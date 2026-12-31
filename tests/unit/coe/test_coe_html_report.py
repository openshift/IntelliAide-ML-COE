"""Tests for intelliaide.coe.step9_export.html_report."""

import json
import tempfile
import unittest
from pathlib import Path

from intelliaide.coe.step9_export import html_report as report


def record(reason="FailedMount", event_type="Warning"):
    return {
        "severity": "requires_attention",
        "warning_reasons": [reason],
        "chain": [
            {
                "reason": reason,
                "event_type": event_type,
                "total_count": 3,
                "first_seen": "2026-10-26T03:00:00Z",
                "last_seen": "2026-10-26T03:01:00Z",
                "sample_message": "A volume could not mount",
            }
        ],
    }


def document():
    return {
        "requires_attention": {"Pod/a": record()},
        "investigate": {},
        "normal": {},
    }


class CoeHtmlReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def write(self, name, doc):
        path = self.base / name
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def scenarios(self, first=None, second=None, annotations=None):
        specs = []
        for name, doc in [("one", first or document()), ("two", second or document())]:
            self.write(name + ".json", doc)
            specs.append(
                {
                    "id": name,
                    "input": name + ".json",
                    "entity_annotations": (annotations or {}).get(name, {}),
                }
            )
        return report.load_scenarios({"scenarios": specs}, self.base, [])

    def test_shared_identical_record_is_displayed_once(self):
        groups = report.gather(self.scenarios(), "requires_attention")
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["scenarios"]), 2)

    def test_html_and_messages_are_escaped(self):
        doc = document()
        doc["requires_attention"]["Pod/a"]["chain"][0]["sample_message"] = (
            '<script>alert("x")</script>'
        )
        output = report.render_coe_chronology_html(doc)
        self.assertIn("&lt;script&gt;", output)
        self.assertNotIn("<script>", output)

    def test_missing_tier_is_unknown_instead_of_zero(self):
        doc = {"requires_attention": {"Pod/a": record()}}
        notes = report.validate_coe_document(doc, "partial")
        self.assertEqual(len(notes), 2)
        output = report.render_coe_chronology_html(doc)
        self.assertIn("investigate: not supplied", output)

    def test_export_writes_file(self):
        doc = document()
        out = self.base / "report.html"
        path = report.export_coe_chronology_html(doc, out)
        self.assertEqual(path, str(out))
        text = out.read_text(encoding="utf-8")
        self.assertIn("</html>", text)
        self.assertIn("Pod/a", text)

    def test_pipeline_metadata_block(self):
        doc = document()
        doc["metadata"] = {
            "total_chain_steps": 12,
            "superseded_siblings_count": 1,
            "total_entities": 1,
        }
        output = report.render_coe_chronology_html(doc)
        self.assertIn("total chain steps", output)
        self.assertIn("superseded siblings count", output)


if __name__ == "__main__":
    unittest.main()
