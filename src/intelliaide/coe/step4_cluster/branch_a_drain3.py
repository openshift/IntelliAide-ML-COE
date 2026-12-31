"""
Step 4 -- Branch A: Drain3 Template Mining

Flatten each event's text into a string, run Drain3 template mining,
produce cluster_key = entity_key + reason + template_id.

Core Drain3 logic copied from Version_V1/Machine-learning/ML_YAML_CLASSIFICATION.py
(process_objects_with_drain3, flatten helpers) and adapted for the
Chronology Builder intermediate data format.

Input:  Dict[str, List[dict]] -- entity buckets from step3
Output: List[dict] -- cluster records
"""

from typing import Any, Dict, List, Tuple

try:
    from drain3 import TemplateMiner
    from drain3.masking import MaskingInstruction
    from drain3.template_miner_config import TemplateMinerConfig

    DRAIN3_AVAILABLE = True
except ImportError:
    DRAIN3_AVAILABLE = False


# ---------------------------------------------------------------------------
# Helpers copied from Version_V1 ML_YAML_CLASSIFICATION.py, adapted
# ---------------------------------------------------------------------------


def _flatten_event_to_string(event: dict) -> str:
    """Flatten an enriched event dict into a single string for Drain3.

    Uses masked_text (reason + message with IDs masked) as the primary
    content, plus type and entity kind for structural context.
    """
    parts = []
    etype = event.get("type", "")
    if etype:
        parts.append(f"type:{etype}")

    reason = event.get("reason", "")
    if reason:
        parts.append(f"reason:{reason}")

    masked = event.get("masked_text", "")
    if masked:
        parts.append(masked)

    kind = event.get("involvedObject", {}).get("kind", "")
    if kind:
        parts.append(f"kind:{kind}")

    return " ".join(parts)


def _create_drain3_miner(cfg_drain3: dict) -> "TemplateMiner":
    """Create and configure a Drain3 TemplateMiner.

    Uses drain_sim_th / drain_depth / drain_max_children (Drain3 API names) so
    config.yaml step4_cluster.drain3 values actually apply. MaskingInstruction
    replaces legacy dict masking so UUID/timestamp/number patterns are applied.
    """
    config = TemplateMinerConfig()
    config.drain_sim_th = cfg_drain3.get("sim_th", 0.3)
    config.drain_depth = cfg_drain3.get("depth", 4)
    config.drain_max_children = cfg_drain3.get("max_children", 100)
    config.profiling_enabled = False

    config.masking_instructions = [
        MaskingInstruction(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
            "UUID",
        ),
        MaskingInstruction(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
            "TIMESTAMP",
        ),
        MaskingInstruction(
            r"\d+",
            "NUM",
        ),
    ]
    return TemplateMiner(config=config)


def _extract_drain3_results(
    miner: "TemplateMiner",
) -> Tuple[Dict[int, int], List[dict]]:
    """Extract cluster sizes and template list from miner (Version_V1 pattern)."""
    cluster_sizes: Dict[int, int] = {}
    template_list: List[dict] = []

    clusters = miner.drain.clusters if hasattr(miner, "drain") else []
    if isinstance(clusters, dict):
        cluster_list = list(clusters.values())
    elif hasattr(clusters, "__iter__"):
        cluster_list = list(clusters)
    else:
        cluster_list = []

    for cluster in cluster_list:
        try:
            cid = getattr(cluster, "cluster_id", None)
            if cid is None:
                continue
            size = getattr(cluster, "size", 1)
            template = (
                cluster.get_template()
                if hasattr(cluster, "get_template")
                else str(cluster)
            )
            cluster_sizes[cid] = size
            template_list.append({"id": cid, "template": template, "size": size})
        except Exception:
            pass

    return cluster_sizes, template_list


def run(buckets: Dict[str, List[Dict[str, Any]]], cfg: dict) -> List[Dict[str, Any]]:
    """Run Drain3 clustering on entity-bucketed events.

    Returns list of cluster dicts:
        cluster_key, entity_key, reason, template_id, template, events
    """
    if not DRAIN3_AVAILABLE:
        raise ImportError("drain3 not installed. pip install drain3")

    cfg_drain3 = cfg.get("step4_cluster", {}).get("drain3", {})
    miner = _create_drain3_miner(cfg_drain3)

    # Flatten all events and feed to Drain3
    all_events: List[dict] = []
    all_strings: List[str] = []
    for entity_key, events in buckets.items():
        for ev in events:
            all_events.append(ev)
            all_strings.append(_flatten_event_to_string(ev))

    # Train Drain3
    for s in all_strings:
        if s.strip():
            miner.add_log_message(s)

    # Match each event to its final cluster
    event_cluster_ids: List[int | None] = []
    for s in all_strings:
        if s.strip():
            result = miner.match(s)
            event_cluster_ids.append(result.cluster_id if result else None)
        else:
            event_cluster_ids.append(None)

    _, template_list = _extract_drain3_results(miner)
    template_map = {t["id"]: t["template"] for t in template_list}

    # Group events by (entity_key, reason, template_id) -> cluster
    cluster_groups: Dict[str, dict] = {}

    for idx, ev in enumerate(all_events):
        tid = event_cluster_ids[idx]
        entity_key = ev.get("entity_key", "")
        reason = ev.get("reason", "")
        ckey = f"{entity_key}|{reason}|tmpl_{tid}"

        if ckey not in cluster_groups:
            cluster_groups[ckey] = {
                "cluster_key": ckey,
                "entity_key": entity_key,
                "reason": reason,
                "template_id": tid,
                "template": template_map.get(tid, ""),
                "events": [],
            }
        cluster_groups[ckey]["events"].append(ev)

    return list(cluster_groups.values())
