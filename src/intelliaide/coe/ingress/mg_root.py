"""Locate must-gather roots and events.yaml glob patterns (no Hydra dependencies)."""

from pathlib import Path


def find_mg_root(path: Path) -> Path | None:
    """Return the directory that contains namespace event YAMLs under *path*."""
    root = path.resolve()
    if not root.is_dir():
        return None

    if list(root.glob("namespaces/*/core/events.yaml")):
        return root

    if list(root.rglob("namespaces/*/core/events.yaml")):
        for candidate in [root] + sorted(
            (p for p in root.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
        ):
            if (candidate / "namespaces").is_dir() and list(
                candidate.rglob("namespaces/*/core/events.yaml")
            ):
                return candidate

    return None


def events_glob_for_mg_root(mg_root: Path) -> str:
    """Build glob for all namespace events.yaml files under *mg_root*."""
    mg_root = mg_root.resolve()
    if list(mg_root.glob("namespaces/*/core/events.yaml")):
        return str(mg_root / "namespaces" / "*" / "core" / "events.yaml")

    matches = list(mg_root.rglob("namespaces/*/core/events.yaml"))
    if matches:
        ns_parent = matches[0].parent.parent.parent
        return str(ns_parent / "namespaces" / "*" / "core" / "events.yaml")

    raise ValueError(
        f"No events.yaml files under {mg_root}. "
        "Expected paths like namespaces/*/core/events.yaml"
    )
