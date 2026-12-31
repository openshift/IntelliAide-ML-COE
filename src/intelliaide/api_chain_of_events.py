"""
intelliaide.chain_of_events — independently callable chronology builder.

Wraps build_chronology_from_payload() to produce a time-ordered
sequence of events from YAML timestamps and log entries.
"""

from typing import Any, Dict, List, Optional

from intelliaide.llm.rca import build_chronology_from_payload


def chain_of_events(
    yaml_payload: Dict[str, List[Dict[str, Any]]],
    log_entries: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """Build a time-ordered chronology from analysis results.

    Parameters
    ----------
    yaml_payload : dict
        Classified YAML payload from analyze_data() — maps category
        names to lists of classified objects with timestamps.
    log_entries : list of dict, optional
        Log error entries from analyze_data() log classification.

    Returns
    -------
    list of dict
        Chronologically sorted events, each with ``timestamp``,
        ``source``, and ``description`` keys.
    """
    return build_chronology_from_payload(yaml_payload, log_entries)
