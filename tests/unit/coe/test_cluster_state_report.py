"""Tests for cluster-state rendering in the step 8 HTML report.

Cluster-scoped entities are few but cluster-wide in meaning, so they get
a dedicated unsampled section instead of competing with thousands of
namespaced records for a sample slot.
"""

import re
import unittest

from intelliaide.coe.step9_export.html_report import render_coe_chronology_html


def _step(reason, event_type="Normal", synthetic=False, confidence=""):
    step = {
        "reason": reason,
        "event_type": event_type,
        "first_seen": "2025-01-01T10:00:00Z",
        "last_seen": "2025-01-01T10:00:00Z",
        "total_count": 1,
        "sample_message": f"{reason} happened",
    }
    if synthetic:
        step["synthetic"] = True
        step["confidence"] = confidence or "explicit"
    return step


def _entity(*steps, severity="normal"):
    return {"chain": list(steps), "severity": severity}


def _document(**tiers):
    document = {"metadata": {"generated_at": "2025-01-01T00:00:00"}}
    for tier in ("requires_attention", "investigate", "normal"):
        document[tier] = tiers.get(tier, {})
    return document


def _headings(html):
    return re.findall(r"<h3>([^<]+)</h3>", html)


class TestClusterStateSection(unittest.TestCase):
    """The dedicated section lists every cluster-scoped entity."""

    def setUp(self):
        # Far more normal pods than the sample budget, so cluster-scoped
        # entities would be crowded out without their own section.
        normal = {f"ns/Pod/pod-{i}": _entity(_step("Started")) for i in range(40)}
        normal["cluster/Node/node-a"] = _entity(
            _step("NodeReadyTransition", synthetic=True, confidence="approximate")
        )
        normal["cluster/ClusterVersion/version"] = _entity(
            _step(
                "ClusterUpgradeStarted_4.19.18", synthetic=True, confidence="explicit"
            )
        )
        normal["cluster/MachineConfigPool/master"] = _entity(
            _step("MachineConfigPoolUpdated", synthetic=True, confidence="explicit")
        )
        self.document = _document(normal=normal)
        self.html = render_coe_chronology_html(self.document, samples=2)

    def test_section_and_nav_present(self):
        self.assertIn('id="infrastructure-events"', self.html)
        self.assertIn("#infrastructure-events", self.html)

    def test_all_cluster_entities_survive_sampling(self):
        headings = _headings(self.html)
        for key in (
            "cluster/Node/node-a",
            "cluster/ClusterVersion/version",
            "cluster/MachineConfigPool/master",
        ):
            self.assertIn(key, headings)

    def test_no_entity_is_rendered_twice(self):
        headings = _headings(self.html)
        self.assertEqual(len(headings), len(set(headings)))

    def test_pod_sampling_still_capped(self):
        pods = [h for h in _headings(self.html) if h.startswith("ns/Pod/")]
        self.assertLessEqual(len(pods), 2)

    def test_derived_steps_are_marked(self):
        self.assertIn("derived", self.html)
        self.assertIn("Steps marked ~ are derived", self.html)

    def test_approximate_caveat_is_shown(self):
        self.assertIn("most recent", self.html)


class TestClusterStateScoping(unittest.TestCase):
    """Section appears only when relevant to the requested scope."""

    def setUp(self):
        self.document = _document(
            normal={
                "ns/Pod/pod-a": _entity(_step("Started")),
                "cluster/Node/node-a": _entity(
                    _step(
                        "NodeReadyTransition", synthetic=True, confidence="approximate"
                    )
                ),
            }
        )

    def test_absent_for_pod_scope(self):
        html = render_coe_chronology_html(self.document, kind="Pod")
        self.assertNotIn('id="infrastructure-events"', html)

    def test_present_for_node_scope(self):
        html = render_coe_chronology_html(self.document, kind="Node")
        self.assertIn('id="infrastructure-events"', html)

    def test_absent_when_no_cluster_entities(self):
        document = _document(normal={"ns/Pod/pod-a": _entity(_step("Started"))})
        html = render_coe_chronology_html(document)
        self.assertNotIn('id="infrastructure-events"', html)


class TestClusterStateMetrics(unittest.TestCase):
    """RA counts must span both sections."""

    def test_ra_metric_includes_cluster_entities(self):
        document = _document(
            requires_attention={
                "ns/Pod/pod-a": _entity(
                    _step("BackOff", "Warning"), severity="requires_attention"
                ),
                "cluster/ClusterOperator/op-a": _entity(
                    _step(
                        "ClusterOperatorDegraded",
                        "Warning",
                        synthetic=True,
                        confidence="explicit",
                    ),
                    severity="requires_attention",
                ),
            }
        )
        html = render_coe_chronology_html(document)
        match = re.search(
            r"<strong>(\d+)</strong><span>distinct exported RA entity keys",
            html,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "2")

    def test_ra_cluster_entity_rendered_once(self):
        document = _document(
            requires_attention={
                "cluster/ClusterOperator/op-a": _entity(
                    _step(
                        "ClusterOperatorDegraded",
                        "Warning",
                        synthetic=True,
                        confidence="explicit",
                    ),
                    severity="requires_attention",
                ),
            }
        )
        html = render_coe_chronology_html(document)
        headings = _headings(html)
        self.assertEqual(headings.count("cluster/ClusterOperator/op-a"), 1)


class TestUpgradeHistoryTable(unittest.TestCase):
    """Upgrade history renders as a table of version spans."""

    def test_upgrade_history_table_renders(self):
        document = _document(
            requires_attention={
                "cluster/ClusterVersion/version": _entity(
                    _step("ClusterUpgradeStarted_4.19.18"),
                    _step("ClusterUpgradeCompleted_4.19.18"),
                    _step("ClusterUpgradeStarted_4.18.27"),
                    severity="requires_attention",
                ),
            }
        )
        html = render_coe_chronology_html(document)
        self.assertIn("<h3>Upgrade history</h3>", html)
        self.assertIn("4.19.18", html)
        self.assertIn("Completed", html)
        # A started-but-never-completed upgrade shows as in progress with
        # an empty completion cell.
        self.assertIn("4.18.27", html)
        self.assertIn("In progress", html)
        self.assertIn("<td>—</td>", html)

    def test_upgrade_history_absent_without_version_entity(self):
        document = _document(
            normal={"cluster/Node/node-a": _entity(_step("NodeReadyTransition"))}
        )
        html = render_coe_chronology_html(document)
        self.assertNotIn("<h3>Upgrade history</h3>", html)


if __name__ == "__main__":
    unittest.main()
