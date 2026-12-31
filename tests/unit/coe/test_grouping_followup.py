"""Follow-up review regressions for req-attention-grouping (N01-N06).

Second-round review of 121324a2. Each test pins a behaviour that the
first round of fixes left open; the C-prefixed controls prevent a change
that simply disables suppression, recovery or grouping from looking like
a fix.

    C01/N01  a recreated Deployment (same name, new UID) must not clear
             the previous Deployment's failure.
    N02/C02  a positive event must post-date the failure's last
             occurrence before it counts as recovery.
    N03      creation evidence covers one Pod lifecycle, not every pod
             that ever reused the name.
    N04      cluster-prefixed keys never share a snapshot entry.
    N05      distinct owner UIDs produce distinct exported identities in
             step 7 and distinct groups in step 3.
    N06      a Job is never resolved through a same-named Pod.
"""

from intelliaide.coe.pipeline import load_default_coe_config
from intelliaide.coe.step3_entity.ownership import (
    build_ownership_index,
    lookup_workload,
    resolve_pod,
    verified_workload,
)
from intelliaide.coe.step3_entity.workload_groups import group_identity
from intelliaide.coe.step7_combine.combine_outputs import (
    _apply_sibling_suppression,
    _workload_group_cards,
    categorise_chains,
)

CFG7 = {
    "suppress_superseded_siblings": True,
    "supersede_terminal_reasons": ["FailedScheduling"],
}


def _ref(kind, name, uid):
    return {
        "apiVersion": "v1",
        "kind": kind,
        "name": name,
        "uid": uid,
        "controller": True,
    }


def _doc(kind, name, uid, ns, spec=None, status=None, owner_refs=None):
    metadata = {"name": name, "namespace": ns}
    if uid:
        metadata["uid"] = uid
    if owner_refs is not None:
        metadata["ownerReferences"] = owner_refs
    return {
        "resource_kind": kind,
        "doc": {
            "kind": kind,
            "metadata": metadata,
            "spec": spec or {},
            "status": status or {},
        },
        "_collection_id": "mg-1",
    }


def _pod(name, uid, ns, *, ready, phase="Running", deleted=False, refs=None):
    metadata = {"name": name, "namespace": ns}
    if uid:
        metadata["uid"] = uid
    if deleted:
        metadata["deletionTimestamp"] = "2026-01-01T10:00:00Z"
    if refs is not None:
        metadata["ownerReferences"] = refs
    return {
        "resource_kind": "Pod",
        "doc": {
            "kind": "Pod",
            "metadata": metadata,
            "spec": {},
            "status": {
                "phase": phase,
                "conditions": [
                    {"type": "Ready", "status": "True" if ready else "False"}
                ],
            },
        },
        "_collection_id": "mg-1",
    }


def _failed(reason="FailedScheduling", ts="2026-01-01T10:00:00"):
    return {
        "severity": "requires_attention",
        "warning_reasons": [reason],
        "chain": [
            {
                "reason": reason,
                "event_type": "Warning",
                "first_seen": ts,
                "last_seen": ts,
            }
        ],
    }


def _started(ts="2026-01-01T10:05:00"):
    return {
        "severity": "normal",
        "chain": [
            {
                "reason": "Started",
                "event_type": "Normal",
                "first_seen": ts,
                "last_seen": ts,
            }
        ],
    }


def _stamped(reason, event_type, first, last=None):
    return {
        "reason": reason,
        "event_type": event_type,
        "cluster_key": f"ent|{reason}|{event_type}|tmpl",
        "first_seen": first,
        "last_seen": last or first,
    }


def _rollout_docs(dep_snapshot_uid):
    """Deployment web -> RS web-rs -> pods old (failed) / new (Ready).

    The ReplicaSet's parent reference always names Deployment uid
    ``dep-uid``; only the Deployment *snapshot* UID varies, which is
    what a recreated Deployment looks like in an archive.
    """
    return [
        _doc(
            "Deployment",
            "web",
            dep_snapshot_uid,
            "demo",
            spec={"replicas": 1},
            status={"replicas": 1, "availableReplicas": 1, "readyReplicas": 1},
        ),
        _doc(
            "ReplicaSet",
            "web-rs",
            "rs-uid",
            "demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid")],
            spec={"replicas": 1},
            status={"replicas": 1, "readyReplicas": 1},
        ),
        _pod(
            "old",
            "old",
            "demo",
            ready=False,
            phase="Failed",
            deleted=True,
            refs=[_ref("ReplicaSet", "web-rs", "rs-uid")],
        ),
        _pod(
            "new",
            "new",
            "demo",
            ready=True,
            refs=[_ref("ReplicaSet", "web-rs", "rs-uid")],
        ),
    ]


OLD_EK, NEW_EK = "demo/Pod/old#uid=old", "demo/Pod/new#uid=new"
NS_MAP = {OLD_EK: "demo", NEW_EK: "demo"}


def _suppress(index):
    buckets = {
        "requires_attention": {OLD_EK: _failed()},
        "normal": {NEW_EK: _started()},
        "investigate": {},
    }
    count = _apply_sibling_suppression(buckets, CFG7, dict(NS_MAP), index)
    return count, buckets


# ── C01 / N01 — the suppressing workload must be the owner's own ─────────


def test_c01_matching_deployment_uid_still_supersedes():
    """Control: unchanged UID keeps the verified supersession working."""
    index = build_ownership_index(_rollout_docs("dep-uid"), [])
    count, buckets = _suppress(index)
    assert count == 1
    assert OLD_EK not in buckets["requires_attention"]


def test_n01_recreated_deployment_does_not_clear_old_failure():
    """A new Deployment UID under the same name is a different workload."""
    index = build_ownership_index(_rollout_docs("recreated"), [])
    count, buckets = _suppress(index)
    assert count == 0
    assert OLD_EK in buckets["requires_attention"]


def test_n01_card_availability_is_unverifiable_after_recreation():
    index = build_ownership_index(_rollout_docs("recreated"), [])
    buckets = {
        "requires_attention": {OLD_EK: _failed()},
        "normal": {NEW_EK: _started()},
        "investigate": {},
    }
    cards = _workload_group_cards(buckets, index, dict(NS_MAP))
    owned = [c for c in cards if c.get("owner")]
    # Unverifiable, never "available": None, not True.
    assert all(c["workload_available"] is None for c in owned)


def test_n01_verified_workload_requires_a_uid():
    index = build_ownership_index(_rollout_docs("dep-uid"), [])
    assert verified_workload(index, "Deployment", "demo", "web", "dep-uid")
    assert verified_workload(index, "Deployment", "demo", "web", "other") is None
    # No UID to compare with -> unverifiable.
    assert verified_workload(index, "Deployment", "demo", "web", "") is None
    # The unverified lookup still exists for callers that only display.
    assert lookup_workload(index, "Deployment", "demo", "web") is not None


def test_n01_event_fallback_path_also_validates_the_parent():
    """The SuccessfulCreate route must apply the same parent check."""
    docs = [
        _doc(
            "Deployment",
            "web",
            "recreated",
            "demo",
            spec={"replicas": 1},
            status={"replicas": 1, "availableReplicas": 1, "readyReplicas": 1},
        ),
        _doc(
            "ReplicaSet",
            "web-rs",
            "rs-uid",
            "demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid")],
        ),
    ]
    events = [
        {
            "reason": "SuccessfulCreate",
            "message": "Created pod: web-abcde",
            "involvedObject": {
                "kind": "ReplicaSet",
                "name": "web-rs",
                "namespace": "demo",
                "uid": "rs-uid",
            },
            "firstTimestamp": "2026-01-01T10:00:00Z",
            "lastTimestamp": "2026-01-01T10:00:00Z",
            "_collection_id": "mg-1",
        },
        {
            "reason": "FailedScheduling",
            "message": "no nodes",
            "involvedObject": {
                "kind": "Pod",
                "name": "web-abcde",
                "namespace": "demo",
                "uid": "pod-1",
            },
            "firstTimestamp": "2026-01-01T10:00:30Z",
            "lastTimestamp": "2026-01-01T10:00:30Z",
            "_collection_id": "mg-1",
        },
    ]
    index = build_ownership_index(docs, events)
    entry = resolve_pod(index, "demo", "web-abcde")
    assert (entry or {}).get("owner") is None


# ── N02 / C02 — recovery must follow the last failure ────────────────────


def _backoff_then(started_ts):
    """BackOff aggregated 09:00-11:00, then a Started at *started_ts*."""
    return {
        "demo/Pod/p#uid=1": {
            "chain": [
                _stamped(
                    "BackOff", "Warning", "2026-01-01T09:00:00", "2026-01-01T11:00:00"
                ),
                _stamped("Started", "Normal", started_ts),
            ]
        }
    }


def _tier_of(result, key="demo/Pod/p#uid=1"):
    for tier in ("requires_attention", "investigate", "normal"):
        if key in (result.get(tier) or {}):
            return tier
    return None


def test_n02_recovery_inside_the_failure_interval_stays_actionable():
    """Started at 10:00 cannot clear a BackOff still occurring at 11:00."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    result = categorise_chains(_backoff_then("2026-01-01T10:00:00"), cfg)
    assert _tier_of(result) == "requires_attention"
    entity = result["requires_attention"]["demo/Pod/p#uid=1"]
    assert entity["current_resolution"] == "unresolved"
    assert "resolved_at" not in entity


def test_n02_recovery_at_the_last_occurrence_stays_actionable():
    """Boundary: equal timestamps are not 'after' (strictly later rule)."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    result = categorise_chains(_backoff_then("2026-01-01T11:00:00"), cfg)
    assert _tier_of(result) == "requires_attention"


def test_c02_recovery_after_the_last_occurrence_clears():
    """Control: a genuinely later Started still recovers the pod."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    result = categorise_chains(_backoff_then("2026-01-01T12:00:00"), cfg)
    assert _tier_of(result) == "normal"
    entity = result["normal"]["demo/Pod/p#uid=1"]
    assert entity["current_resolution"] == "recovered"
    assert entity["resolved_at"] == "2026-01-01T12:00:00"


def test_n02_entity_level_downgrade_honours_the_interval():
    """The whole-entity happy ending needs the same temporal evidence."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    chains = {
        "demo/Pod/p#uid=1": {
            "chain": [
                _stamped(
                    "BackOff", "Warning", "2026-01-01T09:00:00", "2026-01-01T11:00:00"
                ),
                _stamped("Unhealthy", "Warning", "2026-01-01T10:30:00"),
                _stamped("Pulled", "Normal", "2026-01-01T10:35:00"),
            ]
        }
    }
    result = categorise_chains(chains, cfg)
    assert _tier_of(result) == "requires_attention"


def test_n02_untimestamped_chain_keeps_positional_behaviour():
    """Nothing to compare -> chain order still decides (unchanged)."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    chains = {
        "demo/Pod/p#uid=1": {
            "chain": [
                {
                    "reason": "BackOff",
                    "event_type": "Warning",
                    "cluster_key": "e|BackOff|Warning|t",
                },
                {
                    "reason": "Started",
                    "event_type": "Normal",
                    "cluster_key": "e|Started|Normal|t",
                },
            ]
        }
    }
    result = categorise_chains(chains, cfg)
    assert _tier_of(result) == "normal"


# ── N03 — creation evidence covers one Pod lifecycle ─────────────────────


def _create_event(ts, owner_uid="job-uid"):
    return {
        "reason": "SuccessfulCreate",
        "message": "Created pod: p1",
        "involvedObject": {
            "kind": "Job",
            "name": "batch",
            "namespace": "demo",
            "uid": owner_uid,
        },
        "firstTimestamp": ts,
        "lastTimestamp": ts,
        "_collection_id": "mg-1",
        "namespace": "demo",
    }


def _pod_event(uid, ts):
    return {
        "reason": "Started",
        "message": "x",
        "involvedObject": {
            "kind": "Pod",
            "name": "p1",
            "namespace": "demo",
            "uid": uid,
        },
        "firstTimestamp": ts,
        "lastTimestamp": ts,
        "_collection_id": "mg-1",
        "namespace": "demo",
    }


JOB_DOCS = [
    _doc(
        "Job",
        "batch",
        "job-uid",
        "demo",
        spec={"completions": 1},
        status={"succeeded": 1, "conditions": [{"type": "Complete", "status": "True"}]},
    ),
]


def test_n03_later_lifecycle_does_not_inherit_creation_evidence():
    """p1@10:00 and p1@15:00 are two pods; only the first is covered."""
    events = [
        _create_event("2026-01-01T10:00:00Z"),
        _pod_event("first", "2026-01-01T10:00:01Z"),
        _pod_event("second", "2026-01-01T15:00:00Z"),
    ]
    index = build_ownership_index(JOB_DOCS, events)
    covered = resolve_pod(index, "demo", "p1", "first")
    assert covered is not None and covered["owner"]["name"] == "batch"
    # The reused name at 15:00 has no creation evidence of its own.
    assert resolve_pod(index, "demo", "p1", "second") is None


def test_n03_single_lifecycle_still_resolves():
    """Control: one lifecycle near the creation event is unambiguous."""
    events = [
        _create_event("2026-01-01T10:00:00Z"),
        _pod_event("only", "2026-01-01T10:00:01Z"),
    ]
    index = build_ownership_index(JOB_DOCS, events)
    entry = resolve_pod(index, "demo", "p1", "only")
    assert entry["ownership_confidence"] == "event_fallback"
    assert entry["owner"]["name"] == "batch"


def test_n03_two_lifecycles_inside_the_window_stay_unowned():
    """Ambiguity inside the tolerance window resolves to nothing."""
    events = [
        _create_event("2026-01-01T10:00:00Z"),
        _pod_event("a", "2026-01-01T10:00:01Z"),
        _pod_event("b", "2026-01-01T10:00:02Z"),
    ]
    index = build_ownership_index(JOB_DOCS, events)
    for uid in ("a", "b"):
        assert (resolve_pod(index, "demo", "p1", uid) or {}).get("owner") is None


# ── N04 — cluster prefixes constrain the lookup ──────────────────────────


def _uidless_cluster_docs():
    return [
        _doc(
            "Deployment",
            "web",
            "dep-uid",
            "demo",
            spec={"replicas": 1},
            status={"replicas": 1, "availableReplicas": 1, "readyReplicas": 1},
        ),
        _pod(
            "old",
            "",
            "demo",
            ready=False,
            phase="Failed",
            deleted=True,
            refs=[_ref("Deployment", "web", "dep-uid")],
        ),
        _pod(
            "new", "", "demo", ready=True, refs=[_ref("Deployment", "web", "dep-uid")]
        ),
    ]


def _cluster_index(cluster_id):
    return build_ownership_index(
        _uidless_cluster_docs(), [], {"pipeline": {"cluster_id": cluster_id}}
    )


def test_n04_other_cluster_does_not_resolve_against_these_snapshots():
    index = _cluster_index("east")
    assert resolve_pod(index, "demo", "old", "", "east") is not None
    assert resolve_pod(index, "demo", "old", "", "west") is None


def test_n04_cluster_prefixed_keys_do_not_share_a_card():
    """Two clusters, same namespace/name, missing Pod UIDs -> two cards."""
    index = _cluster_index("east")
    east, west = "east|demo/Pod/old#novuid", "west|demo/Pod/old#novuid"
    buckets = {
        "requires_attention": {east: _failed(), west: _failed()},
        "investigate": {},
        "normal": {},
    }
    cards = _workload_group_cards(buckets, index, {east: "demo", west: "demo"})
    assert len(cards) == 2
    assert all(len(c["entity_keys"]) == 1 for c in cards)


def test_n04_no_cross_cluster_supersession():
    """A Ready pod in the west cluster cannot clear an east failure."""
    index = _cluster_index("east")
    east_old, west_new = "east|demo/Pod/old#novuid", "west|demo/Pod/new#novuid"
    buckets = {
        "requires_attention": {east_old: _failed()},
        "normal": {west_new: _started()},
        "investigate": {},
    }
    count = _apply_sibling_suppression(
        buckets, CFG7, {east_old: "demo", west_new: "demo"}, index
    )
    assert count == 0
    assert east_old in buckets["requires_attention"]


def test_n04_index_without_cluster_id_serves_every_key():
    """Single-cluster runs and hand-built fixtures keep working."""
    index = build_ownership_index(_uidless_cluster_docs(), [])
    assert resolve_pod(index, "demo", "old", "", "east") is not None
    assert resolve_pod(index, "demo", "old", "", "") is not None


# ── N05 — identity is the owner UID, not the display label ──────────────


SAME_NAME_JOB_DOCS = [
    _pod("p1", "p1", "demo", ready=False, refs=[_ref("Job", "batch", "job-uid-1")]),
    _pod("p2", "p2", "demo", ready=False, refs=[_ref("Job", "batch", "job-uid-2")]),
]
K1, K2 = "demo/Pod/p1#uid=p1", "demo/Pod/p2#uid=p2"


def test_n05a_distinct_owner_uids_export_distinct_group_keys():
    """Two Jobs named demo/batch are two owners, so two identities."""
    index = build_ownership_index(SAME_NAME_JOB_DOCS, [])
    buckets = {
        "requires_attention": {K1: _failed(), K2: _failed()},
        "investigate": {},
        "normal": {},
    }
    cards = _workload_group_cards(buckets, index, {K1: "demo", K2: "demo"})
    assert len(cards) == 2
    assert len({c["group_key"] for c in cards}) == 2
    # The short display label is still available, and is shared.
    assert {c["label"] for c in cards} == {"demo/Job/batch"}


def test_n05b_identity_keeps_distinct_owner_uids_apart():
    """The shared identity rule separates same-named owners."""
    index = build_ownership_index(SAME_NAME_JOB_DOCS, [])
    identities = {
        group_identity(
            "",
            (resolve_pod(index, "demo", name, uid) or {}).get("owner"),
            ek,
            "demo",
        )
        for name, uid, ek in (("p1", "p1", K1), ("p2", "p2", K2))
    }
    assert len(identities) == 2


def test_n05_same_owner_uid_still_shares_one_group():
    """Control: one owner keeps its pods together in both steps."""
    docs = [
        _doc(
            "Job",
            "batch",
            "job-uid-1",
            "demo",
            spec={"completions": 2},
            status={
                "succeeded": 2,
                "conditions": [{"type": "Complete", "status": "True"}],
            },
        ),
        _pod("p1", "p1", "demo", ready=False, refs=[_ref("Job", "batch", "job-uid-1")]),
        _pod("p2", "p2", "demo", ready=False, refs=[_ref("Job", "batch", "job-uid-1")]),
    ]
    index = build_ownership_index(docs, [])
    cards = _workload_group_cards(
        {
            "requires_attention": {K1: _failed(), K2: _failed()},
            "investigate": {},
            "normal": {},
        },
        index,
        {K1: "demo", K2: "demo"},
    )
    assert len(cards) == 1 and len(cards[0]["entity_keys"]) == 2
    # The card key is the shared identity rule's output.
    owner = (resolve_pod(index, "demo", "p1", "p1") or {}).get("owner")
    assert cards[0]["group_key"] == group_identity("", owner, K1, "demo")


# ── N06 — a Job is not resolved through a same-named Pod ────────────────


def test_n06_job_entity_is_not_grouped_under_a_pods_owner():
    index = build_ownership_index(
        [
            _doc(
                "Deployment",
                "web",
                "dep-uid",
                "demo",
                spec={"replicas": 1},
                status={"availableReplicas": 1, "readyReplicas": 1},
            ),
            _pod(
                "old",
                "pod-old-uid",
                "demo",
                ready=False,
                refs=[_ref("Deployment", "web", "dep-uid")],
            ),
        ],
        [],
    )
    job_ek = "demo/Job/old#novuid"
    pod_ek = "demo/Pod/old#uid=pod-old-uid"
    # Non-pod entities never resolve through the pod index, and the
    # workload identity is namespaced, so a Job entity key can never
    # equal the group key of a Pod's owner (R05).
    owner = (resolve_pod(index, "demo", "old", "pod-old-uid") or {}).get("owner")
    pod_identity = group_identity("", owner, pod_ek, "demo")
    assert pod_identity != job_ek
    assert pod_identity.startswith("workload:demo/Deployment/web")
    cards = _workload_group_cards(
        {"requires_attention": {pod_ek: _failed()}, "investigate": {}, "normal": {}},
        index,
        {pod_ek: "demo"},
    )
    assert cards[0]["group_key"] == pod_identity
