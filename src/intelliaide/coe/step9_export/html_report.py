"""Offline COE chronology HTML report (stdlib only)."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import urlsplit

from intelliaide.coe.entity_keys import kind_from_entity_key

CHRONOLOGY_HTML_NAME = "chronology_report.html"

TIERS = ("requires_attention", "investigate", "normal")
LABELS = {
    "requires_attention": "Requires attention (RA)",
    "investigate": "Investigate",
    "normal": "Normal",
}

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f5f7f8;color:#203342;
font:15px/1.55 Arial,sans-serif}.page{max-width:1180px;margin:auto;padding:36px 30px}
h1{font-size:32px;line-height:1.2;margin:6px 0 15px}h2{font-size:23px;margin:30px 0 12px}
h3{font-size:17px;line-height:1.4;margin:0;overflow-wrap:anywhere}p{margin:10px 0}
header{border-bottom:2px solid #153749;padding-bottom:21px}.eyebrow{font-size:12px;
letter-spacing:1px;color:#55717e;text-transform:uppercase}.muted,.meta{color:#586e7c}
.meta{font-size:12px;margin-top:5px;overflow-wrap:anywhere}.metrics{display:flex;
gap:35px;flex-wrap:wrap;margin:20px 0}.metric strong{font-size:28px;display:block}
.metric span{font-size:13px}.nav{display:flex;flex-wrap:wrap;gap:10px 23px;margin:19px 0}
a{color:#146b7e;text-underline-offset:3px}.context{max-width:1080px}.scenario,.pod{
background:white;border:1px solid #d8e0e5;padding:17px 19px;margin:12px 0;
break-inside:avoid}.podhead{display:grid;grid-template-columns:1fr auto;gap:14px}
.tier{font-size:12px;font-weight:bold}.ra{color:#a42c36}.investigate{color:#8b610c}
.normal{color:#14665d}.chain{display:flex;flex-wrap:wrap;gap:5px;align-items:center;
font-size:12px;margin:10px 0}.step{padding:3px 6px;background:#f1f5f7;
border-bottom:2px solid #9cb3bc}.warn{background:#fff3ef;border-bottom-color:#bc654f}
.derived{border-bottom-style:dashed;font-style:italic}
.arrow{color:#718b97}.evidence{font-size:13px;color:#455f6e;overflow-wrap:anywhere}
.note{background:#eaf1f4;padding:11px 15px;font-size:13px}.guide li{margin:9px 0}
code{font:12px Consolas,monospace;overflow-wrap:anywhere}.detail{width:100%;
border-collapse:collapse;font-size:12px;margin-top:12px}.detail th{text-align:left;
font-weight:normal;color:#536575}.detail td,.detail th{padding:6px 5px;
border-bottom:1px solid #dde5e9;vertical-align:top}.sources{font-size:12px;
overflow-wrap:anywhere}footer{font-size:12px;color:#647885;margin-top:25px;
border-top:1px solid #ccd8df;padding-top:13px}section{scroll-margin-top:20px}
@media(max-width:700px){.page{padding:24px 15px}.podhead{grid-template-columns:1fr}}
@media print{@page{size:A4;margin:12mm}body{background:white;font-size:11px}
.page{padding:0}.nav{display:none}h1{font-size:25px}h2{font-size:18px}
.pod,.scenario{padding:11px 12px}.chain,.meta,.detail{font-size:10px}}
"""


class CoeReportError(ValueError):
    """Invalid COE document or report options."""


ReportError = CoeReportError


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def link(url: str, label: str) -> str:
    if not isinstance(url, str):
        raise CoeReportError("Reference URLs must be strings")
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise CoeReportError(f"Invalid reference URL: {url!r}") from exc
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise CoeReportError(f"Reference URL must use http(s): {url!r}")
    if any(ord(c) < 32 for c in url):
        raise CoeReportError("Reference URL contains a control character")
    return (
        f'<a href="{esc(url)}" target="_blank" '
        f'rel="noopener noreferrer">{esc(label)}</a>'
    )


def read_json(path: Path) -> dict:
    def reject_constant(value: Any) -> None:
        raise CoeReportError(f"Non-finite JSON value {value!r} in {path.name}")

    def unique_keys(pairs: list) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                raise CoeReportError(f"Duplicate JSON key {key!r} in {path.name}")
            result[key] = value
        return result

    try:
        return json.loads(
            path.read_text(encoding="utf-8-sig"),
            parse_constant=reject_constant,
            object_pairs_hook=unique_keys,
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CoeReportError(f"Cannot read {path}: {exc}") from exc


def string_list(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
        raise CoeReportError(f"{name} must be a list of strings")
    return value


def validate_coe_document(document: dict, source: str) -> list[str]:
    """Validate tiered COE JSON; omitted tiers remain unknown, not zero."""
    if not isinstance(document, dict) or not any(t in document for t in TIERS):
        raise CoeReportError(
            f"{source}: expected at least one tier: {', '.join(TIERS)}"
        )
    metadata = document.get("metadata", {})
    if not isinstance(metadata, dict):
        raise CoeReportError(f"{source}: metadata must be an object")
    warnings: list[str] = []
    seen: set[str] = set()
    for tier in TIERS:
        if tier not in document:
            warnings.append(
                f"{source}: {tier} tier was not supplied; its contents are unknown."
            )
            continue
        entries = document[tier]
        if not isinstance(entries, dict):
            raise CoeReportError(f"{source}: {tier} must map entity keys to objects")
        for key, record in entries.items():
            if not isinstance(key, str) or not key or not isinstance(record, dict):
                raise CoeReportError(f"{source}: invalid entity record in {tier}")
            if key in seen:
                raise CoeReportError(f"{source}: {key} appears in multiple tiers")
            seen.add(key)
            if record.get("severity", tier) != tier:
                raise CoeReportError(
                    f"{source}: {key} severity conflicts with its enclosing tier"
                )
            if "chain" not in record:
                warnings.append(f"{source}: {key} has no exported chain.")
            if not isinstance(record.get("chain", []), list):
                raise CoeReportError(f"{source}: {key}.chain must be a list")
            for index, step in enumerate(record.get("chain", [])):
                where = f"{source}: {key}.chain[{index}]"
                if not isinstance(step, dict) or not isinstance(
                    step.get("reason"), str
                ):
                    raise CoeReportError(
                        f"{where}: expected an object with a string reason"
                    )
                for field in (
                    "first_seen",
                    "last_seen",
                    "event_type",
                    "sample_message",
                ):
                    if (
                        field in step
                        and step[field] is not None
                        and not isinstance(step[field], str)
                    ):
                        raise CoeReportError(
                            f"{where}.{field} must be a string or null"
                        )
                if (
                    "hard_failure" in step
                    and step["hard_failure"] is not None
                    and not isinstance(step["hard_failure"], bool)
                ):
                    raise CoeReportError(
                        f"{where}.hard_failure must be a boolean or null"
                    )
                if "total_count" in step:
                    count = step["total_count"]
                    if (
                        isinstance(count, bool)
                        or not isinstance(count, (int, float))
                        or not math.isfinite(count)
                        or count < 0
                    ):
                        raise CoeReportError(
                            f"{where}.total_count must be a finite nonnegative number"
                        )
            for field in ("warning_reasons", "suppressed_warning_reasons"):
                if field in record:
                    string_list(record[field], f"{source}: {key}.{field}")
        declared = metadata.get(tier + "_count")
        if declared is not None and declared != len(entries):
            warnings.append(
                f"{source}: metadata reports {declared} {tier}, but "
                f"{len(entries)} records were supplied. The export may be filtered."
            )
    if all(t in document for t in TIERS):
        actual = sum(len(document[t]) for t in TIERS)
        if metadata.get("total_entities", actual) != actual:
            warnings.append(
                f"{source}: total_entities differs from the {actual} included records."
            )
    return warnings


validate_document = validate_coe_document


def document_digest(document: dict) -> str:
    payload = json.dumps(document, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class Scenario:
    id: str
    name: str
    path: Path
    config: dict
    document: dict
    warnings: list[str]
    content_digest: Optional[str] = None


def scenario_from_document(
    document: dict,
    *,
    source_name: str = "COE export",
    json_source_path: Optional[Union[str, Path]] = None,
) -> Scenario:
    """Build a single-scenario view from an in-memory COE document."""
    warnings = validate_coe_document(document, source_name)
    path = (
        Path(json_source_path) if json_source_path else Path("chronology_chains.json")
    )
    digest = None
    if path.is_file():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        digest = document_digest(document)
    return Scenario(
        id="export",
        name=source_name,
        path=path,
        config={
            "description": (
                "Snapshot produced by intelliaide.build_coe_chronology "
                "(Chronology of Events pipeline)."
            ),
        },
        document=document,
        warnings=warnings,
        content_digest=digest,
    )


def load_scenarios(config: dict, base: Path, inputs: list[Path]) -> list[Scenario]:
    if not isinstance(config, dict):
        raise CoeReportError("Configuration must be a JSON object")
    specs = config.get("scenarios", [])
    if not isinstance(specs, list) or any(not isinstance(s, dict) for s in specs):
        raise CoeReportError("scenarios must be a list of objects")
    if any(not isinstance(s.get("input"), str) or not s["input"] for s in specs):
        raise CoeReportError("Each configured scenario requires a nonempty input path")
    if inputs:
        by_name = {Path(s.get("input", "")).name: s for s in specs}
        specs = [
            {**by_name.get(path.name, {}), "input": str(path.resolve())}
            for path in inputs
        ]
    if not specs:
        raise CoeReportError(
            "Provide --input JSON files or a config containing scenarios"
        )
    result: list[Scenario] = []
    ids: set[str] = set()
    for spec in specs:
        if not isinstance(spec.get("input"), str) or not spec["input"]:
            raise CoeReportError("Each scenario requires a nonempty input path")
        path = Path(spec["input"])
        if not path.is_absolute():
            path = base / path
        sid = spec.get("id", path.stem)
        if not isinstance(sid, str) or not sid or sid in ids:
            raise CoeReportError("Scenario IDs must be nonempty and unique")
        ids.add(sid)
        name = spec.get("name", sid)
        if not isinstance(name, str):
            raise CoeReportError("Scenario name must be a string")
        document = read_json(path)
        warnings = validate_coe_document(document, name)
        target = spec.get("target_entity")
        if target and not any(target in document.get(t, {}) for t in TIERS):
            warnings.append(
                f"{name}: configured target {target} was not present in this export."
            )
        result.append(
            Scenario(
                sid,
                name,
                path,
                spec,
                document,
                warnings,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        )
    return result


def annotation(scenario: Scenario, key: str, record: dict) -> dict:
    ann = dict(scenario.config.get("entity_annotations", {}).get(key, {}))
    for field in ("namespace", "cluster", "uid", "uids"):
        if field in record:
            ann[field] = record[field]
    for field in ("namespace", "cluster", "uid"):
        if field in ann and not isinstance(ann[field], str):
            raise CoeReportError(f"{key}: {field} must be a string")
    if "uids" in ann:
        string_list(ann["uids"], f"{key}.uids")
    return ann


def gather(scenarios: list[Scenario], tier: str, kind: str = "all") -> list[dict]:
    groups: dict[str, dict] = {}
    for scenario in scenarios:
        for key, record in scenario.document.get(tier, {}).items():
            if kind != "all" and kind_from_entity_key(key) != kind:
                continue
            ann = annotation(scenario, key, record)
            signature = json.dumps(
                [key, ann, record], sort_keys=True, ensure_ascii=True, default=str
            )
            if signature not in groups:
                groups[signature] = {
                    "key": key,
                    "record": record,
                    "annotations": ann,
                    "scenarios": [],
                    "target": False,
                }
            group = groups[signature]
            group["scenarios"].append(scenario)
            group["target"] |= key == scenario.config.get("target_entity")
    return sorted(
        groups.values(),
        key=lambda g: (
            not g["target"],
            g["key"],
            ",".join(s.id for s in g["scenarios"]),
        ),
    )


# Kinds sourced from cluster-scoped resource files. These are few per
# archive (one version, a handful of nodes and pools) but describe
# cluster-wide state, so they are listed in full rather than sampled --
# otherwise they are lost among thousands of namespaced records.
CLUSTER_STATE_KINDS = (
    "Node",
    "ClusterVersion",
    "ClusterOperator",
    "MachineConfigPool",
)


def gather_cluster_state(
    scenarios: list[Scenario],
    kind: str = "all",
) -> list[tuple[str, dict]]:
    """Collect every cluster-scoped entity across all tiers, in full.

    Returns (tier, group) pairs ordered by kind, then severity, then key,
    so the timeline reads the same way for any given input.
    """
    if kind != "all" and kind not in CLUSTER_STATE_KINDS:
        return []

    wanted = (kind,) if kind != "all" else CLUSTER_STATE_KINDS
    collected: list[tuple[str, dict]] = []
    for tier in TIERS:
        for group in gather(scenarios, tier):
            if kind_from_entity_key(group["key"]) in wanted:
                collected.append((tier, group))

    tier_rank = {name: index for index, name in enumerate(TIERS)}
    kind_rank = {name: index for index, name in enumerate(CLUSTER_STATE_KINDS)}
    return sorted(
        collected,
        key=lambda item: (
            kind_rank.get(kind_from_entity_key(item[1]["key"]), len(kind_rank)),
            tier_rank.get(item[0], len(tier_rank)),
            item[1]["key"],
        ),
    )


# Step 1's cluster-state parser anchors the version in the upgrade reasons
# (ClusterUpgradeStarted_4.19.18) so template mining keeps upgrades apart;
# the report reuses that convention to pair start and completion steps.
_UPGRADE_STEP_RE = re.compile(
    r"^ClusterUpgrade(?P<phase>Started|Completed|Partial)_(?P<version>\d.+)$"
)


def upgrade_history_rows(scenarios: list[Scenario]) -> list[dict]:
    """Derive upgrade-history rows from ClusterVersion chain steps.

    Each row pairs ``ClusterUpgradeStarted_<version>`` with its
    ``ClusterUpgradeCompleted_<version>`` / ``ClusterUpgradePartial_<version>``
    step. A version with no completion step never finished (in flight or
    abandoned) and renders an empty completion cell. Newest first.
    """
    rows: dict[str, dict] = {}
    for scenario in scenarios:
        for tier in TIERS:
            for key, record in scenario.document.get(tier, {}).items():
                if kind_from_entity_key(key) != "ClusterVersion":
                    continue
                for step in record.get("chain", []):
                    match = _UPGRADE_STEP_RE.match(str(step.get("reason", "")))
                    if not match:
                        continue
                    version = match.group("version")
                    row = rows.setdefault(
                        version,
                        {
                            "version": version,
                            "state": "",
                            "started": "",
                            "completed": "",
                        },
                    )
                    if match.group("phase") == "Started":
                        row["started"] = row["started"] or str(
                            step.get("first_seen") or ""
                        )
                    else:
                        row["state"] = match.group("phase")
                        row["completed"] = row["completed"] or str(
                            step.get("first_seen") or ""
                        )
    return sorted(
        rows.values(),
        key=lambda row: row["started"] or row["completed"] or "",
        reverse=True,
    )


def _upgrade_history_html(rows: list[dict]) -> str:
    parts = [
        '<table class="detail"><thead><tr><th>Version</th><th>State</th>'
        "<th>Started</th><th>Completed</th></tr></thead><tbody>"
    ]
    for row in rows:
        started = time_label(row["started"]) if row["started"] else "—"
        completed = time_label(row["completed"]) if row["completed"] else "—"
        parts.append(
            f"<tr><td>{esc(row['version'])}</td>"
            f"<td>{esc(row['state'] or 'In progress')}</td>"
            f"<td>{esc(started)}</td><td>{esc(completed)}</td></tr>"
        )
    parts.append("</tbody></table>")
    return "".join(parts)


def select_samples(groups: list[dict], count: int, tier: str) -> list[dict]:
    def priority(group: dict) -> tuple:
        record = group["record"]
        clean = (
            bool(record.get("chain"))
            and not record.get("suppressed_warning_reasons")
            and not any(
                step.get("event_type") == "Warning" or step.get("hard_failure")
                for step in record.get("chain", [])
            )
        )
        return (
            tier == "normal" and not clean,
            group["key"],
            ",".join(s.id for s in group["scenarios"]),
        )

    return sorted(groups, key=priority)[:count]


def time_label(value: Any) -> str:
    if not value:
        return "not supplied"
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return str(value).replace("T", " ") + " (offset unspecified)"
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        return str(value) + " (unparsed)"


def _pipeline_metadata_html(metadata: dict) -> str:
    if not metadata:
        return ""
    parts = ['<div class="note"><strong>Pipeline export metadata</strong><ul>']
    for key in (
        "generated_at",
        "total_entities",
        "total_chain_steps",
        "requires_attention_count",
        "investigate_count",
        "normal_count",
        "superseded_siblings_count",
    ):
        if key in metadata:
            parts.append(f"<li>{esc(key.replace('_', ' '))}: {esc(metadata[key])}</li>")
    cfg = metadata.get("config")
    if isinstance(cfg, dict):
        flags = []
        for flag in (
            "include_investigate",
            "include_normal",
            "suppress_recovered_hard_failures",
            "suppress_superseded_siblings",
        ):
            if flag in cfg:
                flags.append(f"{flag}={cfg[flag]}")
        if flags:
            parts.append("<li>Step 7 options: " + esc(", ".join(flags)) + "</li>")
        rules = cfg.get("severity_rules")
        if isinstance(rules, dict):
            parts.append(
                "<li>Severity rule sets are recorded in chronology_chains.json "
                "metadata.config.severity_rules (not re-evaluated here).</li>"
            )
    parts.append("</ul></div>")
    return "".join(parts)


def render_pod(group: dict, tier: str, detailed: bool = False) -> str:
    key, record, ann = group["key"], group["record"], group["annotations"]
    css = "ra" if tier == "requires_attention" else tier
    body = [
        f'<article class="pod"><div class="podhead"><h3>{esc(key)}</h3>',
        f'<span class="tier {css}">{esc(LABELS[tier])}</span></div>',
        '<div class="meta">Scenario(s): '
        + esc(", ".join(s.name for s in group["scenarios"]))
        + " / Namespace: "
        + esc(ann.get("namespace") or "not supplied")
        + "</div>",
    ]
    uids = set(ann.get("uids", [])) | ({ann["uid"]} if ann.get("uid") else set())
    if len(uids) > 1:
        body.append(
            f'<p class="meta">Identity caveat: this exported record spans '
            f"{len(uids)} distinct object UIDs.</p>"
        )
    if record.get("warning_reasons"):
        body.append(
            '<p class="evidence"><strong>Actionable reasons:</strong> '
            + esc(", ".join(record["warning_reasons"]))
            + "</p>"
        )
    steps = record.get("chain", [])
    if any(s.get("synthetic") for s in steps):
        approximate = sum(1 for s in steps if s.get("confidence") == "approximate")
        note = (
            "Steps marked ~ are derived from cluster-scoped resource state "
            "rather than recorded events."
        )
        if approximate:
            note += (
                f" {approximate} of them are approximate: those files capture "
                "current state only, so the timestamp is the most recent "
                "transition and earlier ones may be absent."
            )
        body.append(f'<p class="meta">{esc(note)}</p>')
    if steps:
        body.append('<div class="chain">')
        for index, step in enumerate(steps):
            if index:
                body.append('<span class="arrow">&#8594;</span>')
            label = step["reason"]
            count = step.get("total_count")
            if count is not None and count != 1:
                label += f" ×{count:g}"
            tip = (
                f"{time_label(step.get('first_seen'))} to "
                f"{time_label(step.get('last_seen'))}; "
                f"Event type: {step.get('event_type') or 'not supplied'}; "
                f"Event count: {count if count is not None else 'not supplied'}"
            )
            style = "step warn" if step.get("event_type") == "Warning" else "step"
            # A hard-failure reason is a failure even when Kubernetes
            # reported it with type Normal (e.g. image-pull BackOff).
            if step.get("hard_failure"):
                style = "step warn"
                tip += "; hard-failure reason"
            # Derived rows are marked so a value inferred from a snapshot
            # is never read as an observed transition.
            if step.get("synthetic"):
                confidence = step.get("confidence") or "derived"
                label = "~ " + label
                style += " derived"
                tip += f"; Source: cluster-scoped resource state ({confidence})"
                if confidence == "approximate":
                    tip += (
                        "; the collected files hold current state only, so "
                        "this is the latest transition, not full history"
                    )
            body.append(f'<span class="{style}" title="{esc(tip)}">{esc(label)}</span>')
        body.append("</div>")
    else:
        body.append('<p class="meta">No event chain was supplied for this entry.</p>')
    if detailed and steps:
        body.append(
            '<table class="detail"><thead><tr><th>Event reason</th>'
            "<th>First / last observed</th><th>Event count</th></tr></thead><tbody>"
        )
        for step in steps:
            body.append(
                f"<tr><td>{esc(step['reason'])}</td><td>"
                f"{esc(time_label(step.get('first_seen')))}<br>"
                f"{esc(time_label(step.get('last_seen')))}</td><td>"
                f"{esc(step.get('total_count', 'not supplied'))}</td></tr>"
            )
        body.append("</tbody></table>")
    actionable = set(record.get("warning_reasons", []))
    shown: set[str] = set()
    for step in steps:
        reason = step["reason"]
        if reason in actionable and reason not in shown and step.get("sample_message"):
            msg = " ".join(step["sample_message"].split())
            if len(msg) > 280:
                msg = msg[:280] + "…"
            body.append(
                f'<p class="evidence"><strong>{esc(reason)} evidence:</strong> {esc(msg)}</p>'
            )
            shown.add(reason)
    if record.get("suppressed_warning_reasons"):
        body.append(
            '<p class="meta">Suppressed in supplied output: '
            + esc(", ".join(record["suppressed_warning_reasons"]))
            + "</p>"
        )
    if record.get("superseded_by"):
        body.append(
            '<p class="meta">Superseded by, as supplied: '
            + esc(record["superseded_by"])
            + "</p>"
        )
    body.append("</article>")
    return "".join(body)


def render_coe_chronology_html(
    document: dict,
    *,
    title: Optional[str] = None,
    kind: str = "all",
    samples: int = 2,
    generated_at: Optional[str] = None,
    source_name: str = "COE export",
    json_source_path: Optional[Union[str, Path]] = None,
    notes: Optional[list[str]] = None,
) -> str:
    """Render HTML string from a COE chronology document."""
    if samples < 0:
        raise CoeReportError("Sample count must be nonnegative")
    if not isinstance(document, dict):
        raise CoeReportError("COE document must be a JSON object")
    scenario = scenario_from_document(
        document,
        source_name=source_name,
        json_source_path=json_source_path,
    )
    config: dict = {
        "title": title or "COE chronology report",
        "notes": notes or [],
    }
    return render_report(
        [scenario],
        config,
        samples=samples,
        kind=kind,
        generated_at=generated_at,
    )


def render_report(
    scenarios: list[Scenario],
    config: dict,
    samples: int = 2,
    kind: str = "all",
    generated_at: str | None = None,
) -> str:
    if samples < 0:
        raise CoeReportError("Sample count must be nonnegative")
    title = config.get("title", "COE chronology report")
    if not isinstance(title, str):
        raise CoeReportError("title must be a string")
    notes = string_list(config.get("notes", []), "notes")
    repository = config.get("repository_url")
    cluster_state = gather_cluster_state(scenarios, kind)
    # Cluster-scoped entities get their own unsampled section, so they are
    # held out of the tier sections below to avoid listing them twice.
    cluster_state_keys = {group["key"] for _tier, group in cluster_state}

    def _without_cluster_state(groups: list[dict]) -> list[dict]:
        return [g for g in groups if g["key"] not in cluster_state_keys]

    ra = _without_cluster_state(gather(scenarios, "requires_attention", kind))
    inv = select_samples(
        _without_cluster_state(gather(scenarios, "investigate", kind)),
        samples,
        "investigate",
    )
    normal = select_samples(
        _without_cluster_state(gather(scenarios, "normal", kind)),
        samples,
        "normal",
    )
    cluster_state_ra = sum(
        1 for tier, _g in cluster_state if tier == "requires_attention"
    )
    # RA totals span both sections: RA cluster-scoped entities are rendered
    # under "Node and cluster state", so counting only `ra` would undercount.
    unique_keys = {group["key"] for group in ra} | {
        group["key"] for tier, group in cluster_state if tier == "requires_attention"
    }
    generated_at = generated_at or datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )
    meta_block = _pipeline_metadata_html(
        scenarios[0].document.get("metadata", {}) if scenarios else {}
    )
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f'<title>{esc(title)}</title><style>{CSS}</style></head><body><main class="page">',
        f'<header><div class="eyebrow">Chronology of Events</div><h1>{esc(title)}</h1>',
        '<p class="muted">All supplied RA entries in the selected resource scope, '
        "with samples of investigate and normal. Shared identical records appear once.</p>",
        f'<div class="metrics"><div class="metric"><strong>{len(unique_keys)}</strong>'
        "<span>distinct exported RA entity keys</span></div>",
        f'<div class="metric"><strong>{len(ra) + cluster_state_ra}</strong>'
        "<span>RA record variants displayed</span></div>",
        f'<div class="metric"><strong>{len(scenarios)}</strong>'
        "<span>input snapshots</span></div>",
        f'<div class="metric"><strong>{len(inv) + len(normal)}</strong>'
        "<span>sample records displayed</span></div></div>",
        meta_block,
        "</header>",
        '<nav class="nav" aria-label="Contents"><a href="#context">Context</a>'
        '<a href="#read">How to read</a>'
        + (
            '<a href="#infrastructure-events">Infrastructure events</a>'
            if cluster_state
            else ""
        )
        + '<a href="#ra">Requires attention</a>'
        '<a href="#investigate">Investigate samples</a><a href="#normal">Normal samples</a>'
        '<a href="#sources">Sources and limits</a></nav>',
        '<section id="context" class="context"><h2>What this report shows</h2>',
        "<p>COE means <strong>Chronology of Events</strong>. "
        "This is a historical snapshot of supplied JSON results, not a live cluster view. "
        "The generator formats existing classifications and histories. "
        "It does not run an ML model or reclassify severity.</p>",
        f"<p><strong>Resource scope:</strong> {esc(kind)}.</p>",
    ]
    if repository:
        out.append(
            "<p><strong>Scenario repository:</strong> "
            + link(repository, repository)
            + "</p>"
        )
    for scenario in scenarios:
        spec, doc = scenario.config, scenario.document
        out.append(f'<section class="scenario"><h3>{esc(scenario.name)}</h3>')
        out.append(
            "<p>"
            + esc(spec.get("description") or "No scenario description was supplied.")
            + "</p>"
        )
        counts = [
            f"{len(doc[t])} {LABELS[t].lower()}" if t in doc else f"{t}: not supplied"
            for t in TIERS
        ]
        out.append(
            "<p><strong>Records included in this export:</strong> "
            + esc(", ".join(counts))
            + ".</p>"
        )
        out.append("</section>")
    out.append("</section>")
    out.append(
        '<section id="read"><h2>How to read the histories</h2><ul class="guide">'
        "<li><strong>RA:</strong> requires attention according to the supplied rules.</li>"
        "<li><strong>Investigate / Normal:</strong> per supplied COE severity policy.</li>"
        "<li><strong>Order:</strong> chips preserve the exported sequence.</li>"
        "<li><strong>Red chips:</strong> Warning-type events or reasons marked "
        "hard failure — some, like image-pull back-offs, are recorded by "
        "Kubernetes with event type Normal.</li>"
        "<li><strong>Steps marked ~:</strong> derived from cluster-scoped "
        "resource state rather than recorded events.</li>"
        "</ul></section>"
    )
    if cluster_state:
        grouped: dict[str, list[tuple[str, dict]]] = {}
        for tier, group in cluster_state:
            grouped.setdefault(kind_from_entity_key(group["key"]), []).append(
                (tier, group)
            )
        upgrades = (
            upgrade_history_rows(scenarios) if kind in ("all", "ClusterVersion") else []
        )
        out.append(
            '<section id="infrastructure-events"><h2>Infrastructure events</h2>'
            '<p class="muted">Nodes, upgrade history, operator and '
            "MachineConfigPool state, listed in full rather than sampled. "
            "Entries combine collected events with the cluster-scoped "
            "resource snapshots, which record current state only: a step "
            "marked approximate is the most recent transition and earlier "
            "ones may be absent, and snapshot files redacted by the "
            "collector contribute nothing.</p>"
        )
        version_entries = grouped.get("ClusterVersion", [])
        if version_entries or upgrades:
            out.append("<h3>Upgrade history</h3>")
            if upgrades:
                out.append(_upgrade_history_html(upgrades))
            for tier, group in version_entries:
                out.append(render_pod(group, tier, detailed=group["target"]))
        for heading, kind_name in (
            ("Nodes", "Node"),
            ("Cluster operators", "ClusterOperator"),
            ("Machine config pools", "MachineConfigPool"),
        ):
            out.append(f"<h3>{heading}</h3>")
            entries = grouped.get(kind_name, [])
            if not entries:
                out.append(f"<p>No {kind_name} entries in this export.</p>")
                continue
            for tier, group in entries:
                out.append(render_pod(group, tier, detailed=group["target"]))
        out.append("</section>")
    for tier, groups in (
        ("requires_attention", ra),
        ("investigate", inv),
        ("normal", normal),
    ):
        anchor = "ra" if tier == "requires_attention" else tier
        heading = (
            "Requires attention: all entries in scope"
            if tier == "requires_attention"
            else LABELS[tier] + ": selected samples"
        )
        out.append(f'<section id="{anchor}"><h2>{heading}</h2>')
        if tier != "requires_attention":
            out.append(f'<p class="muted">Up to {samples} deterministic samples.</p>')
        if not groups:
            out.append("<p>No records to display in this section.</p>")
        for group in groups:
            out.append(render_pod(group, tier, detailed=group["target"]))
        out.append("</section>")
    out.append('<section id="sources" class="sources"><h2>Sources and limits</h2>')
    warnings = [warning for scenario in scenarios for warning in scenario.warnings]
    if warnings:
        out.append('<div class="note"><strong>Input completeness notes</strong><ul>')
        out.extend(f"<li>{esc(w)}</li>" for w in warnings)
        out.append("</ul></div>")
    if notes:
        out.append("<ul>")
        out.extend(f"<li>{esc(note)}</li>" for note in notes)
        out.append("</ul>")
    out.append("<ul>")
    for scenario in scenarios:
        digest = scenario.content_digest
        if digest is None:
            if scenario.path.is_file():
                digest = hashlib.sha256(scenario.path.read_bytes()).hexdigest()
            else:
                digest = document_digest(scenario.document)
        out.append(
            f"<li><strong>{esc(scenario.name)}:</strong> {esc(scenario.path.name)}"
            f"<br>SHA-256: <code>{digest}</code></li>"
        )
    out.append(
        "</ul><p>All displayed labels and histories come from the supplied JSON. "
        "This file embeds its styles and displayed data, uses no JavaScript, "
        "and opens offline.</p></section>"
        f"<footer>Generated {esc(generated_at)}. intelliaide COE HTML report.</footer>"
        "</main></body></html>"
    )
    return "".join(out)


def export_coe_chronology_html(
    coe_document: dict,
    output_path: Union[str, Path],
    *,
    kind: str = "all",
    samples: int = 2,
    title: Optional[str] = None,
    generated_at: Optional[str] = None,
    source_name: str = "COE export",
    json_source_path: Optional[Union[str, Path]] = None,
) -> str:
    """Validate document, render HTML, and write atomically to output_path."""
    output_path = Path(output_path)
    json_path = Path(json_source_path) if json_source_path else None
    if json_path and output_path.resolve() == json_path.resolve():
        raise CoeReportError("Output must not overwrite the JSON source file")
    report = render_coe_chronology_html(
        coe_document,
        title=title,
        kind=kind,
        samples=samples,
        generated_at=generated_at,
        source_name=source_name,
        json_source_path=json_source_path,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=output_path.parent,
            prefix=".coe-report-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            stream.write(report)
        os.replace(temp_path, output_path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return str(output_path)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        nargs="+",
        type=Path,
        default=[],
        help="One or more tiered COE JSON files",
    )
    parser.add_argument(
        "--config", type=Path, help="Optional scenario JSON configuration"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Destination HTML file"
    )
    parser.add_argument(
        "--samples", type=int, default=2, help="Samples per non-RA tier"
    )
    parser.add_argument(
        "--kind",
        default="all",
        help="Resource kind to display, or all (default: all)",
    )
    parser.add_argument("--title", help="Override the report title")
    parser.add_argument(
        "--generated-at", help="Fixed timestamp label for reproducible HTML builds"
    )
    args = parser.parse_args(argv)
    temp_path = None
    try:
        config = read_json(args.config) if args.config else {}
        if not isinstance(config, dict):
            raise CoeReportError("Configuration must be a JSON object")
        if args.title:
            config["title"] = args.title
        base = args.config.resolve().parent if args.config else Path.cwd()
        if args.input and len(args.input) == 1 and not config.get("scenarios"):
            document = read_json(args.input[0])
            report = render_coe_chronology_html(
                document,
                title=config.get("title"),
                kind=args.kind,
                samples=args.samples,
                generated_at=args.generated_at,
                json_source_path=args.input[0],
            )
            inputs_resolved = {args.input[0].resolve()}
        else:
            scenarios = load_scenarios(config, base, args.input)
            inputs_resolved = {s.path.resolve() for s in scenarios}
            if args.output.resolve() in inputs_resolved | (
                {args.config.resolve()} if args.config else set()
            ):
                raise CoeReportError("Output must not overwrite an input/config file")
            report = render_report(
                scenarios, config, args.samples, args.kind, args.generated_at
            )
        if args.output.resolve() in (
            {p.resolve() for p in args.input}
            | ({args.config.resolve()} if args.config else set())
        ):
            raise CoeReportError("Output must not overwrite an input/config file")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=args.output.parent,
            prefix=".coe-report-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            stream.write(report)
        os.replace(temp_path, args.output)
        temp_path = None
        print(f"Created {args.output} ({len(report.encode('utf-8')):,} bytes)")
        return 0
    except (CoeReportError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
