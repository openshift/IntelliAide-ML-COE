"""Run the COE chronology pipeline (steps 0–9).

Step 0 (``step0_cluster_state``) reads the cluster-scoped resource files
from a must-gather archive and Step 1's ``parse_cluster_state`` converts
their status blocks into normalised events, so steps 2–8 serve both
collected events and cluster state from one code path.

Branch selection mirrors the upstream Chronology-builder: step 4 accepts
``drain3`` / ``hdbscan`` / ``hybrid`` and step 6 accepts
``sequence_mining``. The packaged config keeps the library defaults
(hybrid + sequence_mining), which need no dependency beyond drain3. Branch
modules are imported lazily so selecting one never costs an unused import —
the hdbscan branch needs the optional ``intelliaide[hdbscan]`` extra.
"""

from __future__ import annotations

import importlib
import json
from types import ModuleType
from typing import Any, Dict, List, Tuple

import yaml

from intelliaide.coe.entity_keys import parse_entity_key
from intelliaide.coe.step0_cluster_state import (
    discover_cluster_state,
    find_archive_root,
)
from intelliaide.coe.step1_parse import parse_cluster_state as step1_cluster_state
from intelliaide.coe.step1_parse.parse_normalize import (
    run_with_report as step1_run_with_report,
)
from intelliaide.coe.step2_features.feature_engineering import run as step2_run
from intelliaide.coe.step3_entity.entity_bucket import run as step3_run
from intelliaide.coe.step3_entity.ownership import build_ownership_index
from intelliaide.coe.step5_merge.merge_clusters import run as step5_run
from intelliaide.coe.step7_combine.combine_outputs import (
    build_entity_namespace_map,
)
from intelliaide.coe.step7_combine.combine_outputs import (
    run as step7_run,
)
from intelliaide.coe.step8_summarise import summarise as step8_summarise
from intelliaide.coe.step9_export import report_exports as step9_run

# Branch name -> module path. Imported on demand by _load_branch().
STEP4_BRANCHES = {
    "drain3": "intelliaide.coe.step4_cluster.branch_a_drain3",
    "hdbscan": "intelliaide.coe.step4_cluster.branch_b_hdbscan",
    "hybrid": "intelliaide.coe.step4_cluster.branch_c_hybrid",
}

STEP6_BRANCHES = {
    "sequence_mining": "intelliaide.coe.step6_chains.branch_sequence_mining",
}

# Extras needed by branches whose dependencies are not installed by default.
_BRANCH_EXTRAS = {"hdbscan": "intelliaide[hdbscan]"}

DEFAULT_STEP4_METHOD = "hybrid"
DEFAULT_STEP6_METHOD = "sequence_mining"


def _load_branch(method: str, branches: Dict[str, str], step: str) -> ModuleType:
    """Import the module implementing *method*, or explain what is missing."""
    module_path = branches.get(method)
    if module_path is None:
        raise ValueError(
            f"Unknown {step} method: {method!r}. "
            f"Expected one of: {', '.join(sorted(branches))}"
        )
    try:
        return importlib.import_module(module_path)
    except ImportError as exc:
        extra = _BRANCH_EXTRAS.get(method)
        if extra:
            raise ImportError(
                f"The {step} {method!r} branch needs optional dependencies. "
                f"Install them with: pip install '{extra}'"
            ) from exc
        raise


def load_default_coe_config() -> dict:
    """Load the packaged COE config, pinning the branch defaults.

    The methods are set only when absent, so a caller that edits the
    config (or passes its own) can select another branch.
    """
    from intelliaide.paths import get_resource_dir

    config_path = get_resource_dir() / "coe" / "config.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    cfg.setdefault("step4_cluster", {}).setdefault("method", DEFAULT_STEP4_METHOD)
    cfg.setdefault("step6_chains", {}).setdefault("method", DEFAULT_STEP6_METHOD)
    return cfg


def _cluster_state_roots(cfg: dict, events: List[Dict[str, Any]]) -> List[str]:
    """Resolve the distinct archive roots holding cluster-scoped resources.

    An explicit ``cluster_state.archive_root`` wins. Otherwise the roots
    are derived from the source paths of the events just parsed, so a run
    pointed at an archive picks up its cluster-scoped files automatically.

    Event paths are resolved to their archive root and **deduplicated
    before any file is read**. One must-gather holds a separate events
    file per namespace, and every one of them resolves to the same root:
    returning the raw paths made the caller re-read and re-parse the whole
    cluster-scoped tree once per namespace (100 namespace files x 50
    cluster-state files = 5,000 reads instead of 50). Deduplicating here
    makes the fetch once per archive.
    """
    configured = (cfg.get("cluster_state") or {}).get("archive_root", "")
    if configured:
        return [configured]

    roots: List[str] = []
    seen_sources = set()
    seen_roots = set()
    for event in events:
        source = event.get("_source_file", "")
        if not source or source in seen_sources:
            continue
        seen_sources.add(source)

        # Collapse every event file to the archive that contains it.
        # find_archive_root() only walks the directory tree, so this is
        # cheap relative to loading and parsing the resource files.
        root = find_archive_root(source)
        key = str(root) if root is not None else f"unresolved:{source}"
        if key in seen_roots:
            continue
        seen_roots.add(key)
        roots.append(str(root) if root is not None else source)
    return roots


def run_cluster_state(cfg: dict, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Step 0 + cluster-state parse: fetch resources, normalise to events.

    Returns the synthetic events (empty when disabled or unavailable) and
    records the UID index and the verified ownership index on ``cfg`` for
    Step 2 identity repair and Step 3/7 grouping and supersession.
    """
    cs_cfg = cfg.get("cluster_state") or {}
    if not cs_cfg.get("enabled", True):
        return []

    include_namespaced = cs_cfg.get("namespaced_resources", True)
    documents = []
    fetch_reports = []
    seen_files = set()
    # Roots are already deduplicated, so each archive is read exactly once.
    for root in _cluster_state_roots(cfg, events):
        docs, report = discover_cluster_state(
            root, include_namespaced=include_namespaced
        )
        if not report.get("cluster_scoped_found"):
            continue
        # Safety net only: distinct roots can still overlap when one
        # archive is nested inside another, or via an explicit
        # archive_root that duplicates a derived one.
        fresh = [d for d in docs if d["_source_file"] not in seen_files]
        if not fresh:
            continue
        seen_files.update(d["_source_file"] for d in fresh)
        documents.extend(fresh)
        fetch_reports.append(report)

    if not documents:
        cfg["_cluster_state_report"] = {"found": False}
        return []

    cs_events, uid_index, parse_report = step1_cluster_state.run(documents, cfg)

    # Verified ownership (Pod -> ReplicaSet -> Deployment through UIDs,
    # SuccessfulCreate event fallback) from the fetched snapshots + the
    # parsed namespaced events.
    ownership_index = build_ownership_index(documents, events, cfg)
    cfg["_ownership_index"] = ownership_index

    cfg["_cluster_state_uid_index"] = uid_index
    cfg["_cluster_state_report"] = {
        "found": True,
        "archive_roots": [r["archive_root"] for r in fetch_reports],
        "files_read": sum(r["files_read"] for r in fetch_reports),
        "files_failed": [f for r in fetch_reports for f in r["files_failed"]],
        "files_long_path": [
            f for r in fetch_reports for f in r.get("files_long_path", [])
        ],
        "files_redacted": [
            f for r in fetch_reports for f in r.get("files_redacted", [])
        ],
        "missing_resources": sorted(
            {m for r in fetch_reports for m in r["missing_resources"]}
        ),
        "namespaces_scanned": sum(
            r.get("namespaces_scanned", 0) for r in fetch_reports
        ),
        "namespaced_resources_found": any(
            r.get("namespaced_resources_found") for r in fetch_reports
        ),
        "missing_namespaced_resources": sorted(
            {
                m
                for r in fetch_reports
                for m in r.get("missing_namespaced_resources", [])
                if r.get("namespaces_scanned")
            }
        ),
        "ownership": ownership_index.get("report", {}),
        **parse_report,
    }
    return cs_events


def _assert_single_cluster(features: List[Dict[str, Any]]) -> None:
    """Reject a run whose entity keys mix cluster prefixes.

    One run reads one archive, i.e. one cluster: the ownership
    snapshots are keyed by namespace and name only, and the severity
    views compare pods as peers. Two clusters in one run would need
    every lookup and every group to carry the cluster, which this
    pipeline does not support -- so the limit is enforced here rather
    than left to produce quietly mixed output.
    """
    clusters = set()
    for event in features:
        parsed = parse_entity_key(event.get("entity_key", ""))
        if parsed is not None:
            clusters.add(parsed.cluster_id)
    if len(clusters) > 1:
        raise ValueError(
            "Entity keys mix cluster prefixes: "
            f"{sorted(repr(c) for c in clusters)}. "
            "One run supports one cluster; run the pipeline once per "
            "archive, or unset pipeline.cluster_id."
        )


def run_coe_pipeline(cfg: dict) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Execute steps 0–8. Returns (step7 JSON payload, combined run summary)."""
    events, ingestion_report = step1_run_with_report(cfg)
    if not events:
        raise ValueError(
            "No Kubernetes events extracted from input. "
            "Ensure paths contain Event or EventList YAML."
        )

    # Step 0 / 1 -- cluster-scoped resource state. Runs after event parsing
    # so the archive root can be derived from the event source paths; its
    # output joins the same event list and shares steps 2-8.
    cluster_state_events = run_cluster_state(cfg, events)
    if cluster_state_events:
        events = events + cluster_state_events

    features = step2_run(events, cfg)
    _assert_single_cluster(features)
    buckets = step3_run(features, cfg)

    step4_method = (cfg.get("step4_cluster") or {}).get("method", DEFAULT_STEP4_METHOD)
    step6_method = (cfg.get("step6_chains") or {}).get("method", DEFAULT_STEP6_METHOD)
    step4_branch = _load_branch(step4_method, STEP4_BRANCHES, "step4_cluster")
    step6_branch = _load_branch(step6_method, STEP6_BRANCHES, "step6_chains")

    clusters = step4_branch.run(buckets, cfg)
    merged = step5_run(clusters, cfg)
    chains = step6_branch.run(merged, cfg)

    cfg["entity_namespaces"] = build_entity_namespace_map(features)
    if ingestion_report:
        cfg["_ingestion_report"] = ingestion_report

    summary = step7_run(chains, cfg)

    out_path = summary["output_path"]
    with open(out_path, "r", encoding="utf-8") as f:
        file_payload = json.load(f)

    cfg.setdefault("_report_context", {})
    cfg["_report_context"].setdefault("json_source_path", out_path)

    # Step 8 -- summary lists. Adds warnings_to_review, node_operations,
    # cascades and suppressed_count next to the tiers (plus the pod -> node
    # annotations) and rewrites chronology_chains.json in place, so every
    # consumer of the file gets the same classification.
    file_payload, summarise_summary = step8_summarise.run(file_payload, cfg)
    summary.update(summarise_summary)

    # Step 9 -- derived reports (RA Pod JSON + HTML) from the final document.
    export_summary = step9_run.run(file_payload, cfg)
    summary.update(export_summary)

    return file_payload, summary
