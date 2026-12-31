"""
Step 6 -- Shared chain-building utilities.

Functions from the flowchart used by the step 6 chain-building
branch (``branch_sequence_mining``):
  - sort_by_timestamp()
  - dedupe_consecutive()
  - build_entity_chain()
"""

from collections import defaultdict
from typing import Any, Dict, List, Tuple


def sort_by_timestamp(
    merged: List[Dict[str, Any]],
) -> Dict[str, List[Dict[str, Any]]]:
    """Group merged clusters by entity_key and sort by first_seen.

    Returns: {entity_key: [sorted merged-cluster records]}
    """
    entity_clusters: Dict[str, list] = defaultdict(list)
    for rec in merged:
        ek = rec.get("entity_key", "")
        entity_clusters[ek].append(rec)

    sorted_groups: Dict[str, List[Dict[str, Any]]] = {}
    for ek, recs in entity_clusters.items():
        sorted_groups[ek] = sorted(recs, key=lambda r: r.get("first_seen", ""))
    return sorted_groups


def dedupe_consecutive(
    sorted_records: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Collapse consecutive records with the same reason.

    When adjacent clusters share the same reason, merge them:
      - total_count = sum of both
      - first_seen = earlier first_seen
      - last_seen = later last_seen
      - sample_message kept from first occurrence
      - cluster_key joined with '+'

    This removes stutter (e.g. [Unhealthy, Unhealthy, BackOff] → [Unhealthy, BackOff]).

    Step 6 chain builders must look up cluster rows by cluster_key on this *deduped*
    list (deduped_lookup), not on the raw Step 5 merged list — otherwise merged keys
    like "keyA+keyB" miss total_count and sample_message.
    """
    if not sorted_records:
        return []

    deduped = [dict(sorted_records[0])]  # shallow copy
    for rec in sorted_records[1:]:
        prev = deduped[-1]
        if rec.get("reason", "") == prev.get("reason", ""):
            # Merge into previous
            prev["total_count"] = prev.get("total_count", 0) + rec.get("total_count", 0)
            prev["event_count"] = prev.get("event_count", 0) + rec.get("event_count", 0)
            if rec.get("last_seen", "") > prev.get("last_seen", ""):
                prev["last_seen"] = rec["last_seen"]
            prev["cluster_key"] = f"{prev['cluster_key']}+{rec['cluster_key']}"
        else:
            deduped.append(dict(rec))

    return deduped


def build_entity_chain(
    deduped_records: List[Dict[str, Any]],
) -> List[Tuple[str, str, str]]:
    """Convert deduped merged records into a simple (reason, first_seen, cluster_key) sequence.

    This is the canonical chain representation used by the step 6
    sequence-mining branch.
    """
    return [(r["reason"], r["first_seen"], r["cluster_key"]) for r in deduped_records]
