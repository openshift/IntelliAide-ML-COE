"""
intelliaide.select_files — independently callable file selection.

Wraps MustGatherFileSelector.suggest_files() to select which must-gather
files are relevant for a given problem statement.
"""

from typing import Any, Dict, Optional

from intelliaide.config import IntelliAideConfig
from intelliaide.selection.file_selector import MustGatherFileSelector
from intelliaide.session import AnalysisSession


def select_files(
    session: AnalysisSession,
    query: str,
    must_gather_root: str,
    config: Optional[IntelliAideConfig] = None,
    *,
    must_gather_docs_dir: Optional[str] = None,
    case_number: Optional[str] = None,
) -> Dict[str, Any]:
    """Select relevant must-gather files for a problem statement.

    Parameters
    ----------
    session : AnalysisSession
        Active analysis session for state tracking.
    query : str
        User's problem statement / description.
    must_gather_root : str
        Path to the must-gather bundle root directory.
    config : IntelliAideConfig, optional
        LLM and runtime configuration. Uses defaults if not provided.
    must_gather_docs_dir : str, optional
        Path to MUST_GATHER_*.md documentation directory. Resolved from
        config or defaults to bundled resources/datasource if not provided.
    case_number : str, optional
        Red Hat support case number (for context, not used in file selection yet).

    Returns
    -------
    dict
        File selection results including prioritized file lists.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    if must_gather_docs_dir is None:
        from intelliaide.paths import get_must_gather_docs_dir

        must_gather_docs_dir = str(get_must_gather_docs_dir())

    from intelliaide.paths import get_config_path

    config_path = getattr(config, "_vertex_ai_config_file", None) or str(
        get_config_path()
    )
    selector = MustGatherFileSelector(config_path=config_path)

    result = selector.suggest_files(query, must_gather_docs_dir)

    # API consumers expect `files` as a list of path strings; the selector
    # returns rich metadata under `suggested_files`.
    if "files" not in result and result.get("suggested_files"):
        result["files"] = [
            f.get("path", "")
            for f in result["suggested_files"]
            if isinstance(f, dict) and f.get("path")
        ]

    return result
