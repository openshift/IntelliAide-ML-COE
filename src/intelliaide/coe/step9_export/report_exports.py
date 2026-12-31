"""Step 9 — chronology report exports (RA Pod JSON, HTML summary)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from intelliaide.coe.step9_export.chronology_exports import (
    CHRONOLOGY_RA_PODS_JSON_NAME,
    build_ra_pods_document,
    write_coe_json,
)
from intelliaide.coe.step9_export.html_report import (
    CHRONOLOGY_HTML_NAME,
    export_coe_chronology_html,
)


def run(document: dict, cfg: dict) -> Dict[str, Any]:
    """Write optional derived reports from step 7 JSON payload.

    Config: ``step9_reports`` (``export_html``, ``export_ra_pods_json``,
    ``html_kind``, ``html_samples``, ``html_title``).

    Context (optional): ``cfg["_report_context"]`` with ``session_id``,
    ``source_name``, ``json_source_path`` (defaults from pipeline output_dir).
    """
    if not isinstance(document, dict):
        raise ValueError("document must be a dict")

    step9 = cfg.get("step9_reports")
    if step9 is None:
        # Back-compat: before the summary step existed this block was
        # configured under ``step8_reports``.
        step9 = cfg.get("step8_reports", {})
    output_dir = Path(cfg.get("pipeline", {}).get("output_dir", "output/"))
    output_dir.mkdir(parents=True, exist_ok=True)
    ctx = cfg.get("_report_context") or {}

    export_html = bool(step9.get("export_html", True))
    export_ra_pods = bool(step9.get("export_ra_pods_json", True))

    json_source = Path(
        ctx.get("json_source_path") or output_dir / "chronology_chains.json"
    )
    session_id = str(ctx.get("session_id") or "export")
    source_name = str(ctx.get("source_name") or f"Session {session_id}")

    result: Dict[str, Any] = {}

    if export_ra_pods:
        ra_pods_path = output_dir / CHRONOLOGY_RA_PODS_JSON_NAME
        ra_pods_data = build_ra_pods_document(document)
        write_coe_json(ra_pods_data, ra_pods_path)
        result["ra_pods_output_path"] = str(ra_pods_path)
        result["ra_pods_data"] = ra_pods_data

    if export_html:
        html_path = output_dir / CHRONOLOGY_HTML_NAME
        html_title = step9.get("html_title")
        title = html_title or f"COE chronology — {session_id}"
        generated_at = None
        meta = document.get("metadata")
        if isinstance(meta, dict):
            generated_at = meta.get("generated_at")
        export_coe_chronology_html(
            document,
            html_path,
            kind=str(step9.get("html_kind", "all")),
            samples=int(step9.get("html_samples", 2)),
            title=str(title),
            generated_at=str(generated_at) if generated_at else None,
            source_name=source_name,
            json_source_path=json_source,
        )
        result["html_output_path"] = str(html_path)

    return result
