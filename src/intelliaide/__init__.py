"""
IntelliAide — AI-powered Root Cause Analysis for OpenShift must-gather data.

All pipeline stages are independently callable:

    import intelliaide

    intelliaide.select_files(...)
    intelliaide.ml_compression(...)
    intelliaide.chain_of_events(...)
    intelliaide.build_coe_chronology(...)
    intelliaide.perform_rca(...)
    intelliaide.generate_causal_dag(...)
    intelliaide.run(...)
"""

__version__ = "0.1.0"

# These will be populated as modules are migrated
from intelliaide.api_analyze_data import (
    analyze_data,  # backward-compatible alias
    ml_compression,
)
from intelliaide.api_build_coe_chronology import build_coe_chronology
from intelliaide.api_chain_of_events import chain_of_events
from intelliaide.api_check_llm import check_llm_availability
from intelliaide.api_generate_causal_dag import generate_causal_dag
from intelliaide.api_perform_rca import perform_rca
from intelliaide.api_run import continue_with_feedback, run

# Top-level convenience API — each function is independently callable
from intelliaide.api_select_files import select_files
from intelliaide.api_validate_token_budget import validate_token_budget
from intelliaide.coe.step9_export.html_report import export_coe_chronology_html
from intelliaide.config import IntelliAideConfig

# Hydra API for downloading must-gather dumps from Red Hat support cases
from intelliaide.hydra_client import (
    HydraAPIError,
    HydraClient,
    download_must_gather_from_case,
)
from intelliaide.session import AnalysisSession

__all__ = [
    "__version__",
    "IntelliAideConfig",
    "AnalysisSession",
    "select_files",
    "ml_compression",
    "analyze_data",  # backward-compatible alias for ml_compression
    "chain_of_events",
    "perform_rca",
    "generate_causal_dag",
    "run",
    "continue_with_feedback",
    "check_llm_availability",
    "validate_token_budget",
    "build_coe_chronology",
    "export_coe_chronology_html",
    "HydraClient",
    "HydraAPIError",
    "download_must_gather_from_case",
]
