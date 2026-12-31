"""Tests for RA Pod JSON export helper."""

from intelliaide.coe.step9_export.chronology_exports import build_ra_pods_document


def test_build_ra_pods_document_filters_kind():
    full = {
        "metadata": {"requires_attention_count": 2, "total_entities": 5},
        "requires_attention": {
            "Pod/a": {"severity": "requires_attention", "chain": []},
            "Node/b": {"severity": "requires_attention", "chain": []},
        },
        "investigate": {"Pod/x": {}},
    }
    slim = build_ra_pods_document(full)
    assert set(slim["requires_attention"]) == {"Pod/a"}
    assert slim["metadata"]["requires_attention_count"] == 1
    assert slim["metadata"]["export_scope"] == "requires_attention_pod_only"
    assert "investigate" not in slim
