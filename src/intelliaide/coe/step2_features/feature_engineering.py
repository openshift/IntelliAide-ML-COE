"""
Step 2 -- Feature Engineering

For each event dict from Step 1, add:
  - entity_key:    stable object identity (namespace/kind/name#uid=...)
  - display_name:  Kind/name for UI
  - object_ref:    normalized involvedObject struct
  - text / masked_text / log_count / duration_sec / timestamps metadata

Cluster-scoped kinds (Node, ClusterVersion, ClusterOperator,
MachineConfigPool) get extra identity repair -- see
``_canonicalise_cluster_scoped``.
"""

import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from intelliaide.coe.step2_features.masking import mask_with_registry
from intelliaide.coe.step2_features.timestamps import (
    enrich_timestamp_fields,
    parse_ts_utc_naive,
)

# Masking patterns (fallback if masking module missing - use inline)
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")
_NUMERIC_ID_RE = re.compile(r"\b[0-9a-fA-F]{6,}\b")

# Kinds that exist outside any namespace. Events referencing them are
# recorded in whichever namespace the reporting controller lives in, which
# would otherwise split one object across several entity keys.
DEFAULT_CLUSTER_SCOPED_KINDS = (
    "Node",
    "ClusterVersion",
    "ClusterOperator",
    "MachineConfigPool",
)

# Canonical namespace segment for cluster-scoped entity keys. Replaces the
# reporting namespace so every reference to one object agrees.
CLUSTER_SCOPE_LABEL = "cluster"

_UID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _cluster_scoped_kinds(cfg: dict) -> frozenset:
    """Resolve which kinds receive cluster-scoped identity treatment."""
    configured = cfg.get("step2_features", {}).get("cluster_scoped_kinds")
    if configured is None:
        return frozenset(DEFAULT_CLUSTER_SCOPED_KINDS)
    return frozenset(configured)


def _canonicalise_cluster_scoped(
    object_ref: dict,
    uid_index: Optional[Dict[Tuple[str, str], str]],
) -> dict:
    """Repair namespace and UID for one cluster-scoped object reference.

    Two defects in collected events fragment a single object:

    1. Namespace drift -- the object has no namespace, so the event's own
       namespace leaks into the key and the same object appears several
       times (once per reporting controller).

    2. Unusable UID -- some controllers set ``involvedObject.uid`` to the
       object *name*, others leave it empty. Both break UID-based
       identity, and an empty UID additionally triggers the ``#novuid``
       disambiguator, which splits every event into its own entity.

    The cluster-scoped resource files are authoritative for the real UID,
    so ``uid_index`` (from Step 1's cluster-state parser) repairs the
    reference when available. Mutates and returns ``object_ref``.
    """
    object_ref["namespace"] = CLUSTER_SCOPE_LABEL

    name = object_ref.get("name") or ""
    uid = object_ref.get("uid") or ""
    if _UID_RE.match(uid) and uid != name:
        return object_ref

    resolved = ""
    if uid_index:
        resolved = uid_index.get((object_ref.get("kind") or "", name), "")
    # No authoritative UID: drop the bogus value so the name-based key is
    # used rather than keying on a UID that is really a name.
    object_ref["uid"] = resolved
    return object_ref


def _build_object_ref(event: dict) -> dict:
    io = event.get("involvedObject") or {}
    if not isinstance(io, dict):
        io = {}
    ns = event.get("namespace") or io.get("namespace") or ""
    return {
        "namespace": ns,
        "apiVersion": io.get("apiVersion", ""),
        "kind": io.get("kind", "") or "Unknown",
        "name": io.get("name", "") or "unknown",
        "uid": io.get("uid", "") or "",
    }


def _build_display_name(object_ref: dict) -> str:
    return f"{object_ref['kind']}/{object_ref['name']}"


def _base_entity_key(object_ref: dict) -> str:
    ns = object_ref.get("namespace") or "default"
    kind = object_ref.get("kind") or "Unknown"
    name = object_ref.get("name") or "unknown"
    uid = object_ref.get("uid") or ""
    if uid:
        return f"{ns}/{kind}/{name}#uid={uid}"
    return f"{ns}/{kind}/{name}#novuid"


def _apply_cluster_prefix(entity_key: str, cfg: dict) -> str:
    cluster_id = cfg.get("pipeline", {}).get("cluster_id", "")
    if cluster_id:
        return f"{cluster_id}|{entity_key}"
    return entity_key


def _build_text(event: dict) -> str:
    reason = event.get("reason", "") or ""
    message = event.get("message", "") or ""
    return f"{reason} {message}".strip()


def _mask_text(text: str, cfg_features: dict) -> str:
    try:
        masked, _registry = mask_with_registry(text, cfg_features)
        return masked
    except Exception:
        masked = text
        if cfg_features.get("mask_uuids", True):
            masked = _UUID_RE.sub("<UUID>", masked)
        if cfg_features.get("mask_ips", True):
            masked = _IP_RE.sub("<IP>", masked)
        if cfg_features.get("mask_numeric_ids", True):
            masked = _NUMERIC_ID_RE.sub("<ID>", masked)
        return masked


def _compute_duration(event: dict) -> float:
    first = parse_ts_utc_naive(str(event.get("firstTimestamp", "")))
    last = parse_ts_utc_naive(str(event.get("lastTimestamp", "")))
    if first and last:
        delta = (last - first).total_seconds()
        return max(0.0, delta)
    return 0.0


def _disambiguate_novuid_keys(enriched: List[Dict[str, Any]]) -> None:
    """Append #ev= suffix when same novuid key collides within one collection."""
    groups: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    for ev in enriched:
        if "#novuid" not in ev.get("entity_key", ""):
            continue
        # Cluster-scoped objects are singletons identified by name, so a
        # repeated novuid key is the same object, not a collision. Splitting
        # them per event would scatter one object's chain across many
        # single-step entities.
        if ev.get("_cluster_scoped"):
            continue
        key = (
            ev.get("_collection_id", ""),
            ev.get("entity_key", ""),
        )
        groups[key].append(ev)

    for (_coll, base_key), evs in groups.items():
        event_uids = {e.get("event_uid") or "" for e in evs}
        event_uids.discard("")
        if len(evs) <= 1 or len(event_uids) <= 1:
            continue
        for ev in evs:
            euid = (ev.get("event_uid") or "").strip()
            if euid:
                ev["entity_key"] = f"{base_key}#ev={euid[:8]}"


def run(events: List[Dict[str, Any]], cfg: dict) -> List[Dict[str, Any]]:
    """Enrich events with derived features.

    Config (``step2_features``):
        cluster_scoped_kinds (list): kinds treated as cluster-scoped for
            identity purposes. Defaults to Node, ClusterVersion,
            ClusterOperator, MachineConfigPool.

    ``cfg["_cluster_state_uid_index"]``, populated by Step 1's
    cluster-state parser, supplies authoritative UIDs for those kinds.
    """
    cfg_features = cfg.get("step2_features", {})
    cluster_kinds = _cluster_scoped_kinds(cfg)
    uid_index = cfg.get("_cluster_state_uid_index") or {}

    enriched = []
    for ev in events:
        ev = dict(ev)
        object_ref = _build_object_ref(ev)
        if object_ref.get("kind") in cluster_kinds:
            object_ref = _canonicalise_cluster_scoped(object_ref, uid_index)
            ev["_cluster_scoped"] = True
            ev["namespace"] = ""
        ev["object_ref"] = object_ref
        ev["display_name"] = _build_display_name(object_ref)
        ev["entity_key"] = _apply_cluster_prefix(_base_entity_key(object_ref), cfg)
        enrich_timestamp_fields(ev)
        ev["text"] = _build_text(ev)
        try:
            masked, registry = mask_with_registry(ev["text"], cfg_features)
            ev["masked_text"] = masked
            ev["mask_registry"] = registry
        except Exception:
            ev["masked_text"] = _mask_text(ev["text"], cfg_features)
        ev["log_count"] = int(ev.get("count", 1))
        ev["duration_sec"] = _compute_duration(ev)
        ev["source_component"] = (
            ev.get("source", {}).get("component", "")
            if isinstance(ev.get("source"), dict)
            else ""
        )
        ev["action"] = ev.get("action", "")
        enriched.append(ev)

    _disambiguate_novuid_keys(enriched)
    return enriched
