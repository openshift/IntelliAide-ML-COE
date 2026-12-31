"""Tests for cluster-state fetch (step 0) and normalisation (step 1)."""

import tempfile
import unittest
from pathlib import Path

import yaml

from intelliaide.coe.step0_cluster_state import (
    discover_cluster_state,
    find_archive_root,
)
from intelliaide.coe.step1_parse import parse_cluster_state as pcs
from intelliaide.coe.step1_parse.parse_normalize import _is_event_object


def _reasons(events):
    return [e["reason"] for e in events]


def _by_reason(events, reason):
    return next(e for e in events if e["reason"] == reason)


def _doc(kind, name, uid, status=None, spec=None):
    """Build one raw fetched document as step 0 would emit it."""
    return {
        "resource_kind": kind,
        "doc": {
            "kind": kind,
            "metadata": {"name": name, "uid": uid},
            "spec": spec or {},
            "status": status or {},
        },
        "_source_file": f"/archive/{kind}.yaml",
        "_ingest_file": f"/archive/{kind}.yaml",
        "_collection_id": "archive-1",
    }


def _cond(ctype, status, transition, message="", reason=""):
    return {
        "type": ctype,
        "status": status,
        "lastTransitionTime": transition,
        "message": message,
        "reason": reason,
    }


class TestNodeNormalisation(unittest.TestCase):
    """Node conditions, pressure, and cordon state."""

    def test_ready_true_is_normal_and_approximate(self):
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [_cond("Ready", "True", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        event = _by_reason(events, "NodeReadyTransition")
        self.assertEqual(event["type"], "Normal")
        # Snapshot-derived: must never claim to be an observed transition.
        self.assertEqual(event["_synthetic_confidence"], "approximate")
        self.assertEqual(event["firstTimestamp"], "2025-01-01T10:00:00Z")

    def test_ready_false_is_warning(self):
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [_cond("Ready", "False", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _by_reason(events, "NodeNotReadyTransition")["type"], "Warning"
        )

    def test_pressure_only_emitted_when_true(self):
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [
                        _cond("MemoryPressure", "True", "2025-01-01T10:00:00Z"),
                        _cond("DiskPressure", "False", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertIn("NodeMemoryPressure", _reasons(events))
        self.assertNotIn("NodeDiskPressure", _reasons(events))

    def test_absent_condition_emits_nothing(self):
        """An unreported condition must not be read as healthy."""
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [_cond("Ready", "True", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertNotIn("NodeNetworkUnavailable", _reasons(events))

    def test_true_pressure_without_transition_is_retained(self):
        """A current failure is not dropped just because onset is unknown.

        MemoryPressure=True with no lastTransitionTime is emitted as a
        current-status finding, placed at the snapshot moment and marked
        so the timestamp is never read as the incident start.
        """
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [
                        _cond("Ready", "True", "2025-01-01T10:00:00Z"),
                        {
                            "type": "MemoryPressure",
                            "status": "True",
                            "message": "kubelet has insufficient memory",
                        },
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        event = _by_reason(events, "NodeMemoryPressure")
        self.assertEqual(event["type"], "Warning")
        self.assertEqual(event["_synthetic_onset"], "unknown")
        self.assertEqual(event["_synthetic_confidence"], "approximate")
        # Placed at the snapshot moment for ordering, not claimed as onset.
        self.assertEqual(event["firstTimestamp"], "2025-01-01T10:00:00Z")
        self.assertIn("onset unknown", event["message"])

    def test_false_pressure_emits_clearance(self):
        """Pressure=False provides the snapshot recovery evidence."""
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [
                        _cond("MemoryPressure", "False", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        event = _by_reason(events, "NodeHasSufficientMemory")
        self.assertEqual(event["type"], "Normal")
        self.assertEqual(event["_synthetic_onset"], "condition_transition")

    def test_degraded_pool_with_updated_condition_is_both_events(self):
        """The contradictory pool snapshot yields warning + Updated.

        Reconciliation happens at classification (Updated does not clear
        an active degradation); the parser must emit both observations.
        """
        docs = [
            _doc(
                "MachineConfigPool",
                "worker",
                "uid-p",
                {
                    "machineCount": 3,
                    "updatedMachineCount": 3,
                    "readyMachineCount": 2,
                    "degradedMachineCount": 1,
                    "conditions": [
                        _cond("Degraded", "True", "2025-01-01T09:00:00Z"),
                        _cond("Updated", "True", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        reasons = _reasons(events)
        self.assertIn("MachineConfigPoolDegraded", reasons)
        self.assertIn("MachineConfigPoolUpdated", reasons)
        # No clearance while machines are still degraded.
        self.assertNotIn("MachineConfigPoolNotDegraded", reasons)

    def test_network_unavailable_emitted_when_present(self):
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [
                        _cond("NetworkUnavailable", "True", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _by_reason(events, "NodeNetworkUnavailable")["type"], "Warning"
        )

    def test_unschedulable_emits_cordon(self):
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {"conditions": [_cond("Ready", "True", "2025-01-01T10:00:00Z")]},
                {"unschedulable": True},
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        event = _by_reason(events, "NodeCordoned")
        self.assertEqual(event["type"], "Warning")
        self.assertEqual(event["_synthetic_confidence"], "approximate")

    def test_condition_without_transition_time_is_skipped(self):
        docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [_cond("Ready", "True", "")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(events, [])


class TestClusterVersionNormalisation(unittest.TestCase):
    """Upgrade history spans and version-level conditions."""

    def test_history_entry_yields_start_and_end(self):
        docs = [
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "history": [
                        {
                            "version": "4.19.18",
                            "state": "Completed",
                            "startedTime": "2025-01-01T10:00:00Z",
                            "completionTime": "2025-01-01T11:00:00Z",
                        }
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _reasons(events),
            [
                "ClusterUpgradeStarted_4.19.18",
                "ClusterUpgradeCompleted_4.19.18",
            ],
        )

    def test_versions_stay_distinct(self):
        """Version in the reason keeps separate upgrades from merging."""
        docs = [
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "history": [
                        {
                            "version": "4.19.18",
                            "state": "Completed",
                            "startedTime": "2025-01-02T10:00:00Z",
                        },
                        {
                            "version": "4.18.27",
                            "state": "Completed",
                            "startedTime": "2025-01-01T10:00:00Z",
                        },
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(len(set(_reasons(events))), 2)

    def test_partial_upgrade_is_warning(self):
        docs = [
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "history": [
                        {
                            "version": "4.19.18",
                            "state": "Partial",
                            "completionTime": "2025-01-01T11:00:00Z",
                        }
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _by_reason(events, "ClusterUpgradePartial_4.19.18")["type"],
            "Warning",
        )

    def test_failing_and_not_upgradeable(self):
        docs = [
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "conditions": [
                        _cond(
                            "Failing",
                            "True",
                            "2025-01-01T10:00:00Z",
                            "boom",
                            "UpdatePayloadFailed",
                        ),
                        _cond(
                            "Upgradeable",
                            "False",
                            "2025-01-01T09:00:00Z",
                            "ack",
                            "AdminAckRequired",
                        ),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertIn("ClusterVersionFailing", _reasons(events))
        self.assertIn("ClusterNotUpgradeable", _reasons(events))
        # The condition's own reason is surfaced, not assumed.
        self.assertIn(
            "(AdminAckRequired)",
            _by_reason(events, "ClusterNotUpgradeable")["message"],
        )
        self.assertIn(
            "(UpdatePayloadFailed)",
            _by_reason(events, "ClusterVersionFailing")["message"],
        )

    def test_not_upgradeable_without_reason_says_unknown(self):
        docs = [
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "conditions": [
                        _cond("Upgradeable", "False", "2025-01-01T09:00:00Z", "ack"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertIn(
            "(unknown)",
            _by_reason(events, "ClusterNotUpgradeable")["message"],
        )

    def test_events_are_time_ordered(self):
        docs = [
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "history": [
                        {
                            "version": "4.19.18",
                            "state": "Completed",
                            "startedTime": "2025-02-01T10:00:00Z",
                        },
                        {
                            "version": "4.18.27",
                            "state": "Completed",
                            "startedTime": "2025-01-01T10:00:00Z",
                        },
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        stamps = [e["firstTimestamp"] for e in events]
        self.assertEqual(stamps, sorted(stamps))


class TestClusterOperatorNormalisation(unittest.TestCase):
    """Operator health.

    No archive currently to hand carries a degraded operator, so these
    paths are exercised by fixture only and remain unverified against
    collected data.
    """

    def test_degraded_and_unavailable_are_warnings(self):
        docs = [
            _doc(
                "ClusterOperator",
                "op-a",
                "uid-1",
                {
                    "conditions": [
                        _cond("Degraded", "True", "2025-01-01T10:00:00Z"),
                    ],
                },
            ),
            _doc(
                "ClusterOperator",
                "op-b",
                "uid-2",
                {
                    "conditions": [
                        _cond("Available", "False", "2025-01-01T10:00:00Z"),
                    ],
                },
            ),
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _by_reason(events, "ClusterOperatorDegraded")["type"], "Warning"
        )
        self.assertEqual(
            _by_reason(events, "ClusterOperatorUnavailable")["type"], "Warning"
        )

    def test_progressing_is_normal(self):
        docs = [
            _doc(
                "ClusterOperator",
                "op-a",
                "uid-1",
                {
                    "conditions": [
                        _cond("Progressing", "True", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _by_reason(events, "ClusterOperatorProgressing")["type"], "Normal"
        )

    def test_healthy_operator_emits_clearance_not_warnings(self):
        """A healthy operator now provides snapshot recovery evidence.

        The clearance reasons (ClusterOperatorNotDegraded /
        ClusterOperatorAvailable) are what the Step 7 recovery map clears
        historical warnings with; a healthy operator must not emit any
        Warning.
        """
        docs = [
            _doc(
                "ClusterOperator",
                "op-a",
                "uid-1",
                {
                    "conditions": [
                        _cond("Degraded", "False", "2025-01-01T10:00:00Z"),
                        _cond("Available", "True", "2025-01-01T10:00:00Z"),
                        _cond("Progressing", "False", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        reasons = _reasons(events)
        self.assertIn("ClusterOperatorNotDegraded", reasons)
        self.assertIn("ClusterOperatorAvailable", reasons)
        self.assertNotIn("ClusterOperatorDegraded", reasons)
        self.assertNotIn("ClusterOperatorUnavailable", reasons)
        self.assertNotIn("ClusterOperatorProgressing", reasons)
        self.assertTrue(all(e["type"] == "Normal" for e in events))


class TestEventContract(unittest.TestCase):
    """Synthetic events must be indistinguishable to downstream steps."""

    def setUp(self):
        self.docs = [
            _doc(
                "Node",
                "node-a",
                "uid-a",
                {
                    "conditions": [_cond("Ready", "True", "2025-01-01T10:00:00Z")],
                },
            ),
            _doc(
                "ClusterVersion",
                "version",
                "uid-v",
                {
                    "history": [
                        {
                            "version": "4.19.18",
                            "state": "Completed",
                            "startedTime": "2025-01-01T09:00:00Z",
                        }
                    ],
                },
            ),
        ]
        self.events, self.uid_index, self.report = pcs.run(self.docs)

    def test_accepted_by_event_parser(self):
        self.assertTrue(all(_is_event_object(e) for e in self.events))

    def test_provenance_matches_event_path(self):
        for event in self.events:
            for field in ("_source_file", "_ingest_file", "_collection_id"):
                self.assertTrue(event[field], f"{field} missing")

    def test_cluster_scoped_objects_have_no_namespace(self):
        for event in self.events:
            self.assertEqual(event["involvedObject"]["namespace"], "")

    def test_uid_index_covers_all_documents(self):
        self.assertEqual(self.uid_index[("Node", "node-a")], "uid-a")
        self.assertEqual(self.uid_index[("ClusterVersion", "version")], "uid-v")

    def test_report_counts(self):
        self.assertEqual(self.report["documents_in"], 2)
        self.assertEqual(self.report["events_out"], len(self.events))

    def test_unknown_kind_is_skipped_not_fatal(self):
        docs = [
            _doc(
                "Widget",
                "w",
                "uid-w",
                {
                    "conditions": [_cond("Ready", "True", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, report = pcs.run(docs)
        self.assertEqual(events, [])
        self.assertEqual(report["skipped_kinds"], {"Widget": 1})


class TestDiscovery(unittest.TestCase):
    """Archive root resolution and partial-archive tolerance."""

    def _archive(self, base: Path, nest: str = "") -> Path:
        root = base / nest if nest else base
        (root / "namespaces" / "ns-a" / "core").mkdir(parents=True)
        (root / "namespaces" / "ns-a" / "core" / "events.yaml").write_text(
            "items: []\n", encoding="utf-8"
        )
        csr = root / "cluster-scoped-resources"
        (csr / "config.openshift.io").mkdir(parents=True)
        (csr / "core" / "nodes").mkdir(parents=True)
        (csr / "config.openshift.io" / "clusterversions.yaml").write_text(
            yaml.safe_dump(
                {
                    "kind": "ClusterVersionList",
                    "items": [
                        {
                            "kind": "ClusterVersion",
                            "metadata": {"name": "version", "uid": "uid-v"},
                            "status": {"history": []},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (csr / "core" / "nodes" / "node-a.yaml").write_text(
            yaml.safe_dump(
                {
                    "kind": "Node",
                    "metadata": {"name": "node-a", "uid": "uid-a"},
                    "status": {"conditions": []},
                }
            ),
            encoding="utf-8",
        )
        return root

    def test_finds_root_at_top_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._archive(Path(tmp))
            self.assertEqual(find_archive_root(tmp), root.resolve())

    def test_finds_nested_root(self):
        """Archives are often wrapped in one or two outer directories."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._archive(Path(tmp), "outer/collector-hash")
            self.assertEqual(find_archive_root(tmp), root.resolve())

    def test_fetch_unwraps_list_and_single_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._archive(Path(tmp))
            docs, report = discover_cluster_state(tmp)
            kinds = {d["resource_kind"] for d in docs}
            self.assertEqual(kinds, {"ClusterVersion", "Node"})
            self.assertTrue(report["cluster_scoped_found"])

    def test_namespaced_workload_resources_are_fetched(self):
        """pods/replicasets/deployments feed the ownership index."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._archive(Path(tmp))
            pods = root / "namespaces" / "ns-a" / "core"
            apps = root / "namespaces" / "ns-a" / "apps"
            apps.mkdir(parents=True, exist_ok=True)
            pods.mkdir(parents=True, exist_ok=True)
            (pods / "pods.yaml").write_text(
                yaml.safe_dump(
                    {
                        "kind": "PodList",
                        "items": [
                            {
                                "kind": "Pod",
                                "metadata": {
                                    "name": "web-abcde",
                                    "uid": "pod-uid-1",
                                    "ownerReferences": [
                                        {
                                            "kind": "ReplicaSet",
                                            "name": "web-7666b9ddd7",
                                            "uid": "rs-uid-1",
                                            "controller": True,
                                        }
                                    ],
                                },
                                "spec": {"nodeName": "node-a"},
                                "status": {
                                    "phase": "Running",
                                    "conditions": [{"type": "Ready", "status": "True"}],
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (apps / "replicasets.yaml").write_text(
                yaml.safe_dump(
                    {
                        "kind": "ReplicaSetList",
                        "items": [
                            {
                                "kind": "ReplicaSet",
                                "metadata": {
                                    "name": "web-7666b9ddd7",
                                    "uid": "rs-uid-1",
                                    "ownerReferences": [
                                        {
                                            "kind": "Deployment",
                                            "name": "web",
                                            "uid": "dep-uid-1",
                                            "controller": True,
                                        }
                                    ],
                                },
                                "spec": {},
                                "status": {},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            docs, report = discover_cluster_state(tmp)
            by_kind = {}
            for entry in docs:
                by_kind.setdefault(entry["resource_kind"], []).append(entry)
            self.assertIn("Pod", by_kind)
            self.assertIn("ReplicaSet", by_kind)
            pod_entry = by_kind["Pod"][0]
            self.assertEqual(pod_entry["_namespace"], "ns-a")
            self.assertTrue(report["namespaced_resources_found"])
            self.assertEqual(report["namespaces_scanned"], 1)
            self.assertNotIn("core/pods.yaml", report["missing_namespaced_resources"])
            self.assertIn("batch/jobs.yaml", report["missing_namespaced_resources"])
            self.assertEqual(report["files_long_path"], [])

    def test_namespaced_fetch_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._archive(Path(tmp))
            docs, report = discover_cluster_state(tmp, include_namespaced=False)
            kinds = {d["resource_kind"] for d in docs}
            self.assertEqual(kinds, {"ClusterVersion", "Node"})
            self.assertFalse(report["namespaced_resources_found"])

    def test_long_path_fallback_reads_and_records(self):
        """Files visible only via extended-length lookup are still read.

        Simulates the Windows MAX_PATH failure: the ordinary glob finds
        nothing, the extended lookup finds the file, the loader reads it
        through the extended path, and the report records the workaround
        instead of reporting the resource missing.
        """
        from unittest import mock

        import intelliaide.coe.step0_cluster_state.discover as discover_module

        with tempfile.TemporaryDirectory() as tmp:
            root = self._archive(Path(tmp))
            pools = (
                root
                / "cluster-scoped-resources"
                / "machineconfiguration.openshift.io"
                / "machineconfigpools"
            )
            pools.mkdir(parents=True)
            pool_file = pools / "master.yaml"
            pool_file.write_text(
                yaml.safe_dump(
                    {
                        "kind": "MachineConfigPool",
                        "metadata": {"name": "master", "uid": "uid-p"},
                        "status": {"conditions": []},
                    }
                ),
                encoding="utf-8",
            )
            # Hide the pool file from the ordinary glob only; everything
            # else keeps working through the real lookup.
            real_glob = Path.glob

            def _selective_glob(self, pattern):
                if "machineconfigpools" in pattern:
                    return []
                return list(real_glob(self, pattern))

            with (
                mock.patch.object(
                    discover_module,
                    "_extended_glob",
                    side_effect=lambda base, pattern: (
                        [str(pool_file)] if "machineconfigpools" in pattern else []
                    ),
                ),
                mock.patch.object(
                    Path, "glob", side_effect=_selective_glob, autospec=True
                ),
            ):
                docs, report = discover_cluster_state(tmp)

            self.assertEqual(
                {d["resource_kind"] for d in docs},
                {"ClusterVersion", "Node", "MachineConfigPool"},
            )
            self.assertTrue(report["files_long_path"])
            self.assertNotIn(
                "machineconfiguration.openshift.io/machineconfigpools/*.yaml",
                report["missing_resources"],
            )

    def test_missing_resources_are_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._archive(Path(tmp))
            _docs, report = discover_cluster_state(tmp)
            self.assertIn(
                "config.openshift.io/clusteroperators.yaml",
                report["missing_resources"],
            )

    def test_directory_without_archive_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs, report = discover_cluster_state(tmp)
            self.assertEqual(docs, [])
            self.assertFalse(report["cluster_scoped_found"])


class TestMachineConfigPoolNormalisation(unittest.TestCase):
    """Pool rollout state."""

    def test_updated_pool_is_normal(self):
        docs = [
            _doc(
                "MachineConfigPool",
                "master",
                "uid-p",
                {
                    "machineCount": 3,
                    "updatedMachineCount": 3,
                    "conditions": [_cond("Updated", "True", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        event = _by_reason(events, "MachineConfigPoolUpdated")
        self.assertEqual(event["type"], "Normal")
        self.assertIn("3/3", event["message"])

    def test_degraded_pool_is_warning(self):
        docs = [
            _doc(
                "MachineConfigPool",
                "master",
                "uid-p",
                {
                    "degradedMachineCount": 2,
                    "conditions": [_cond("Degraded", "True", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertEqual(
            _by_reason(events, "MachineConfigPoolDegraded")["type"], "Warning"
        )

    def test_degraded_count_without_condition_is_warning(self):
        """degradedMachineCount > 0 is an active operation by itself."""
        docs = [
            _doc(
                "MachineConfigPool",
                "master",
                "uid-p",
                {
                    "machineCount": 3,
                    "updatedMachineCount": 1,
                    "readyMachineCount": 1,
                    "degradedMachineCount": 2,
                    "conditions": [
                        _cond("Updating", "True", "2025-01-01T10:00:00Z"),
                        _cond("Degraded", "False", "2025-01-01T09:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        event = _by_reason(events, "MachineConfigPoolDegraded")
        self.assertEqual(event["type"], "Warning")
        self.assertIn("2 machine(s)", event["message"])
        # Timing inferred from the rollout transition, not an observed one.
        self.assertEqual(event["_synthetic_confidence"], "approximate")
        self.assertEqual(event["firstTimestamp"], "2025-01-01T10:00:00Z")

    def test_updated_pool_message_includes_ready_count(self):
        docs = [
            _doc(
                "MachineConfigPool",
                "master",
                "uid-p",
                {
                    "machineCount": 3,
                    "updatedMachineCount": 3,
                    "readyMachineCount": 3,
                    "conditions": [_cond("Updated", "True", "2025-01-01T10:00:00Z")],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        self.assertIn(
            "3 ready", _by_reason(events, "MachineConfigPoolUpdated")["message"]
        )

    def test_false_conditions_emit_no_warnings(self):
        """False pool conditions emit clearance, never a Warning.

        MachineConfigPoolNotDegraded is the recovery evidence the Step 7
        map clears a historical pool degradation with.
        """
        docs = [
            _doc(
                "MachineConfigPool",
                "master",
                "uid-p",
                {
                    "conditions": [
                        _cond("Updating", "False", "2025-01-01T10:00:00Z"),
                        _cond("Degraded", "False", "2025-01-01T10:00:00Z"),
                    ],
                },
            )
        ]
        events, _idx, _rep = pcs.run(docs)
        reasons = _reasons(events)
        self.assertIn("MachineConfigPoolNotDegraded", reasons)
        self.assertNotIn("MachineConfigPoolDegraded", reasons)
        self.assertNotIn("MachineConfigPoolUpdated", reasons)
        self.assertNotIn("MachineConfigPoolUpdating", reasons)
        self.assertTrue(all(e["type"] == "Normal" for e in events))
