"""
intelliaide.generate_causal_dag — independently callable causal DAG generator.

Wraps the LLM-powered causal DAG extraction from an RCA report text.
"""

from typing import Any, Dict, Optional

from intelliaide.config import IntelliAideConfig
from intelliaide.llm.rca import generate_rca_causal_dag


def generate_causal_dag(
    rca_text: str,
    config: Optional[IntelliAideConfig] = None,
    *,
    problem_statement: str = "",
) -> Dict[str, Any]:
    """Generate a structured causal DAG from an RCA report.

    Parameters
    ----------
    rca_text : str
        Full RCA report text to distill into a causal chain.
    config : IntelliAideConfig, optional
        LLM configuration. Uses defaults if not provided.
    problem_statement : str, optional
        Original problem statement for context.

    Returns
    -------
    dict
        Causal DAG structure with nodes, edges, root cause, and
        contributing factors.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    from intelliaide.paths import get_config_path

    return generate_rca_causal_dag(
        rca_text=rca_text,
        problem_statement=problem_statement,
        config_path=str(get_config_path()),
    )
