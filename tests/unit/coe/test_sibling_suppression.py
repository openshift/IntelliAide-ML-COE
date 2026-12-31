"""Sibling pod suppression and node/cluster level severity rules.

Supersession is verified-outcome-based: a failing pod is downgraded only
when its owner is verified (ownerReferences UIDs or the SuccessfulCreate
event fallback), the pod is deleted/terminated, a same-owner sibling is
Ready in the snapshot, and the owner workload reached its desired replica
availability. Anything unproven retains the failure classification.
"""

from intelliaide.coe.pipeline import load_default_coe_config
from intelliaide.coe.step7_combine.combine_outputs import (
    _apply_sibling_suppression,
    _classify_entity,
    _reason_variants,
)


def _deployment_pod_name(workload: str, revision: str, pod_id: str = "s5q4d") -> str:
    return f"{workload}-{revision}-{pod_id}"


def _pod_entry(name, ns, owner, *, ready, phase="Running", deleted=False, uid=None):
    # uid defaults to a per-name value; tests that assert verified
    # ownership must pass the UID their entity key carries (#uid=...), so
    # the resolve_pod UID check sees the same object.
    return {
        "namespace": ns,
        "name": name,
        "uid": uid or f"uid-{name}",
        "phase": phase,
        "deletion_timestamp": "2026-01-01T10:05:00Z" if deleted else "",
        "ready": ready,
        "node_name": "",
        "owner_references": [],
        "owner": owner,
        "ownership_confidence": "direct",
        "ownership_evidence": "test fixture",
    }


def _deployment_workload(ns, name, spec, available, uid=None):
    # uid must equal the owner reference's UID: verified_workload only
    # accepts the snapshot when they agree (N01).
    return {
        "kind": "Deployment",
        "namespace": ns,
        "name": name,
        "uid": uid or f"uid-{name}",
        "owner": None,
        "spec_replicas": spec,
        "replicas": available,
        "available_replicas": available,
        "ready_replicas": available,
    }


def _ownership(pods, workloads):
    return {"pods": pods, "workloads": workloads, "report": {}}


def _started_pod_entity(ts):
    return {
        "severity": "normal",
        "chain": [
            {
                "reason": "Started",
                "first_seen": ts,
                "last_seen": ts,
            }
        ],
    }


def _failed_scheduling_entity(ts="2026-01-01T10:00:00"):
    return {
        "severity": "requires_attention",
        "warning_reasons": ["FailedScheduling"],
        "chain": [
            {
                "reason": "FailedScheduling",
                "first_seen": ts,
                "last_seen": ts,
            },
        ],
    }


def test_sibling_suppression_with_namespace_pod_keys():
    """Verified rollout noise is downgraded with resolution evidence."""
    owner = {
        "kind": "Deployment",
        "name": "web",
        "uid": "uid-web",
        "namespace": "demo",
    }
    old_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'abcde')}#uid=old"
    new_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'vwxyz')}#uid=new"

    buckets = {
        "requires_attention": {old_ek: _failed_scheduling_entity()},
        "normal": {new_ek: _started_pod_entity("2026-01-01T10:05:00")},
        "investigate": {},
    }

    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    entity_ns = {old_ek: "demo", new_ek: "demo"}
    ownership = _ownership(
        {
            ("demo", "web-7666b9ddd7-abcde"): _pod_entry(
                "web-7666b9ddd7-abcde",
                "demo",
                owner,
                ready=False,
                phase="Succeeded",
                uid="old",
            ),
            ("demo", "web-7666b9ddd7-vwxyz"): _pod_entry(
                "web-7666b9ddd7-vwxyz", "demo", owner, ready=True, uid="new"
            ),
        },
        {("Deployment", "demo", "web"): _deployment_workload("demo", "web", 2, 2)},
    )

    count = _apply_sibling_suppression(buckets, cfg7, entity_ns, ownership)
    assert count >= 1
    assert old_ek not in buckets["requires_attention"]
    assert old_ek in buckets["normal"]
    moved = buckets["normal"][old_ek]
    assert moved.get("superseded_by") == new_ek
    assert moved.get("historical_severity") == "requires_attention"
    assert moved.get("current_resolution") == "superseded"
    assert moved["resolution_evidence"]["checks"] == {
        "pod_terminated": True,
        "replacement_ready": True,
        "workload_available": True,
    }


def test_unavailable_deployment_retains_failure():
    """The ticket's Pod A/B/C scenario: starting a sibling resolves nothing.

    Deployment wants 3 replicas. Pod A is stuck in FailedScheduling and was
    never deleted; Pod B is Ready; Pod C started after A failed. The
    Deployment still has only 2 of 3 required replicas available, so A's
    failure must stay in requires_attention.
    """
    owner = {
        "kind": "Deployment",
        "name": "web",
        "uid": "uid-web",
        "namespace": "demo",
    }
    a_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'aaaaa')}#uid=a"
    b_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'bbbbb')}#uid=b"
    c_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'ccccc')}#uid=c"

    buckets = {
        "requires_attention": {a_ek: _failed_scheduling_entity()},
        "normal": {
            b_ek: _started_pod_entity("2026-01-01T08:00:00"),
            c_ek: _started_pod_entity("2026-01-01T10:05:00"),
        },
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    entity_ns = {a_ek: "demo", b_ek: "demo", c_ek: "demo"}
    ownership = _ownership(
        {
            ("demo", "web-7666b9ddd7-aaaaa"): _pod_entry(
                "web-7666b9ddd7-aaaaa",
                "demo",
                owner,
                ready=False,
                phase="Pending",
                uid="a",
            ),
            ("demo", "web-7666b9ddd7-bbbbb"): _pod_entry(
                "web-7666b9ddd7-bbbbb", "demo", owner, ready=True, uid="b"
            ),
            ("demo", "web-7666b9ddd7-ccccc"): _pod_entry(
                "web-7666b9ddd7-ccccc", "demo", owner, ready=True, uid="c"
            ),
        },
        # 2 of 3 required replicas available -> not superseded.
        {("Deployment", "demo", "web"): _deployment_workload("demo", "web", 3, 2)},
    )

    count = _apply_sibling_suppression(buckets, cfg7, entity_ns, ownership)
    assert count == 0
    assert a_ek in buckets["requires_attention"]


def test_not_ready_sibling_retains_failure():
    """A bare Started event does not verify sustained readiness."""
    owner = {
        "kind": "Deployment",
        "name": "web",
        "uid": "uid-web",
        "namespace": "demo",
    }
    a_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'aaaaa')}#uid=a"
    b_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'bbbbb')}#uid=b"
    buckets = {
        "requires_attention": {a_ek: _failed_scheduling_entity()},
        "normal": {b_ek: _started_pod_entity("2026-01-01T10:05:00")},
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    entity_ns = {a_ek: "demo", b_ek: "demo"}
    ownership = _ownership(
        {
            ("demo", "web-7666b9ddd7-aaaaa"): _pod_entry(
                "web-7666b9ddd7-aaaaa",
                "demo",
                owner,
                ready=False,
                phase="Succeeded",
                uid="a",
            ),
            # Started, but the snapshot does not report Ready=True.
            ("demo", "web-7666b9ddd7-bbbbb"): _pod_entry(
                "web-7666b9ddd7-bbbbb", "demo", owner, ready=False, uid="b"
            ),
        },
        {("Deployment", "demo", "web"): _deployment_workload("demo", "web", 2, 2)},
    )

    count = _apply_sibling_suppression(buckets, cfg7, entity_ns, ownership)
    assert count == 0
    assert a_ek in buckets["requires_attention"]


def test_unverified_ownership_retains_failure():
    """A shared name prefix is not ownership: no index -> no suppression."""
    old_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'abcde')}#uid=old"
    new_ek = f"demo/Pod/{_deployment_pod_name('web', '7666b9ddd7', 'vwxyz')}#uid=new"
    buckets = {
        "requires_attention": {old_ek: _failed_scheduling_entity()},
        "normal": {new_ek: _started_pod_entity("2026-01-01T10:05:00")},
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    entity_ns = {old_ek: "demo", new_ek: "demo"}

    # No ownership index at all (archive without pods.yaml).
    count = _apply_sibling_suppression(buckets, cfg7, entity_ns, None)
    assert count == 0
    assert old_ek in buckets["requires_attention"]

    # Ownership present but unverified for these pods.
    ownership = _ownership({}, {})
    count = _apply_sibling_suppression(buckets, cfg7, entity_ns, ownership)
    assert count == 0
    assert old_ek in buckets["requires_attention"]


def test_same_name_prefix_different_owners_never_suppress():
    """CronJob-style pods with similar names have distinct owners."""
    owner_a = {
        "kind": "Job",
        "name": "collect-29533800",
        "uid": "job-1",
        "namespace": "demo",
    }
    owner_b = {
        "kind": "Job",
        "name": "collect-29533815",
        "uid": "job-2",
        "namespace": "demo",
    }
    a_ek = "demo/Pod/collect-29533800-d6lkg#uid=a"
    b_ek = "demo/Pod/collect-29533815-xn9qv#uid=b"
    buckets = {
        "requires_attention": {a_ek: _failed_scheduling_entity()},
        "normal": {b_ek: _started_pod_entity("2026-01-01T10:05:00")},
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    entity_ns = {a_ek: "demo", b_ek: "demo"}
    ownership = _ownership(
        {
            ("demo", "collect-29533800-d6lkg"): _pod_entry(
                "collect-29533800-d6lkg",
                "demo",
                owner_a,
                ready=False,
                phase="Succeeded",
                uid="a",
            ),
            ("demo", "collect-29533815-xn9qv"): _pod_entry(
                "collect-29533815-xn9qv", "demo", owner_b, ready=True, uid="b"
            ),
        },
        {
            ("Job", "demo", "collect-29533800"): {
                "kind": "Job",
                "namespace": "demo",
                "name": "collect-29533800",
                "uid": "job-1",
                "owner": None,
                "spec_replicas": None,
                "succeeded": 1,
                "failed": 0,
                "completion_time": "2026-01-01T10:00:00Z",
            },
            ("Job", "demo", "collect-29533815"): {
                "kind": "Job",
                "namespace": "demo",
                "name": "collect-29533815",
                "uid": "job-2",
                "owner": None,
                "spec_replicas": None,
                "succeeded": 1,
                "failed": 0,
                "completion_time": "2026-01-01T10:00:00Z",
            },
        },
    )

    count = _apply_sibling_suppression(buckets, cfg7, entity_ns, ownership)
    assert count == 0
    assert a_ek in buckets["requires_attention"]


def test_workload_group_cards_group_by_verified_owner():
    """Three failing revisions of one workload form one card."""
    from intelliaide.coe.step7_combine.combine_outputs import categorise_chains

    owner = {
        "kind": "Deployment",
        "name": "demo-db-0",
        "uid": "dep-uid-1",
        "namespace": "demo-storage",
    }
    eks = [
        "demo-storage/Pod/demo-db-0-6b5b55c789-8xk2p#uid=a",
        "demo-storage/Pod/demo-db-0-545f775dd5-q4w7n#uid=b",
        "demo-storage/Pod/demo-db-0-684d7cc745-z9m3t#uid=c",
    ]
    pods = {
        ("demo-storage", "demo-db-0-6b5b55c789-8xk2p"): _pod_entry(
            "demo-db-0-6b5b55c789-8xk2p", "demo-storage", owner, ready=False, uid="a"
        ),
        ("demo-storage", "demo-db-0-545f775dd5-q4w7n"): _pod_entry(
            "demo-db-0-545f775dd5-q4w7n", "demo-storage", owner, ready=False, uid="b"
        ),
        ("demo-storage", "demo-db-0-684d7cc745-z9m3t"): _pod_entry(
            "demo-db-0-684d7cc745-z9m3t", "demo-storage", owner, ready=False, uid="c"
        ),
    }
    workloads = {
        ("Deployment", "demo-storage", "demo-db-0"): _deployment_workload(
            "demo-storage", "demo-db-0", 3, 2, uid="dep-uid-1"
        )
    }
    ownership = _ownership(pods, workloads)

    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    cfg["_ownership_index"] = ownership
    chains = {ek: _failed_scheduling_entity() for ek in eks}
    result = categorise_chains(chains, cfg)

    cards = result["workload_groups"]
    multi = [c for c in cards if len(c["entity_keys"]) > 1]
    assert len(multi) == 1
    card = multi[0]
    # group_key is the owner's identity: namespaced with "workload:" so
    # it can never equal an entity key (R05), and UID-bearing (N05).
    # The display label keeps the short namespace/kind/name form.
    assert (
        card["group_key"] == "workload:demo-storage/Deployment/demo-db-0#uid=dep-uid-1"
    )
    assert card["label"] == "demo-storage/Deployment/demo-db-0"
    assert card["ownership_confidence"] == "direct"
    assert sorted(card["entity_keys"]) == sorted(eks)
    assert card["tiers"]["requires_attention"] == sorted(eks)
    assert card["warning_reasons"] == ["FailedScheduling"]
    # The workload health snapshot rides along on the card.
    assert card["workload_available"] is False


def test_workload_group_cards_never_merge_unowned_pods():
    from intelliaide.coe.step7_combine.combine_outputs import categorise_chains

    cfg = load_default_coe_config()
    # No ownership index: every pod is its own group, name prefixes aside.
    chains = {
        "demo/Pod/collect-29533800-d6lkg#uid=a": _failed_scheduling_entity(),
        "demo/Pod/collect-29533815-xn9qv#uid=b": _failed_scheduling_entity(),
    }
    result = categorise_chains(chains, cfg)
    cards = result["workload_groups"]
    assert len(cards) == 2
    assert all(len(c["entity_keys"]) == 1 for c in cards)
    assert all(c["ownership_confidence"] == "unknown" for c in cards)


# ── Node and cluster level severity ─────────────────────────────────────
#
# Cluster-state upgrade reasons embed the version (ClusterUpgradeCompleted_4.19.18)
# so template mining keeps distinct upgrades apart; severity rules are
# configured on the unversioned stem.


def _chain(*steps):
    """Wrap step dicts in an entity-like dict with a chain list."""
    return {"chain": list(steps)}


def _step(reason, event_type="Normal"):
    """Build a minimal chain step with cluster_key encoding."""
    return {
        "reason": reason,
        "event_type": event_type,
        "cluster_key": f"ent|{reason}|{event_type}|tmpl",
    }


def test_versioned_reason_exposes_stem():
    assert _reason_variants("ClusterUpgradeCompleted_4.19.18") == (
        "ClusterUpgradeCompleted_4.19.18",
        "ClusterUpgradeCompleted",
    )


def test_plain_reason_has_no_stem():
    assert _reason_variants("BackOff") == ("BackOff",)


def test_underscored_non_version_reason_is_left_alone():
    assert _reason_variants("Some_Reason") == ("Some_Reason",)


def test_degraded_operator_requires_attention():
    data = _chain(_step("ClusterOperatorDegraded", "Warning"))
    tier, reasons, _sup, _resolution = _classify_entity(
        data, {"hard_failure_reasons": ["ClusterOperatorDegraded"]}
    )
    assert tier == "requires_attention"
    assert "ClusterOperatorDegraded" in reasons


def test_partial_upgrade_matches_on_stem():
    """Config lists the stem; the reason carries a version suffix."""
    data = _chain(_step("ClusterUpgradePartial_4.19.18", "Warning"))
    tier, _reasons, _sup, _resolution = _classify_entity(
        data, {"hard_failure_reasons": ["ClusterUpgradePartial"]}
    )
    assert tier == "requires_attention"


def test_completed_upgrade_is_a_happy_ending():
    data = _chain(
        _step("ClusterUpgradePartial_4.19.18", "Warning"),
        _step("ClusterUpgradeCompleted_4.20.3"),
    )
    tier, _reasons, _sup, _resolution = _classify_entity(
        data,
        {
            "hard_failure_reasons": ["ClusterUpgradePartial"],
            "happy_ending_positive_reasons": ["ClusterUpgradeCompleted"],
            "suppress_recovered_hard_failures": True,
        },
    )
    assert tier == "normal"


def test_restart_suppresses_following_unreachable_warning():
    """Warnings right after a restart are teardown noise."""
    data = _chain(
        _step("Reboot"),
        _step("NodeNotReadyTransition", "Warning"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(
        data,
        {
            "lifecycle_terminal_reasons": ["Reboot"],
            "warnings_ignore_after_terminal": ["NodeNotReadyTransition"],
            "hard_failure_reasons": ["NodeNotReadyTransition"],
        },
    )
    assert tier == "normal"
    assert "NodeNotReadyTransition" in suppressed


def test_disk_pressure_requires_attention():
    data = _chain(_step("NodeDiskPressure", "Warning"))
    tier, _reasons, _sup, _resolution = _classify_entity(
        data, {"hard_failure_reasons": ["NodeDiskPressure"]}
    )
    assert tier == "requires_attention"


def test_healthy_node_chain_is_normal():
    data = _chain(_step("NodeReadyTransition"))
    tier, reasons, _sup, _resolution = _classify_entity(data, {})
    assert tier == "normal"
    assert reasons == []
