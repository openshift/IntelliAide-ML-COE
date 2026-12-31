"""
intelliaide.check_llm_availability — independently callable LLM health check.

Verifies that the configured LLM API endpoint is reachable and returns
model information and rate-limit headers.
"""

from typing import Any, Dict, Optional

from intelliaide.config import IntelliAideConfig


def check_llm_availability(
    config: Optional[IntelliAideConfig] = None,
) -> Dict[str, Any]:
    """Check that the LLM API is reachable and return model info.

    Parameters
    ----------
    config : IntelliAideConfig, optional
        LLM configuration. Uses defaults if not provided.

    Returns
    -------
    dict
        Health-check result with ``success``, ``model_id``,
        ``context_window``, ``max_output_tokens``, and rate-limit info.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    from intelliaide.orchestrator.tools import execute_check_llm_availability
    from intelliaide.paths import get_config_path

    context = {"config_path": str(get_config_path())}
    return execute_check_llm_availability(params={}, context=context)
