"""Parse COE entity_key strings (legacy and namespace/kind/name forms).

Shared identity module for the COE package: step 3 grouping and step 7
combine both consume the entity-key grammar that step 2 emits, so the
parser lives at the package level rather than under any one step (the
grouping review asked for a common module to avoid cross-step imports).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ParsedEntityKey:
    """Structured view of an entity_key from step 2 feature engineering."""

    namespace: str
    kind: str
    name: str
    uid: str
    cluster_id: str
    raw: str


def parse_entity_key(entity_key: str) -> Optional[ParsedEntityKey]:
    """Parse entity keys from step 2 or legacy Pod/name-only keys."""
    if not entity_key or not isinstance(entity_key, str):
        return None

    raw = entity_key.strip()
    cluster_id = ""
    body = raw
    if "|" in raw:
        cluster_id, body = raw.split("|", 1)

    uid = ""
    if "#uid=" in body:
        base, _, uid = body.partition("#uid=")
    else:
        # Any other disambiguator -- "#novuid" or the "#ev=<event uid>"
        # suffix step 2 appends on novuid collisions -- carries no UID and
        # is not part of the name, so it is stripped wholesale.
        base = body.split("#", 1)[0]

    parts = [p for p in base.split("/") if p != ""]
    if len(parts) == 2 and parts[0] == "Pod":
        return ParsedEntityKey(
            namespace="",
            kind="Pod",
            name=parts[1],
            uid=uid,
            cluster_id=cluster_id,
            raw=raw,
        )
    if len(parts) >= 3:
        ns, kind, name = parts[0], parts[1], "/".join(parts[2:])
        return ParsedEntityKey(
            namespace=ns,
            kind=kind,
            name=name,
            uid=uid,
            cluster_id=cluster_id,
            raw=raw,
        )
    return None


def kind_from_entity_key(entity_key: str) -> str:
    """Return the Kind segment of an entity_key, or "" when unparseable.

    Step 2 emits ``{namespace}/{kind}/{name}`` with an optional
    ``{cluster_id}|`` prefix and a ``#uid=`` / ``#novuid`` / ``#ev=``
    suffix; legacy keys use the shorter ``Kind/name`` form. This is
    deliberately more permissive than :func:`parse_entity_key`: it strips
    *any* ``#`` suffix (including ``#ev=``, which step 2 appends on
    novuid collisions) and accepts a two-segment key of any Kind, so
    callers filtering by Kind never silently match nothing.
    """
    if not entity_key or not isinstance(entity_key, str):
        return ""
    body = entity_key.split("|", 1)[-1]
    base = body.split("#", 1)[0]
    parts = [p for p in base.split("/") if p]
    if len(parts) >= 3:
        return parts[1]
    if len(parts) == 2:
        return parts[0]
    return ""


def is_pod_entity_key(entity_key: str) -> bool:
    return kind_from_entity_key(entity_key) == "Pod"


def pod_name_from_entity_key(entity_key: str) -> Optional[str]:
    parsed = parse_entity_key(entity_key)
    if parsed is None or parsed.kind != "Pod":
        return None
    return parsed.name


def namespace_from_entity_key(
    entity_key: str, fallback_map: Optional[dict] = None
) -> str:
    parsed = parse_entity_key(entity_key)
    if parsed and parsed.namespace:
        return parsed.namespace
    if fallback_map and entity_key in fallback_map:
        return fallback_map[entity_key]
    return ""
