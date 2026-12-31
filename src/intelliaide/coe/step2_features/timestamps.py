"""Parse Kubernetes event timestamps for compare/duration; keep raw strings."""

from __future__ import annotations

from datetime import datetime, timezone

_TS_FORMATS = [
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%d %H:%M:%S",
]


def timestamp_precision(raw: str) -> str:
    if not raw:
        return "unknown"
    text = str(raw)
    if "." in text.split("T")[-1] if "T" in text else "." in text:
        return "microseconds"
    if "T" in text or ":" in text:
        return "seconds"
    return "unknown"


def parse_ts_utc_naive(raw: str) -> datetime | None:
    if not raw:
        return None
    text = str(raw)
    for fmt in _TS_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt
        except (ValueError, TypeError):
            continue
    return None


def enrich_timestamp_fields(event: dict) -> None:
    """Mutate event with raw copies and precision labels (in place)."""
    first_raw = str(event.get("firstTimestamp") or "")
    last_raw = str(event.get("lastTimestamp") or "")
    event["firstTimestamp_raw"] = first_raw
    event["lastTimestamp_raw"] = last_raw
    event["first_timestamp_precision"] = timestamp_precision(first_raw)
    event["last_timestamp_precision"] = timestamp_precision(last_raw)
    precisions = {
        event["first_timestamp_precision"],
        event["last_timestamp_precision"],
    }
    if "seconds" in precisions and "microseconds" in precisions:
        event["timestamp_precision"] = "mixed"
    elif "microseconds" in precisions:
        event["timestamp_precision"] = "microseconds"
    elif "seconds" in precisions:
        event["timestamp_precision"] = "seconds"
    else:
        event["timestamp_precision"] = "unknown"
