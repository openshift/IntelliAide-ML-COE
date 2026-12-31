"""MR regression tests for the req-attention-grouping review (F01-F07).

Mapping from the review's proposed repository tests:

    G01/G02  F01  the owner namespace is inherited from the snapshot, so
                  a verified replacement pod can supersede a failure.
    G03      F02  a snapshot entry with a conflicting UID never lends its
                  owner, readiness or termination evidence.
    G04      F03  unowned pods that share a name stay separate cards.
    G05      F04  Job availability requires completion evidence.
    G06      F05  teardown noise is reported as "suppressed", never as a
                  fabricated recovery timestamp.
    G07      F06  reversing creation events cannot change ownership.
    G08      F07  workload group membership follows the tier visibility
                  flags of the exported document.
    G09      --   two Jobs of one CronJob keep distinct execution
                  identities while the parent link is retained.
    G10      --   cluster-prefixed entity keys never share a card.
"""

from intelliaide.coe.pipeline import load_default_coe_config
from intelliaide.coe.step3_entity.ownership import (
    OWNERSHIP_EVENT_FALLBACK,
    OWNERSHIP_UNKNOWN,
    build_ownership_index,
    lookup_workload,
    resolve_pod,
    workload_fully_available,
)
from intelliaide.coe.step7_combine.combine_outputs import (
    _apply_sibling_suppression,
    _workload_group_cards,
    categorise_chains,
)


def _doc(kind, name, uid, ns, spec=None, status=None, owner_refs=None):
    metadata = {"name": name, "namespace": ns, "uid": uid}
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
        "_source_file": f"/mg/{kind}-{name}.yaml",
        "_ingest_file": f"/mg/{kind}-{name}.yaml",
        "_collection_id": "mg-1",
    }


def _ref(kind, name, uid, controller=True):
    return {
        "apiVersion": "v1",
        "kind": kind,
        "name": name,
        "uid": uid,
        "controller": controller,
    }


def _pod_doc(name, uid, ns, *, ready, phase="Running", owner_refs=None, deleted=False):
    metadata = {"name": name, "namespace": ns, "uid": uid}
    if deleted:
        metadata["deletionTimestamp"] = "2026-01-01T10:00:00Z"
    if owner_refs is not None:
        metadata["ownerReferences"] = owner_refs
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
        "_source_file": f"/mg/pod-{name}.yaml",
        "_ingest_file": f"/mg/pod-{name}.yaml",
        "_collection_id": "mg-1",
    }


def _failed_entity(reason="FailedScheduling", ts="2026-01-01T10:00:00"):
    return {
        "severity": "requires_attention",
        "warning_reasons": [reason],
        "chain": [{"reason": reason, "first_seen": ts, "last_seen": ts}],
    }


def _started_entity(ts="2026-01-01T10:05:00"):
    return {
        "severity": "normal",
        "chain": [{"reason": "Started", "first_seen": ts, "last_seen": ts}],
    }


def _stamped(reason, event_type, first, last=None):
    return {
        "reason": reason,
        "event_type": event_type,
        "cluster_key": f"ent|{reason}|{event_type}|tmpl",
        "first_seen": first,
        "last_seen": last or first,
    }


def _web_rollout_docs(available=1, replicas=1):
    """Deployment web -> RS web-rs -> pods old/new, ownerRefs without ns."""
    return [
        _doc(
            "Deployment",
            "web",
            "dep-uid",
            "demo",
            spec={"replicas": replicas},
            status={
                "replicas": available,
                "availableReplicas": available,
                "readyReplicas": available,
            },
        ),
        _doc(
            "ReplicaSet",
            "web-rs",
            "rs-uid",
            "demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid")],
        ),
        _pod_doc(
            "old",
            "old",
            "demo",
            ready=False,
            phase="Failed",
            deleted=True,
            owner_refs=[_ref("ReplicaSet", "web-rs", "rs-uid")],
        ),
        _pod_doc(
            "new",
            "new",
            "demo",
            ready=True,
            owner_refs=[_ref("ReplicaSet", "web-rs", "rs-uid")],
        ),
    ]


# ── G01 / G02 — owner namespace inheritance (F01) ─────────────────────────


def test_g01_owner_namespace_inherited_from_snapshot():
    """The resolved Deployment inherits demo; the workload lookup hits."""
    index = build_ownership_index(_web_rollout_docs(), [])
    entry = resolve_pod(index, "demo", "old", "old")
    owner = entry["owner"]
    # ownerReferences carry no namespace; it must be inherited from the
    # snapshot resource (was "" before the fix, so the lookup missed).
    assert owner["namespace"] == "demo"
    workload = lookup_workload(index, owner["kind"], owner["namespace"], owner["name"])
    assert workload is not None
    assert workload_fully_available(workload) is True


def test_g02_verified_replacement_supersedes_failure():
    """Terminated failed pod + Ready sibling + full availability -> normal."""
    index = build_ownership_index(_web_rollout_docs(available=1, replicas=1), [])
    old_ek, new_ek = "demo/Pod/old#uid=old", "demo/Pod/new#uid=new"
    buckets = {
        "requires_attention": {old_ek: _failed_entity()},
        "normal": {new_ek: _started_entity()},
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    ns = {old_ek: "demo", new_ek: "demo"}
    count = _apply_sibling_suppression(buckets, cfg7, ns, index)
    assert count == 1
    assert old_ek not in buckets["requires_attention"]
    moved = buckets["normal"][old_ek]
    assert moved["current_resolution"] == "superseded"
    assert moved["resolution_evidence"]["checks"]["workload_available"] is True


def test_g02_unavailable_workload_retains_failure():
    """Zero available replicas: the same pod stays in requires_attention."""
    index = build_ownership_index(_web_rollout_docs(available=0, replicas=1), [])
    old_ek, new_ek = "demo/Pod/old#uid=old", "demo/Pod/new#uid=new"
    buckets = {
        "requires_attention": {old_ek: _failed_entity()},
        "normal": {new_ek: _started_entity()},
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    ns = {old_ek: "demo", new_ek: "demo"}
    count = _apply_sibling_suppression(buckets, cfg7, ns, index)
    assert count == 0
    assert old_ek in buckets["requires_attention"]


# ── G03 — conflicting UID is not ownership (F02) ──────────────────────────


def test_g03_conflicting_uid_does_not_borrow_ownership():
    """A reused pod name must not inherit the snapshot pod's owner."""
    index = build_ownership_index(_web_rollout_docs(), [])

    # Matching UID resolves the owner...
    entry = resolve_pod(index, "demo", "old", "old")
    assert entry["owner"]["kind"] == "Deployment"
    # ...a different UID is a different pod object and stays unowned.
    assert resolve_pod(index, "demo", "old", "old2") is None

    # The historical chain keeps its own unknown card and never borrows
    # the snapshot pod's termination or readiness evidence.
    old2_ek, new_ek = "demo/Pod/old#uid=old2", "demo/Pod/new#uid=new"
    ns_map = {old2_ek: "demo", new_ek: "demo"}
    buckets = {
        "requires_attention": {old2_ek: _failed_entity()},
        "normal": {new_ek: _started_entity()},
        "investigate": {},
    }
    cards = _workload_group_cards(buckets, index, ns_map)
    card = next(c for c in cards if old2_ek in c["entity_keys"])
    assert card["ownership_confidence"] == "unknown"
    assert card["owner"] is None

    # And no supersession fires on the borrowed entry.
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["FailedScheduling"],
    }
    count = _apply_sibling_suppression(buckets, cfg7, ns_map, index)
    assert count == 0
    assert old2_ek in buckets["requires_attention"]


# ── G04 — unowned lifecycles stay separate cards (F03) ────────────────────


def test_g04_unowned_same_name_pods_stay_separate():
    """Two failure chains for the same ns/name but different UIDs."""
    buckets = {
        "requires_attention": {
            "demo/Pod/old#uid=old": _failed_entity(),
            "demo/Pod/old#uid=old2": _failed_entity("BackOff"),
        },
        "investigate": {},
        "normal": {},
    }
    cards = _workload_group_cards(buckets, None, {})
    assert len(cards) == 2
    assert all(len(c["entity_keys"]) == 1 for c in cards)
    assert all(c["ownership_confidence"] == "unknown" for c in cards)
    assert len({c["group_key"] for c in cards}) == 2
    # Display labels keep the short form for rendering.
    assert {c["label"] for c in cards} == {"demo/Pod/old"}


def test_g04_same_verified_owner_still_shares_one_card():
    index = build_ownership_index(_web_rollout_docs(), [])
    buckets = {
        "requires_attention": {
            "demo/Pod/old#uid=old": _failed_entity(),
            "demo/Pod/new#uid=new": _failed_entity("BackOff"),
        },
        "investigate": {},
        "normal": {},
    }
    cards = _workload_group_cards(
        buckets,
        index,
        {"demo/Pod/old#uid=old": "demo", "demo/Pod/new#uid=new": "demo"},
    )
    multi = [c for c in cards if len(c["entity_keys"]) > 1]
    assert len(multi) == 1
    assert multi[0]["group_key"] == "workload:demo/Deployment/web#uid=dep-uid"
    assert multi[0]["label"] == "demo/Deployment/web"


# ── G05 — Job completion evidence (F04) ───────────────────────────────────


def test_g05_job_availability_requires_completion_evidence():
    docs = [
        _doc(
            "Job",
            "batch",
            "job-uid",
            "demo",
            spec={"completions": 3},
            status={"succeeded": 1, "active": 2},
        )
    ]
    index = build_ownership_index(docs, [])
    job = lookup_workload(index, "Job", "demo", "batch")
    assert job["completions"] == 3
    # One success out of three completions: incomplete.
    assert workload_fully_available(job) is False

    assert (
        workload_fully_available(
            {
                "kind": "Job",
                "succeeded": 3,
                "completions": 3,
                "conditions": [{"type": "Complete", "status": "True"}],
            }
        )
        is True
    )
    assert (
        workload_fully_available(
            {
                "kind": "Job",
                "succeeded": 0,
                "conditions": [{"type": "Failed", "status": "True"}],
            }
        )
        is False
    )
    # Work-queue job without spec.completions: unverified, never available.
    assert workload_fully_available({"kind": "Job", "succeeded": 1}) is None


# ── G06 — suppression is not recovery (F05) ───────────────────────────────


def test_g06_teardown_noise_is_suppressed_not_recovered():
    """Killing -> Unhealthy carries no claim or timestamp of recovery."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    chains = {
        "demo/Pod/web-abcde#uid=1": {
            "chain": [
                _stamped("Killing", "Normal", "2026-01-01T10:00:00"),
                _stamped("Unhealthy", "Warning", "2026-01-01T10:00:05"),
            ]
        }
    }
    result = categorise_chains(chains, cfg)
    entity = result["normal"]["demo/Pod/web-abcde#uid=1"]
    assert entity["current_resolution"] == "suppressed"
    assert "resolved_at" not in entity
    assert entity["resolution_evidence"] == {"filtered_warnings": ["Unhealthy"]}
    assert entity["historical_severity"] == "investigate"


def test_g06_mixed_chain_separates_filtered_and_recovered():
    """One chain holding both kinds keeps their evidence separate."""
    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    chains = {
        "demo/Pod/web-abcde#uid=1": {
            "chain": [
                _stamped("BackOff", "Warning", "2026-01-01T09:00:00"),
                _stamped("Started", "Normal", "2026-01-01T09:30:00"),
                _stamped("Killing", "Normal", "2026-01-01T10:00:00"),
                _stamped("Unhealthy", "Warning", "2026-01-01T10:00:05"),
            ]
        }
    }
    result = categorise_chains(chains, cfg)
    entity = result["normal"]["demo/Pod/web-abcde#uid=1"]
    assert entity["current_resolution"] == "recovered"
    # resolved_at is the verified recovery step, not the chain end.
    assert entity["resolved_at"] == "2026-01-01T09:30:00"
    evidence = entity["resolution_evidence"]
    assert evidence["recovered_warnings"] == ["BackOff"]
    assert evidence["filtered_warnings"] == ["Unhealthy"]
    assert evidence["ending_reason"] == "Started"


# ── G07 — event order must not change ownership (F06) ─────────────────────


def _create_event(owner_uid, ts):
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


_POD_EVENT = {
    "reason": "Started",
    "message": "x",
    "involvedObject": {"kind": "Pod", "name": "p1", "namespace": "demo", "uid": ""},
    "firstTimestamp": "2026-01-01T10:00:01Z",
    "lastTimestamp": "2026-01-01T10:00:01Z",
    "_collection_id": "mg-1",
    "namespace": "demo",
}


def test_g07_creation_event_order_does_not_change_ownership():
    docs = [
        _doc(
            "Job",
            "batch",
            "job-uid",
            "demo",
            spec={"completions": 1},
            status={"succeeded": 1},
        )
    ]
    stale = _create_event("stale-uid", "2026-01-01T09:00:00Z")  # >1h out of window
    fresh = _create_event("job-uid", "2026-01-01T10:00:00Z")
    results = set()
    for events in (
        [stale, fresh, dict(_POD_EVENT)],
        [fresh, stale, dict(_POD_EVENT)],
    ):
        index = build_ownership_index(docs, events)
        results.add(resolve_pod(index, "demo", "p1")["ownership_confidence"])
    assert results == {OWNERSHIP_EVENT_FALLBACK}


def test_g07_conflicting_valid_candidates_stay_unknown():
    docs = [
        _doc(
            "Job",
            "batch",
            "job-uid",
            "demo",
            spec={"completions": 1},
            status={"succeeded": 1},
        )
    ]
    a = _create_event("job-uid", "2026-01-01T10:00:00Z")
    b = _create_event("other-uid", "2026-01-01T10:00:30Z")  # also in window
    index = build_ownership_index(docs, [a, b, dict(_POD_EVENT)])
    entry = resolve_pod(index, "demo", "p1")
    assert entry["ownership_confidence"] == OWNERSHIP_UNKNOWN
    assert entry["owner"] is None


# ── G08 — group membership follows tier visibility (F07) ──────────────────


def test_g08_group_membership_follows_tier_visibility():
    """All four include_investigate x include_normal combinations."""
    chains = {
        "demo/Pod/ra#uid=1": _failed_entity(),
        "demo/Pod/inv#uid=2": {
            "chain": [_stamped("Unhealthy", "Warning", "2026-01-01T09:00:00")]
        },
        "demo/Pod/norm#uid=3": _started_entity(),
    }
    for include_inv, include_norm in (
        (True, True),
        (True, False),
        (False, True),
        (False, False),
    ):
        cfg = load_default_coe_config()
        cfg["step7_combine"]["include_investigate"] = include_inv
        cfg["step7_combine"]["include_normal"] = include_norm
        result = categorise_chains(chains, cfg)
        expected = {"demo/Pod/ra#uid=1"}
        if include_inv:
            expected.add("demo/Pod/inv#uid=2")
        if include_norm:
            expected.add("demo/Pod/norm#uid=3")
        exported = set()
        for tier in ("requires_attention", "investigate", "normal"):
            exported |= set(result.get(tier) or {})
        assert exported == expected
        grouped = {
            ek for card in result["workload_groups"] for ek in card["entity_keys"]
        }
        assert grouped == expected
        # Toggling display flags never changes the classification itself.
        assert set(result["requires_attention"]) == {"demo/Pod/ra#uid=1"}


# ── G09 — CronJob executions stay distinct ────────────────────────────────


def test_g09_two_jobs_of_one_cronjob_stay_distinct():
    docs = [
        _doc("CronJob", "nightly", "cron-uid", "demo"),
        _doc(
            "Job",
            "batch-1",
            "job-uid-1",
            "demo",
            owner_refs=[_ref("CronJob", "nightly", "cron-uid")],
            spec={"completions": 1},
            status={"succeeded": 1, "completionTime": "2026-01-01T10:00:00Z"},
        ),
        _doc(
            "Job",
            "batch-2",
            "job-uid-2",
            "demo",
            owner_refs=[_ref("CronJob", "nightly", "cron-uid")],
            spec={"completions": 1},
            status={"succeeded": 1, "completionTime": "2026-01-01T11:00:00Z"},
        ),
        _pod_doc(
            "p1",
            "p1",
            "demo",
            ready=True,
            owner_refs=[_ref("Job", "batch-1", "job-uid-1")],
        ),
        _pod_doc(
            "p2",
            "p2",
            "demo",
            ready=True,
            owner_refs=[_ref("Job", "batch-2", "job-uid-2")],
        ),
    ]
    index = build_ownership_index(docs, [])
    # Parent CronJob linkage is retained on each Job...
    j1 = lookup_workload(index, "Job", "demo", "batch-1")
    j2 = lookup_workload(index, "Job", "demo", "batch-2")
    assert j1["owner"] == {
        "kind": "CronJob",
        "name": "nightly",
        "uid": "cron-uid",
        "namespace": "demo",
    }
    assert j2["owner"]["uid"] == "cron-uid"
    # ...but each execution is its own owner identity.
    e1 = resolve_pod(index, "demo", "p1", "p1")
    e2 = resolve_pod(index, "demo", "p2", "p2")
    assert e1["owner"]["uid"] == "job-uid-1"
    assert e2["owner"]["uid"] == "job-uid-2"
    # Two failing executions of one CronJob must not share one card.
    buckets = {
        "requires_attention": {
            "demo/Pod/p1#uid=p1": _failed_entity(),
            "demo/Pod/p2#uid=p2": _failed_entity(),
        },
        "investigate": {},
        "normal": {},
    }
    ns_map = {"demo/Pod/p1#uid=p1": "demo", "demo/Pod/p2#uid=p2": "demo"}
    cards = _workload_group_cards(buckets, index, ns_map)
    assert len(cards) == 2
    assert all(len(c["entity_keys"]) == 1 for c in cards)


# ── G10 — cluster boundaries preserved ────────────────────────────────────


def test_g10_cluster_prefixed_keys_stay_separate():
    """Identical ns/name in different clusters never share a card."""
    buckets = {
        "requires_attention": {
            "cluster-a|demo/Pod/old#uid=x": _failed_entity(),
            "cluster-b|demo/Pod/old#uid=y": _failed_entity(),
        },
        "investigate": {},
        "normal": {},
    }
    cards = _workload_group_cards(buckets, None, {})
    assert len(cards) == 2
    assert {c["group_key"] for c in cards} == {
        "cluster-a|demo/Pod/old#uid=x",
        "cluster-b|demo/Pod/old#uid=y",
    }
    assert all(c["ownership_confidence"] == "unknown" for c in cards)
