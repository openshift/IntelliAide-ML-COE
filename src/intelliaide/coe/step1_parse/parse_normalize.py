"""
Step 1 -- Parse and Normalize

Chunk Kubernetes / OpenShift Events YAML files into per-Event dicts.
Extract critical fields: namespace, type, reason, message, count,
involvedObject, source, timestamps, action, series, related,
reportingComponent, reportingInstance.

Handles both API versions:
  - core/v1 Event  (involvedObject, message, firstTimestamp, lastTimestamp,
    count, reportingComponent)
  - events.k8s.io/v1 Event  (regarding, note, eventTime, series,
    deprecatedCount, deprecatedFirstTimestamp, deprecatedLastTimestamp,
    reportingController)

Preprocessing applied:
  - managedFields stripped (metadata noise reduction)
  - YAML null → empty string (prevents "None" string pollution)
  - reportingComponent ↔ reportingController aliasing
  - Empty source {} normalised to {"component": "", "host": ""}
  - Events without reason still captured if kind: Event

Handles wrapper formats:
  - EventList / List  (items: [...])
  - Multi-document YAML  (--- separators)
  - Single-event files
  - Multiple input files (glob patterns)

Input:  cfg dict (pipeline.input_file or pipeline.input_files)
Output: List[dict] -- one dict per K8s Event (via run() or run_with_report())

run_with_report() also builds an ingestion report (files read/failed, dedup stats)
stored on cfg["_ingestion_report"] for Step 7 JSON metadata. Malformed YAML per
file returns ([], yaml_failed=True) so other input files can still be processed.
"""

import glob
import warnings
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

DEFAULT_EXTRACT_FIELDS = [
    "namespace",
    "type",
    "reason",
    "message",
    "count",
    "involvedObject",
    "source",
    "firstTimestamp",
    "lastTimestamp",
    "eventTime",
    "action",
    "series",
    "related",
    "reportingComponent",
    "reportingInstance",
]


def _safe_str(val: Any) -> str:
    """Convert value to string, treating None/null as empty string.

    YAML ``null`` becomes Python ``None``; ``str(None)`` = ``"None"``
    which poisons downstream text fields.  This helper prevents that.
    """
    if val is None:
        return ""
    return str(val)


def _normalise_object_ref(raw: dict | None) -> dict:
    """Normalise an ObjectReference (involvedObject / regarding / related).

    Handles both core/v1 (involvedObject) and events.k8s.io/v1 (regarding)
    field shapes.  Missing sub-fields default to empty strings.
    """
    if not raw or not isinstance(raw, dict):
        return {
            "kind": "",
            "name": "",
            "namespace": "",
            "uid": "",
            "apiVersion": "",
            "resourceVersion": "",
            "fieldPath": "",
        }
    return {
        "kind": raw.get("kind", ""),
        "name": raw.get("name", ""),
        "namespace": raw.get("namespace", ""),
        "uid": raw.get("uid", ""),
        "apiVersion": raw.get("apiVersion", ""),
        "resourceVersion": raw.get("resourceVersion", ""),
        "fieldPath": raw.get("fieldPath", ""),
    }


def _normalise_source(raw: dict | None) -> dict:
    """Normalise EventSource / deprecatedSource.

    Tells which controller or node generated this event
    (e.g. component='kubelet', host='node-1').
    """
    if not raw or not isinstance(raw, dict):
        return {"component": "", "host": ""}
    return {
        "component": raw.get("component", ""),
        "host": raw.get("host", ""),
    }


def _normalise_series(raw: dict | None) -> dict:
    """Normalise EventSeries (recurring event metadata).

    Present in events.k8s.io/v1 when an event recurs.
    Contains count and lastObservedTime.
    """
    if not raw or not isinstance(raw, dict):
        return {"count": 0, "lastObservedTime": ""}
    return {
        "count": raw.get("count", 0),
        "lastObservedTime": raw.get("lastObservedTime", ""),
    }


def _resolve_timestamp(raw: dict, *keys: str) -> str:
    """Walk a priority list of timestamp keys, return first non-empty value.

    Handles both core/v1 (firstTimestamp/lastTimestamp) and
    events.k8s.io/v1 (eventTime, deprecatedFirstTimestamp, etc.).
    """
    for key in keys:
        val = raw.get(key)
        if val:
            return _safe_str(val)
    return ""


def _resolve_count(raw: dict) -> int:
    """Resolve event count across API versions.

    Priority: series.count > count > deprecatedCount > 1
    """
    series = raw.get("series")
    if isinstance(series, dict) and series.get("count"):
        return int(series["count"])

    for key in ("count", "deprecatedCount"):
        val = raw.get(key)
        if val and int(val) > 0:
            return int(val)

    return 1


def _extract_event_fields(raw: dict, fields: List[str]) -> dict:
    """Pull requested fields from a raw K8s Event dict.

    Handles both core/v1 and events.k8s.io/v1 field layouts:
      - involvedObject  ↔  regarding
      - message         ↔  note
      - firstTimestamp   ↔  deprecatedFirstTimestamp / eventTime
      - lastTimestamp    ↔  deprecatedLastTimestamp / eventTime
      - count           ↔  deprecatedCount / series.count
      - source          ↔  deprecatedSource
    """
    event = {}
    for field in fields:
        if field == "namespace":
            # Try metadata.namespace → involvedObject.namespace →
            # regarding.namespace → top-level namespace
            event["namespace"] = (
                raw.get("metadata", {}).get("namespace")
                or raw.get("involvedObject", {}).get("namespace", "")
                or raw.get("regarding", {}).get("namespace", "")
                or raw.get("namespace", "")
            )

        elif field == "involvedObject":
            # events.k8s.io/v1 uses 'regarding' instead of 'involvedObject'
            io_raw = raw.get("involvedObject") or raw.get("regarding")
            event["involvedObject"] = _normalise_object_ref(io_raw)

        elif field == "related":
            event["related"] = _normalise_object_ref(raw.get("related"))

        elif field == "source":
            # events.k8s.io/v1 uses 'deprecatedSource'
            src_raw = raw.get("source") or raw.get("deprecatedSource")
            event["source"] = _normalise_source(src_raw)

        elif field == "series":
            event["series"] = _normalise_series(raw.get("series"))

        elif field == "message":
            # events.k8s.io/v1 uses 'note' instead of 'message'
            event["message"] = _safe_str(raw.get("message") or raw.get("note") or "")

        elif field == "count":
            event["count"] = _resolve_count(raw)

        elif field == "firstTimestamp":
            event["firstTimestamp"] = _resolve_timestamp(
                raw,
                "firstTimestamp",
                "deprecatedFirstTimestamp",
                "eventTime",
            )
            # metadata.creationTimestamp is nested — handle as fallback
            if not event["firstTimestamp"]:
                event["firstTimestamp"] = raw.get("metadata", {}).get(
                    "creationTimestamp", ""
                )

        elif field == "lastTimestamp":
            event["lastTimestamp"] = _resolve_timestamp(
                raw,
                "lastTimestamp",
                "deprecatedLastTimestamp",
                "eventTime",
                "firstTimestamp",
                "deprecatedFirstTimestamp",
            )
            # Also check series.lastObservedTime (may be more recent)
            series_last = (
                raw.get("series", {}).get("lastObservedTime", "")
                if isinstance(raw.get("series"), dict)
                else ""
            )
            if series_last and event.get("lastTimestamp", ""):
                if series_last > event["lastTimestamp"]:
                    event["lastTimestamp"] = series_last
            elif series_last:
                event["lastTimestamp"] = series_last

        elif field == "eventTime":
            event["eventTime"] = _safe_str(raw.get("eventTime") or "")

        elif field == "action":
            event["action"] = _safe_str(raw.get("action") or "")

        elif field == "type":
            event["type"] = _safe_str(raw.get("type") or "")

        elif field == "reportingComponent":
            # events.k8s.io/v1 uses 'reportingController'
            event["reportingComponent"] = _safe_str(
                raw.get("reportingComponent") or raw.get("reportingController") or ""
            )

        elif field == "reportingInstance":
            event["reportingInstance"] = _safe_str(raw.get("reportingInstance") or "")

        elif field == "reason":
            event["reason"] = _safe_str(raw.get("reason") or "")

        else:
            event[field] = _safe_str(raw.get(field) or "")

    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    event["event_uid"] = meta.get("uid", "") or ""
    event["event_resource_version"] = meta.get("resourceVersion", "") or ""
    event["event_name"] = meta.get("name", "") or ""

    # Metadata always kept for downstream traceability
    event["_kind"] = raw.get("kind", "Event")
    event["_apiVersion"] = raw.get("apiVersion", "")
    event["_name"] = event["event_name"]
    return event


def _is_event_object(doc: dict) -> bool:
    """Check if a YAML doc is a K8s Event (or likely one).

    Accepts both explicit kind: Event and docs that have
    event-specific fields (involvedObject/regarding + reason).
    Also catches events missing 'reason' if they have kind: Event.
    """
    kind = doc.get("kind", "")
    if kind == "Event":
        return True
    # Heuristic: has involvedObject or regarding + reason → likely an Event
    if ("involvedObject" in doc or "regarding" in doc) and "reason" in doc:
        return True
    return False


def _load_yaml_documents(path: str) -> Tuple[List[dict], bool]:
    """Load all YAML documents / items from a file.

    Handles:
      - Multi-doc YAML (--- separators)
      - EventList / List wrapper with .items[]
      - Single-event files
      - Non-event objects are silently skipped
      - Malformed YAML files (logged as warning; returns ([], True))

    Returns:
        (events, yaml_failed): yaml_failed is True if the file could not be parsed.
    """
    raw_docs = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for doc in yaml.safe_load_all(f):
                if doc is None:
                    continue
                if isinstance(doc, dict):
                    raw_docs.append(doc)
                elif isinstance(doc, list):
                    raw_docs.extend(d for d in doc if isinstance(d, dict))
    except yaml.YAMLError as exc:
        warnings.warn(f"Skipping malformed YAML file {path}: {exc}")
        return [], True

    events = []
    for doc in raw_docs:
        kind = doc.get("kind", "")
        # Unwrap EventList / List wrappers
        if kind in ("EventList", "List") and "items" in doc:
            items = doc["items"]
            if isinstance(items, list):
                events.extend(
                    i for i in items if isinstance(i, dict) and _is_event_object(i)
                )
        elif _is_event_object(doc):
            events.append(doc)
        # else: skip non-event documents (ConfigMaps, Pods, etc.)

    return events, False


def _resolve_input_paths(cfg: dict) -> List[str]:
    """Resolve input file path(s) from config.

    Supports:
      - pipeline.input_file: single path or glob pattern
      - pipeline.input_files: list of paths / glob patterns

    Glob patterns let you point at all namespaces:
      input_file: "must-gather/*/namespaces/*/core/events.yaml"
    """
    paths: List[str] = []

    # Single file or glob
    single = cfg.get("pipeline", {}).get("input_file", "")
    if single:
        expanded = glob.glob(single, recursive=True)
        if expanded:
            paths.extend(expanded)
        elif Path(single).exists():
            paths.append(single)

    # List of files/globs
    multi = cfg.get("pipeline", {}).get("input_files", [])
    if isinstance(multi, list):
        for pattern in multi:
            expanded = glob.glob(str(pattern), recursive=True)
            if expanded:
                paths.extend(expanded)
            elif Path(str(pattern)).exists():
                paths.append(str(pattern))

    # Deduplicate, preserve order
    seen = set()
    unique = []
    for p in paths:
        rp = str(Path(p).resolve())
        if rp not in seen:
            seen.add(rp)
            unique.append(p)

    return unique


def _derive_collection_id(source_path: str, cfg: dict) -> str:
    """Stable id for one input file's snapshot / must-gather collection."""
    explicit = cfg.get("pipeline", {}).get("collection_id", "")
    if explicit:
        return str(explicit)

    resolved = Path(source_path).resolve()
    parts = resolved.parts
    if "namespaces" in parts:
        idx = parts.index("namespaces")
        if idx > 0:
            return parts[idx - 1]
    return resolved.parent.name or str(resolved)


def _empty_ingestion_report() -> Dict[str, Any]:
    return {
        "files_read": 0,
        "files_failed": [],
        "raw_events_extracted": 0,
        "events_after_dedup": 0,
        "duplicates_dropped": 0,
        "dedup_mode": "none",
        "collection_ids_seen": [],
    }


def _apply_dedup(
    events: List[Dict[str, Any]], dedup_mode: str
) -> Tuple[List[Dict[str, Any]], int]:
    if dedup_mode != "per_collection_event_uid":
        return events, 0

    seen: set[tuple[str, str]] = set()
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for ev in events:
        event_uid = (ev.get("event_uid") or "").strip()
        collection_id = ev.get("_collection_id") or ""
        if not event_uid:
            kept.append(ev)
            continue
        key = (collection_id, event_uid)
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        kept.append(ev)
    return kept, dropped


def run_with_report(cfg: dict) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Parse YAML events and return (events, ingestion_report).

    dedup_mode (config step1_parse): when per_collection_event_uid, drops duplicate
    Event metadata.uid within the same _collection_id before downstream steps run.
    """
    input_paths = _resolve_input_paths(cfg)
    if not input_paths:
        raw_file = cfg.get("pipeline", {}).get("input_file", "")
        raise FileNotFoundError(f"No event files found. input_file='{raw_file}'")

    fields = cfg.get("step1_parse", {}).get("extract_fields", DEFAULT_EXTRACT_FIELDS)
    dedup_mode = cfg.get("step1_parse", {}).get("dedup_mode", "none")

    report = _empty_ingestion_report()
    report["dedup_mode"] = dedup_mode
    collections_seen: set[str] = set()

    all_events: List[Dict[str, Any]] = []
    for path in input_paths:
        report["files_read"] += 1
        raw_events, yaml_failed = _load_yaml_documents(path)
        if yaml_failed:
            report["files_failed"].append(path)
            continue
        collection_id = _derive_collection_id(path, cfg)
        collections_seen.add(collection_id)
        for raw in raw_events:
            # Strip managedFields — large metadata noise, not useful
            meta = raw.get("metadata")
            if isinstance(meta, dict):
                meta.pop("managedFields", None)
            ev = _extract_event_fields(raw, fields)
            ingest_path = str(path)
            ev["_source_file"] = ingest_path
            ev["_ingest_file"] = ingest_path
            ev["_collection_id"] = collection_id
            all_events.append(ev)

    report["raw_events_extracted"] = len(all_events)
    report["collection_ids_seen"] = sorted(collections_seen)

    all_events, dropped = _apply_dedup(all_events, dedup_mode)
    report["duplicates_dropped"] = dropped
    report["events_after_dedup"] = len(all_events)

    if not all_events:
        warnings.warn(f"No Event objects found in {report['files_read']} input file(s)")

    cfg["_ingestion_report"] = report
    return all_events, report


def run(cfg: dict) -> List[Dict[str, Any]]:
    """Execute Step 1: parse YAML → per-Event dicts.

    Args:
        cfg: Full pipeline config dict.

    Returns:
        List of normalised event dicts.
    """
    events, _report = run_with_report(cfg)
    return events
