"""
Step 5 -- Merge Clusters

Aggregates per-cluster event rows from Step 4. Timestamps are parsed via
step2_features.timestamps.parse_ts_utc_naive so min/max (first_seen, last_seen)
never compare mixed timezone-aware and naive datetimes.

For each cluster_key, aggregate:
  - total_count:    sum of event counts
  - first_seen:     min timestamp
  - last_seen:      max timestamp
  - sample_message: the plain Kubernetes message of one representative event

Input:  List[dict] -- cluster records from step4
Output: List[dict] -- merged cluster summaries
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from intelliaide.coe.step2_features.timestamps import parse_ts_utc_naive


def _parse_ts(raw) -> datetime | None:
    """Normalise K8s timestamp strings to naive UTC for safe min/max."""
    if not raw:
        return None
    return parse_ts_utc_naive(str(raw))


def run(clusters: List[Dict[str, Any]], cfg: dict) -> List[Dict[str, Any]]:
    """Merge events within each cluster → summary record."""
    merged = []
    for cluster in clusters:
        events = cluster.get("events", [])
        if not events:
            continue

        total_count = sum(ev.get("log_count", 1) for ev in events)

        timestamps = []
        for ev in events:
            for field in ("firstTimestamp", "lastTimestamp"):
                ts = _parse_ts(ev.get(field))
                if ts:
                    timestamps.append(ts)

        first_seen = min(timestamps).isoformat() if timestamps else ""
        last_seen = max(timestamps).isoformat() if timestamps else ""

        # The plain Kubernetes message, not the step-2 mining text: ``text``
        # is "<reason> <message>" (the reason is a structured anchor for
        # Drain3), so reusing it here duplicated the reason in reports and
        # in the exported JSON whenever the message also starts with it.
        sample = (
            events[0].get("message", "")
            or events[0].get("masked_text", "")
            or events[0].get("text", "")
        )

        # Provenance for cluster-state derived rows. "approximate" marks a
        # value inferred from a point-in-time snapshot rather than an
        # observed transition; reports must not present the two alike.
        synthetic = any(ev.get("_synthetic") for ev in events)
        confidences = {
            ev.get("_synthetic_confidence")
            for ev in events
            if ev.get("_synthetic_confidence")
        }

        merged.append(
            {
                "cluster_key": cluster.get("cluster_key", ""),
                "entity_key": cluster.get("entity_key", ""),
                "reason": cluster.get("reason", ""),
                "template_id": cluster.get("template_id"),
                "template": cluster.get("template", ""),
                "total_count": total_count,
                "first_seen": first_seen,
                "last_seen": last_seen,
                "sample_message": sample,
                "event_count": len(events),
                "synthetic": synthetic,
                "confidence": (
                    "approximate"
                    if "approximate" in confidences
                    else ("explicit" if confidences else "")
                ),
            }
        )

    return merged
