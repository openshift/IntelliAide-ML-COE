"""Branch selection and cluster-state wiring in the COE pipeline.

The library pins hybrid + sequence_mining by default; branches remain
selectable via config.
"""

import pytest

from intelliaide.coe.pipeline import (
    DEFAULT_STEP4_METHOD,
    DEFAULT_STEP6_METHOD,
    STEP4_BRANCHES,
    STEP6_BRANCHES,
    _load_branch,
    load_default_coe_config,
    run_cluster_state,
)


def test_all_upstream_branches_are_registered():
    assert set(STEP4_BRANCHES) == {"drain3", "hdbscan", "hybrid"}
    assert set(STEP6_BRANCHES) == {"sequence_mining"}


@pytest.mark.parametrize("method", ["drain3", "hybrid"])
def test_step4_branches_load_and_expose_run(method):
    """drain3 and hybrid need only the core drain3 dependency."""
    module = _load_branch(method, STEP4_BRANCHES, "step4_cluster")
    assert callable(module.run)


@pytest.mark.parametrize("method", ["sequence_mining"])
def test_step6_branches_load_and_expose_run(method):
    module = _load_branch(method, STEP6_BRANCHES, "step6_chains")
    assert callable(module.run)


def test_unknown_branch_names_the_valid_options():
    with pytest.raises(ValueError) as excinfo:
        _load_branch("nope", STEP4_BRANCHES, "step4_cluster")
    message = str(excinfo.value)
    assert "nope" in message
    assert "hybrid" in message


def test_defaults_are_hybrid_and_sequence_mining():
    cfg = load_default_coe_config()
    assert cfg["step4_cluster"]["method"] == DEFAULT_STEP4_METHOD == "hybrid"
    assert cfg["step6_chains"]["method"] == DEFAULT_STEP6_METHOD == "sequence_mining"


def test_markov_branch_is_gone():
    """Selecting the removed branch fails fast with a clear error."""
    with pytest.raises(ValueError) as excinfo:
        _load_branch("markov", STEP6_BRANCHES, "step6_chains")
    assert "markov" in str(excinfo.value)
    assert "sequence_mining" in str(excinfo.value)


def test_packaged_config_enables_cluster_state():
    cfg = load_default_coe_config()
    assert cfg["cluster_state"]["enabled"] is True
    assert "Node" in cfg["step2_features"]["cluster_scoped_kinds"]


def test_cluster_state_can_be_disabled():
    cfg = {"cluster_state": {"enabled": False}}
    assert run_cluster_state(cfg, [{"_source_file": "/nowhere/events.yaml"}]) == []
    assert "_cluster_state_report" not in cfg


def test_cluster_state_absent_is_reported_not_raised(tmp_path):
    """A must-gather without cluster-scoped-resources/ must not abort."""
    events = tmp_path / "namespaces" / "ns" / "core" / "events.yaml"
    events.parent.mkdir(parents=True)
    events.write_text("items: []\n", encoding="utf-8")

    cfg = {"cluster_state": {"enabled": True}}
    assert run_cluster_state(cfg, [{"_source_file": str(events)}]) == []
    assert cfg["_cluster_state_report"] == {"found": False}
