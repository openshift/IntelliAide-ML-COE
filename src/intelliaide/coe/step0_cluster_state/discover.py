"""Step 0 -- locate cluster-scoped resource files inside a collected archive.

Archive layout (the collector hash directory is the archive root)::

    <archive-root>/
      cluster-scoped-resources/
        config.openshift.io/clusterversions.yaml
        config.openshift.io/clusteroperators.yaml
        core/nodes/<node>.yaml
        machineconfiguration.openshift.io/machineconfigpools/<pool>.yaml
      namespaces/<ns>/core/events.yaml

Root resolution accepts any path at or above the archive root and walks
down to the directory holding ``namespaces/`` -- the same anchor the event
parser keys on, so both halves of the pipeline agree on one root.

This module performs **fetch only**.  Nothing here reads ``status`` fields;
that is ``step1_parse.parse_cluster_state``.

Input:  path at/above/inside an archive root
Output: List[dict] -- raw resource documents with provenance stamped
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from intelliaide.coe.step0_cluster_state.loaders import load_resource_documents

# Cluster-scoped resource kind -> path relative to cluster-scoped-resources/.
# A "*" marks a directory glob (one object per file); otherwise the file is
# a *List wrapper holding many objects.
RESOURCE_SPECS: Tuple[Tuple[str, str], ...] = (
    ("ClusterVersion", "config.openshift.io/clusterversions.yaml"),
    ("ClusterOperator", "config.openshift.io/clusteroperators.yaml"),
    ("Node", "core/nodes/*.yaml"),
    (
        "MachineConfigPool",
        "machineconfiguration.openshift.io/machineconfigpools/*.yaml",
    ),
)

# Namespaced workload kinds -> path relative to namespaces/<ns>/.  These
# feed the ownership index (Pod -> ReplicaSet -> Deployment UIDs, pod
# readiness, workload replica counts); they produce no chronology events.
NAMESPACED_RESOURCE_SPECS: Tuple[Tuple[str, str], ...] = (
    ("Pod", "core/pods.yaml"),
    ("ReplicaSet", "apps/replicasets.yaml"),
    ("Deployment", "apps/deployments.yaml"),
    ("DaemonSet", "apps/daemonsets.yaml"),
    ("StatefulSet", "apps/statefulsets.yaml"),
    ("Job", "batch/jobs.yaml"),
    ("CronJob", "batch/cronjobs.yaml"),
)

_CLUSTER_SCOPED_DIR = "cluster-scoped-resources"
_NAMESPACES_DIR = "namespaces"


def find_archive_root(path: str | Path) -> Optional[Path]:
    """Return the archive root directory at or beneath *path*.

    The root is the directory containing ``namespaces/``.  A sibling
    ``cluster-scoped-resources/`` directory is preferred when several
    candidates match, since that is the directory this step needs.

    Adapted from the shared ingress helper in the IntelliAide library
    (``coe/ingress/mg_root.py``) and narrowed to stdlib + pathlib so this
    package keeps the repo's dependency surface unchanged.
    """
    root = Path(path).expanduser()
    if not root.is_dir():
        # A file was supplied (e.g. an events.yaml); walk up to the root.
        for ancestor in root.resolve().parents:
            if (ancestor / "namespaces").is_dir():
                return ancestor
        return None

    root = root.resolve()
    if (root / "namespaces").is_dir():
        return root

    candidates = [
        candidate
        for candidate in sorted(
            (p for p in root.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
        )
        if (candidate / "namespaces").is_dir()
    ]
    if not candidates:
        return None

    for candidate in candidates:
        if (candidate / _CLUSTER_SCOPED_DIR).is_dir():
            return candidate
    return candidates[0]


def _empty_report() -> Dict[str, Any]:
    return {
        "archive_root": "",
        "cluster_scoped_found": False,
        "namespaced_resources_found": False,
        "namespaces_scanned": 0,
        "files_read": 0,
        "files_failed": [],
        "files_redacted": [],
        # Files only reachable through Windows extended-length paths. An
        # ordinary lookup reports these as missing (path > 260 chars), so
        # recording them keeps ingestion failure from masquerading as
        # missing data.
        "files_long_path": [],
        "missing_resources": [],
        "missing_namespaced_resources": [],
        "documents_by_kind": {},
    }


def _extended_path_str(path: Path) -> str:
    r"""Windows extended-length form of *path* (\\?\C:\...); "" elsewhere."""
    if os.name != "nt":
        return ""
    resolved = os.path.abspath(str(path))
    if resolved.startswith("\\\\?\\"):
        return resolved
    if resolved.startswith("\\\\"):
        return "\\\\?\\UNC\\" + resolved[2:]
    return "\\\\?\\" + resolved


def _extended_is_file(path: Path) -> bool:
    extended = _extended_path_str(path)
    return bool(extended) and os.path.isfile(extended)


def _extended_glob(base: Path, pattern: str) -> List[str]:
    """List *pattern* under *base* via an extended-length path (Windows only)."""
    extended_base = _extended_path_str(base)
    if not extended_base or not os.path.isdir(extended_base):
        return []
    dir_part, _, file_pattern = pattern.rpartition("/")
    scan_dir = (
        os.path.join(extended_base, *dir_part.split("/")) if dir_part else extended_base
    )
    try:
        names = os.listdir(scan_dir)
    except OSError:
        return []
    return [
        os.path.join(scan_dir, name)
        for name in names
        if fnmatch.fnmatch(name, file_pattern)
    ]


def _resolve_resource_paths(
    base: Path, relative: str, report: Optional[Dict[str, Any]] = None
) -> List[Union[Path, str]]:
    """Expand one resource spec into concrete file paths.

    Some collectors replace cluster-scoped objects with
    ``<name>.yaml.redacted`` (content ``REDACTED``). Those are matched too,
    so the report can distinguish "redacted by the collector" from
    "absent"; the loader yields no documents for redacted content.

    When the ordinary lookup finds nothing, a Windows extended-length
    (``\\?\\``) lookup is attempted: ``Path.glob`` / ``Path.is_file`` fail
    for paths beyond MAX_PATH even though the file exists, which used to
    surface as ``missing_resources``. Files found only that way are still
    read (through the extended path) and are listed under
    ``files_long_path`` so the report shows the ingestion workaround.
    """
    if "*" in relative:
        found = set(base.glob(relative)) | set(base.glob(relative + ".redacted"))
        if found:
            return sorted(found)
        extended = sorted(
            set(_extended_glob(base, relative))
            | set(_extended_glob(base, relative + ".redacted"))
        )
        if extended and report is not None:
            report["files_long_path"].extend(extended)
        return extended

    candidate = base / relative
    if candidate.is_file():
        return [candidate]
    if _extended_is_file(candidate):
        extended = _extended_path_str(candidate)
        if report is not None:
            report["files_long_path"].append(extended)
        return [extended]

    redacted = base / (relative + ".redacted")
    if redacted.is_file():
        return [redacted]
    if _extended_is_file(redacted):
        extended = _extended_path_str(redacted)
        if report is not None:
            report["files_long_path"].append(extended)
        return [extended]
    return []


def discover_cluster_state(
    path: str | Path,
    collection_id: str = "",
    include_namespaced: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch every cluster-scoped and namespaced workload resource document.

    Each returned entry wraps one resource object::

        {
            "resource_kind": "Node",
            "doc": {...},                 # raw YAML object, untouched
            "_source_file": "<abs path>",
            "_ingest_file": "<abs path>",
            "_collection_id": "<archive dir name>",
            "_namespace": "<ns>",        # namespaced files only
        }

    Provenance keys mirror those stamped by
    ``step1_parse.parse_normalize.run_with_report`` so downstream dedup and
    entity-key disambiguation treat both inputs identically. Namespaced
    documents additionally carry ``_namespace`` (from the directory, with
    the object's own ``metadata.namespace`` taking precedence downstream).

    Missing files are recorded in the report rather than raised: archives
    are frequently partial, and a missing pool file must not abort the run.
    Collector-redacted files (``*.yaml.redacted``) are listed under
    ``files_redacted`` and contribute no documents. Files reachable only
    via Windows extended-length paths are listed under
    ``files_long_path``.

    Args:
        path: Path at/above/inside an archive root.
        collection_id: Overrides the archive dir name when given.
        include_namespaced: Also fetch pods/replicasets/deployments/...
            under ``namespaces/*/`` for the ownership index.

    Returns:
        (documents, report)
    """
    report = _empty_report()

    archive_root = find_archive_root(path)
    if archive_root is None:
        return [], report
    report["archive_root"] = str(archive_root)

    base = archive_root / _CLUSTER_SCOPED_DIR
    if not base.is_dir():
        report["missing_resources"] = [rel for _kind, rel in RESOURCE_SPECS]
        return [], report
    report["cluster_scoped_found"] = True

    resolved_collection = collection_id or archive_root.name
    documents: List[Dict[str, Any]] = []

    def _read_file(file_path: Union[Path, str], kind: str, namespace: str = "") -> None:
        report["files_read"] += 1
        if str(file_path).endswith(".redacted"):
            report["files_redacted"].append(str(file_path))
        raw_docs, failed = load_resource_documents(file_path)
        if failed:
            report["files_failed"].append(str(file_path))
            return
        for raw in raw_docs:
            entry: Dict[str, Any] = {
                "resource_kind": kind,
                "doc": raw,
                "_source_file": str(file_path),
                "_ingest_file": str(file_path),
                "_collection_id": resolved_collection,
            }
            if namespace:
                entry["_namespace"] = namespace
            documents.append(entry)

    for kind, relative in RESOURCE_SPECS:
        paths = _resolve_resource_paths(base, relative, report)
        if not paths:
            report["missing_resources"].append(relative)
            continue
        for file_path in paths:
            _read_file(file_path, kind)

    if include_namespaced:
        namespaces_dir = archive_root / _NAMESPACES_DIR
        if namespaces_dir.is_dir():
            try:
                namespace_dirs = sorted(
                    p for p in namespaces_dir.iterdir() if p.is_dir()
                )
            except OSError:
                namespace_dirs = []
            report["namespaces_scanned"] = len(namespace_dirs)
            specs_found = set()
            for ns_dir in namespace_dirs:
                for kind, relative in NAMESPACED_RESOURCE_SPECS:
                    paths = _resolve_resource_paths(ns_dir, relative, report)
                    if not paths:
                        continue
                    specs_found.add(relative)
                    for file_path in paths:
                        _read_file(file_path, kind, namespace=ns_dir.name)
            report["namespaced_resources_found"] = bool(specs_found)
            report["missing_namespaced_resources"] = [
                rel
                for _kind, rel in NAMESPACED_RESOURCE_SPECS
                if rel not in specs_found
            ]

    counts: Dict[str, int] = {}
    for entry in documents:
        counts[entry["resource_kind"]] = counts.get(entry["resource_kind"], 0) + 1
    report["documents_by_kind"] = dict(sorted(counts.items()))

    return documents, report
