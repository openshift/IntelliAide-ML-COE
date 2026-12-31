"""Typed relationships from Event related refs and heuristics."""

from __future__ import annotations

import re
from typing import Dict, List

_NODE_NAME_RE = re.compile(
    r"(?:node\s+)?(\S+)\s+is\s+(?:not\s+)?(?:ready|available)",
    re.IGNORECASE,
)


def _object_ref_from_io(io: dict) -> dict:
    if not isinstance(io, dict):
        return {}
    return {
        "namespace": io.get("namespace", ""),
        "apiVersion": io.get("apiVersion", ""),
        "kind": io.get("kind", ""),
        "name": io.get("name", ""),
        "uid": io.get("uid", ""),
    }


def _edge(
    rel_type: str,
    to_ref: dict,
    confidence: str = "explicit",
) -> dict:
    return {
        "type": rel_type,
        "to": to_ref,
        "confidence": confidence,
    }


def relationships_for_event(event: dict) -> List[dict]:
    edges: List[dict] = []
    related = event.get("related") or {}
    if isinstance(related, dict) and related.get("kind"):
        edges.append(_edge("related", _object_ref_from_io(related), "explicit"))

    io = event.get("involvedObject") or {}
    reason = (event.get("reason") or "").strip()
    message = (event.get("message") or "").strip()
    io_kind = (io.get("kind") or "").lower() if isinstance(io, dict) else ""

    rel_kind = (related.get("kind") or "").lower() if isinstance(related, dict) else ""
    if io_kind == "pod" and rel_kind == "persistentvolumeclaim":
        edges.append(
            _edge(
                "PodDependsOnPVC",
                _object_ref_from_io(related),
                "explicit",
            )
        )
    elif reason == "FailedMount" and rel_kind == "persistentvolumeclaim":
        edges.append(
            _edge(
                "PodDependsOnPVC",
                _object_ref_from_io(related),
                "heuristic",
            )
        )

    if reason in ("Scheduled", "FailedScheduling") and io_kind == "pod":
        host = ""
        if isinstance(event.get("source"), dict):
            host = event["source"].get("host") or ""
        if host:
            edges.append(
                _edge(
                    "PodScheduledOnNode",
                    {
                        "namespace": "",
                        "apiVersion": "",
                        "kind": "Node",
                        "name": host,
                        "uid": "",
                    },
                    "heuristic",
                )
            )
        else:
            m = _NODE_NAME_RE.search(message)
            if m:
                edges.append(
                    _edge(
                        "PodScheduledOnNode",
                        {
                            "namespace": "",
                            "apiVersion": "",
                            "kind": "Node",
                            "name": m.group(1),
                            "uid": "",
                        },
                        "heuristic",
                    )
                )

    return edges


def _dedupe_edges(edges: List[dict]) -> List[dict]:
    seen: set[tuple] = set()
    out: List[dict] = []
    for edge in edges:
        to_ref = edge.get("to") or {}
        key = (
            edge.get("type"),
            to_ref.get("kind"),
            to_ref.get("name"),
            to_ref.get("uid"),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(edge)
    return out


def build_entity_relationships(
    buckets: Dict[str, List[dict]],
) -> Dict[str, List[dict]]:
    result: Dict[str, List[dict]] = {}
    for ek, evs in buckets.items():
        all_edges: List[dict] = []
        for ev in evs:
            all_edges.extend(relationships_for_event(ev))
        result[ek] = _dedupe_edges(all_edges)
    return result
