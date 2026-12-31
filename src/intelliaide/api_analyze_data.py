"""
intelliaide.ml_compression — ML-based compression and classification
of must-gather files.

Reads YAML manifests and log files, extracts critical fields, and uses
Drain3 template mining + pattern classification to compress thousands
of lines into a compact JSON summary of errors, warnings, and anomalies.

Supports two workflows:
1. Local must-gather: provide must_gather_path
2. Case download: provide case_number (downloads from Hydra API)
"""

from typing import Any, Dict, List, Optional

from intelliaide.analysis.data_analyzer import DataAnalyzer
from intelliaide.config import IntelliAideConfig
from intelliaide.hydra_client import HydraClient
from intelliaide.session import AnalysisSession


def ml_compression(
    session: AnalysisSession,
    files: List[str],
    config: Optional[IntelliAideConfig] = None,
    *,
    file_types: Optional[List[str]] = None,
    must_gather_base_dir: Optional[str] = None,
    suggested_files_with_priority: Optional[List[Dict]] = None,
    must_gather_path: Optional[str] = None,
    case_number: Optional[str] = None,
) -> Dict[str, Any]:
    """Compress and classify must-gather files using ML (Drain3).

    Reads YAML manifests and log files, extracts critical fields, and
    uses Drain3 template mining to compress raw data into a structured
    JSON summary of errors, warnings, anomalies, and log patterns.

    **Workflow 1: Local must-gather dump**
    >>> result = ml_compression(
    ...     session=session,
    ...     files=["pods.yaml", "events.yaml"],
    ...     must_gather_path="/path/to/dump"
    ... )

    **Workflow 2: Download from Red Hat case**
    >>> result = ml_compression(
    ...     session=session,
    ...     files=["pods.yaml", "events.yaml"],
    ...     case_number="01234567",
    ...     config=config  # OAuth2 Hydra client (no user API key)
    ... )

    Parameters
    ----------
    session : AnalysisSession
        Active analysis session for result storage.
    files : list of str
        File paths to analyze (relative to must-gather root).
    config : IntelliAideConfig, optional
        Runtime configuration. Uses defaults if not provided.
    file_types : list of str, optional
        File types to analyze: ``['yaml']``, ``['log']``, or both.
        Defaults to all types.
    must_gather_base_dir : str, optional
        Must-gather root directory (deprecated - use must_gather_path).
    suggested_files_with_priority : list of dict, optional
        Priority-annotated file list from select_files().
    must_gather_path : str, optional
        Path to local must-gather directory.
    case_number : str, optional
        Red Hat support case number (downloads must-gather from Hydra API).

    Returns
    -------
    dict
        Analysis results keyed by file path.

    Raises
    ------
    ValueError
        If both must_gather_path and case_number provided, or neither provided.
    """
    if config is None:
        config = IntelliAideConfig.from_defaults()

    # Determine must-gather root directory
    # Priority: must_gather_path > case_number > must_gather_base_dir (legacy)
    base_dir = must_gather_base_dir

    if must_gather_path and case_number:
        raise ValueError(
            "Cannot specify both must_gather_path and case_number. "
            "Use must_gather_path for local dumps or case_number to download from Hydra API."
        )

    if must_gather_path:
        # Workflow 1: User provided local path
        base_dir = must_gather_path
        print(f"[ml_compression] Using local must-gather: {must_gather_path}")

    elif case_number:
        # Workflow 2: Download from Hydra API (OAuth2 - no API key needed)
        print(f"[ml_compression] Downloading must-gather for case {case_number}...")

        client = HydraClient()

        base_dir = client.download_must_gather(case_number)
        print(f"[ml_compression] Must-gather downloaded to: {base_dir}")

    # Run ML classification
    analyzer = DataAnalyzer(must_gather_base_dir=base_dir)
    return analyzer.analyze_files(
        file_paths=files,
        file_types=file_types,
        suggested_files_with_priority=suggested_files_with_priority,
    )


# Backward-compatible alias (old name)
analyze_data = ml_compression
