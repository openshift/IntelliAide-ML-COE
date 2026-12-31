"""
Step 3 -- Entity Bucket

Group enriched events by entity_key.
Optionally filter to specific kinds (Pod, Node, PVC).
Records inclusion stats and relationship / precision metadata on cfg.

Workload grouping is *not* done here: step 7 builds the one exported
grouping view from verified ownership. A second map was previously
written to ``cfg["_workload_groups"]`` that no step ever read, and
recomputing the identity rule in two places let the two views drift
(same owner resolved to different group keys). The rule now lives in
``step3_entity.workload_groups.group_identity`` with a single caller.
"""

from collections import defaultdict
from typing import Any, Dict, List

from intelliaide.coe.step3_entity.relationships import build_entity_relationships


def _involved_kind(event: dict) -> str:
    io = event.get("involvedObject") or event.get("object_ref") or {}
    if isinstance(io, dict):
        return io.get("kind") or "Unknown"
    return "Unknown"


def _precision_warnings(buckets: Dict[str, List[dict]]) -> Dict[str, bool]:
    warnings_map: Dict[str, bool] = {}
    for ek, evs in buckets.items():
        precisions = set()
        for ev in evs:
            precisions.add(ev.get("timestamp_precision", "unknown"))
        if "mixed" in precisions:
            warnings_map[ek] = True
        elif "seconds" in precisions and "microseconds" in precisions:
            warnings_map[ek] = True
    return warnings_map


def run(events: List[Dict[str, Any]], cfg: dict) -> Dict[str, List[Dict[str, Any]]]:
    """Group events by entity_key, optionally filtering by kind."""
    allowed_kinds = cfg.get("step3_entity", {}).get("group_by_kinds", [])
    allowed_set = {k.lower() for k in allowed_kinds} if allowed_kinds else set()

    included_by_kind: Dict[str, int] = defaultdict(int)
    excluded_by_kind: Dict[str, int] = defaultdict(int)

    buckets: Dict[str, List[dict]] = defaultdict(list)
    for ev in events:
        kind = _involved_kind(ev)
        entity_key = ev.get("entity_key", "Unknown/unknown")

        if allowed_set and kind.lower() not in allowed_set:
            excluded_by_kind[kind] += 1
            continue

        included_by_kind[kind] += 1
        buckets[entity_key].append(ev)

    bucket_dict = dict(buckets)
    cfg["_entity_filter_report"] = {
        "included_by_kind": dict(sorted(included_by_kind.items())),
        "excluded_by_kind": dict(sorted(excluded_by_kind.items())),
        "included_total": sum(included_by_kind.values()),
        "excluded_total": sum(excluded_by_kind.values()),
    }
    cfg["_entity_relationships"] = build_entity_relationships(bucket_dict)
    cfg["_sort_precision_warnings"] = _precision_warnings(bucket_dict)

    return bucket_dict
