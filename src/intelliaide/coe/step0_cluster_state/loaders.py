"""Step 0 helpers -- YAML loading and list unwrapping (fetch only).

Cluster-scoped resource files come in two shapes:

  * A ``*List`` wrapper with an ``items: []`` array
    (``clusterversions.yaml``, ``clusteroperators.yaml``)
  * A single bare object
    (``core/nodes/<node>.yaml``, ``machineconfigpools/<pool>.yaml``)

``load_resource_documents`` normalises both into a flat list so callers
never branch on the wrapper shape.  No ``status`` interpretation occurs
here -- that belongs to ``step1_parse.parse_cluster_state``.
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml


def _unwrap_documents(doc: Any) -> List[dict]:
    """Flatten one parsed YAML document into a list of resource objects."""
    if isinstance(doc, dict):
        items = doc.get("items")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
        return [doc]
    if isinstance(doc, list):
        return [item for item in doc if isinstance(item, dict)]
    return []


def load_resource_documents(path: str | Path) -> Tuple[List[dict], bool]:
    """Load every resource object from one YAML file.

    Handles multi-document YAML, ``*List`` wrappers, and bare single
    objects.  Mirrors the failure contract of
    ``step1_parse.parse_normalize._load_yaml_documents``: a malformed file
    warns and yields ``([], True)`` so one bad file cannot abort the run.

    Returns:
        (documents, yaml_failed)
    """
    documents: List[dict] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for raw_doc in yaml.safe_load_all(handle):
                if raw_doc is None:
                    continue
                documents.extend(_unwrap_documents(raw_doc))
    except yaml.YAMLError as exc:
        warnings.warn(f"Skipping malformed YAML file {path}: {exc}")
        return [], True
    except OSError as exc:
        warnings.warn(f"Cannot read {path}: {exc}")
        return [], True

    return documents, False


def resource_identity(doc: dict) -> Dict[str, str]:
    """Extract ``name`` / ``uid`` from a resource's metadata block."""
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    return {
        "name": meta.get("name", "") or "",
        "uid": meta.get("uid", "") or "",
        "creationTimestamp": meta.get("creationTimestamp", "") or "",
    }
