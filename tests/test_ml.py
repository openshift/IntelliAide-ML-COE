"""Tests for ML modules (no LLM needed)."""

from intelliaide.ml import analyze_logs, classify_critical_fields


class TestMLImports:
    """ML pipeline functions are importable."""

    def test_classify_critical_fields_import(self):
        assert callable(classify_critical_fields)

    def test_analyze_logs_import(self):
        assert callable(analyze_logs)
