"""Tests for intelliaide.session.AnalysisSession."""

import re
from pathlib import Path

from intelliaide.session import AnalysisSession


class TestCreateSession:
    """Basic session creation."""

    def test_create_session(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        assert sess.workspace == tmp_workspace
        assert tmp_workspace.exists()

    def test_workspace_is_path(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        assert isinstance(sess.workspace, Path)


class TestSessionId:
    """Session ID generation and custom IDs."""

    def test_custom_session_id(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace, session_id="my-custom-id")
        assert sess.session_id == "my-custom-id"

    def test_auto_session_id(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        assert re.fullmatch(r"[0-9a-f]{16}", sess.session_id), (
            f"Auto session_id should be 16 hex chars, got {sess.session_id!r}"
        )


class TestResultsDir:
    """Results directory lifecycle."""

    def test_results_dir_exists(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        assert sess.results_dir.exists()
        assert sess.results_dir == tmp_workspace / "results"


class TestMemory:
    """Save / load round-trip for session memory."""

    def test_memory_save_load(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        sess.memory = {"iteration": 3, "notes": ["a", "b"]}
        sess.save_memory()

        mem_file = sess.workspace / "agent_memory.json"
        assert mem_file.exists()

        sess2 = AnalysisSession(workspace=tmp_workspace)
        loaded = sess2.load_memory()
        assert loaded == {"iteration": 3, "notes": ["a", "b"]}
        assert sess2.memory == loaded

    def test_load_memory_empty(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        loaded = sess.load_memory()
        assert loaded == {}

    def test_memory_setter(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        sess.memory = {"key": "value"}
        assert sess.memory == {"key": "value"}


class TestCleanup:
    """Session cleanup removes workspace."""

    def test_cleanup(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        assert tmp_workspace.exists()
        sess.cleanup()
        assert not tmp_workspace.exists()

    def test_cleanup_idempotent(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace)
        sess.cleanup()
        sess.cleanup()  # should not raise


class TestRepr:
    """String representation."""

    def test_repr(self, tmp_workspace):
        sess = AnalysisSession(workspace=tmp_workspace, session_id="abc123")
        r = repr(sess)
        assert "AnalysisSession" in r
        assert "abc123" in r
