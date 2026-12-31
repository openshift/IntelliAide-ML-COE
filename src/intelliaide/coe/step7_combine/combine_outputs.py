"""
Step 7 -- Combine Outputs

Assemble per-entity chains with timestamps into final output.
Clean internal fields, extract event_type from cluster_key,
categorise entities into severity tiers, and write JSON or CSV.

Severity tiers (based on K8s event type=Warning + reason):
  requires_attention — hard failures: FailedScheduling, Failed, BackOff,
                       FailedMount, FailedAttachVolume, FailedCreatePodSandBox,
                       FailedPreStopHook, FailedCreate, ErrorAddingResource,
                       ErrorUpdatingResource, Preempted, ErrImagePull,
                       ImagePullBackOff, FailedToRetrieveImagePullSecret,
                       ExceededQuota, ProvisioningFailed, FailedGetScale,
                       FailedComputeMetrics, StaticPodInstallerFailed
  investigate        — non-fatal warnings: Unhealthy, ProbeError, NodeNotReady,
                       NetworkNotReady, TaintManagerEviction, Rebooted,
                       ConnectivityOutageDetected, KubeAPIReadyz, etc.
  normal             — zero Warning-type events, OR chain ends with a positive
                       Normal step (happy ending) suppressing warnings

Kubernetes reports some hard failures with event type Normal: the kubelet
uses reason BackOff for both image-pull back-off (type Normal, message
"Back-off pulling image ...") and container-restart back-off (type
Warning, message "Back-off restarting failed container ...").
Classification therefore counts a step toward actionable warnings when
its event type is Warning OR its reason is a hard-failure reason, and
every exported step whose reason is a hard-failure reason carries
``hard_failure: True`` so consumers can render or count it as a failure
while ``event_type`` stays exactly as Kubernetes reported it.

Input:  Dict from step6 (entity_key → chain data), cfg
Output: dict with output path + summary stats
"""

import csv
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from intelliaide.coe.entity_keys import (
    is_pod_entity_key,
    namespace_from_entity_key,
    parse_entity_key,
    pod_name_from_entity_key,
)
from intelliaide.coe.recovery import recovery_follows_failure, step_datetime
from intelliaide.coe.step3_entity.ownership import (
    OWNERSHIP_DIRECT,
    OWNERSHIP_EVENT_FALLBACK,
    owner_group_key,
    pod_terminated,
    resolve_pod,
    verified_workload,
    workload_fully_available,
)
from intelliaide.coe.step3_entity.workload_groups import group_identity

# ── Severity classification ─────────────────────────────────────────────

DEFAULT_HARD_FAILURE_REASONS = (
    "Failed",
    "FailedScheduling",
    "BackOff",
    "FailedMount",
    "FailedAttachVolume",
    "FailedCreatePodSandBox",
    "FailedPreStopHook",
    "FailedCreate",
    "ErrorAddingResource",
    "ErrorUpdatingResource",
    "Preempted",
)

DEFAULT_LIFECYCLE_TERMINAL_REASONS = (
    "Killing",
    "TerminationStart",
    "Killed",
)

DEFAULT_WARNINGS_IGNORE_AFTER_TERMINAL = (
    "Unhealthy",
    "ProbeError",
)

DEFAULT_HAPPY_ENDING_POSITIVE_REASONS = (
    "Started",
    "Pulled",
    "Created",
    "Scheduled",
    "ConnectivityRestored",
    "Uncordon",
    "NodeDone",
    "NodeReady",
    "CertificateUpdated",
    "CSRApproval",
    "TerminationGracefulTerminationFinished",
    "FeatureGatesInitialized",
    "CreatedSCCRanges",
    "ConfigDriftMonitorStarted",
)

DEFAULT_SUPERSEDE_TERMINAL_REASONS = (
    "FailedScheduling",
    "FailedMount",
    "BackOff",
    "StaticPodInstallerFailed",
)

# Deployment pod: workload-replicasethash-podsuffix (e.g. apiserver-7666b9ddd7-s5q4d)
_DEPLOYMENT_POD_RE = re.compile(
    r"^(?P<workload>.+?)-(?P<revision>[a-f0-9]{8,10})-(?P<pod_id>[a-z0-9]{5})$"
)
# Installer pod: installer-<rev>[-retry-<n>]-<node>
_INSTALLER_POD_RE = re.compile(
    r"^installer-(?P<rev>\d+)(?:-retry-(?P<retry>\d+))?-(?P<node>.+)$"
)
_NS_FROM_ASSIGNED_RE = re.compile(r"assigned ([^/]+)/")
_NS_FROM_CLAIM_RE = re.compile(r'claim "([^/]+)/')

HARD_FAILURE_REASONS = frozenset(DEFAULT_HARD_FAILURE_REASONS)

# Internal pipeline keys that should not appear in final output
_ENTITY_INTERNAL_KEYS = frozenset(
    {
        "typicality_score",
        "greedy_canonical",
        "alignment",
        "coverage_score",
        "canonical_chain",
    }
)

_STEP_INTERNAL_KEYS = frozenset(
    {
        "cluster_key",
    }
)

# Cluster-state upgrade reasons embed the version so template mining keeps
# distinct upgrades apart (e.g. ClusterUpgradeCompleted_4.19.18). Severity
# rules are configured on the unversioned stem, so strip the suffix before
# matching. Only a version-looking tail is removed, leaving ordinary
# underscored reasons untouched.
_VERSIONED_REASON_RE = re.compile(r"^(?P<stem>[A-Za-z]+)_(?P<version>\d[\w.+-]*)$")


def _reason_variants(reason: str) -> Tuple[str, ...]:
    """Return the reason plus its unversioned stem, when one exists."""
    if not reason:
        return ()
    match = _VERSIONED_REASON_RE.match(reason)
    if match:
        return (reason, match.group("stem"))
    return (reason,)


def _reason_in(reason: str, rule_set) -> bool:
    """True when a reason (or its unversioned stem) is in a rule set."""
    return any(variant in rule_set for variant in _reason_variants(reason))


def _extract_event_type(cluster_key: str) -> str:
    """Extract K8s event type (Warning/Normal) from a cluster_key.

    cluster_key format: ``entity|reason|type|template``
    Merged keys use ``+`` separator: ``key1+key2``

    Returns 'Warning' if any sub-key contains Warning, else 'Normal'.
    """
    for sub_key in cluster_key.split("+"):
        segments = sub_key.split("|")
        if len(segments) >= 3 and segments[2] == "Warning":
            return "Warning"
    return "Normal"


def _clean_step(step: dict, hard_failure: frozenset) -> dict:
    """Clean a single chain step: strip cluster_key, add event_type.

    ``event_type`` keeps the Kubernetes-reported type verbatim (only the
    internal cluster_key encoding is decoded).  Steps whose reason is a
    hard-failure reason additionally carry ``hard_failure: True`` so
    consumers can show them as failures even when the type is Normal
    (e.g. image-pull BackOff); the key is omitted otherwise.
    """
    cluster_key = step.get("cluster_key", "")
    cleaned = {k: v for k, v in step.items() if k not in _STEP_INTERNAL_KEYS}
    if cluster_key:
        cleaned["event_type"] = _extract_event_type(cluster_key)
    elif "event_type" not in cleaned:
        cleaned["event_type"] = "Normal"
    if _reason_in(cleaned.get("reason", ""), hard_failure):
        cleaned["hard_failure"] = True
    return cleaned


def _clean_entity(data: dict, hard_failure: frozenset) -> dict:
    """Clean entity-level output: strip internal metrics, clean chain steps."""
    if not isinstance(data, dict) or "chain" not in data:
        return data

    cleaned = {
        k: v for k, v in data.items() if k not in _ENTITY_INTERNAL_KEYS and k != "chain"
    }
    cleaned["chain"] = [_clean_step(s, hard_failure) for s in data["chain"]]
    return cleaned


# Warnings that describe a *specific* condition still being true in the
# snapshot. A generic positive step does not clear these: a node can be
# Ready while memory pressure persists. Each entry maps a warning reason
# to the only reasons that count as its recovery.
#
# Without this, a Node with MemoryPressure=True at 09:00 and Ready=True at
# 10:00 was classified "normal", because the later Ready transition looked
# like a happy ending for the pressure warning.
#
# NodeNotReadyTransition is condition-scoped too: Starting (kubelet coming
# up) does not establish restored Node readiness, only NodeReadyTransition
# does. MachineConfigPoolDegraded is cleared by MachineConfigPoolNotDegraded
# (snapshot free of degradation), never by MachineConfigPoolUpdated: a
# pool can hold Updated=True and degraded machines at once, and the
# snapshot itself contradicts "recovered" then.
DEFAULT_CONDITION_RECOVERY_REASONS = {
    "NodeMemoryPressure": ("NodeHasSufficientMemory",),
    "NodeDiskPressure": ("NodeHasNoDiskPressure",),
    "NodePIDPressure": ("NodeHasSufficientPID",),
    "NodeNetworkUnavailable": ("NodeNetworkAvailable", "ConnectivityRestored"),
    "NodeNotReadyTransition": ("NodeReadyTransition",),
    "NodeCordoned": ("Uncordon",),
    "ClusterOperatorDegraded": ("ClusterOperatorNotDegraded",),
    "ClusterOperatorUnavailable": ("ClusterOperatorAvailable",),
    "ClusterVersionFailing": ("ClusterVersionNotFailing",),
    "MachineConfigPoolDegraded": ("MachineConfigPoolNotDegraded",),
}

# Owner kinds whose replica semantics allow sibling supersession. Pods
# owned by ConfigMaps / Nodes (static pods) have no sibling semantics.
_SUPERSEDE_OWNER_KINDS = frozenset(
    {"Deployment", "ReplicaSet", "StatefulSet", "DaemonSet", "Job"}
)


def _condition_recovery_rules(cfg7: dict) -> dict:
    """Build the warning -> recovery-reasons map (config overridable)."""
    configured = cfg7.get("condition_recovery_reasons")
    source = (
        configured if configured is not None else DEFAULT_CONDITION_RECOVERY_REASONS
    )
    return {
        warning: frozenset((recoveries,) if isinstance(recoveries, str) else recoveries)
        for warning, recoveries in dict(source).items()
    }


def _severity_rules(cfg7: dict) -> dict:
    """Load severity rule sets from config (with defaults)."""
    hard = cfg7.get("hard_failure_reasons")
    terminal = cfg7.get("lifecycle_terminal_reasons")
    ignore_after = cfg7.get("warnings_ignore_after_terminal")
    exclude = cfg7.get("investigate_exclude_reasons")
    happy = cfg7.get("happy_ending_positive_reasons")

    return {
        "hard_failure": frozenset(
            hard if hard is not None else DEFAULT_HARD_FAILURE_REASONS
        ),
        "lifecycle_terminal": frozenset(
            terminal if terminal is not None else DEFAULT_LIFECYCLE_TERMINAL_REASONS
        ),
        "ignore_after_terminal": frozenset(
            ignore_after
            if ignore_after is not None
            else DEFAULT_WARNINGS_IGNORE_AFTER_TERMINAL
        ),
        "investigate_exclude": frozenset(exclude or ()),
        "happy_ending_reasons": frozenset(
            happy if happy is not None else DEFAULT_HAPPY_ENDING_POSITIVE_REASONS
        ),
        "condition_recovery": _condition_recovery_rules(cfg7),
    }


def _recovery_reasons_for(reason: str, rules: dict) -> Optional[frozenset]:
    """Return the reasons that clear *reason*, or None if any positive does.

    A return of ``None`` means "not condition-scoped": the generic
    happy-ending set applies, which is the behaviour for ordinary Pod
    warnings such as BackOff.
    """
    recovery = rules.get("condition_recovery") or {}
    for variant in _reason_variants(reason):
        if variant in recovery:
            return recovery[variant]
    return None


def _step_event_type(step: dict) -> str:
    """Return Warning or Normal for a chain step."""
    event_type = step.get("event_type", "")
    if not event_type:
        event_type = _extract_event_type(step.get("cluster_key", ""))
    return event_type


def _counts_as_warning(step: dict, rules: dict) -> bool:
    """True when a chain step counts toward actionable warnings.

    Warning-type steps always count.  So do steps whose reason is a
    hard-failure reason, whatever the type: Kubernetes reports some hard
    failures with type Normal (the kubelet emits image-pull BackOff as
    Normal, container-restart BackOff as Warning), so the reason must be
    allowed to speak for itself.
    """
    if _step_event_type(step) == "Warning":
        return True
    return _reason_in(step.get("reason", ""), rules["hard_failure"])


# The temporal recovery rule is shared with step 8 (see coe.recovery):
# both steps answer "did this warning recover?" and must not drift.
_step_datetime = step_datetime
_recovery_follows_failure = recovery_follows_failure


def _find_recovery_step(
    chain: List[dict],
    warn_index: int,
    rules: dict,
) -> Optional[dict]:
    """Return the first step that clears ``chain[warn_index]``, or None.

    For a condition-scoped warning (node pressure, operator degraded, …)
    only its matching counter-condition counts: the snapshot still
    reports the condition as true, so an unrelated positive step such as
    NodeReadyTransition must not clear it.

    The recovery must also post-date the warning's last recorded
    occurrence -- walking chain order alone let an in-flight recovery
    clear a failure whose aggregate interval still contained later
    occurrences. None is returned when a later warning candidate appears
    first: the intervening failure means the recovery did not hold.

    The returned step is the verified recovery evidence for the
    resolution annotation: its reason and timestamp are what
    ``resolved_at`` may report.
    """
    warn_step = chain[warn_index]
    warn_reason = warn_step.get("reason", "")
    specific = _recovery_reasons_for(warn_reason, rules)
    accepted = specific if specific is not None else rules["happy_ending_reasons"]

    for j in range(warn_index + 1, len(chain)):
        if _counts_as_warning(chain[j], rules):
            return None
        # The interval guard applies to every reason, not only the
        # condition-scoped ones: a Started at 10:00 does not clear a
        # BackOff whose aggregated interval runs to 11:00. Chain order
        # alone is not evidence of recovery.
        if _reason_in(
            chain[j].get("reason", ""), accepted
        ) and _recovery_follows_failure(warn_step, chain[j]):
            return chain[j]
    return None


def _collect_actionable_warnings(
    chain: List[dict],
    rules: dict,
    suppress_recovered_hard: bool = False,
) -> Tuple[List[str], List[str], List[Tuple[str, str, Optional[dict]]], List[dict]]:
    """Return (actionable, suppressed, causes, unresolved_steps).

    Walks the chain step-by-step.  A warning candidate — a Warning-type
    step or a hard-failure reason (any type) — is suppressed when:
      * its reason is in ``investigate_exclude``, or
      * the nearest preceding *non-suppressed* step is a lifecycle-terminal
        reason (e.g. Killing) and this warning is in
        ``ignore_after_terminal`` (teardown probe noise), or
      * a happy-ending Normal step appears before the next warning
        candidate (per-warning recovery).  Hard-failure recovery requires
        ``suppress_recovered_hard`` to be True.

    *causes* records, per suppressed candidate, ``(reason, kind, step)``:
    kind is ``"filtered"`` for the two rule-based suppressions (step is
    None) and ``"recovered"`` when a qualifying recovery step cleared it
    (step is that step).  The resolution annotation needs this so a
    warning hidden by a filtering rule is never presented as a recovery.

    *unresolved_steps* holds the actual warning rows left actionable --
    rows, not reasons, because two occurrences of one reason can end at
    different times. A whole-entity downgrade must check its ending
    step against every one of them.

    The "nearest non-suppressed" look-back handles consecutive warnings
    after a terminal step, e.g. Killing → ProbeError(W) → Unhealthy(W)
    suppresses both ProbeError and Unhealthy.
    """
    actionable: List[str] = []
    suppressed: List[str] = []
    causes: List[Tuple[str, str, Optional[dict]]] = []
    unresolved_steps: List[dict] = []
    suppressed_indices: set = set()

    for i, step in enumerate(chain):
        if not _counts_as_warning(step, rules):
            continue

        reason = step.get("reason", "")
        if _reason_in(reason, rules["investigate_exclude"]):
            suppressed.append(reason)
            suppressed_indices.add(i)
            causes.append((reason, "filtered", None))
            continue

        prev_reason = ""
        for j in range(i - 1, -1, -1):
            if j not in suppressed_indices:
                prev_reason = chain[j].get("reason", "")
                break

        if _reason_in(prev_reason, rules["lifecycle_terminal"]) and _reason_in(
            reason, rules["ignore_after_terminal"]
        ):
            suppressed.append(reason)
            suppressed_indices.add(i)
            causes.append((reason, "filtered", None))
            continue

        recovery = _find_recovery_step(chain, i, rules)
        if recovery is not None:
            is_hard = _reason_in(reason, rules["hard_failure"])
            if not is_hard or suppress_recovered_hard:
                suppressed.append(reason)
                suppressed_indices.add(i)
                causes.append((reason, "recovered", recovery))
                continue

        actionable.append(reason)
        unresolved_steps.append(step)

    return actionable, suppressed, causes, unresolved_steps


def _unrecovered_condition_warnings(chain: List[dict], rules: dict) -> List[str]:
    """Condition-scoped warnings in *chain* with no matching recovery after them.

    These describe state the snapshot still reports as true, so they block
    a whole-entity downgrade no matter how the chain ends. The matching
    recovery must post-date the warning's last recorded occurrence: an
    in-flight recovery inside a still-running failure interval does not
    count.
    """
    unrecovered: List[str] = []
    for i, step in enumerate(chain):
        if _step_event_type(step) != "Warning":
            continue
        reason = step.get("reason", "")
        accepted = _recovery_reasons_for(reason, rules)
        if accepted is None:
            continue
        if not any(
            _reason_in(later.get("reason", ""), accepted)
            and _recovery_follows_failure(step, later)
            for later in chain[i + 1 :]
        ):
            unrecovered.append(reason)
    return unrecovered


def _has_happy_ending(chain: List[dict], rules: dict) -> bool:
    """Check if chain ends with a positive Normal outcome after warnings.

    Returns True if the chain's last step is a Normal-type event whose
    reason is in the happy_ending_positive_reasons set.

    A chain still holding an unrecovered condition-scoped warning never
    counts as a happy ending: a node that is Ready but still under memory
    pressure has not recovered, it is only partly healthy.
    """
    if not chain:
        return False
    if _unrecovered_condition_warnings(chain, rules):
        return False
    last_step = chain[-1]
    last_event_type = last_step.get("event_type", "")
    if not last_event_type:
        last_event_type = _extract_event_type(last_step.get("cluster_key", ""))
    if last_event_type == "Warning":
        return False
    return _reason_in(last_step.get("reason", ""), rules["happy_ending_reasons"])


def _classify_entity(
    data: dict, cfg7: dict
) -> Tuple[str, List[str], List[str], Dict[str, Any]]:
    """Classify an entity into a severity tier.

    Returns:
        (tier, actionable_warning_reasons, suppressed_warning_reasons,
         resolution)

        tier is one of 'requires_attention', 'investigate', 'normal'.

        resolution feeds ``_annotate_resolution``: ``filtered`` and
        ``recovered`` split the suppressed reasons by the evidence behind
        their suppression, and ``recovery_step`` is the chain step that
        verified the recovery (None when the warnings were hidden by a
        filtering rule only).
    """
    rules = _severity_rules(cfg7)
    chain = data.get("chain", [])
    suppress_recovered_hard = cfg7.get("suppress_recovered_hard_failures", False)
    warning_reasons, suppressed, causes, unresolved_steps = (
        _collect_actionable_warnings(chain, rules, suppress_recovered_hard)
    )
    resolution: Dict[str, Any] = {
        "filtered": [],
        "recovered": [],
        "recovery_step": None,
    }
    for reason, kind, step in causes:
        if kind == "recovered":
            resolution["recovered"].append(reason)
            if step is not None:
                resolution["recovery_step"] = step
        else:
            resolution["filtered"].append(reason)

    def _can_clear() -> bool:
        # Entity-level downgrade: the chain must end on a happy step
        # that post-dates *every* warning still actionable. Without the
        # interval check a Started at 10:00 cleared a BackOff whose
        # aggregated interval ran to 11:00.
        if not _has_happy_ending(chain, rules):
            return False
        ending = chain[-1] if chain else None
        if ending is None:
            return False
        return all(
            _recovery_follows_failure(warning, ending) for warning in unresolved_steps
        )

    def _happy_ending_clears() -> None:
        resolution["recovered"].extend(warning_reasons)
        resolution["recovery_step"] = chain[-1] if chain else None

    if not warning_reasons:
        return "normal", [], suppressed, resolution

    if any(_reason_in(r, rules["hard_failure"]) for r in warning_reasons):
        suppress_recovered = cfg7.get("suppress_recovered_hard_failures", False)
        if suppress_recovered and _can_clear():
            _happy_ending_clears()
            return "normal", [], suppressed + warning_reasons, resolution
        return "requires_attention", warning_reasons, suppressed, resolution

    if _can_clear():
        _happy_ending_clears()
        return "normal", [], suppressed + warning_reasons, resolution

    return "investigate", warning_reasons, suppressed, resolution


# ── Sibling / rollout supersession ────────────────────────────────────────


def _parse_timestamp(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _namespace_from_chain(chain: List[dict]) -> Optional[str]:
    for step in chain:
        msg = step.get("sample_message", "")
        m = _NS_FROM_ASSIGNED_RE.search(msg)
        if m:
            return m.group(1)
        m = _NS_FROM_CLAIM_RE.search(msg)
        if m:
            return m.group(1)
    return None


def build_entity_namespace_map(events: List[dict]) -> Dict[str, str]:
    """Build entity_key → namespace from parsed/enriched pipeline events."""
    ns_map: Dict[str, str] = {}
    for event in events:
        ek = event.get("entity_key")
        if not ek:
            continue
        ns = event.get("namespace")
        if not ns:
            obj = event.get("involvedObject") or {}
            ns = obj.get("namespace", "")
        if ns:
            ns_map[ek] = ns
    return ns_map


def _build_pod_namespace_map(
    buckets: Dict[str, Dict[str, Any]],
    entity_namespaces: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Map Pod entity keys to namespace using events, chain messages, peers."""
    ns_map: Dict[str, str] = dict(entity_namespaces or {})
    revision_peers: Dict[Tuple[str, str], List[str]] = {}

    for tier_data in buckets.values():
        for ek, ent in tier_data.items():
            if not is_pod_entity_key(ek):
                continue
            pod = pod_name_from_entity_key(ek)
            if not pod:
                continue
            parsed = _DEPLOYMENT_POD_RE.match(pod)
            if parsed:
                key = (parsed.group("workload"), parsed.group("revision"))
                revision_peers.setdefault(key, []).append(ek)
            chain_ns = _namespace_from_chain(ent.get("chain", []))
            if chain_ns:
                ns_map[ek] = chain_ns

    for (_workload, _revision), peers in revision_peers.items():
        known = [ek for ek in peers if ek in ns_map]
        if not known:
            continue
        ns = ns_map[known[0]]
        for ek in peers:
            ns_map.setdefault(ek, ns)

    return ns_map


def _chain_reached_started(chain: List[dict]) -> bool:
    return any(step.get("reason") == "Started" for step in chain)


def _chain_has_reason(chain: List[dict], reason: str) -> bool:
    return any(step.get("reason") == reason for step in chain)


def _parse_deployment_pod(pod_name: str) -> Optional[dict]:
    m = _DEPLOYMENT_POD_RE.match(pod_name)
    if not m:
        return None
    return {
        "workload": m.group("workload"),
        "revision": m.group("revision"),
        "pod_id": m.group("pod_id"),
    }


def _parse_installer_pod(pod_name: str) -> Optional[dict]:
    m = _INSTALLER_POD_RE.match(pod_name)
    if not m:
        return None
    return {
        "revision": int(m.group("rev")),
        "retry": int(m.group("retry") or 0),
        "node": m.group("node"),
    }


def _installer_sort_key(parsed: dict) -> Tuple[int, int]:
    return (parsed["revision"], parsed["retry"])


def _find_verified_superseder(
    ek: str,
    peers: List[dict],
) -> Optional[str]:
    """Return the entity key of a snapshot-Ready sibling of the same owner.

    The peer must sit in the normal tier and its pod snapshot must report
    Ready=True -- a bare ``Started`` event does not establish sustained
    readiness. Ownership equality is already guaranteed by the group the
    peers come from (verified owner UID, never a name prefix).
    """
    candidates: List[str] = []
    for peer in peers:
        peer_ek = peer["ek"]
        if peer_ek == ek:
            continue
        if peer["ent"].get("severity") != "normal":
            continue
        pod_entry = peer.get("pod_entry")
        if not isinstance(pod_entry, dict) or pod_entry.get("ready") is not True:
            continue
        candidates.append(peer_ek)
    if not candidates:
        return None
    return sorted(candidates)[0]


def _owner_group_for_pod(
    ownership: Optional[dict],
    ns_map: Dict[str, str],
    ek: str,
) -> Optional[Tuple[Tuple[str, str, str, str], Optional[dict]]]:
    """Resolve a pod entity key to (verified owner group key, pod entry).

    Only ``direct`` / ``event_fallback`` ownership counts; a name-pattern
    match is never ownership. Owner kinds without replica semantics
    (ConfigMap, Node, ...) do not form supersession groups. A snapshot
    entry whose UID conflicts with the entity key's UID is a different
    pod object reusing the name: it is not ownership evidence, and its
    readiness or termination must never be borrowed.
    """
    pod_name = pod_name_from_entity_key(ek)
    if not pod_name:
        return None
    ns = namespace_from_entity_key(ek, ns_map)
    parsed = parse_entity_key(ek)
    pod_entry = resolve_pod(
        ownership,
        ns,
        pod_name,
        parsed.uid if parsed else "",
        parsed.cluster_id if parsed else "",
    )
    if not isinstance(pod_entry, dict):
        return None
    confidence = pod_entry.get("ownership_confidence")
    if confidence not in (OWNERSHIP_DIRECT, OWNERSHIP_EVENT_FALLBACK):
        return None
    owner = pod_entry.get("owner") or {}
    if owner.get("kind") not in _SUPERSEDE_OWNER_KINDS:
        return None
    # The cluster comes from the entity key, which always carries it when
    # one is configured -- not from the ownership index, whose cluster id
    # is empty in a default run (pipeline.cluster_id is optional). Peers
    # of different clusters must never share a suppression group: a Ready
    # pod in one cluster cannot clear another cluster's failure.
    cluster_id = parsed.cluster_id if parsed else ""
    return (cluster_id,) + owner_group_key(owner), pod_entry


def _find_superseding_installer(
    ek: str,
    ent: dict,
    peers: List[Tuple[str, dict]],
) -> Optional[str]:
    """Return a later-revision installer on the same node that completed."""
    pod_name = pod_name_from_entity_key(ek)
    if not pod_name:
        return None
    parsed = _parse_installer_pod(pod_name)
    if not parsed:
        return None

    warning_reasons = set(ent.get("warning_reasons") or [])
    if "StaticPodInstallerFailed" not in warning_reasons:
        return None

    my_key = _installer_sort_key(parsed)
    candidates: List[Tuple[Tuple[int, int], str]] = []

    for peer_ek, peer_ent in peers:
        if peer_ek == ek:
            continue
        if peer_ent.get("severity") != "normal":
            continue
        peer_parsed = _parse_installer_pod(pod_name_from_entity_key(peer_ek) or "")
        if not peer_parsed:
            continue
        peer_key = _installer_sort_key(peer_parsed)
        if peer_key <= my_key:
            continue
        peer_chain = peer_ent.get("chain", [])
        if not _chain_has_reason(peer_chain, "StaticPodInstallerCompleted"):
            continue
        candidates.append((peer_key, peer_ek))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _apply_sibling_suppression(
    buckets: Dict[str, Dict[str, Any]],
    cfg7: dict,
    entity_namespaces: Optional[Dict[str, str]] = None,
    ownership: Optional[dict] = None,
) -> int:
    """Downgrade *verified* rollout noise from requires_attention → normal.

    A pod's failure is superseded only when every check passes:

    * verified owner: both pods resolve to the same workload through the
      ownership index (ownerReferences UIDs, or the SuccessfulCreate event
      fallback). A shared name prefix is NOT ownership; without verified
      ownership the failure classification is retained.
    * the failing pod was deleted or terminated -- snapshot
      ``deletionTimestamp`` / terminal phase, or a lifecycle-terminal step
      (Killing, ...) in its own chain;
    * a sibling pod of the same owner is Ready in the snapshot (a bare
      ``Started`` event does not establish readiness);
    * the owner workload achieved its desired replica availability
      (Deployment availableReplicas, StatefulSet readyReplicas, DaemonSet
      numberReady, Job completion). Unverifiable counts as *not*
      superseded.

    Installer pods (installer-<rev>[-retry-<n>]-<node>) keep the previous
    revision-based supersession, which needs no ownership data.

    Returns the number of entities superseded.
    """
    terminal = cfg7.get("supersede_terminal_reasons")
    terminal_reasons = frozenset(
        terminal if terminal is not None else DEFAULT_SUPERSEDE_TERMINAL_REASONS
    )
    lifecycle_terminal_cfg = cfg7.get("lifecycle_terminal_reasons")
    lifecycle_terminal = frozenset(
        lifecycle_terminal_cfg
        if lifecycle_terminal_cfg is not None
        else DEFAULT_LIFECYCLE_TERMINAL_REASONS
    )
    ns_map = _build_pod_namespace_map(buckets, entity_namespaces)

    owner_groups: Dict[Tuple[str, str, str, str], List[dict]] = {}
    installer_groups: Dict[str, List[Tuple[str, dict]]] = {}

    for tier_name, tier_data in buckets.items():
        for ek, ent in tier_data.items():
            if not is_pod_entity_key(ek):
                continue
            pod = pod_name_from_entity_key(ek)
            if not pod:
                continue
            ns = namespace_from_entity_key(ek, ns_map)
            resolved = _owner_group_for_pod(ownership, ns_map, ek)
            if resolved is not None:
                gkey, pod_entry = resolved
                owner_groups.setdefault(gkey, []).append(
                    {"ek": ek, "ent": ent, "pod_entry": pod_entry}
                )
                continue
            inst = _parse_installer_pod(pod)
            if inst and ns:
                # Installer revisions are compared within one cluster.
                parsed_ek = parse_entity_key(ek)
                cluster_id = parsed_ek.cluster_id if parsed_ek else ""
                group_key = f"{cluster_id}|{ns}/{inst['node']}"
                installer_groups.setdefault(group_key, []).append((ek, ent))

    superseded_count = 0
    to_move: List[Tuple[str, str, dict]] = []

    for gkey, peers in owner_groups.items():
        _cluster, _ns, owner_kind, _owner_uid, owner_name = gkey
        # Group-level check: the owner workload must have achieved its
        # desired replica availability, otherwise every failure in the
        # group is retained (the workload is still short of replicas).
        # The snapshot must also be the owner's *own* workload: a
        # recreated Deployment reuses namespace/kind/name with a new
        # UID, and its healthy status must never clear the previous
        # Deployment's failure. No UID to compare -> unverifiable.
        workload = verified_workload(ownership, owner_kind, _ns, owner_name, _owner_uid)
        availability = workload_fully_available(workload)
        if availability is not True:
            continue

        for peer in peers:
            ek = peer["ek"]
            ent = peer["ent"]
            if ent.get("severity") != "requires_attention":
                continue
            warning_reasons = set(ent.get("warning_reasons") or [])
            if not warning_reasons & terminal_reasons:
                continue
            chain = ent.get("chain", [])
            if _chain_reached_started(chain):
                continue
            chain_terminal = any(
                _reason_in(step.get("reason", ""), lifecycle_terminal) for step in chain
            )
            if not pod_terminated(peer.get("pod_entry"), chain_terminal):
                continue
            superseder = _find_verified_superseder(ek, peers)
            if not superseder:
                continue

            updated = dict(ent)
            updated["severity"] = "normal"
            updated["superseded_by"] = superseder
            prior = list(updated.get("suppressed_warning_reasons") or [])
            updated["suppressed_warning_reasons"] = sorted(set(prior) | warning_reasons)
            updated.pop("warning_reasons", None)
            # Resolution is recorded separately from severity: the history
            # was a hard failure, it is currently superseded, and here is
            # the evidence that was verified.
            updated["historical_severity"] = "requires_attention"
            updated["current_resolution"] = "superseded"
            pod_entry = peer.get("pod_entry") or {}
            updated["resolved_at"] = pod_entry.get("deletion_timestamp") or ""
            updated["resolution_evidence"] = {
                "superseded_by": superseder,
                "owner": {
                    "kind": owner_kind,
                    "name": owner_name,
                    "namespace": _ns,
                },
                "ownership_confidence": (peer.get("pod_entry") or {}).get(
                    "ownership_confidence", ""
                ),
                "checks": {
                    "pod_terminated": True,
                    "replacement_ready": True,
                    "workload_available": True,
                },
            }
            to_move.append((ek, superseder, updated))

    for _group, peers in installer_groups.items():
        for ek, ent in peers:
            if ent.get("severity") != "requires_attention":
                continue
            superseder = _find_superseding_installer(ek, ent, peers)
            if not superseder:
                continue
            updated = dict(ent)
            updated["severity"] = "normal"
            updated["superseded_by"] = superseder
            prior = list(updated.get("suppressed_warning_reasons") or [])
            updated["suppressed_warning_reasons"] = sorted(
                set(prior) | set(ent.get("warning_reasons") or [])
            )
            updated.pop("warning_reasons", None)
            updated["historical_severity"] = "requires_attention"
            updated["current_resolution"] = "superseded"
            updated["resolution_evidence"] = {
                "superseded_by": superseder,
                "owner": {"kind": "Node", "name": _group.split("/", 1)[-1]},
                "checks": {
                    "later_revision_completed": True,
                },
            }
            to_move.append((ek, superseder, updated))

    for ek, _superseder, updated in to_move:
        buckets["requires_attention"].pop(ek, None)
        buckets["normal"][ek] = updated
        superseded_count += 1

    return superseded_count


def _annotate_resolution(
    cleaned: dict,
    tier: str,
    suppressed: List[str],
    resolution: dict,
    rules: dict,
) -> None:
    """Record resolution separately from the current severity tier.

    Resolution meanings (one per entity):

    * ``recovered`` -- a qualifying step in the chain verifies that a
      failure cleared; ``resolved_at`` is that step's timestamp.
    * ``superseded`` -- a verified replacement pod meets the readiness
      and workload checks (sibling suppression records this itself).
    * ``suppressed`` -- a filtering rule (teardown noise, excluded
      reason) hid the warning; no recovery is claimed and no
      ``resolved_at`` is invented from the warning's own timestamp.
    * ``unresolved`` -- the failure remains actionable.

    A downgraded entity keeps its historical severity either way, so
    consumers never have to infer resolution from missing fields.  Chains
    holding both filtered and recovered warnings keep the two kinds of
    evidence separate in ``resolution_evidence``.
    """
    if tier == "normal" and suppressed:
        historical = "investigate"
        for reason in suppressed:
            if _reason_in(reason, rules["hard_failure"]):
                historical = "requires_attention"
                break
        cleaned["historical_severity"] = historical
        step = resolution.get("recovery_step") or None
        filtered = sorted(set(resolution.get("filtered") or []))
        recovered = sorted(set(resolution.get("recovered") or []))
        if step is not None:
            cleaned["current_resolution"] = "recovered"
            cleaned["resolved_at"] = (
                step.get("last_seen") or step.get("first_seen") or ""
            )
            evidence: Dict[str, Any] = {
                "recovered_warnings": recovered,
                "ending_reason": step.get("reason", ""),
            }
            if filtered:
                # Both kinds present: keep per-warning evidence separate.
                evidence["filtered_warnings"] = filtered
        else:
            cleaned["current_resolution"] = "suppressed"
            cleaned.pop("resolved_at", None)
            evidence = {"filtered_warnings": filtered}
        cleaned["resolution_evidence"] = evidence
    elif tier in ("requires_attention", "investigate"):
        cleaned["current_resolution"] = "unresolved"


def _workload_group_cards(
    buckets: Dict[str, Dict[str, Any]],
    ownership: Optional[dict],
    ns_map: Dict[str, str],
) -> List[dict]:
    """One card per verified workload owner; unowned pods stay singletons.

    This is the grouping data for the Requires Attention view: pods that
    share a verified owner (same Deployment/StatefulSet/DaemonSet/Job UID)
    form one group, so three failing revisions of one workload render as
    one card. Pods with unknown ownership are never merged with anything.
    Grouping is display-only; suppression has its own verified checks.
    """
    groups: Dict[Tuple[str, str, str, str], dict] = {}
    for tier in ("requires_attention", "investigate", "normal"):
        for ek, ent in (buckets.get(tier) or {}).items():
            if not is_pod_entity_key(ek):
                continue
            parsed = parse_entity_key(ek)
            pod = pod_name_from_entity_key(ek)
            if not pod:
                continue
            ns = namespace_from_entity_key(ek, ns_map)
            cluster_id = parsed.cluster_id if parsed else ""
            entry = resolve_pod(
                ownership,
                ns,
                pod,
                parsed.uid if parsed else "",
                cluster_id,
            )
            confidence = (entry or {}).get("ownership_confidence")
            owner = None
            if isinstance(entry, dict) and confidence in (
                OWNERSHIP_DIRECT,
                OWNERSHIP_EVENT_FALLBACK,
            ):
                owner = entry.get("owner") or None
            if owner:
                label = (
                    f"{owner.get('namespace') or ns}/{owner.get('kind')}/"
                    f"{owner.get('name')}"
                )
            else:
                confidence = "unknown"
                label = f"{ns or 'unknown'}/Pod/{pod}"
            # One identity, used both to bucket the cards and as the
            # exported group_key. A parallel grouping tuple merged
            # owners whose UID was empty -- the tuple collapsed to
            # (cluster, ns, kind, "", name) for both -- while the
            # exported key fell back to the entity key, so the surviving
            # card's identity depended on input order. group_identity
            # applies that fallback *before* anything is merged.
            card_key = group_identity(cluster_id, owner, ek, ns)
            card = groups.setdefault(
                card_key,
                {
                    "group_key": card_key,
                    "label": label,
                    "owner": owner,
                    "ownership_confidence": confidence,
                    "entity_keys": [],
                    "tiers": {
                        "requires_attention": [],
                        "investigate": [],
                        "normal": [],
                    },
                    "warning_reasons": [],
                },
            )
            card["entity_keys"].append(ek)
            card["tiers"][tier].append(ek)
            card["warning_reasons"].extend(ent.get("warning_reasons") or [])
            card["warning_reasons"].extend(ent.get("suppressed_warning_reasons") or [])

    cards: List[dict] = []
    for _gkey, card in groups.items():
        card["entity_keys"] = sorted(card["entity_keys"])
        card["tiers"] = {tier: sorted(keys) for tier, keys in card["tiers"].items()}
        card["warning_reasons"] = sorted(set(card["warning_reasons"]))
        owner = card.get("owner") or {}
        workload = None
        if owner:
            # Same verified lookup as suppression: a workload recreated
            # under this name is a different object, so its health is
            # not this owner's availability.
            workload = verified_workload(
                ownership,
                owner.get("kind", ""),
                owner.get("namespace", ""),
                owner.get("name", ""),
                owner.get("uid", ""),
            )
        card["workload_available"] = workload_fully_available(workload)
        cards.append(card)
    cards.sort(key=lambda card: (-len(card["entity_keys"]), card["group_key"]))
    return cards


def categorise_chains(
    chains: dict,
    cfg: dict,
) -> dict:
    """Clean and categorise all entity chains into severity tiers.

    Config keys (under ``step7_combine``):
        include_investigate (bool): Include 'investigate' tier in output.
            Default True.
        include_normal (bool): Include 'normal' tier in output.
            Default False.
        suppress_recovered_hard_failures (bool): If True, hard-failure
            entities whose chain ends with a happy ending are downgraded
            from requires_attention → normal.  Default False.
        hard_failure_reasons (list): Reasons -> requires_attention.
        lifecycle_terminal_reasons (list): Prior step reasons (e.g. Killing).
        warnings_ignore_after_terminal (list): Warning reasons to drop when
            immediately after a lifecycle_terminal step (teardown probe noise).
        investigate_exclude_reasons (list): Warnings never used for tiering.
        happy_ending_positive_reasons (list): Normal-type ending reasons that
            downgrade an investigate/requires_attention entity to normal.
        suppress_superseded_siblings (bool): If True, downgrade requires_attention
            pods superseded by a healthy sibling (rollout/installer revision).
        supersede_terminal_reasons (list): Terminal warning reasons eligible for
            sibling supersession (default: FailedScheduling, FailedMount, BackOff,
            StaticPodInstallerFailed).

    Every exported chain step whose reason is in ``hard_failure_reasons``
    carries ``hard_failure: True``; ``event_type`` keeps the type reported
    by Kubernetes (some hard failures, e.g. image-pull BackOff, arrive as
    Normal).

    Returns:
        {
          "metadata": { ... },
          "requires_attention": { entity_key: {...}, ... },
          "investigate": { ... },       # if included
          "normal": { ... },            # if included
        }
    """
    cfg7 = cfg.get("step7_combine", {})
    entity_namespaces = cfg.get("entity_namespaces") or cfg7.get("entity_namespaces")
    ownership = cfg.get("_ownership_index")
    include_investigate = cfg7.get("include_investigate", True)
    include_normal = cfg7.get("include_normal", False)
    suppress_recovered = cfg7.get("suppress_recovered_hard_failures", False)
    suppress_siblings = cfg7.get("suppress_superseded_siblings", False)
    severity_rules = _severity_rules(cfg7)

    buckets: Dict[str, Dict[str, Any]] = {
        "requires_attention": {},
        "investigate": {},
        "normal": {},
    }
    tier_warning_reasons: Dict[str, Dict[str, List[str]]] = {
        "requires_attention": {},
        "investigate": {},
        "normal": {},
    }

    for ek, data in chains.items():
        cleaned = _clean_entity(data, severity_rules["hard_failure"])
        tier, warning_reasons, suppressed, resolution = _classify_entity(cleaned, cfg7)
        cleaned["severity"] = tier
        if warning_reasons:
            cleaned["warning_reasons"] = sorted(set(warning_reasons))
        if suppressed:
            cleaned["suppressed_warning_reasons"] = sorted(set(suppressed))
        _annotate_resolution(cleaned, tier, suppressed, resolution, severity_rules)
        buckets[tier][ek] = cleaned
        tier_warning_reasons[tier][ek] = warning_reasons

    superseded_count = 0
    if suppress_siblings:
        superseded_count = _apply_sibling_suppression(
            buckets, cfg7, entity_namespaces, ownership
        )

    total_steps = 0
    for tier_data in buckets.values():
        for ent_data in tier_data.values():
            total_steps += len(ent_data.get("chain", []))

    metadata = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total_entities": len(chains),
        "total_chain_steps": total_steps,
        "requires_attention_count": len(buckets["requires_attention"]),
        "investigate_count": len(buckets["investigate"]),
        "normal_count": len(buckets["normal"]),
        "superseded_siblings_count": superseded_count,
        "config": {
            "include_investigate": include_investigate,
            "include_normal": include_normal,
            "suppress_recovered_hard_failures": suppress_recovered,
            "suppress_superseded_siblings": suppress_siblings,
            "severity_rules": {
                "hard_failure_reasons": sorted(severity_rules["hard_failure"]),
                "lifecycle_terminal_reasons": sorted(
                    severity_rules["lifecycle_terminal"]
                ),
                "warnings_ignore_after_terminal": sorted(
                    severity_rules["ignore_after_terminal"]
                ),
                "investigate_exclude_reasons": sorted(
                    severity_rules["investigate_exclude"]
                ),
                "happy_ending_positive_reasons": sorted(
                    severity_rules["happy_ending_reasons"]
                ),
                "supersede_terminal_reasons": sorted(
                    frozenset(
                        cfg7.get("supersede_terminal_reasons")
                        or DEFAULT_SUPERSEDE_TERMINAL_REASONS
                    )
                ),
            },
        },
    }

    result: Dict[str, Any] = {"metadata": metadata}
    result["requires_attention"] = buckets["requires_attention"]
    if include_investigate:
        result["investigate"] = buckets["investigate"]
    if include_normal:
        result["normal"] = buckets["normal"]

    # Grouping data for the Requires Attention view: one card per verified
    # workload owner. Display-only; the per-entity tiers above are
    # unaffected by grouping. Membership follows the same tier visibility
    # flags as the exported tiers: a card must never reference an entity
    # key that this document omits, so hidden peers cannot leak through
    # entity_keys, tiers or warning_reasons.
    visible = {
        tier: result[tier]
        for tier in ("requires_attention", "investigate", "normal")
        if tier in result
    }
    result["workload_groups"] = _workload_group_cards(
        visible, ownership, _build_pod_namespace_map(visible, entity_namespaces)
    )

    return result


# ── CSV flattening ───────────────────────────────────────────────────────


def _flatten_for_csv(categorised: dict) -> List[dict]:
    """Flatten categorised chain data into flat rows for CSV export."""
    rows = []
    for tier in ("requires_attention", "investigate", "normal"):
        tier_data = categorised.get(tier, {})
        for ek, data in tier_data.items():
            chain_steps = data.get("chain", [])
            for i, step in enumerate(chain_steps):
                rows.append(
                    {
                        "severity": tier,
                        "entity_key": ek,
                        "step_index": i,
                        "reason": step.get("reason", ""),
                        "event_type": step.get("event_type", ""),
                        "hard_failure": step.get("hard_failure", False),
                        "first_seen": step.get("first_seen", ""),
                        "last_seen": step.get("last_seen", ""),
                        "total_count": step.get("total_count", 0),
                        "sample_message": step.get("sample_message", ""),
                    }
                )
    return rows


# ── Public entry point ───────────────────────────────────────────────────


def run(chains: dict, cfg: dict) -> dict:
    """Clean, categorise, and write final output to disk.

    Args:
        chains: Entity-keyed chain data from step6.
        cfg: Full pipeline config.

    Returns:
        dict with output_path, format, entity_count, total_steps,
        and per-tier counts.
    """
    output_dir = cfg.get("pipeline", {}).get("output_dir", "output/")
    fmt = cfg.get("step7_combine", {}).get("format", "json")
    os.makedirs(output_dir, exist_ok=True)

    categorised = categorise_chains(chains, cfg)
    meta = categorised["metadata"]

    if fmt == "csv":
        out_path = os.path.join(output_dir, "chronology_chains.csv")
        rows = _flatten_for_csv(categorised)
        if rows:
            fieldnames = list(rows[0].keys())
            with open(out_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(rows)
        else:
            with open(out_path, "w", encoding="utf-8") as f:
                f.write("")
    else:
        out_path = os.path.join(output_dir, "chronology_chains.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(categorised, f, indent=2, default=str)

    return {
        "output_path": out_path,
        "format": fmt,
        "entity_count": meta["total_entities"],
        "total_steps": meta["total_chain_steps"],
        "requires_attention": meta["requires_attention_count"],
        "investigate": meta["investigate_count"],
        "normal": meta["normal_count"],
    }
