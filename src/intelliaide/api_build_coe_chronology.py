"""
intelliaide.build_coe_chronology — offline COE chronology from must-gather events.

Runs COE pipeline steps 1–9 (step 7: JSON; step 8: summary lists;
step 9: optional RA Pod JSON + HTML).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from intelliaide.coe.ingress import resolve_coe_input
from intelliaide.coe.pipeline import load_default_coe_config, run_coe_pipeline
from intelliaide.session import AnalysisSession

CHRONOLOGY_JSON_NAME = "chronology_chains.json"


def _apply_export_flags(
    cfg: dict,
    export_html: Optional[bool],
    export_ra_pods_json: Optional[bool],
) -> None:
    step9 = cfg.setdefault("step9_reports", {})
    if export_html is not None:
        step9["export_html"] = export_html
    if export_ra_pods_json is not None:
        step9["export_ra_pods_json"] = export_ra_pods_json


def build_coe_chronology(
    session: AnalysisSession,
    must_gather_path: str,
    *,
    output_dir: Optional[str] = None,
    export_html: Optional[bool] = None,
    export_ra_pods_json: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build COE entity chains from a must-gather path (offline, no LLM).

    Step 7 always writes ``chronology_chains.json``. Step 8 (default on) may write:

    - ``chronology_chains_ra_pods.json`` (RA Pod/* only)
    - ``chronology_report.html`` (summary of full JSON)

    Flags default from ``step9_reports`` in ``resources/coe/config.yaml``.
    """
    out = Path(output_dir) if output_dir else session.results_dir / "coe"
    out.mkdir(parents=True, exist_ok=True)

    input_spec = resolve_coe_input(must_gather_path)

    cfg = load_default_coe_config()
    cfg.setdefault("pipeline", {})
    cfg["pipeline"]["input_file"] = input_spec
    cfg["pipeline"]["output_dir"] = str(out)
    cfg["pipeline"]["session_id"] = session.session_id
    cfg.setdefault("step7_combine", {})["format"] = "json"
    cfg["_report_context"] = {
        "session_id": session.session_id,
        "source_name": f"Session {session.session_id}",
    }
    _apply_export_flags(cfg, export_html, export_ra_pods_json)

    file_payload, summary = run_coe_pipeline(cfg)

    output_path = out / CHRONOLOGY_JSON_NAME
    if summary.get("output_path") != str(output_path):
        output_path = Path(summary["output_path"])

    result: Dict[str, Any] = {
        "output_path": str(output_path),
        "output_dir": str(out),
        "summary": {
            "format": summary.get("format"),
            "entity_count": summary.get("entity_count"),
            "total_steps": summary.get("total_steps"),
            "requires_attention": summary.get("requires_attention"),
            "investigate": summary.get("investigate"),
            "normal": summary.get("normal"),
        },
        "data": file_payload,
    }

    if summary.get("ra_pods_output_path"):
        result["ra_pods_output_path"] = summary["ra_pods_output_path"]
        result["ra_pods_data"] = summary.get("ra_pods_data")
    if summary.get("html_output_path"):
        result["html_output_path"] = summary["html_output_path"]

    return result
