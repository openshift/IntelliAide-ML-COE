"""Step 8 -- Summarise: warnings to review, node operations, cascades.

Step 7 tiers answer "which entities are failing", but reviewing a cluster
from a must-gather needs three more views that were previously built only
inside the Pendrive report adapter:

* problems without a hard-failure reason (sustained probe failures, node
  pressure, warning reasons outside the taxonomy live in ``investigate``),
* node operations (reboot / drain / cordon / MCO update) that often
  explain the pod failures shown in ``requires_attention``,
* cascades: one warning hitting several entities nearly simultaneously
  is one cluster-level symptom, not N separate problems.

This step computes those views once, in the pipeline, and writes them
into ``chronology_chains.json`` so every consumer gets the same
classification. The three original tiers keep their name and shape; the
only change to them is two optional fields on requires_attention pods
(``node`` and ``node_in_infrastructure_events``).

New top-level keys (all additive):

* ``warnings_to_review`` -- investigate entities whose warnings matter:
  the hard-failure safety net, singles with unknown/mixed reasons or
  sustained noise, and Node episodes that still carry an actionable
  warning. Sorted by total warnings, descending.
* ``node_operations`` -- per-node episodes (split wherever nothing
  happens for longer than ``node_episode_gap_minutes``) holding at least
  one reason that is neither a noise reason, nor a happy-ending reason,
  nor routine bookkeeping. ``operation`` lists the qualifying reasons
  with their counts, ``outcome`` lists the last recovery of each kind --
  both literal, nothing inferred from absent events. Every event is kept
  in ``all_events`` with ``routine`` flagged, and ``outcome_times``
  carries the same facts in structured form.
* ``cascades`` -- groups of ``cascade_min_pods``+ investigate entities
  sharing the same warning-reason set and message pattern (Drain3
  ``template_id`` when present, masked message otherwise) whose
  ``first_seen`` gaps stay under ``cascade_window_minutes``. No cause is
  attached: time proximity alone does not prove which event triggered a
  cascade. A cascade whose reasons are all noise and where no entity
  exceeds ``sustained_warning_threshold`` warnings is not written; its
  members are only counted.
* ``suppressed_count`` / ``suppressed_keys`` -- noise-only singles and
  noise-only cascades below the threshold, counted (and keyed for
  investigate) instead of shown.
* ``source_file`` -- absolute path of the rewritten chronology JSON.

Thresholds and the routine-reason lists live in config
(``step8_summarise`` in resources/coe/config.yaml). Severity rules come
from the document (``metadata.config.severity_rules``), falling back to
step 7's built-in defaults for hand-built documents.

The pod -> node mapping uses the pod's latest Scheduled event message
("Successfully assigned <ns>/<pod> to <node>") -- the same source the
Pendrive report used, so behaviour is identical; entities without a
Scheduled step simply omit the field. Reading ``spec.nodeName`` from the
must-gather pod YAMLs would be more authoritative but needs a new
ingestion path, and is deliberately left as a follow-up.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from intelliaide.coe.entity_keys import parse_entity_key
from intelliaide.coe.recovery import recovery_follows_failure
from intelliaide.coe.step7_combine.combine_outputs import (
    DEFAULT_CONDITION_RECOVERY_REASONS,
    DEFAULT_HAPPY_ENDING_POSITIVE_REASONS,
    DEFAULT_HARD_FAILURE_REASONS,
    DEFAULT_WARNINGS_IGNORE_AFTER_TERMINAL,
)
from intelliaide.coe.step9_export.chronology_exports import write_coe_json

# "Successfully assigned <ns>/<pod> to <node>".
_SCHEDULED_NODE_RE = re.compile(r"Successfully assigned \S+ to (\S+)")

# Friendly labels for the outcome sentence; unknown reasons keep their
# own name. Wording lives here so consumers parsing ``outcome_times``
# do not depend on it.
_OUTCOME_LABELS = {
    "NodeReady": "Ready",
    "NodeReadyTransition": "Ready",
    "NodeNotReady": "NotReady",
    "NodeNotReadyTransition": "NotReady",
    "Uncordon": "schedulable",
    "Cordon": "unschedulable",
    "Drain": "drained",
    "Reboot": "reboot",
    "Rebooted": "rebooted",
    "OSUpdateStarted": "OS update started",
    "NodeDone": "update done",
    "ConnectivityRestored": "connectivity restored",
    "NodeHasNoDiskPressure": "disk pressure cleared",
    "NodeHasSufficientMemory": "memory pressure cleared",
    "NodeHasSufficientPID": "pid pressure cleared",
}

# Fallback cascade pattern (used only when a step carries no Drain3
# template_id): mask UUIDs, IP:port, long hex ids, numbers, and the
# entity's own name/namespace before comparing messages.
_EVIDENCE_MASKS = (
    (
        re.compile(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
        ),
        "<UUID>",
    ),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<IP>"),
    (re.compile(r"\b[0-9a-fA-F]{6,}\b"), "<ID>"),
    (re.compile(r"\d+"), "<NUM>"),
)

DEFAULTS: Dict[str, Any] = {
    "node_episode_gap_minutes": 60,
    "cascade_window_minutes": 10,
    "cascade_min_pods": 2,
    "sustained_warning_threshold": 20,
    "routine_node_reasons": [
        "NodeAllocatableEnforced",
        "RegisteredNode",
        "ConfigDriftMonitorStarted",
        "ConfigDriftMonitorStopped",
        "AddSigtermProtection",
        "RemoveSigtermProtection",
    ],
    "pressure_cleared_by": {
        "NodeDiskPressure": ["NodeHasNoDiskPressure"],
        "NodeMemoryPressure": ["NodeHasSufficientMemory"],
        "NodePIDPressure": ["NodeHasSufficientPID"],
    },
}


def _cfg8(cfg: dict) -> Dict[str, Any]:
    """Merge the packaged defaults with the ``step8_summarise`` config."""
    merged = dict(DEFAULTS)
    merged.update(cfg.get("step8_summarise") or {})
    merged["routine_node_reason_set"] = frozenset(merged["routine_node_reasons"])
    return merged


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts


def _step_sort_key(step: dict) -> datetime:
    return (
        _parse_ts(step.get("first_seen"))
        or _parse_ts(step.get("last_seen"))
        or datetime.min
    )


def _rules(document: dict, cfg: Optional[dict] = None) -> Dict[str, Any]:
    """Severity rules from the document, with step 7 defaults as fallback.

    An explicit empty list is honoured -- the operator asked for no
    suppression -- and only missing or null values fall back, first to
    the pipeline config (``step7_combine``), then to the packaged
    defaults. ``condition_recovery_reasons`` is not part of the step 7
    export, so it comes from the config or the defaults.
    """
    config = (document.get("metadata") or {}).get("config") or {}
    rules = config.get("severity_rules") or {}
    cfg7 = (cfg or {}).get("step7_combine") or {}

    def pick(key: str, default) -> list:
        value = rules.get(key)
        if value is None:
            value = cfg7.get(key)
        return value if value is not None else list(default)

    condition = rules.get("condition_recovery_reasons")
    if condition is None:
        condition = cfg7.get("condition_recovery_reasons")
    if condition is None:
        condition = DEFAULT_CONDITION_RECOVERY_REASONS
    condition = {
        warning: frozenset((recoveries,) if isinstance(recoveries, str) else recoveries)
        for warning, recoveries in dict(condition).items()
    }

    return {
        "hard": frozenset(pick("hard_failure_reasons", DEFAULT_HARD_FAILURE_REASONS)),
        "noise": frozenset(
            pick(
                "warnings_ignore_after_terminal", DEFAULT_WARNINGS_IGNORE_AFTER_TERMINAL
            )
        ),
        "happy": frozenset(
            pick("happy_ending_positive_reasons", DEFAULT_HAPPY_ENDING_POSITIVE_REASONS)
        ),
        "condition_recovery": condition,
    }


def _entity_meta(entity_key: str) -> Dict[str, str]:
    parsed = parse_entity_key(entity_key)
    if parsed is not None:
        return {
            "kind": parsed.kind,
            "name": parsed.name,
            "namespace": parsed.namespace,
        }
    return {"kind": "", "name": entity_key, "namespace": ""}


def _warning_steps(chain: List[dict]) -> List[dict]:
    return [step for step in chain if step.get("event_type") == "Warning"]


def _total_warnings(chain: List[dict]) -> int:
    return sum(int(step.get("total_count") or 0) for step in _warning_steps(chain))


def _first_seen_of(chain: List[dict]) -> str:
    stamps = [step.get("first_seen") for step in chain if step.get("first_seen")]
    return min(stamps) if stamps else ""


def _last_seen_of(chain: List[dict]) -> str:
    stamps = [step.get("last_seen") for step in chain if step.get("last_seen")]
    return max(stamps) if stamps else ""


def _node_from_scheduled(chain: List[dict]) -> Optional[str]:
    """Latest node from "Successfully assigned <ns>/<pod> to <node>"."""
    node = None
    for step in chain:
        match = _SCHEDULED_NODE_RE.search(step.get("sample_message") or "")
        if match:
            node = match.group(1)
    return node


def _evidence_pattern(message: Any, name: str, namespace: str) -> str:
    """Mask a message for cascade comparison.

    The entity's own name and namespace are replaced first, as ``<pod>``
    and ``<ns>``, so a digit-bearing name is never mangled into generic
    number tokens before the exact replacement can find it; the generic
    masks run afterwards for everything else in the message.
    """
    text = str(message or "")
    if name:
        text = text.replace(name, "<pod>")
    if namespace:
        text = text.replace(namespace, "<ns>")
    for pattern, token in _EVIDENCE_MASKS:
        text = pattern.sub(token, text)
    return text


def _hhmm(raw: str, ts: Optional[datetime]) -> str:
    return ts.strftime("%H:%M") if ts is not None else raw


# ── Node episodes ─────────────────────────────────────────────────────────


def _routine_flags(episode: List[dict], cfg8: Dict[str, Any]) -> List[bool]:
    """Routine flag per event, honouring the pressure-recovery rule."""
    reasons = {row.get("reason") for row in episode}
    flags = []
    for row in episode:
        reason = row.get("reason") or ""
        routine = reason in cfg8["routine_node_reason_set"]
        if not routine:
            for pressure, cleared in cfg8["pressure_cleared_by"].items():
                if reason in cleared and pressure not in reasons:
                    # No matching pressure started in this episode, so the
                    # report is steady-state bookkeeping, not a recovery.
                    routine = True
                    break
        flags.append(routine)
    return flags


def _operation_summary(
    episode: List[dict], flags: List[bool], rules: Dict[str, frozenset]
) -> str:
    """Qualifying reasons with counts, e.g. "Cordon + Rebooted ×2"."""
    counts: Dict[str, int] = {}
    order: List[str] = []
    for row, routine in zip(episode, flags):
        reason = row.get("reason") or ""
        if routine or reason in rules["noise"] or reason in rules["happy"]:
            continue
        if reason not in counts:
            counts[reason] = 0
            order.append(reason)
        counts[reason] += int(row.get("total_count") or 0)
    return " + ".join(
        reason if counts[reason] == 1 else f"{reason} ×{counts[reason]}"
        for reason in order
    )


def _outcome_summary(
    episode: List[dict], flags: List[bool], rules: Dict[str, frozenset]
) -> Tuple[str, dict]:
    """Last recovery of each kind, e.g. "Ready at 08:06, schedulable at 08:14".

    The ``operation`` sentence already lists the doings (qualifying
    reasons with counts); the outcome lists the last happy-ending event
    of each kind -- the recoveries. Returns (sentence, outcome_times);
    an episode with no recovery has an empty outcome, because nothing
    is inferred from events that are absent.
    """
    times: Dict[str, str] = {}
    stamps: Dict[str, datetime] = {}
    for row, routine in zip(episode, flags):
        if routine:
            continue
        reason = row.get("reason") or ""
        if reason not in rules["happy"]:
            continue
        raw = row.get("last_seen") or row.get("first_seen") or ""
        ts = _parse_ts(raw) or datetime.min
        if reason not in stamps or ts > stamps[reason]:
            stamps[reason] = ts
            times[reason] = raw
    parts = []
    for reason in sorted(times, key=lambda r: stamps[r]):
        label = _OUTCOME_LABELS.get(reason, reason)
        parts.append(f"{label} at {_hhmm(times[reason], _parse_ts(times[reason]))}")
    return ", ".join(parts), times


def _episode_actionable(
    episode: List[dict],
    node_warnings: Set[str],
    rules: Dict[str, Any],
) -> List[str]:
    """Warning reasons actionable within THIS episode only.

    A Warning row is actionable when its reason belongs to the node's
    warning_reasons (step 7 found it unresolved somewhere on the node)
    and nothing later in the same episode recovers it -- the
    condition-scoped recovery map decides what counts as recovery when
    the reason is mapped there (a generic positive must not clear an
    active pressure), the generic happy set otherwise. A warning
    recovered inside its episode makes the episode an operation, so a
    later active warning on the same node cannot resurrect an earlier
    resolved episode in review.

    Recovery is judged with the same temporal rule step 7 uses
    (``coe.recovery``): the recovery must start strictly after the
    warning's last occurrence. A set intersection over later reasons
    treated a NodeReady at 10:00 as clearing a warning that went on
    until 11:00, so step 7 kept the node in ``investigate`` while this
    step reported a resolved operation and no warning to review.
    """
    actionable: Set[str] = set()
    for index, row in enumerate(episode):
        if row.get("event_type") != "Warning":
            continue
        reason = row.get("reason") or ""
        if reason not in node_warnings:
            continue
        accepted = rules["condition_recovery"].get(reason)
        if accepted is None:
            accepted = rules["happy"]
        recovered = any(
            (later.get("reason") or "") in accepted
            and recovery_follows_failure(row, later)
            for later in episode[index + 1 :]
        )
        if recovered:
            continue
        actionable.add(reason)
    return sorted(actionable)


def _episode_entry(
    name: str,
    episode: List[dict],
    node_warnings: Set[str],
    rules: Dict[str, Any],
    cfg8: Dict[str, Any],
) -> Optional[dict]:
    """Build one node episode entry, or None when nothing is worth showing."""
    flags = _routine_flags(episode, cfg8)
    actionable = _episode_actionable(episode, node_warnings, rules)
    if not actionable:
        qualifies = any(
            not routine
            and (row.get("reason") or "") not in rules["noise"]
            and (row.get("reason") or "") not in rules["happy"]
            for row, routine in zip(episode, flags)
        )
        if not qualifies:
            return None  # routine-only episode

    operation = _operation_summary(episode, flags, rules)
    outcome, outcome_times = _outcome_summary(episode, flags, rules)

    all_events = []
    for row, routine in zip(episode, flags):
        event = {k: v for k, v in row.items() if not k.startswith("_")}
        event["routine"] = routine
        all_events.append(event)

    source_keys: List[str] = []
    for row in episode:
        for key in row.get("_source_keys") or [row.get("_source_key")]:
            if key and key not in source_keys:
                source_keys.append(key)

    return {
        "key": f"Node/{name}@{episode[0].get('first_seen') or ''}",
        "kind": "Node",
        "name": name,
        "namespace": "",
        "operation": operation,
        "outcome": outcome,
        "outcome_times": outcome_times,
        "all_events": all_events,
        "warning_reasons": actionable,
        "total_warnings": sum(
            int(row.get("total_count") or 0)
            for row in episode
            if row.get("event_type") == "Warning"
        ),
        "first_seen": episode[0].get("first_seen") or "",
        "last_seen": _last_seen_of(episode),
        "source_keys": source_keys,
    }


def _node_view(
    document: dict, rules: Dict[str, frozenset], cfg8: Dict[str, Any]
) -> Tuple[List[dict], List[dict]]:
    """Merge node entities per name, split episodes, classify each once.

    Entities are already one-per-node in this pipeline (step 2 repairs
    cluster-scoped identity), but merging by name keeps the step correct
    for exports where kubelet, node-controller and MCO split one node.
    """
    per_node: Dict[str, List[dict]] = {}
    warnings_per_node: Dict[str, Set[str]] = {}
    for tier in ("investigate", "normal"):
        for entity_key, entity in (document.get(tier) or {}).items():
            meta = _entity_meta(entity_key)
            if meta["kind"] != "Node":
                continue
            for step in entity.get("chain") or []:
                row = dict(step)
                row["_source_key"] = entity_key
                per_node.setdefault(meta["name"], []).append(row)
            if tier == "investigate":
                warnings_per_node.setdefault(meta["name"], set()).update(
                    entity.get("warning_reasons") or []
                )

    operations: List[dict] = []
    review_nodes: List[dict] = []
    gap_seconds = int(cfg8["node_episode_gap_minutes"]) * 60

    for name in sorted(per_node):
        rows = sorted(per_node[name], key=_step_sort_key)

        # Split by elapsed activity FIRST. Inactivity is measured against
        # the maximum end seen so far in the episode, not just the
        # previous row's end: a long-running interval can overlap rows
        # that end earlier, and one continuous operation must not appear
        # as two incidents. The maximum resets after each split.
        episodes: List[List[dict]] = []
        current: List[dict] = []
        max_end: Optional[datetime] = None
        for row in rows:
            if current:
                row_start = _parse_ts(row.get("first_seen"))
                if (
                    row_start is not None
                    and max_end is not None
                    and (row_start - max_end).total_seconds() > gap_seconds
                ):
                    episodes.append(current)
                    current = []
                    max_end = None
            current.append(row)
            row_end = _parse_ts(row.get("last_seen") or row.get("first_seen"))
            if row_end is not None and (max_end is None or row_end > max_end):
                max_end = row_end
        if current:
            episodes.append(current)

        # Episodes keep every raw event: counts are aggregated only for
        # the operation label, so event types, timing and sources stay
        # in all_events.
        node_warnings = warnings_per_node.get(name, set())
        for episode in episodes:
            entry = _episode_entry(name, episode, node_warnings, rules, cfg8)
            if entry is None:
                continue
            if entry["warning_reasons"]:
                review_nodes.append(entry)
            else:
                operations.append(entry)

    operations.sort(key=lambda e: (e["first_seen"], e["name"]))
    return operations, review_nodes


# ── Investigate entities: cascades and singles ────────────────────────────


def _review_card(entity_key: str, entity: dict, meta: dict, reason_list: List[str]):
    """A warnings_to_review card for one investigate entity."""
    chain = entity.get("chain") or []
    card = {
        "key": entity_key,
        "kind": meta["kind"],
        "name": meta["name"],
        "namespace": meta["namespace"],
        "chain": chain,
        "warning_reasons": list(reason_list),
        "total_warnings": _total_warnings(chain),
        "first_seen": _first_seen_of(chain),
        "last_seen": _last_seen_of(chain),
        "suppressed_warning_reasons": sorted(
            set(entity.get("suppressed_warning_reasons") or [])
        ),
    }
    if meta["kind"] == "Pod":
        node = _node_from_scheduled(chain)
        if node:
            card["node"] = node
    return card


def _evidence_steps_by_reason(chain: List[dict], wanted: Set[str]) -> Dict[str, dict]:
    """Representative step per reason, preferring the Warning occurrence.

    A reason enters ``warning_reasons`` through a Warning-type (or
    hard-failure) step; choosing that step -- rather than the first
    occurrence of the reason -- keeps the cascade pattern and evidence
    tied to the actionable event.
    """
    chosen: Dict[str, dict] = {}
    for step in chain:
        reason = step.get("reason") or ""
        if reason not in wanted:
            continue
        existing = chosen.get(reason)
        if existing is None or (
            existing.get("event_type") != "Warning"
            and step.get("event_type") == "Warning"
        ):
            chosen[reason] = step
    return chosen


def _pattern_key(entity: dict, meta: dict, warning_reasons: List[str]) -> tuple:
    """(reason, pattern) per warning reason for cascade grouping.

    The pattern is the Drain3 ``template_id`` of the evidence step's
    merged message when there is one, and the masked message otherwise,
    so two entities only cluster when their evidence says the same thing.
    """
    wish = set(warning_reasons)
    evidence_by_reason = _evidence_steps_by_reason(entity.get("chain") or [], wish)
    parts = []
    for reason in sorted(wish):
        step = evidence_by_reason.get(reason)
        if step is None:
            parts.append((reason, "none"))
        elif step.get("template_id") is not None:
            parts.append((reason, f"tmpl:{step.get('template_id')}"))
        else:
            parts.append(
                (
                    reason,
                    "msg:"
                    + _evidence_pattern(
                        step.get("sample_message"), meta["name"], meta["namespace"]
                    ),
                )
            )
    return tuple(parts)


def _time_clusters(members: List[dict], window_minutes: int) -> List[List[dict]]:
    """Split group members into clusters whose first_seen gaps stay inside *window*."""
    clusters: List[List[dict]] = []
    current: List[dict] = []
    previous_ts: Optional[datetime] = None
    for member in sorted(
        members, key=lambda m: _parse_ts(m["first_seen"]) or datetime.min
    ):
        ts = _parse_ts(member["first_seen"])
        if current and (
            ts is None
            or previous_ts is None
            or (ts - previous_ts).total_seconds() > window_minutes * 60
        ):
            clusters.append(current)
            current = []
        current.append(member)
        previous_ts = ts
    if current:
        clusters.append(current)
    return clusters


def _cascade_entry(cluster: List[dict], warning_reasons: List[str], cfg8: dict):
    """One cascade card. No cause is attached: proximity is not proof."""
    pods = []
    evidence_by_reason: Dict[str, Tuple[str, str]] = {}
    namespaces: Set[str] = set()
    first_seen = ""
    last_seen = ""
    for member in cluster:
        chain = member["entity"].get("chain") or []
        own_evidence = {
            reason: step.get("sample_message") or ""
            for reason, step in _evidence_steps_by_reason(
                chain, set(warning_reasons)
            ).items()
        }
        for reason, message in own_evidence.items():
            existing = evidence_by_reason.get(reason)
            if existing is None or (
                member["first_seen"]
                and (not existing[0] or member["first_seen"] < existing[0])
            ):
                evidence_by_reason[reason] = (member["first_seen"], message)
        pods.append(
            {
                "key": member["key"],
                "kind": member["meta"]["kind"],
                "namespace": member["meta"]["namespace"],
                "name": member["meta"]["name"],
                "first_seen": member["first_seen"],
                "total_warnings": member["total_warnings"],
                "evidence": own_evidence,
            }
        )
        if member["meta"]["namespace"]:
            namespaces.add(member["meta"]["namespace"])
        member_last = _last_seen_of(chain)
        if member["first_seen"] and (
            not first_seen or member["first_seen"] < first_seen
        ):
            first_seen = member["first_seen"]
        if member_last and (not last_seen or member_last > last_seen):
            last_seen = member_last
    evidence = [
        {
            "reason": reason,
            "message": evidence_by_reason[reason][1],
            "pods": len(cluster),
        }
        for reason in sorted(warning_reasons)
    ]
    return {
        "count": len(cluster),
        "reasons": sorted(warning_reasons),
        "namespaces": sorted(namespaces),
        "first_seen": first_seen,
        "last_seen": last_seen,
        "window_minutes": cfg8["cascade_window_minutes"],
        "evidence": evidence,
        "pods": pods,
    }


def _investigate_view(document, rules, cfg8):
    """Classify investigate entities: safety net, cascades, singles, hidden.

    Returns (hard_cards, review_cards, cascades, suppressed_keys).
    """
    hard_cards: List[dict] = []
    groups: Dict[tuple, List[dict]] = {}
    singles: List[dict] = []
    suppressed_keys: List[str] = []
    cascades: List[dict] = []
    review_cards: List[dict] = []

    threshold = int(cfg8["sustained_warning_threshold"])
    window = int(cfg8["cascade_window_minutes"])
    min_pods = int(cfg8["cascade_min_pods"])

    for entity_key, entity in (document.get("investigate") or {}).items():
        meta = _entity_meta(entity_key)
        if meta["kind"] == "Node":
            continue  # handled by the node-episode view
        reason_list = sorted(set(entity.get("warning_reasons") or []))
        if not reason_list:
            continue
        chain = entity.get("chain") or []
        if set(reason_list) & rules["hard"]:
            # Safety net: hard-failure reasons normally land in
            # requires_attention at step 7; anything that slipped through
            # is shown directly rather than clustered or hidden.
            hard_cards.append(_review_card(entity_key, entity, meta, reason_list))
            continue
        member = {
            "key": entity_key,
            "entity": entity,
            "meta": meta,
            "reasons": reason_list,
            "first_seen": _first_seen_of(chain),
            "total_warnings": _total_warnings(chain),
        }
        if meta["kind"] != "Pod":
            # Cascades are a pod phenomenon: every other kind is
            # evaluated on its own and never clustered.
            singles.append(member)
            continue
        member["pattern_key"] = _pattern_key(entity, meta, reason_list)
        groups.setdefault(member["pattern_key"], []).append(member)

    for pattern_key in sorted(groups, key=str):
        for cluster in _time_clusters(groups[pattern_key], window):
            if len(cluster) >= min_pods:
                all_noise = all(set(m["reasons"]) <= rules["noise"] for m in cluster)
                quiet = all(m["total_warnings"] <= threshold for m in cluster)
                if all_noise and quiet:
                    # A noise-only cascade under the threshold is one
                    # cluster-level non-event: counted, never shown.
                    suppressed_keys.extend(m["key"] for m in cluster)
                else:
                    cascades.append(
                        _cascade_entry(cluster, cluster[0]["reasons"], cfg8)
                    )
            else:
                # Below the cascade minimum every member is evaluated on
                # its own; none is dropped.
                singles.extend(cluster)

    for member in singles:
        if (
            set(member["reasons"]) <= rules["noise"]
            and member["total_warnings"] <= threshold
        ):
            suppressed_keys.append(member["key"])
        else:
            review_cards.append(
                _review_card(
                    member["key"],
                    member["entity"],
                    member["meta"],
                    member["reasons"],
                )
            )

    cascades.sort(key=lambda c: (-c["count"], c["first_seen"]))
    return hard_cards, review_cards, cascades, suppressed_keys


def run(document: dict, cfg: dict):
    """Summarise the step-7 tiers and write the extended chronology JSON.

    Returns ``(document, summary)`` where *document* carries the four new
    top-level keys plus ``source_file``, and *summary* holds the counts
    for the pipeline's run summary. The three tiers keep their name and
    shape; only requires_attention pods gain the optional ``node`` and
    ``node_in_infrastructure_events`` fields.

    Non-JSON step 7 output (the flat CSV export) has no place for the
    summary lists, so the step is a no-op for it.
    """
    if not isinstance(document, dict):
        raise ValueError("document must be a dict")
    if (cfg.get("step7_combine") or {}).get("format", "json") != "json":
        return document, {"summarise_skipped": "step7 format is not json"}

    cfg8 = _cfg8(cfg)
    rules = _rules(document, cfg)

    operations, review_nodes = _node_view(document, rules, cfg8)
    hard_cards, review_cards, cascades, suppressed = _investigate_view(
        document, rules, cfg8
    )

    review = review_nodes + hard_cards + review_cards
    review.sort(
        key=lambda card: (-card["total_warnings"], card["first_seen"], card["key"])
    )

    shown_nodes = {entry["name"] for entry in operations}
    shown_nodes.update(entry["name"] for entry in review_nodes)

    for entity_key, entity in (document.get("requires_attention") or {}).items():
        if _entity_meta(entity_key)["kind"] != "Pod":
            continue
        node = _node_from_scheduled(entity.get("chain") or [])
        if node:
            entity["node"] = node
            entity["node_in_infrastructure_events"] = node in shown_nodes

    out_dir = Path(cfg.get("pipeline", {}).get("output_dir", "output/"))
    path = Path(
        (cfg.get("_report_context") or {}).get("json_source_path")
        or out_dir / "chronology_chains.json"
    )

    extended = dict(document)
    extended["warnings_to_review"] = review
    extended["node_operations"] = operations
    extended["cascades"] = cascades
    extended["suppressed_count"] = {
        "investigate": len(suppressed),
        "normal": len(document.get("normal") or {}),
    }
    extended["suppressed_keys"] = {"investigate": sorted(suppressed)}
    extended["source_file"] = str(path)

    write_coe_json(extended, path)

    return extended, {
        "warnings_to_review": len(review),
        "node_operations": len(operations),
        "cascades": len(cascades),
        "suppressed_investigate": len(suppressed),
    }
