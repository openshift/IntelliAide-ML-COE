"""Reversible masking registry for chronology templates."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")
_NUMERIC_ID_RE = re.compile(r"\b[0-9a-fA-F]{6,}\b")


def mask_with_registry(
    text: str, cfg_features: dict
) -> Tuple[str, List[Dict[str, Any]]]:
    registry: List[Dict[str, Any]] = []
    masked = text
    if cfg_features.get("mask_uuids", True):
        masked = _UUID_RE.sub("<UUID>", masked)
    if cfg_features.get("mask_ips", True):
        masked = _IP_RE.sub("<IP>", masked)
    if cfg_features.get("mask_numeric_ids", True):
        masked = _NUMERIC_ID_RE.sub("<ID>", masked)
    return masked, registry
