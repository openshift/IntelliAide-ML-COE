"""Condition-scoped recovery: a warning clears only on its counter-condition.

A node can be Ready while still under memory pressure, so a later
NodeReadyTransition must not downgrade NodeMemoryPressure to normal.
"""

import pytest

from intelliaide.coe.pipeline import load_default_coe_config
from intelliaide.coe.step7_combine.combine_outputs import _classify_entity

CFG7 = {
    "hard_failure_reasons": [
        "NodeMemoryPressure",
        "NodeDiskPressure",
        "NodeNotReadyTransition",
        "ClusterOperatorDegraded",
    ],
    "happy_ending_positive_reasons": [
        "NodeReadyTransition",
        "NodeHasSufficientMemory",
        "NodeHasNoDiskPressure",
    ],
    "suppress_recovered_hard_failures": True,
}


def _chain(*steps):
    return {"chain": list(steps)}


def _step(reason, event_type="Normal"):
    return {
        "reason": reason,
        "event_type": event_type,
        "cluster_key": f"node|{reason}|{event_type}|tmpl",
    }


def test_ready_does_not_clear_active_memory_pressure():
    """MemoryPressure=True 09:00, Ready=True 10:00 -> still actionable."""
    data = _chain(
        _step("NodeMemoryPressure", "Warning"),
        _step("NodeReadyTransition"),
    )
    tier, reasons, suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "requires_attention"
    assert "NodeMemoryPressure" in reasons
    assert "NodeMemoryPressure" not in suppressed


def test_matching_counter_condition_clears_pressure():
    data = _chain(
        _step("NodeMemoryPressure", "Warning"),
        _step("NodeHasSufficientMemory"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "normal"
    assert "NodeMemoryPressure" in suppressed


def test_wrong_counter_condition_does_not_clear_pressure():
    """NoDiskPressure must not clear a *memory* pressure warning."""
    data = _chain(
        _step("NodeMemoryPressure", "Warning"),
        _step("NodeHasNoDiskPressure"),
    )
    tier, reasons, _sup, _resolution = _classify_entity(data, CFG7)
    assert tier == "requires_attention"
    assert "NodeMemoryPressure" in reasons


def test_ready_still_clears_not_ready():
    """Regression guard: ordinary Ready recovery keeps working."""
    data = _chain(
        _step("NodeNotReadyTransition", "Warning"),
        _step("NodeReadyTransition"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "normal"
    assert "NodeNotReadyTransition" in suppressed


def test_pod_warnings_keep_generic_happy_ending():
    """Non-condition warnings are unaffected by the scoped rule."""
    data = _chain(_step("BackOff", "Warning"), _step("Started"))
    tier, _reasons, suppressed, _resolution = _classify_entity(
        data,
        {
            "hard_failure_reasons": ["BackOff"],
            "happy_ending_positive_reasons": ["Started"],
            "suppress_recovered_hard_failures": True,
        },
    )
    assert tier == "normal"
    assert "BackOff" in suppressed


@pytest.mark.parametrize(
    "warning",
    [
        "NodeMemoryPressure",
        "NodeDiskPressure",
        "ClusterOperatorDegraded",
    ],
)
def test_condition_warnings_survive_unrelated_positive(warning):
    data = _chain(_step(warning, "Warning"), _step("NodeReadyTransition"))
    tier, reasons, _sup, _resolution = _classify_entity(data, CFG7)
    assert tier == "requires_attention"
    assert warning in reasons


def test_config_can_disable_condition_scoping():
    """An empty map restores the old generic behaviour."""
    cfg7 = dict(CFG7, condition_recovery_reasons={})
    data = _chain(
        _step("NodeMemoryPressure", "Warning"),
        _step("NodeReadyTransition"),
    )
    tier, _reasons, _sup, _resolution = _classify_entity(data, cfg7)
    assert tier == "normal"


def test_packaged_config_ships_the_recovery_map():
    cfg = load_default_coe_config()
    recovery = cfg["step7_combine"]["condition_recovery_reasons"]
    assert recovery["NodeMemoryPressure"] == ["NodeHasSufficientMemory"]
    assert "NodeReadyTransition" not in recovery["NodeMemoryPressure"]


def test_packaged_config_classifies_pressure_as_requires_attention():
    """End-to-end over the shipped rules, not a hand-built cfg."""
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _step("NodeMemoryPressure", "Warning"),
        _step("NodeReadyTransition"),
    )
    tier, reasons, _sup, _resolution = _classify_entity(data, cfg7)
    assert tier == "requires_attention"
    assert "NodeMemoryPressure" in reasons


# ── Recovery must post-date the last failure occurrence ──────────────────


def _stamped_step(reason, event_type, first, last=None):
    return {
        "reason": reason,
        "event_type": event_type,
        "cluster_key": f"node|{reason}|{event_type}|tmpl",
        "first_seen": first,
        "last_seen": last or first,
    }


def test_recovery_inside_failure_interval_does_not_clear():
    """Aggregate warning 09:00–11:00, recovery at 10:00 -> still actionable.

    Walking chain order alone let an in-flight recovery clear a failure
    whose aggregate interval still contained later occurrences.
    """
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step(
            "NodeMemoryPressure",
            "Warning",
            "2026-01-01T09:00:00",
            "2026-01-01T11:00:00",
        ),
        _stamped_step("NodeHasSufficientMemory", "Normal", "2026-01-01T10:00:00"),
    )
    tier, reasons, _sup, _resolution = _classify_entity(data, cfg7)
    assert tier == "requires_attention"
    assert "NodeMemoryPressure" in reasons


def test_recovery_after_last_failure_clears():
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step(
            "NodeMemoryPressure",
            "Warning",
            "2026-01-01T09:00:00",
            "2026-01-01T09:30:00",
        ),
        _stamped_step("NodeHasSufficientMemory", "Normal", "2026-01-01T09:45:00"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, cfg7)
    assert tier == "normal"
    assert "NodeMemoryPressure" in suppressed


def test_starting_does_not_clear_node_not_ready():
    """kubelet Starting does not establish restored Node readiness."""
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step("NodeNotReadyTransition", "Warning", "2026-01-01T09:00:00"),
        _stamped_step("Starting", "Normal", "2026-01-01T09:05:00"),
    )
    tier, reasons, _sup, _resolution = _classify_entity(data, cfg7)
    assert tier == "requires_attention"
    assert "NodeNotReadyTransition" in reasons


def test_node_ready_transition_clears_node_not_ready():
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step("NodeNotReadyTransition", "Warning", "2026-01-01T09:00:00"),
        _stamped_step("NodeReadyTransition", "Normal", "2026-01-01T09:05:00"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, cfg7)
    assert tier == "normal"
    assert "NodeNotReadyTransition" in suppressed


def test_snapshot_clearance_clears_historical_warning():
    """Degraded event at 09:00, snapshot NotDegraded at 11:00 -> normal."""
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step("ClusterOperatorDegraded", "Warning", "2026-01-01T09:00:00"),
        _stamped_step("ClusterOperatorNotDegraded", "Normal", "2026-01-01T11:00:00"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, cfg7)
    assert tier == "normal"
    assert "ClusterOperatorDegraded" in suppressed


def test_pool_updated_does_not_clear_active_degradation():
    """Degraded=True + degradedMachineCount=1 + later Updated -> actionable.

    A single snapshot can hold both conditions; Updated does not reconcile
    the machines still degraded in that same snapshot.
    """
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step("MachineConfigPoolDegraded", "Warning", "2026-01-01T09:00:00"),
        _stamped_step("MachineConfigPoolUpdated", "Normal", "2026-01-01T10:00:00"),
    )
    tier, reasons, _sup, _resolution = _classify_entity(data, cfg7)
    assert tier == "requires_attention"
    assert "MachineConfigPoolDegraded" in reasons


def test_pool_not_degraded_clears_historical_degradation():
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _stamped_step("MachineConfigPoolDegraded", "Warning", "2026-01-01T09:00:00"),
        _stamped_step("MachineConfigPoolNotDegraded", "Normal", "2026-01-01T10:00:00"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, cfg7)
    assert tier == "normal"
    assert "MachineConfigPoolDegraded" in suppressed


def test_untimestamped_steps_keep_positional_behaviour():
    """No timestamps to compare -> chain position decides (legacy paths)."""
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(
        _step("NodeMemoryPressure", "Warning"),
        _step("NodeHasSufficientMemory"),
    )
    tier, _reasons, suppressed, _resolution = _classify_entity(data, cfg7)
    assert tier == "normal"
    assert "NodeMemoryPressure" in suppressed


# ── Resolution recorded separately from severity ──────────────────────────


def test_recovered_entity_carries_resolution_metadata():
    from intelliaide.coe.step7_combine.combine_outputs import categorise_chains

    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    chains = {
        "cluster/Node/node-a#uid=1": {
            "chain": [
                _stamped_step(
                    "NodeMemoryPressure",
                    "Warning",
                    "2026-01-01T09:00:00",
                    "2026-01-01T09:30:00",
                ),
                _stamped_step(
                    "NodeHasSufficientMemory", "Normal", "2026-01-01T09:45:00"
                ),
            ]
        },
    }
    result = categorise_chains(chains, cfg)
    entity = result["normal"]["cluster/Node/node-a#uid=1"]
    assert entity["historical_severity"] == "requires_attention"
    assert entity["current_resolution"] == "recovered"
    assert entity["resolved_at"] == "2026-01-01T09:45:00"
    evidence = entity["resolution_evidence"]
    assert evidence["recovered_warnings"] == ["NodeMemoryPressure"]
    assert evidence["ending_reason"] == "NodeHasSufficientMemory"


def test_unresolved_entity_is_marked():
    from intelliaide.coe.step7_combine.combine_outputs import categorise_chains

    cfg = load_default_coe_config()
    chains = {
        "cluster/Node/node-a#uid=1": {
            "chain": [
                _stamped_step("NodeMemoryPressure", "Warning", "2026-01-01T09:00:00"),
            ]
        },
    }
    result = categorise_chains(chains, cfg)
    entity = result["requires_attention"]["cluster/Node/node-a#uid=1"]
    assert entity["current_resolution"] == "unresolved"
    assert "historical_severity" not in entity


def test_healthy_entity_has_no_resolution_fields():
    from intelliaide.coe.step7_combine.combine_outputs import categorise_chains

    cfg = load_default_coe_config()
    cfg["step7_combine"]["include_normal"] = True
    chains = {
        "ns/Pod/pod-a#uid=1": {
            "chain": [_stamped_step("Started", "Normal", "2026-01-01T09:00:00")]
        },
    }
    result = categorise_chains(chains, cfg)
    entity = result["normal"]["ns/Pod/pod-a#uid=1"]
    assert "current_resolution" not in entity
    assert "historical_severity" not in entity
