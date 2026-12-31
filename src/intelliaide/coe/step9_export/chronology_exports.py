"""Derived COE chronology files (RA Pod JSON slice, atomic JSON write)."""

from __future__ import annotations

import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict

from intelliaide.coe.entity_keys import kind_from_entity_key

CHRONOLOGY_RA_PODS_JSON_NAME = "chronology_chains_ra_pods.json"


def build_ra_pods_document(full_document: dict) -> dict:
    """Subset of full chronology: requires_attention Pod entities only.

    Keys are matched on their parsed Kind segment, not a ``Pod/`` prefix:
    step 2 emits ``{namespace}/{kind}/{name}`` (optionally ``{cluster_id}|``
    prefixed and ``#uid=`` suffixed), so prefix matching selected nothing
    on real data and produced an empty document.
    """
    if not isinstance(full_document, dict):
        raise ValueError("full_document must be a dict")
    ra = full_document.get("requires_attention", {})
    if not isinstance(ra, dict):
        raise ValueError("requires_attention must be a dict")
    pod_ra = {
        key: value for key, value in ra.items() if kind_from_entity_key(key) == "Pod"
    }

    out: Dict[str, Any] = {"requires_attention": pod_ra}
    if "metadata" in full_document and isinstance(full_document["metadata"], dict):
        meta = deepcopy(full_document["metadata"])
        meta["requires_attention_count"] = len(pod_ra)
        meta["total_entities"] = len(pod_ra)
        meta["export_scope"] = "requires_attention_pod_only"
        out["metadata"] = meta
    return out


def write_coe_json(document: dict, output_path: Path) -> None:
    """Write JSON atomically."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=output_path.parent,
            prefix=".coe-json-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            json.dump(document, stream, indent=2, default=str)
        os.replace(temp_path, output_path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
