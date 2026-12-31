"""
intelliaide.run / intelliaide.continue_with_feedback — full pipeline entry points.

Wraps OrchestratorAgent.execute_workflow() and .continue_rca_with_feedback()
for running the complete IntelliAide analysis pipeline.
"""

from typing import Any, Callable, Dict, Optional

from intelliaide.config import IntelliAideConfig
from intelliaide.session import AnalysisSession


def run(
    session: AnalysisSession,
    user_query: str,
    must_gather_root: str,
    config: Optional[IntelliAideConfig] = None,
    *,
    must_gather_docs_dir: Optional[str] = None,
    progress_callback: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Run the full IntelliAide analysis pipeline.

    Executes all stages: file selection → data analysis → ML classification
    → LLM RCA → causal DAG generation.

    Parameters
    ----------
    session : AnalysisSession
        Active analysis session for state tracking and result storage.
    user_query : str
        Problem statement / description to investigate.
    must_gather_root : str
        Path to the must-gather bundle root directory.
    config : IntelliAideConfig, optional
        LLM and runtime configuration. Uses defaults if not provided.
    must_gather_docs_dir : str, optional
        Path to MUST_GATHER_*.md documentation directory.
    progress_callback : callable, optional
        Callback for progress updates during analysis.

    Returns
    -------
    dict
        Full pipeline results including file selection, analysis,
        RCA report, causal DAG, token usage, and cost.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    from intelliaide.orchestrator.agent import OrchestratorAgent
    from intelliaide.paths import get_config_path, get_memory_file_path

    if must_gather_docs_dir is None:
        from intelliaide.paths import get_must_gather_docs_dir

        must_gather_docs_dir = str(get_must_gather_docs_dir())

    agent = OrchestratorAgent(
        config_path=str(get_config_path()),
        memory_file=str(get_memory_file_path()),
    )

    return agent.execute_workflow(
        problem_statement=user_query,
        must_gather_docs_dir=must_gather_docs_dir,
        must_gather_base_dir=must_gather_root,
        progress_callback=progress_callback,
    )


def continue_with_feedback(
    session: AnalysisSession,
    session_id: str,
    satisfactory: bool,
    config: Optional[IntelliAideConfig] = None,
    *,
    must_gather_root: Optional[str] = None,
    progress_callback: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Continue or deepen a previous RCA analysis with user feedback.

    Parameters
    ----------
    session : AnalysisSession
        Active analysis session.
    session_id : str
        ID of the previous analysis session to continue.
    satisfactory : bool
        Whether the user found the previous RCA satisfactory.
        If False, the agent deepens its analysis.
    config : IntelliAideConfig, optional
        LLM and runtime configuration.
    must_gather_root : str, optional
        Path to the must-gather bundle root directory.
    progress_callback : callable, optional
        Callback for progress updates.

    Returns
    -------
    dict
        Updated RCA results with deeper analysis if requested.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    from intelliaide.orchestrator.agent import OrchestratorAgent
    from intelliaide.paths import get_config_path, get_memory_file_path

    agent = OrchestratorAgent(
        config_path=str(get_config_path()),
        memory_file=str(get_memory_file_path()),
    )

    return agent.continue_rca_with_feedback(
        session_id=session_id,
        satisfactory=satisfactory,
        must_gather_base_dir=must_gather_root,
        progress_callback=progress_callback,
    )
