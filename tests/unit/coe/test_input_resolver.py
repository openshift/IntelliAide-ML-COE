"""Tests for COE must-gather input resolution."""

from pathlib import Path

import pytest

from intelliaide.coe.ingress import resolve_coe_input
from intelliaide.coe.ingress.mg_root import events_glob_for_mg_root, find_mg_root


@pytest.fixture
def minimal_mg_root(tmp_path):
    events = tmp_path / "namespaces" / "test-ns" / "core" / "events.yaml"
    events.parent.mkdir(parents=True)
    events.write_text(
        "apiVersion: v1\nkind: EventList\nitems: []\n",
        encoding="utf-8",
    )
    return tmp_path


def test_find_mg_root_direct(minimal_mg_root):
    assert find_mg_root(minimal_mg_root) == minimal_mg_root.resolve()


def test_events_glob_for_mg_root(minimal_mg_root):
    pattern = events_glob_for_mg_root(minimal_mg_root)
    assert "namespaces" in pattern
    assert "events.yaml" in pattern


def test_resolve_coe_input_mg_directory(minimal_mg_root):
    pattern = resolve_coe_input(str(minimal_mg_root))
    assert "namespaces" in pattern and "*" in pattern


def test_resolve_coe_input_single_file():
    sample = (
        Path(__file__).resolve().parents[2] / "fixtures" / "coe" / "sample_events.yaml"
    )
    resolved = resolve_coe_input(str(sample))
    assert resolved == str(sample)


def test_resolve_coe_input_invalid_directory(tmp_path):
    empty = tmp_path / "not-mg"
    empty.mkdir()
    with pytest.raises(ValueError, match="not a must-gather root"):
        resolve_coe_input(str(empty))


def test_resolve_coe_input_yaml_folder(tmp_path):
    folder = tmp_path / "events"
    folder.mkdir()
    (folder / "a.yaml").write_text(
        "apiVersion: v1\nkind: EventList\nitems: []\n",
        encoding="utf-8",
    )
    pattern = resolve_coe_input(str(folder))
    assert pattern.endswith("*.yaml")
    assert "events" in pattern
