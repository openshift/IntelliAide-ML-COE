"""
AnalysisSession — per-analysis workspace and state container.

Replaces global Results/ directory and agent_memory.json with
an isolated, session-scoped workspace. Each analysis run gets
its own AnalysisSession so multiple concurrent analyses don't collide.
"""

import json
import secrets
import shutil
from pathlib import Path
from typing import Any, Dict, Optional


class AnalysisSession:
    """Isolated workspace for a single analysis run.

    Attributes:
        session_id: Unique identifier for this session.
        workspace: Root directory for session artifacts.
        results_dir: Directory for analysis outputs.
    """

    def __init__(
        self,
        workspace: str | Path | None = None,
        session_id: str | None = None,
    ):
        self.session_id = session_id or secrets.token_hex(8)
        if workspace is None:
            from intelliaide.paths import get_results_dir

            self.workspace = get_results_dir() / self.session_id
        else:
            self.workspace = Path(workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.results_dir = self.workspace / "results"
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self._memory: Dict[str, Any] = {}

    # -- Memory (replaces agent_memory.json) --

    def load_memory(self, path: Optional[Path] = None) -> Dict[str, Any]:
        """Load agent memory from a JSON file."""
        if path is None:
            path = self.workspace / "agent_memory.json"
        if path.exists():
            with open(path) as f:
                self._memory = json.load(f)
        return self._memory

    def save_memory(self, path: Optional[Path] = None) -> None:
        """Persist agent memory to a JSON file."""
        if path is None:
            path = self.workspace / "agent_memory.json"
        with open(path, "w") as f:
            json.dump(self._memory, f, indent=2)

    @property
    def memory(self) -> Dict[str, Any]:
        return self._memory

    @memory.setter
    def memory(self, value: Dict[str, Any]) -> None:
        self._memory = value

    def cleanup(self) -> None:
        """Remove all session artifacts from disk."""
        if self.workspace.exists():
            shutil.rmtree(self.workspace)

    def __repr__(self) -> str:
        return f"AnalysisSession(id={self.session_id!r}, workspace={self.workspace})"
