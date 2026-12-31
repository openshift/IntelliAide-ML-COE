"""Tests that all public API imports work."""

import importlib

import pytest


class TestTopLevel:
    """Top-level package import."""

    def test_top_level_import(self):
        import intelliaide

        assert intelliaide is not None

    def test_version(self):
        import intelliaide

        assert intelliaide.__version__ == "0.1.0"


class TestAllExports:
    """Every name in __all__ is importable."""

    def test_all_exports(self):
        import intelliaide

        for name in intelliaide.__all__:
            obj = getattr(intelliaide, name, None)
            assert obj is not None, f"intelliaide.{name} is not accessible"


class TestSubpackageImports:
    """Each subpackage can be imported without errors."""

    def test_import_ml(self):
        mod = importlib.import_module("intelliaide.ml")
        assert hasattr(mod, "classify_critical_fields")
        assert hasattr(mod, "analyze_logs")

    def test_import_orchestrator(self):
        mod = importlib.import_module("intelliaide.orchestrator")
        assert hasattr(mod, "OrchestratorAgent")

    def test_import_selection(self):
        mod = importlib.import_module("intelliaide.selection")
        assert hasattr(mod, "MustGatherFileSelector")

    def test_import_analysis(self):
        mod = importlib.import_module("intelliaide.analysis")
        assert hasattr(mod, "DataAnalyzer")

    def test_import_llm(self):
        mod = importlib.import_module("intelliaide.llm")
        assert mod is not None

    def test_import_export(self):
        # intelliaide.export lazy-imports its backends; render_causal_dag_png
        # pulls in Pillow from the optional ``export`` extra. Skip when the
        # extra is absent (the openshift-ci unit job installs only ``.[dev]``).
        pytest.importorskip("PIL", reason="export extra not installed")
        mod = importlib.import_module("intelliaide.export")
        assert hasattr(mod, "render_causal_dag_png")
