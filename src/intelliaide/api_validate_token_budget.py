"""
intelliaide.validate_token_budget — independently callable token budget check.

Pre-flight check that builds the same RCA prompt and estimates
token counts to verify the request fits within the model's context window.
"""

from typing import Any, Dict, List, Optional

from intelliaide.config import IntelliAideConfig


def validate_token_budget(
    analysis: Dict[str, List[Dict]],
    config: Optional[IntelliAideConfig] = None,
    *,
    problem_statement: Optional[str] = None,
    log_error_entries: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Validate that an RCA request fits within the model's token budget.

    Parameters
    ----------
    analysis : dict
        ML classification results from analyze_data().
    config : IntelliAideConfig, optional
        LLM configuration. Uses defaults if not provided.
    problem_statement : str, optional
        Original problem statement.
    log_error_entries : list of dict, optional
        Log error entries to include in budget calculation.

    Returns
    -------
    dict
        Budget validation result with ``success``, ``estimated_tokens``,
        ``context_window``, and chunk plan if needed.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    from intelliaide.orchestrator.tools import execute_validate_token_budget
    from intelliaide.paths import get_config_path

    context = {
        "config_path": str(get_config_path()),
        "yaml_classification": analysis,
        "problem_statement": problem_statement or "",
        "log_error_entries": log_error_entries or [],
    }
    return execute_validate_token_budget(params={}, context=context)
