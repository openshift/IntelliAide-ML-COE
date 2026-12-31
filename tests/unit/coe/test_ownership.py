"""Verified ownership: direct ownerReferences, event fallback, unknown."""

from intelliaide.coe.step3_entity.ownership import (
    OWNERSHIP_DIRECT,
    OWNERSHIP_EVENT_FALLBACK,
    OWNERSHIP_UNKNOWN,
    build_ownership_index,
    lookup_workload,
    owner_group_key,
    pod_terminated,
    resolve_pod,
    workload_fully_available,
)


def _doc(kind, name, uid, ns=None, spec=None, status=None, owner_refs=None):
    metadata = {"name": name, "uid": uid}
    if ns:
        metadata["namespace"] = ns
    if owner_refs is not None:
        metadata["ownerReferences"] = owner_refs
    doc = {
        "kind": kind,
        "metadata": metadata,
        "spec": spec or {},
        "status": status or {},
    }
    return {
        "resource_kind": kind,
        "doc": doc,
        "_source_file": f"/mg/{kind}.yaml",
        "_ingest_file": f"/mg/{kind}.yaml",
        "_collection_id": "mg-1",
        **({"_namespace": ns} if ns else {}),
    }


def _ref(kind, name, uid, controller=True):
    return {
        "apiVersion": "apps/v1",
        "kind": kind,
        "name": name,
        "uid": uid,
        "controller": controller,
    }


def _pod_status(ready="True", phase="Running"):
    return {
        "phase": phase,
        "conditions": [{"type": "Ready", "status": ready}],
    }


def test_direct_ownership_resolves_replicaset_to_deployment():
    docs = [
        _doc(
            "Pod",
            "web-abcde",
            "pod-uid-1",
            ns="demo",
            status=_pod_status(),
            owner_refs=[_ref("ReplicaSet", "web-7666b9ddd7", "rs-uid-1")],
        ),
        _doc(
            "ReplicaSet",
            "web-7666b9ddd7",
            "rs-uid-1",
            ns="demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid-1")],
        ),
        _doc(
            "Deployment",
            "web",
            "dep-uid-1",
            ns="demo",
            spec={"replicas": 3},
            status={"replicas": 3, "availableReplicas": 3, "readyReplicas": 3},
        ),
    ]
    index = build_ownership_index(docs, [])
    entry = resolve_pod(index, "demo", "web-abcde")
    assert entry["ownership_confidence"] == OWNERSHIP_DIRECT
    assert entry["owner"]["kind"] == "Deployment"
    assert entry["owner"]["name"] == "web"
    assert entry["owner"]["uid"] == "dep-uid-1"
    assert entry["ready"] is True
    report = index["report"]
    assert report["ownership_direct"] == 1
    assert report["ownership_unknown"] == 0


def test_direct_ownership_rejects_uid_mismatch():
    """A name match with a disagreeing UID is not ownership."""
    docs = [
        _doc(
            "Pod",
            "web-abcde",
            "pod-uid-1",
            ns="demo",
            status=_pod_status(),
            owner_refs=[_ref("ReplicaSet", "web-7666b9ddd7", "OTHER-rs-uid")],
        ),
        _doc("ReplicaSet", "web-7666b9ddd7", "rs-uid-1", ns="demo"),
    ]
    index = build_ownership_index(docs, [])
    entry = resolve_pod(index, "demo", "web-abcde")
    assert entry["ownership_confidence"] == OWNERSHIP_UNKNOWN
    assert entry["owner"] is None


def test_daemonset_and_statefulset_owners_resolve_directly():
    docs = [
        _doc(
            "Pod",
            "agent-xyz",
            "pod-uid-2",
            ns="kube-system",
            status=_pod_status(),
            owner_refs=[_ref("DaemonSet", "agent", "ds-uid-1")],
        ),
        _doc(
            "Pod",
            "db-0",
            "pod-uid-3",
            ns="demo-storage",
            status=_pod_status(ready="False"),
            owner_refs=[_ref("StatefulSet", "db", "sts-uid-1")],
        ),
        _doc(
            "DaemonSet",
            "agent",
            "ds-uid-1",
            ns="kube-system",
            status={"desiredNumberScheduled": 3, "numberReady": 3},
        ),
        _doc(
            "StatefulSet",
            "db",
            "sts-uid-1",
            ns="demo-storage",
            spec={"replicas": 3},
            status={"readyReplicas": 2},
        ),
    ]
    index = build_ownership_index(docs, [])
    agent = resolve_pod(index, "kube-system", "agent-xyz")
    assert agent["owner"]["kind"] == "DaemonSet"
    assert agent["ownership_confidence"] == OWNERSHIP_DIRECT
    db = resolve_pod(index, "demo-storage", "db-0")
    assert db["owner"]["kind"] == "StatefulSet"
    assert db["ready"] is False

    ds = lookup_workload(index, "DaemonSet", "kube-system", "agent")
    assert workload_fully_available(ds) is True
    sts = lookup_workload(index, "StatefulSet", "demo-storage", "db")
    assert workload_fully_available(sts) is False


def test_workload_availability_requires_both_counts():
    """Missing spec or status counts mean unverifiable, never available."""
    assert workload_fully_available(None) is None
    assert workload_fully_available({"kind": "Deployment", "spec_replicas": 3}) is None
    assert (
        workload_fully_available(
            {"kind": "Deployment", "spec_replicas": 3, "available_replicas": 3}
        )
        is True
    )
    assert (
        workload_fully_available(
            {"kind": "Deployment", "spec_replicas": 3, "available_replicas": 2}
        )
        is False
    )
    # Job availability needs completion evidence (F04 / G05): a Failed
    # condition is terminal, a Complete condition proves success, and a
    # success count below spec.completions is an incomplete Job. A
    # work-queue Job without completions stays unverified (None).
    assert (
        workload_fully_available(
            {
                "kind": "Job",
                "succeeded": 0,
                "failed": 1,
                "conditions": [{"type": "Failed", "status": "True"}],
            }
        )
        is False
    )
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
        workload_fully_available({"kind": "Job", "succeeded": 1, "completions": 3})
        is False
    )
    assert workload_fully_available({"kind": "Job", "succeeded": 1}) is None


def test_event_fallback_resolves_missing_pod_yaml():
    """SuccessfulCreate + replicasets.yaml resolve the Deployment UID."""
    docs = [
        _doc(
            "ReplicaSet",
            "web-7666b9ddd7",
            "rs-uid-1",
            ns="demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid-1")],
        ),
    ]
    events = [
        {
            "reason": "SuccessfulCreate",
            "message": "Created pod: web-abcde",
            "involvedObject": {
                "kind": "ReplicaSet",
                "name": "web-7666b9ddd7",
                "namespace": "demo",
                "uid": "rs-uid-1",
            },
            "firstTimestamp": "2026-01-01T10:00:00Z",
            "lastTimestamp": "2026-01-01T10:00:00Z",
            "_collection_id": "mg-1",
        },
        # The pod's own events anchor the timestamp consistency check.
        {
            "reason": "FailedScheduling",
            "message": "0/7 nodes are available",
            "involvedObject": {
                "kind": "Pod",
                "name": "web-abcde",
                "namespace": "demo",
                "uid": "",
            },
            "firstTimestamp": "2026-01-01T10:00:30Z",
            "lastTimestamp": "2026-01-01T10:05:00Z",
            "_collection_id": "mg-1",
        },
    ]
    index = build_ownership_index(docs, events)
    entry = resolve_pod(index, "demo", "web-abcde")
    assert entry is not None
    assert entry["ownership_confidence"] == OWNERSHIP_EVENT_FALLBACK
    assert entry["owner"]["kind"] == "Deployment"
    assert entry["owner"]["uid"] == "dep-uid-1"
    assert entry["ready"] is None  # no snapshot -> readiness unverifiable


def test_event_fallback_rejects_inconsistent_timestamps():
    docs = [
        _doc(
            "ReplicaSet",
            "web-7666b9ddd7",
            "rs-uid-1",
            ns="demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid-1")],
        ),
    ]
    events = [
        {
            "reason": "SuccessfulCreate",
            "message": "Created pod: web-abcde",
            "involvedObject": {
                "kind": "ReplicaSet",
                "name": "web-7666b9ddd7",
                "namespace": "demo",
                "uid": "rs-uid-1",
            },
            "firstTimestamp": "2026-01-01T10:00:00Z",
            "lastTimestamp": "2026-01-01T10:00:00Z",
        },
        {
            # Two days later: not the pod this ReplicaSet created.
            "reason": "FailedScheduling",
            "message": "0/7 nodes are available",
            "involvedObject": {
                "kind": "Pod",
                "name": "web-abcde",
                "namespace": "demo",
                "uid": "",
            },
            "firstTimestamp": "2026-01-03T10:00:00Z",
            "lastTimestamp": "2026-01-03T10:05:00Z",
        },
    ]
    index = build_ownership_index(docs, events)
    entry = resolve_pod(index, "demo", "web-abcde")
    assert entry["ownership_confidence"] == OWNERSHIP_UNKNOWN


def test_event_fallback_rejects_ambiguous_ownership():
    """Two different controllers claiming the same pod name -> unknown."""
    events = [
        {
            "reason": "SuccessfulCreate",
            "message": "Created pod: collect-1-d6lkg",
            "involvedObject": {
                "kind": "Job",
                "name": "collect-29533800",
                "namespace": "demo",
                "uid": "job-1",
            },
            "firstTimestamp": "2026-01-01T10:00:00Z",
            "lastTimestamp": "2026-01-01T10:00:00Z",
        },
        {
            "reason": "SuccessfulCreate",
            "message": "Created pod: collect-1-d6lkg",
            "involvedObject": {
                "kind": "Job",
                "name": "collect-29533815",
                "namespace": "demo",
                "uid": "job-2",
            },
            "firstTimestamp": "2026-01-01T10:00:00Z",
            "lastTimestamp": "2026-01-01T10:00:00Z",
        },
        {
            "reason": "FailedScheduling",
            "message": "0/7 nodes are available",
            "involvedObject": {
                "kind": "Pod",
                "name": "collect-1-d6lkg",
                "namespace": "demo",
                "uid": "",
            },
            "firstTimestamp": "2026-01-01T10:00:30Z",
            "lastTimestamp": "2026-01-01T10:00:30Z",
        },
    ]
    index = build_ownership_index([], events)
    entry = resolve_pod(index, "demo", "collect-1-d6lkg")
    assert entry["ownership_confidence"] == OWNERSHIP_UNKNOWN
    assert entry["owner"] is None


def test_unknown_ownership_for_pod_without_any_evidence():
    docs = [
        _doc("Pod", "loose-1", "pod-uid-9", ns="demo", status=_pod_status()),
    ]
    index = build_ownership_index(docs, [])
    entry = resolve_pod(index, "demo", "loose-1")
    assert entry["ownership_confidence"] == OWNERSHIP_UNKNOWN
    assert entry["owner"] is None


def test_owner_group_key_uses_uid():
    a = {"namespace": "demo", "kind": "Deployment", "uid": "dep-1", "name": "web"}
    b = {"namespace": "demo", "kind": "Deployment", "uid": "dep-1", "name": "web"}
    c = {"namespace": "demo", "kind": "Deployment", "uid": "dep-2", "name": "web"}
    assert owner_group_key(a) == owner_group_key(b)
    assert owner_group_key(a) != owner_group_key(c)


def test_pod_terminated_evidence():
    live = {"deletion_timestamp": "", "phase": "Running"}
    deleting = {"deletion_timestamp": "2026-01-01T10:05:00Z", "phase": "Running"}
    done = {"deletion_timestamp": "", "phase": "Succeeded"}
    assert pod_terminated(live, False) is False
    assert pod_terminated(None, False) is False
    assert pod_terminated(None, True) is True  # chain Killing evidence
    assert pod_terminated(deleting, False) is True
    assert pod_terminated(done, False) is True


def test_cross_collection_events_do_not_resolve_ownership():
    """Events from another archive must not claim ownership."""
    docs = [
        _doc(
            "ReplicaSet",
            "web-7666b9ddd7",
            "rs-uid-1",
            ns="demo",
            owner_refs=[_ref("Deployment", "web", "dep-uid-1")],
        ),
    ]
    events = [
        {
            "reason": "SuccessfulCreate",
            "message": "Created pod: web-abcde",
            "involvedObject": {
                "kind": "ReplicaSet",
                "name": "web-7666b9ddd7",
                "namespace": "demo",
                "uid": "rs-uid-1",
            },
            "firstTimestamp": "2026-01-01T10:00:00Z",
            "lastTimestamp": "2026-01-01T10:00:00Z",
            "_collection_id": "other-archive",
        },
        {
            "reason": "FailedScheduling",
            "message": "0/7 nodes are available",
            "involvedObject": {
                "kind": "Pod",
                "name": "web-abcde",
                "namespace": "demo",
                "uid": "",
            },
            "firstTimestamp": "2026-01-01T10:00:30Z",
            "lastTimestamp": "2026-01-01T10:00:30Z",
            "_collection_id": "other-archive",
        },
    ]
    index = build_ownership_index(docs, events)
    entry = resolve_pod(index, "demo", "web-abcde")
    assert entry["ownership_confidence"] == OWNERSHIP_UNKNOWN
