"""Third-round review regressions for req-attention-grouping (R01-R05).

    R01  a replacement Pod in another cluster cannot clear a failure,
         even when the ownership index carries no cluster id.
    R02  step 8 keeps a Node warning visible until a recovery that is
         strictly after its last occurrence.
    R03  reusing a Pod name does not discard the later Pod's own
         creation evidence.
    R04  owners with a missing UID produce stable, per-entity cards in
         either input order.
    R05  a Job entity key can never equal the group key of its Pods.

Controls (C-prefixed) ensure the fixes did not simply disable
suppression, recovery or grouping.
"""

from intelliaide.coe.pipeline import load_default_coe_config
from intelliaide.coe.step3_entity.ownership import build_ownership_index, resolve_pod
from intelliaide.coe.step3_entity.workload_groups import group_identity
from intelliaide.coe.step7_combine.combine_outputs import (
    _apply_sibling_suppression,
    _workload_group_cards,
)
from intelliaide.coe.step8_summarise import summarise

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


def _doc(kind, name, uid, ns, spec=None, status=None, refs=None):
    metadata = {"name": name, "namespace": ns}
    if uid:
        metadata["uid"] = uid
    if refs is not None:
        metadata["ownerReferences"] = refs
    return {
        "resource_kind": kind,
        "_collection_id": "mg-1",
        "doc": {
            "kind": kind,
            "metadata": metadata,
            "spec": spec or {},
            "status": status or {},
        },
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
        "_collection_id": "mg-1",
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
    }


def _failed(reason="FailedScheduling"):
    return {
        "severity": "requires_attention",
        "warning_reasons": [reason],
        "chain": [
            {
                "reason": reason,
                "event_type": "Warning",
                "first_seen": "2026-01-01T10:00:00",
                "last_seen": "2026-01-01T10:00:00",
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


def _rollout_docs():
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
            "old",
            "demo",
            ready=False,
            phase="Failed",
            deleted=True,
            refs=[_ref("Deployment", "web", "dep-uid")],
        ),
        _pod(
            "new",
            "new",
            "demo",
            ready=True,
            refs=[_ref("Deployment", "web", "dep-uid")],
        ),
    ]


# ── R01 — suppression never crosses a cluster boundary ──────────────────


def test_r01_replacement_in_another_cluster_cannot_clear_a_failure():
    """Unscoped index (no cluster id) + cluster-prefixed entity keys."""
    index = build_ownership_index(_rollout_docs(), [])  # no cfg -> no cluster id
    east, west = "east|demo/Pod/old#uid=old", "west|demo/Pod/new#uid=new"
    buckets = {
        "requires_attention": {east: _failed()},
        "normal": {west: _started()},
        "investigate": {},
    }
    count = _apply_sibling_suppression(
        buckets, CFG7, {east: "demo", west: "demo"}, index
    )
    assert count == 0
    assert east in buckets["requires_attention"]
    assert "superseded_by" not in buckets["requires_attention"][east]


def test_c01_same_cluster_replacement_still_supersedes():
    """Control: both pods in one cluster -> the failure is cleared."""
    index = build_ownership_index(_rollout_docs(), [])
    old, new = "east|demo/Pod/old#uid=old", "east|demo/Pod/new#uid=new"
    buckets = {
        "requires_attention": {old: _failed()},
        "normal": {new: _started()},
        "investigate": {},
    }
    count = _apply_sibling_suppression(buckets, CFG7, {old: "demo", new: "demo"}, index)
    assert count == 1
    assert buckets["normal"][old]["superseded_by"] == new


def test_r01_unprefixed_keys_are_unaffected():
    """Control: single-cluster runs carry no prefix and keep working."""
    index = build_ownership_index(_rollout_docs(), [])
    old, new = "demo/Pod/old#uid=old", "demo/Pod/new#uid=new"
    buckets = {
        "requires_attention": {old: _failed()},
        "normal": {new: _started()},
        "investigate": {},
    }
    count = _apply_sibling_suppression(buckets, CFG7, {old: "demo", new: "demo"}, index)
    assert count == 1


# ── R02 — step 8 honours the temporal recovery rule ─────────────────────


def _node_document(warning_last, recovery_first):
    return {
        "metadata": {"config": {"severity_rules": {}}},
        "requires_attention": {},
        "investigate": {
            "cluster/Node/n1#uid=1": {
                "severity": "investigate",
                "warning_reasons": ["NodeNotReadyTransition"],
                "chain": [
                    {
                        "reason": "NodeNotReadyTransition",
                        "event_type": "Warning",
                        "first_seen": "2026-01-01T09:00:00",
                        "last_seen": warning_last,
                        "total_count": 5,
                    },
                    {
                        "reason": "NodeReadyTransition",
                        "event_type": "Normal",
                        "first_seen": recovery_first,
                        "last_seen": recovery_first,
                        "total_count": 1,
                    },
                ],
            }
        },
        "normal": {},
    }


def _run_step8(document, tmp_path):
    cfg = load_default_coe_config()
    cfg["pipeline"] = {"output_dir": str(tmp_path)}
    cfg["_report_context"] = {
        "json_source_path": str(tmp_path / "chronology_chains.json")
    }
    return summarise.run(document, cfg)


def test_r02_recovery_inside_the_warning_interval_stays_for_review(tmp_path):
    """NodeReady at 10:00 does not clear a warning lasting until 11:00."""
    out, _summary = _run_step8(
        _node_document("2026-01-01T11:00:00", "2026-01-01T10:00:00"), tmp_path
    )
    assert len(out["warnings_to_review"]) == 1
    assert out["warnings_to_review"][0]["name"] == "n1"
    assert out["node_operations"] == []


def test_r02_recovery_at_the_last_occurrence_stays_for_review(tmp_path):
    """Boundary: equal timestamps are not strictly later."""
    out, _summary = _run_step8(
        _node_document("2026-01-01T11:00:00", "2026-01-01T11:00:00"), tmp_path
    )
    assert len(out["warnings_to_review"]) == 1
    assert out["node_operations"] == []


def test_c02_recovery_after_the_warning_resolves_the_episode(tmp_path):
    """Control: a recovery after the last occurrence is an operation."""
    out, _summary = _run_step8(
        _node_document("2026-01-01T11:00:00", "2026-01-01T11:30:00"), tmp_path
    )
    assert out["warnings_to_review"] == []
    assert len(out["node_operations"]) == 1
    assert out["node_operations"][0]["warning_reasons"] == []


# ── R03 — a reused name does not destroy later creation evidence ────────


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


def _create_event(ts):
    return {
        "reason": "SuccessfulCreate",
        "message": "Created pod: p1",
        "involvedObject": {
            "kind": "Job",
            "name": "batch",
            "namespace": "demo",
            "uid": "job-uid",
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


def test_r03_earlier_pod_does_not_discard_later_creation_evidence():
    """p1@10:00 (unrelated) must not invalidate p1@15:00's own Job."""
    isolated = build_ownership_index(
        JOB_DOCS,
        [
            _create_event("2026-01-01T15:00:00Z"),
            _pod_event("second", "2026-01-01T15:00:01Z"),
        ],
    )
    with_earlier = build_ownership_index(
        JOB_DOCS,
        [
            _pod_event("first", "2026-01-01T10:00:00Z"),
            _create_event("2026-01-01T15:00:00Z"),
            _pod_event("second", "2026-01-01T15:00:01Z"),
        ],
    )
    alone = resolve_pod(isolated, "demo", "p1", "second")
    together = resolve_pod(with_earlier, "demo", "p1", "second")
    assert alone["ownership_confidence"] == "event_fallback"
    # Adding the earlier, unrelated pod must not change the answer.
    assert together is not None
    assert together["ownership_confidence"] == "event_fallback"
    assert together["owner"]["name"] == "batch"


def test_r03_uncovered_lifecycle_stays_unowned():
    """The earlier pod has no creation evidence and stays unowned."""
    index = build_ownership_index(
        JOB_DOCS,
        [
            _pod_event("first", "2026-01-01T10:00:00Z"),
            _create_event("2026-01-01T15:00:00Z"),
            _pod_event("second", "2026-01-01T15:00:01Z"),
        ],
    )
    assert resolve_pod(index, "demo", "p1", "first") is None


def test_r03_two_lifecycles_in_one_window_stay_unowned():
    """Control: genuine ambiguity still resolves to nothing."""
    index = build_ownership_index(
        JOB_DOCS,
        [
            _create_event("2026-01-01T10:00:00Z"),
            _pod_event("a", "2026-01-01T10:00:01Z"),
            _pod_event("b", "2026-01-01T10:00:02Z"),
        ],
    )
    for uid in ("a", "b"):
        assert (resolve_pod(index, "demo", "p1", uid) or {}).get("owner") is None


# ── R04 — missing owner UIDs give stable, per-entity cards ──────────────


UIDLESS_OWNER_DOCS = [
    _pod("old", "old", "demo", ready=False, refs=[_ref("Job", "batch", "")]),
    _pod("new", "new", "demo", ready=False, refs=[_ref("Job", "batch", "")]),
]
K_OLD, K_NEW = "demo/Pod/old#uid=old", "demo/Pod/new#uid=new"


def test_r04_missing_owner_uid_gives_two_stable_cards_either_order():
    index = build_ownership_index(UIDLESS_OWNER_DOCS, [])
    results = []
    for order in ([K_OLD, K_NEW], [K_NEW, K_OLD]):
        buckets = {
            "requires_attention": {k: _failed() for k in order},
            "investigate": {},
            "normal": {},
        }
        cards = _workload_group_cards(buckets, index, {K_OLD: "demo", K_NEW: "demo"})
        results.append(sorted(c["group_key"] for c in cards))
        assert len(cards) == 2
        assert all(len(c["entity_keys"]) == 1 for c in cards)
    # The identities do not depend on input order.
    assert results[0] == results[1] == sorted([K_OLD, K_NEW])


# ── R05 — a Job entity key never equals a workload group key ────────────


def test_r05_job_entity_key_cannot_collide_with_its_pods_group_key():
    index = build_ownership_index(
        [
            _doc(
                "Job",
                "batch",
                "j",
                "demo",
                spec={"completions": 1},
                status={"succeeded": 1},
            ),
            _pod("old", "old", "demo", ready=False, refs=[_ref("Job", "batch", "j")]),
        ],
        [],
    )
    job_ek = "demo/Job/batch#uid=j"
    pod_ek = "demo/Pod/old#uid=old"
    owner = (resolve_pod(index, "demo", "old", "old") or {}).get("owner")
    identity = group_identity("", owner, pod_ek, "demo")
    assert identity != job_ek
    assert identity == "workload:demo/Job/batch#uid=j"
    cards = _workload_group_cards(
        {"requires_attention": {pod_ek: _failed()}, "investigate": {}, "normal": {}},
        index,
        {pod_ek: "demo"},
    )
    assert cards[0]["group_key"] == identity
    assert cards[0]["label"] == "demo/Job/batch"


def test_r05_sibling_pods_of_one_owner_still_share_a_card():
    """Control: the namespacing does not break genuine grouping."""
    index = build_ownership_index(
        [
            _doc(
                "Job",
                "batch",
                "j",
                "demo",
                spec={"completions": 2},
                status={"succeeded": 2},
            ),
            _pod("p1", "p1", "demo", ready=False, refs=[_ref("Job", "batch", "j")]),
            _pod("p2", "p2", "demo", ready=False, refs=[_ref("Job", "batch", "j")]),
        ],
        [],
    )
    k1, k2 = "demo/Pod/p1#uid=p1", "demo/Pod/p2#uid=p2"
    cards = _workload_group_cards(
        {
            "requires_attention": {k1: _failed(), k2: _failed()},
            "investigate": {},
            "normal": {},
        },
        index,
        {k1: "demo", k2: "demo"},
    )
    assert len(cards) == 1
    assert sorted(cards[0]["entity_keys"]) == [k1, k2]


# ── Mixed cluster prefixes are rejected up front ────────────────────────


def test_mixed_cluster_prefixes_raise():
    from intelliaide.coe.pipeline import _assert_single_cluster

    features = [
        {"entity_key": "east|demo/Pod/a#uid=1"},
        {"entity_key": "west|demo/Pod/b#uid=2"},
    ]
    try:
        _assert_single_cluster(features)
    except ValueError as exc:
        assert "mix cluster prefixes" in str(exc)
    else:
        raise AssertionError("expected ValueError for mixed clusters")


def test_single_cluster_and_unprefixed_runs_are_accepted():
    from intelliaide.coe.pipeline import _assert_single_cluster

    _assert_single_cluster(
        [
            {"entity_key": "east|demo/Pod/a#uid=1"},
            {"entity_key": "east|demo/Pod/b#uid=2"},
        ]
    )
    _assert_single_cluster(
        [{"entity_key": "demo/Pod/a#uid=1"}, {"entity_key": "demo/Pod/b#uid=2"}]
    )
