"""
intelliaide.perform_rca — independently callable root cause analysis.

Wraps the LLM-powered RCA engine to generate a root cause analysis
report from classified must-gather data.
"""

from typing import Any, Dict, List, Optional

from intelliaide.config import IntelliAideConfig
from intelliaide.llm.rca import run_rca_and_summary
from intelliaide.session import AnalysisSession


def perform_rca(
    session: AnalysisSession,
    analysis: Dict[str, List[Dict]],
    config: Optional[IntelliAideConfig] = None,
    *,
    query: Optional[str] = None,
    log_error_entries: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Perform LLM-powered root cause analysis on classified data.

    Parameters
    ----------
    session : AnalysisSession
        Active analysis session for result storage.
    analysis : dict
        ML classification results from analyze_data().
    config : IntelliAideConfig, optional
        LLM and runtime configuration. Uses defaults if not provided.
    query : str, optional
        Original user problem statement for context.
    log_error_entries : list of dict, optional
        Log error entries for inclusion in the RCA prompt.

    Returns
    -------
    dict
        RCA results including summary text, token usage, and cost.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    from intelliaide.paths import get_config_path

    config_path = getattr(config, "_vertex_ai_config_file", None) or str(
        get_config_path()
    )

    # Resolve which payload to send to the LLM, matching the original workflow:
    #   ml_classification_result is {"output_flags": {...}, "files": {fname: {objects, summary}}}
    #   We extract just the "files" sub-dict (error-classified objects only).
    #   If that's empty (no files had error classifications), fall back to
    #   analysis['data'] (extracted_metadata — all objects from every file)
    #   so the LLM always gets meaningful content.
    raw_ml = analysis.get("ml_classification_result", {})
    ml_files = (
        raw_ml.get("files", {})
        if isinstance(raw_ml, dict) and "files" in raw_ml
        else raw_ml
    )
    if not ml_files:
        ml_files = analysis.get("data", {})

    return run_rca_and_summary(
        ml_classification_result=ml_files,
        config_path=config_path,
        problem_statement=query,
        log_error_entries=log_error_entries,
    )
