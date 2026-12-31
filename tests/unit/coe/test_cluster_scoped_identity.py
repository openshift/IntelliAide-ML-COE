"""Tests for cluster-scoped entity identity in step 2.

Covers the two defects that split a single cluster-scoped object across
several entity keys: the reporting namespace leaking into the key, and an
``involvedObject.uid`` that is empty or holds the object name.
"""

import unittest

from intelliaide.coe.step2_features.feature_engineering import run as step2_run


def _event(kind, name, uid, namespace, reason="Something", event_uid=""):
    """Minimal step 1 output shape."""
    return {
        "reason": reason,
        "type": "Normal",
        "message": f"{reason} on {name}",
        "namespace": namespace,
        "involvedObject": {
            "kind": kind,
            "name": name,
            "uid": uid,
            "namespace": namespace,
        },
        "firstTimestamp": "2025-01-01T10:00:00Z",
        "lastTimestamp": "2025-01-01T10:00:00Z",
        "count": 1,
        "event_uid": event_uid,
        "_collection_id": "archive-1",
    }


class TestClusterScopedIdentity(unittest.TestCase):
    """One cluster-scoped object must resolve to exactly one entity."""

    def test_same_node_across_namespaces_collapses(self):
        events = [
            _event("Node", "node-a", "uid-a", "default"),
            _event("Node", "node-a", "uid-a", "openshift-operator"),
            _event("Node", "node-a", "uid-a", "openshift-other"),
        ]
        keys = {e["entity_key"] for e in step2_run(events, {})}
        self.assertEqual(len(keys), 1)

    def test_uid_equal_to_name_is_repaired(self):
        """Some controllers put the object name in the uid field."""
        uid_index = {("Node", "node-a"): "real-uid-1234"}
        events = [
            _event("Node", "node-a", "real-uid-1234", "default"),
            _event("Node", "node-a", "node-a", "default"),
        ]
        cfg = {"_cluster_state_uid_index": uid_index}
        keys = {e["entity_key"] for e in step2_run(events, cfg)}
        self.assertEqual(len(keys), 1)
        self.assertIn("real-uid-1234", keys.pop())

    def test_empty_uid_is_backfilled(self):
        uid_index = {("ClusterVersion", "version"): "real-uid-9876"}
        events = [
            _event("ClusterVersion", "version", "", "default"),
            _event("ClusterVersion", "version", "real-uid-9876", "default"),
        ]
        cfg = {"_cluster_state_uid_index": uid_index}
        keys = {e["entity_key"] for e in step2_run(events, cfg)}
        self.assertEqual(len(keys), 1)

    def test_empty_uid_without_index_still_collapses(self):
        """Without an index the name-based key must not fragment per event."""
        events = [
            _event("ClusterVersion", "version", "", "default", "A", "ev-1"),
            _event("ClusterVersion", "version", "", "default", "B", "ev-2"),
            _event("ClusterVersion", "version", "", "default", "C", "ev-3"),
        ]
        keys = {e["entity_key"] for e in step2_run(events, {})}
        self.assertEqual(len(keys), 1)

    def test_namespace_replaced_with_cluster_scope(self):
        enriched = step2_run([_event("Node", "node-a", "uid-a", "default")], {})
        self.assertTrue(enriched[0]["entity_key"].startswith("cluster/Node/"))

    def test_all_four_kinds_are_cluster_scoped(self):
        for kind in (
            "Node",
            "ClusterVersion",
            "ClusterOperator",
            "MachineConfigPool",
        ):
            with self.subTest(kind=kind):
                enriched = step2_run(
                    [_event(kind, "obj", "uid-1", "some-namespace")], {}
                )
                self.assertTrue(
                    enriched[0]["entity_key"].startswith(f"cluster/{kind}/")
                )

    def test_configurable_kind_list(self):
        cfg = {"step2_features": {"cluster_scoped_kinds": ["Node"]}}
        enriched = step2_run(
            [_event("ClusterOperator", "op-a", "uid-1", "default")], cfg
        )
        # Not listed, so it keeps the namespaced treatment.
        self.assertTrue(
            enriched[0]["entity_key"].startswith("default/ClusterOperator/")
        )


class TestNamespacedKindsUnaffected(unittest.TestCase):
    """Regression guard: namespaced kinds must behave exactly as before."""

    def test_pod_keeps_its_namespace(self):
        enriched = step2_run([_event("Pod", "pod-a", "uid-p", "my-namespace")], {})
        self.assertTrue(enriched[0]["entity_key"].startswith("my-namespace/Pod/pod-a"))
        self.assertNotIn("cluster/", enriched[0]["entity_key"])

    def test_pods_in_different_namespaces_stay_separate(self):
        events = [
            _event("Pod", "pod-a", "uid-1", "ns-one"),
            _event("Pod", "pod-a", "uid-2", "ns-two"),
        ]
        keys = {e["entity_key"] for e in step2_run(events, {})}
        self.assertEqual(len(keys), 2)

    def test_pod_novuid_disambiguation_still_applies(self):
        """Distinct pods sharing a name must not be merged."""
        events = [
            _event("Pod", "pod-a", "", "ns-one", "A", "ev-1"),
            _event("Pod", "pod-a", "", "ns-one", "B", "ev-2"),
        ]
        keys = {e["entity_key"] for e in step2_run(events, {})}
        self.assertEqual(len(keys), 2)

    def test_pvc_unaffected(self):
        enriched = step2_run(
            [_event("PersistentVolumeClaim", "pvc-a", "uid-c", "ns-one")], {}
        )
        self.assertTrue(enriched[0]["entity_key"].startswith("ns-one/"))
