"""
Step 4 -- Branch C: Hybrid (Drain3 + Structured Anchors)

Use Drain3 template_id for message grouping, but keep reason and type
as structured anchors in the cluster key.
cluster_key = entity_key + reason + template_id

This is the recommended default: it gets Drain3's message generalisation
while preserving the semantically meaningful reason/type fields that
pure template mining can blur.

Input:  Dict[str, List[dict]] -- entity buckets from step3
Output: List[dict] -- cluster records
"""

from typing import Any, Dict, List

try:
    from drain3 import TemplateMiner
    from drain3.masking import MaskingInstruction
    from drain3.template_miner_config import TemplateMinerConfig

    DRAIN3_AVAILABLE = True
except ImportError:
    DRAIN3_AVAILABLE = False


def _create_drain3_miner(cfg_drain3: dict) -> "TemplateMiner":
    """Create Drain3 miner (same drain_* config + MaskingInstruction as branch_a)."""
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


def run(buckets: Dict[str, List[Dict[str, Any]]], cfg: dict) -> List[Dict[str, Any]]:
    """Hybrid clustering: Drain3 template_id + structured reason/type anchors."""
    if not DRAIN3_AVAILABLE:
        raise ImportError("drain3 not installed. pip install drain3")

    cfg_drain3 = cfg.get("step4_cluster", {}).get("drain3", {})
    miner = _create_drain3_miner(cfg_drain3)

    # Flatten all events — only feed the message portion to Drain3,
    # reason/type stay as structured anchors
    all_events: List[dict] = []
    all_messages: List[str] = []
    for events in buckets.values():
        for ev in events:
            all_events.append(ev)
            all_messages.append(ev.get("masked_text", "") or "")

    # Train Drain3 on messages only
    for msg in all_messages:
        if msg.strip():
            miner.add_log_message(msg)

    # Match each message to final cluster
    event_template_ids: List[int | None] = []
    for msg in all_messages:
        if msg.strip():
            result = miner.match(msg)
            event_template_ids.append(result.cluster_id if result else None)
        else:
            event_template_ids.append(None)

    # Build template lookup
    template_map: Dict[int, str] = {}
    clusters = miner.drain.clusters if hasattr(miner, "drain") else []
    cluster_list = (
        list(clusters.values())
        if isinstance(clusters, dict)
        else list(clusters)
        if hasattr(clusters, "__iter__")
        else []
    )
    for cluster in cluster_list:
        cid = getattr(cluster, "cluster_id", None)
        if cid is not None:
            template_map[cid] = (
                cluster.get_template()
                if hasattr(cluster, "get_template")
                else str(cluster)
            )

    # Hybrid key: entity + reason + template_id (reason is the structured anchor)
    cluster_groups: Dict[str, dict] = {}
    for idx, ev in enumerate(all_events):
        tid = event_template_ids[idx]
        entity_key = ev.get("entity_key", "")
        reason = ev.get("reason", "")
        etype = ev.get("type", "")
        ckey = f"{entity_key}|{reason}|{etype}|tmpl_{tid}"

        if ckey not in cluster_groups:
            cluster_groups[ckey] = {
                "cluster_key": ckey,
                "entity_key": entity_key,
                "reason": reason,
                "type": etype,
                "template_id": tid,
                "template": template_map.get(tid, ""),
                "events": [],
            }
        cluster_groups[ckey]["events"].append(ev)

    return list(cluster_groups.values())
