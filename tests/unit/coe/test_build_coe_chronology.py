"""Tests for intelliaide.build_coe_chronology."""

import json
from pathlib import Path

import pytest

import intelliaide
from intelliaide.coe.entity_keys import kind_from_entity_key
from intelliaide.session import AnalysisSession


@pytest.fixture
def fixtures_coe_dir():
    return Path(__file__).resolve().parents[2] / "fixtures" / "coe"


@pytest.fixture
def session(tmp_path):
    return AnalysisSession(workspace=tmp_path / "ws")


def test_build_coe_chronology_sample_events(session, fixtures_coe_dir):
    sample = fixtures_coe_dir / "sample_events.yaml"
    result = intelliaide.build_coe_chronology(
        session,
        str(sample),
        output_dir=str(session.results_dir / "coe-test"),
    )

    assert "output_path" in result
    assert result["output_path"].endswith("chronology_chains.json")
    assert result["html_output_path"].endswith("chronology_report.html")
    assert result["ra_pods_output_path"].endswith("chronology_chains_ra_pods.json")
    assert Path(result["output_path"]).is_file()
    assert Path(result["html_output_path"]).is_file()
    assert Path(result["ra_pods_output_path"]).is_file()
    html_text = Path(result["html_output_path"]).read_text(encoding="utf-8")
    assert "</html>" in html_text
    assert "requires_attention" in result["data"]
    assert "metadata" in result["data"]
    assert result["summary"]["entity_count"] >= 1

    with open(result["output_path"], encoding="utf-8") as f:
        on_disk = json.load(f)
    assert on_disk == result["data"]

    ra_on_disk = json.loads(
        Path(result["ra_pods_output_path"]).read_text(encoding="utf-8")
    )
    assert ra_on_disk == result["ra_pods_data"]
    # Step 2 emits namespaced keys ("default/Pod/name#novuid"), so the slice
    # is checked on the parsed Kind segment rather than a "Pod/" prefix.
    for key in ra_on_disk.get("requires_attention", {}):
        assert kind_from_entity_key(key) == "Pod"


def test_build_coe_chronology_export_flags_off(session, fixtures_coe_dir):
    sample = fixtures_coe_dir / "sample_events.yaml"
    out_dir = session.results_dir / "coe-flags-off"
    result = intelliaide.build_coe_chronology(
        session,
        str(sample),
        output_dir=str(out_dir),
        export_html=False,
        export_ra_pods_json=False,
    )
    assert Path(result["output_path"]).is_file()
    assert "html_output_path" not in result
    assert "ra_pods_output_path" not in result
    assert not (out_dir / "chronology_report.html").exists()
    assert not (out_dir / "chronology_chains_ra_pods.json").exists()


def test_build_coe_chronology_minimal_mg(session, tmp_path):
    sample = (
        Path(__file__).resolve().parents[2] / "fixtures" / "coe" / "sample_events.yaml"
    )
    mg = tmp_path / "mg"
    events = mg / "namespaces" / "ns" / "core" / "events.yaml"
    events.parent.mkdir(parents=True)
    events.write_text(sample.read_text(encoding="utf-8"), encoding="utf-8")

    result = intelliaide.build_coe_chronology(session, str(mg))
    assert Path(result["output_path"]).exists()
    assert Path(result["html_output_path"]).exists()
    assert Path(result["ra_pods_output_path"]).exists()
    assert result["summary"]["entity_count"] >= 1
