"""Identity of a verified workload owner, shared by the grouping views.

Grouping is by *verified owner* (see ``step3_entity.ownership``): pods
that resolve to the same Deployment / StatefulSet / DaemonSet / Job /
ReplicaSet UID share one group, so three failing revisions of one
workload collapse into one card. Pods with unknown ownership -- and any
non-pod entity -- stay in their own group and are never merged on a
name-pattern guess: a name like ``collect-profiles-29533800-d6lkg`` is a
CronJob-spawned pod whose numeric segment is a schedule timestamp, not a
ReplicaSet hash, and name-based grouping demonstrably produced false
groups on real archives.

This module holds the *identity rule* only. Step 7 builds the group
cards (the one exported grouping view); step 3 previously kept a second,
parallel map on ``cfg`` that nothing ever read, and recomputing the same
resolve-and-identify logic in two places is what let the two views drift
apart. One rule, one caller.
"""

from __future__ import annotations

from typing import Optional

# Exported identities are namespaced so they can never collide with an
# entity_key. A Job entity is ``demo/Job/batch#uid=j`` while the owner
# group of that Job's pods would otherwise render identically; the
# prefix keeps the two kinds of identifier in separate namespaces.
WORKLOAD_IDENTITY_PREFIX = "workload:"


def _group_label(namespace: str, owner: Optional[dict]) -> str:
    if not owner:
        return ""
    ns = owner.get("namespace") or namespace
    return f"{ns}/{owner.get('kind')}/{owner.get('name')}"


def group_identity(
    cluster_id: str, owner: Optional[dict], entity_key: str, namespace: str = ""
) -> str:
    """Stable grouping identity for one entity.

    ``namespace/kind/name`` is a *display* label: two Jobs named
    ``demo/batch`` from different runs share it while being different
    owners, so using it as the identity merged distinct workloads (and
    exported one group key for two cards). The identity therefore
    carries the owner UID -- and the cluster prefix, so identical names
    in two clusters stay apart -- behind a ``workload:`` marker that
    keeps it out of the entity-key namespace.

    An owner without a UID cannot be told apart from a namesake, so the
    entity key is used instead: one group per entity, never a merge on
    unverifiable evidence.
    """
    if not owner or not owner.get("uid"):
        return entity_key
    label = _group_label(namespace, owner)
    identity = f"{WORKLOAD_IDENTITY_PREFIX}{label}#uid={owner.get('uid')}"
    return f"{cluster_id}|{identity}" if cluster_id else identity
