"""Step 8 summary lists: warnings to review, node operations, cascades.

The classification used to live only in the Pendrive report adapter;
these tests pin its behaviour now that the pipeline writes the lists
into chronology_chains.json itself.
"""

import json

from intelliaide.coe.step8_summarise import summarise

SEVERITY_RULES = {
    "hard_failure_reasons": ["BackOff", "Failed", "NodeDiskPressure"],
    "warnings_ignore_after_terminal": ["Unhealthy", "ProbeError"],
    "happy_ending_positive_reasons": [
        "Started",
        "NodeReadyTransition",
        "NodeDone",
        "Uncordon",
        "RegisteredNode",
        "ConfigDriftMonitorStarted",
        "NodeHasNoDiskPressure",
        "ConnectivityRestored",
    ],
}


def _step(
    reason,
    event_type="Normal",
    count=1,
    first="2025-01-01T10:00:00",
    last=None,
    message=None,
    template_id=None,
):
    step = {
        "reason": reason,
        "event_type": event_type,
        "first_seen": first,
        "last_seen": last or first,
        "total_count": count,
        "sample_message": reason if message is None else message,
    }
    if template_id is not None:
        step["template_id"] = template_id
    return step


def _entity(chain, severity="investigate", warning_reasons=()):
    entity = {"chain": list(chain), "severity": severity}
    if warning_reasons:
        entity["warning_reasons"] = sorted(warning_reasons)
    return entity


def _document(**tiers):
    return {
        "metadata": {
            "generated_at": "2025-01-01T00:00:00",
            "config": {"severity_rules": SEVERITY_RULES},
        },
        "requires_attention": tiers.get("requires_attention", {}),
        "investigate": tiers.get("investigate", {}),
        "normal": tiers.get("normal", {}),
    }


def _run(document, tmp_path, step8=None, **cfg):
    config = {"pipeline": {"output_dir": str(tmp_path)}}
    if step8 is not None:
        config["step8_summarise"] = step8
    config.update(cfg)
    return summarise.run(document, config)


def _pod_entity(
    reason,
    first,
    count=3,
    template_id=7,
    severity="investigate",
    message="network interface not ready",
):
    return _entity(
        [
            _step(
                reason,
                "Warning",
                count,
                first,
                template_id=template_id,
                message=message,
            )
        ],
        severity=severity,
        warning_reasons=[reason],
    )


def _node_entity(name, steps, severity="normal", warning_reasons=()):
    return {
        f"cluster/Node/{name}#uid={name}": _entity(steps, severity, warning_reasons)
    }


# ── Cascades ──────────────────────────────────────────────────────────────


def test_cascade_of_two_pods(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/checkout-web#uid=a": _pod_entity(
                "NetworkNotReady", "2025-05-27T12:00:00"
            ),
            "demo/Pod/edge-proxy#uid=b": _pod_entity(
                "NetworkNotReady", "2025-05-27T12:05:00"
            ),
        }
    )
    out, summary = _run(doc, tmp_path)
    assert len(out["cascades"]) == 1
    cascade = out["cascades"][0]
    assert cascade["count"] == 2
    assert cascade["reasons"] == ["NetworkNotReady"]
    assert cascade["namespaces"] == ["demo"]
    assert cascade["first_seen"] == "2025-05-27T12:00:00"
    assert cascade["window_minutes"] == 10
    assert cascade["evidence"] == [
        {
            "reason": "NetworkNotReady",
            "message": "network interface not ready",
            "pods": 2,
        }
    ]
    assert [p["name"] for p in cascade["pods"]] == ["checkout-web", "edge-proxy"]
    assert summary["cascades"] == 1


def test_cascade_window_splits_groups(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/a#uid=1": _pod_entity("NetworkNotReady", "2025-05-27T12:00:00"),
            "demo/Pod/b#uid=2": _pod_entity("NetworkNotReady", "2025-05-27T12:05:00"),
            "demo/Pod/c#uid=3": _pod_entity("NetworkNotReady", "2025-05-27T14:00:00"),
        }
    )
    out, _summary = _run(doc, tmp_path)
    # The late pod misses the window: one cascade of two, one review card.
    assert len(out["cascades"]) == 1
    assert out["cascades"][0]["count"] == 2
    assert [c["name"] for c in out["warnings_to_review"]] == ["c"]


def test_differing_messages_do_not_cascade(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/a#uid=1": _pod_entity(
                "NetworkNotReady", "2025-05-27T12:00:00", template_id=7
            ),
            "demo/Pod/b#uid=2": _pod_entity(
                "NetworkNotReady", "2025-05-27T12:02:00", template_id=8
            ),
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert out["cascades"] == []
    # Both singles carry a non-noise reason: shown for review.
    assert len(out["warnings_to_review"]) == 2


def test_noise_cascade_below_threshold_is_suppressed(tmp_path):
    doc = _document(
        investigate={
            f"demo/Pod/p{i}#uid={i}": _pod_entity(
                "Unhealthy", f"2025-05-27T12:0{i}:00", template_id=9
            )
            for i in range(3)
        }
    )
    out, summary = _run(doc, tmp_path)
    assert out["cascades"] == []
    assert out["warnings_to_review"] == []
    assert out["suppressed_count"]["investigate"] == 3
    assert len(out["suppressed_keys"]["investigate"]) == 3
    assert summary["suppressed_investigate"] == 3


def test_sustained_noise_single_is_shown(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/payment-api#uid=p": _entity(
                [
                    _step("ProbeError", "Warning", 38, "2025-05-27T12:01:00"),
                    _step("Unhealthy", "Warning", 38, "2025-05-27T12:01:00"),
                ],
                warning_reasons=["ProbeError", "Unhealthy"],
            )
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert len(out["warnings_to_review"]) == 1
    card = out["warnings_to_review"][0]
    assert card["name"] == "payment-api"
    assert card["total_warnings"] == 76


def test_noise_single_below_threshold_is_suppressed(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/grafana#uid=g": _pod_entity(
                "Unhealthy", "2025-05-27T09:00:00", count=4, template_id=3
            )
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert out["warnings_to_review"] == []
    assert out["suppressed_count"]["investigate"] == 1
    assert out["suppressed_keys"]["investigate"] == ["demo/Pod/grafana#uid=g"]


def test_hard_failure_safety_net(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/stray#uid=s": _entity(
                [_step("BackOff", "Warning", 2, "2025-05-27T12:00:00")],
                warning_reasons=["BackOff"],
            )
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert [c["key"] for c in out["warnings_to_review"]] == ["demo/Pod/stray#uid=s"]
    assert out["cascades"] == []


def test_review_sorted_by_total_warnings(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/quiet#uid=q": _pod_entity(
                "NetworkNotReady", "2025-05-27T12:00:00", count=6
            ),
            "demo/Pod/noisy#uid=n": _entity(
                [_step("Unhealthy", "Warning", 76, "2025-05-27T12:02:00")],
                warning_reasons=["Unhealthy"],
            ),
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert [c["name"] for c in out["warnings_to_review"]] == ["noisy", "quiet"]


# ── Node episodes ─────────────────────────────────────────────────────────


def test_node_reboot_episode(tmp_path):
    steps = [
        _step("Cordon", first="2025-05-27T08:00:00"),
        _step("Drain", first="2025-05-27T08:01:00"),
        _step("Rebooted", count=2, first="2025-05-27T08:05:00"),
        _step("NodeReadyTransition", first="2025-05-27T08:06:00"),
        _step("Uncordon", first="2025-05-27T08:14:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-2", steps)), tmp_path)
    assert len(out["node_operations"]) == 1
    entry = out["node_operations"][0]
    assert entry["operation"] == "Cordon + Drain + Rebooted ×2"
    assert entry["outcome"] == "Ready at 08:06, schedulable at 08:14"
    assert entry["outcome_times"] == {
        "NodeReadyTransition": "2025-05-27T08:06:00",
        "Uncordon": "2025-05-27T08:14:00",
    }
    assert entry["source_keys"] == ["cluster/Node/worker-2#uid=worker-2"]
    assert all("routine" in event for event in entry["all_events"])
    assert entry["warning_reasons"] == []


def test_node_episode_split_on_gap(tmp_path):
    steps = [
        _step("Cordon", first="2025-05-27T08:00:00"),
        _step("Rebooted", first="2025-05-27T08:05:00"),
        _step("NodeReadyTransition", first="2025-05-27T08:06:00"),
        _step("OSUpdateStarted", first="2025-05-29T10:00:00"),
        _step("NodeDone", first="2025-05-29T10:30:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-3", steps)), tmp_path)
    assert len(out["node_operations"]) == 2
    assert out["node_operations"][0]["operation"] == "Cordon + Rebooted"
    assert out["node_operations"][1]["operation"] == "OSUpdateStarted"
    assert out["node_operations"][1]["outcome"] == "update done at 10:30"


def test_routine_only_episode_not_written(tmp_path):
    steps = [
        _step("RegisteredNode", count=33, first="2025-05-27T08:00:00"),
        _step("ConfigDriftMonitorStarted", first="2025-05-27T08:05:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-4", steps)), tmp_path)
    assert out["node_operations"] == []
    assert out["warnings_to_review"] == []


def test_pressure_clear_is_a_recovery_only_in_the_same_episode(tmp_path):
    doc = _document(
        normal={
            **_node_entity(
                "worker-5",
                [
                    _step("NodeDiskPressure", "Warning", first="2025-05-27T10:00:00"),
                    _step("NodeHasNoDiskPressure", first="2025-05-27T10:30:00"),
                ],
            ),
            **_node_entity(
                "worker-6",
                [_step("NodeHasNoDiskPressure", first="2025-05-27T09:00:00")],
            ),
        }
    )
    out, _summary = _run(doc, tmp_path)
    # worker-6's lone healthy report is bookkeeping; worker-5's is the recovery.
    assert [e["name"] for e in out["node_operations"]] == ["worker-5"]
    entry = out["node_operations"][0]
    assert entry["operation"] == "NodeDiskPressure"
    assert entry["outcome"] == "disk pressure cleared at 10:30"


def test_recovered_node_warning_episode_is_an_operation(tmp_path):
    """A warning recovered inside its own episode is an operation, not review.

    Episode-scoped actionability: the node's warning_reasons gate applies
    per episode, and a recovery later in the SAME episode clears it, so a
    later active warning on the same node cannot resurrect this episode.
    """
    steps = [
        _step("NodeNotReadyTransition", "Warning", first="2025-05-27T08:00:00"),
        _step("NodeReadyTransition", first="2025-05-27T08:06:00"),
    ]
    doc = _document(
        investigate=_node_entity(
            "worker-7",
            steps,
            severity="investigate",
            warning_reasons=["NodeNotReadyTransition"],
        )
    )
    out, _summary = _run(doc, tmp_path)
    assert out["warnings_to_review"] == []
    assert len(out["node_operations"]) == 1
    entry = out["node_operations"][0]
    assert entry["warning_reasons"] == []
    assert entry["operation"] == "NodeNotReadyTransition"
    assert entry["outcome"] == "Ready at 08:06"


def test_unrecovered_node_warning_episode_goes_to_review(tmp_path):
    steps = [
        _step("NodeNotReadyTransition", "Warning", first="2025-05-27T08:00:00"),
    ]
    doc = _document(
        investigate=_node_entity(
            "worker-7",
            steps,
            severity="investigate",
            warning_reasons=["NodeNotReadyTransition"],
        )
    )
    out, _summary = _run(doc, tmp_path)
    assert out["node_operations"] == []
    card = out["warnings_to_review"][0]
    assert card["kind"] == "Node"
    assert card["name"] == "worker-7"
    assert card["warning_reasons"] == ["NodeNotReadyTransition"]


# ── RA pod annotations, shape, and output file ────────────────────────────


def test_ra_pod_gets_node_annotation(tmp_path):
    scheduled = _step(
        "Scheduled",
        first="2025-05-27T07:30:00",
        message="Successfully assigned demo/checkout-1 to worker-2",
    )
    doc = _document(
        requires_attention={
            "demo/Pod/checkout-1#uid=c1": _entity(
                [scheduled, _step("BackOff", "Warning", 2, "2025-05-27T08:10:00")],
                severity="requires_attention",
                warning_reasons=["BackOff"],
            ),
            "demo/Pod/ghost#uid=c2": _entity(
                [_step("BackOff", "Warning", 1, "2025-05-27T08:10:00")],
                severity="requires_attention",
                warning_reasons=["BackOff"],
            ),
        },
        normal=_node_entity(
            "worker-2",
            [
                _step("Rebooted", first="2025-05-27T08:05:00"),
                _step("NodeReadyTransition", first="2025-05-27T08:06:00"),
            ],
        ),
    )
    out, _summary = _run(doc, tmp_path)
    pod = out["requires_attention"]["demo/Pod/checkout-1#uid=c1"]
    assert pod["node"] == "worker-2"
    assert pod["node_in_infrastructure_events"] is True
    ghost = out["requires_attention"]["demo/Pod/ghost#uid=c2"]
    assert "node" not in ghost
    assert "node_in_infrastructure_events" not in ghost


def test_tiers_unchanged_and_new_keys_added(tmp_path):
    doc = _document(
        normal={
            "demo/Pod/fine#uid=f1": _entity([_step("Started")], severity="normal"),
            "demo/Pod/fine2#uid=f2": _entity([_step("Started")], severity="normal"),
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert set(out) == {
        "metadata",
        "requires_attention",
        "investigate",
        "normal",
        "warnings_to_review",
        "node_operations",
        "cascades",
        "suppressed_count",
        "suppressed_keys",
        "source_file",
    }
    assert out["requires_attention"] is doc["requires_attention"]
    assert out["suppressed_count"] == {"investigate": 0, "normal": 2}


def test_chronology_json_rewritten_with_summary(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/p1#uid=1": _pod_entity("NetworkNotReady", "2025-05-27T12:00:00"),
            "demo/Pod/p2#uid=2": _pod_entity("NetworkNotReady", "2025-05-27T12:05:00"),
        }
    )
    out, summary = _run(doc, tmp_path)
    path = tmp_path / "chronology_chains.json"
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["cascades"] == out["cascades"]
    assert written["source_file"] == str(path)
    assert summary["cascades"] == 1
    assert summary["warnings_to_review"] == 0


def test_non_json_format_is_a_noop(tmp_path):
    doc = _document()
    out, summary = _run(doc, tmp_path, step7_combine={"format": "csv"})
    assert out is doc
    assert "cascades" not in out
    assert summary == {"summarise_skipped": "step7 format is not json"}


def test_thresholds_come_from_config(tmp_path):
    doc = _document(
        investigate={
            "demo/Pod/p#uid=1": _pod_entity(
                "Unhealthy", "2025-05-27T12:00:00", count=4, template_id=9
            ),
        }
    )
    # Default threshold 20 hides this pod; lowering the threshold shows it.
    out, _summary = _run(doc, tmp_path, step8={"sustained_warning_threshold": 3})
    assert out["suppressed_count"]["investigate"] == 0
    assert len(out["warnings_to_review"]) == 1


# ── Review fixes: episode split, pods-only cascades, warning evidence ──────


def test_node_episode_split_before_merge(tmp_path):
    """Two same-reason reboots hours apart are two episodes, not one.

    Regression: summing same-reason rows before the split hid the quiet
    gap between them and collapsed both reboots into one episode.
    """
    steps = [
        _step("Rebooted", first="2025-05-27T08:00:00"),
        _step("Rebooted", first="2025-05-27T15:00:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-9", steps)), tmp_path)
    assert len(out["node_operations"]) == 2
    assert out["node_operations"][0]["operation"] == "Rebooted"
    assert out["node_operations"][0]["first_seen"] == "2025-05-27T08:00:00"
    assert out["node_operations"][1]["first_seen"] == "2025-05-27T15:00:00"


def test_adjacent_same_reason_same_type_merges_within_episode(tmp_path):
    steps = [
        _step("Rebooted", first="2025-05-27T08:00:00"),
        _step("Rebooted", first="2025-05-27T08:05:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-9", steps)), tmp_path)
    assert len(out["node_operations"]) == 1
    assert out["node_operations"][0]["operation"] == "Rebooted ×2"


def test_merge_preserves_event_type_actionability(tmp_path):
    """A Warning occurrence must not disappear into a same-reason Normal one."""
    steps = [
        _step("BackOff", "Normal", first="2025-05-27T10:00:00"),
        _step("BackOff", "Warning", first="2025-05-27T10:05:00"),
    ]
    doc = _document(
        investigate=_node_entity(
            "worker-9",
            steps,
            severity="investigate",
            warning_reasons=["BackOff"],
        )
    )
    out, _summary = _run(doc, tmp_path)
    assert out["node_operations"] == []
    card = out["warnings_to_review"][0]
    assert card["kind"] == "Node"
    assert card["warning_reasons"] == ["BackOff"]


def test_below_minimum_cluster_evaluates_every_member(tmp_path):
    """With cascade_min_pods raised, a small cluster loses no member."""
    doc = _document(
        investigate={
            "demo/Pod/quiet#uid=q": _pod_entity(
                "Unhealthy", "2025-05-27T12:00:00", count=4, template_id=9
            ),
            "demo/Pod/sustained#uid=s": _pod_entity(
                "Unhealthy", "2025-05-27T12:05:00", count=30, template_id=9
            ),
        }
    )
    out, _summary = _run(doc, tmp_path, step8={"cascade_min_pods": 3})
    # The pair is below the minimum of 3: both pods are evaluated singly.
    assert out["cascades"] == []
    assert out["suppressed_keys"]["investigate"] == ["demo/Pod/quiet#uid=q"]
    assert [c["name"] for c in out["warnings_to_review"]] == ["sustained"]


def test_cascades_group_pods_only(tmp_path):
    """A ClusterOperator never joins a pod cascade; it is reviewed on its own."""
    operator = _entity(
        [
            _step(
                "NetworkNotReady",
                "Warning",
                2,
                "2025-05-27T12:01:00",
                template_id=7,
                message="network interface not ready",
            )
        ],
        warning_reasons=["NetworkNotReady"],
    )
    doc = _document(
        investigate={
            "demo/Pod/a#uid=1": _pod_entity("NetworkNotReady", "2025-05-27T12:00:00"),
            "demo/Pod/b#uid=2": _pod_entity("NetworkNotReady", "2025-05-27T12:05:00"),
            "demo/ClusterOperator/net-op#uid=op": operator,
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert len(out["cascades"]) == 1
    cascade = out["cascades"][0]
    assert cascade["count"] == 2
    assert {p["kind"] for p in cascade["pods"]} == {"Pod"}
    assert [c["name"] for c in out["warnings_to_review"]] == ["net-op"]
    assert out["warnings_to_review"][0]["kind"] == "ClusterOperator"


def test_evidence_comes_from_warning_steps(tmp_path):
    """Pattern and evidence use the Warning occurrence, not the first one."""
    pod_a = _entity(
        [
            _step(
                "NetworkNotReady",
                "Normal",
                1,
                "2025-05-27T11:58:00",
                template_id=1,
                message="early normal report",
            ),
            _step(
                "NetworkNotReady",
                "Warning",
                3,
                "2025-05-27T12:00:00",
                template_id=7,
                message="network interface not ready",
            ),
        ],
        warning_reasons=["NetworkNotReady"],
    )
    doc = _document(
        investigate={
            "demo/Pod/a#uid=1": pod_a,
            "demo/Pod/b#uid=2": _pod_entity("NetworkNotReady", "2025-05-27T12:05:00"),
        }
    )
    out, _summary = _run(doc, tmp_path)
    # pod_a's pattern comes from its Warning step (tmpl 7), matching pod_b.
    assert len(out["cascades"]) == 1
    cascade = out["cascades"][0]
    assert cascade["evidence"][0]["message"] == "network interface not ready"
    assert (
        cascade["pods"][0]["evidence"]["NetworkNotReady"]
        == "network interface not ready"
    )


def test_every_investigate_entity_is_accounted_for(tmp_path):
    """Accounting invariant: shown + cascade members + hidden == input."""
    doc = _document(
        investigate={
            "demo/Pod/hard#uid=h": _entity(
                [_step("BackOff", "Warning", 2, "2025-05-27T12:00:00")],
                warning_reasons=["BackOff"],
            ),
            "demo/Pod/noisy#uid=n": _pod_entity(
                "Unhealthy", "2025-05-27T12:00:00", template_id=9
            ),
            "demo/Pod/s1#uid=s1": _pod_entity("NetworkNotReady", "2025-05-27T12:00:00"),
            "demo/Pod/s2#uid=s2": _pod_entity("NetworkNotReady", "2025-05-27T12:05:00"),
            "demo/ClusterOperator/op#uid=o": _entity(
                [
                    _step(
                        "NetworkNotReady",
                        "Warning",
                        5,
                        "2025-05-27T12:01:00",
                        template_id=7,
                        message="network interface not ready",
                    )
                ],
                warning_reasons=["NetworkNotReady"],
            ),
        }
    )
    out, _summary = _run(doc, tmp_path)
    accounted = set(out["suppressed_keys"]["investigate"])
    accounted.update(card["key"] for card in out["warnings_to_review"])
    for cascade in out["cascades"]:
        accounted.update(pod["key"] for pod in cascade["pods"])
    assert accounted == set(doc["investigate"])


# ── Review round 2: intervals, detail, episode scoping, rules, masking ─────


def test_overlapping_interval_keeps_one_episode(tmp_path):
    """Inactivity is measured against the episode's maximum end time."""
    steps = [
        _step("Rebooted", first="2025-05-27T08:00:00", last="2025-05-27T10:30:00"),
        _step("Rebooted", first="2025-05-27T09:00:00", last="2025-05-27T09:30:00"),
        _step("NodeNotReady", first="2025-05-27T11:00:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-9", steps)), tmp_path)
    # The first interval extends to 10:30, so 11:00 is only 30m of quiet.
    assert len(out["node_operations"]) == 1


def test_all_events_keep_every_raw_row(tmp_path):
    """Counts aggregate only in the operation label; every row survives."""
    steps = [
        _step("Rebooted", first="2025-05-27T08:00:00"),
        _step("Rebooted", first="2025-05-27T08:05:00"),
    ]
    out, _summary = _run(_document(normal=_node_entity("worker-9", steps)), tmp_path)
    entry = out["node_operations"][0]
    assert entry["operation"] == "Rebooted ×2"
    rows = [e for e in entry["all_events"] if e.get("reason") == "Rebooted"]
    assert [r["first_seen"] for r in rows] == [
        "2025-05-27T08:00:00",
        "2025-05-27T08:05:00",
    ]


def test_recovered_episode_stays_operation_and_later_warning_reviews(tmp_path):
    """A later active warning must not resurrect an earlier recovered episode."""
    steps = [
        _step("ConnectivityOutageDetected", "Warning", first="2025-05-27T09:00:00"),
        _step("ConnectivityRestored", first="2025-05-27T09:30:00"),
        _step("ConnectivityOutageDetected", "Warning", first="2025-05-27T15:00:00"),
    ]
    doc = _document(
        investigate=_node_entity(
            "worker-9",
            steps,
            severity="investigate",
            warning_reasons=["ConnectivityOutageDetected"],
        )
    )
    out, _summary = _run(doc, tmp_path)
    operations = [e for e in out["node_operations"] if e["name"] == "worker-9"]
    reviews = [e for e in out["warnings_to_review"] if e.get("name") == "worker-9"]
    assert len(operations) == 1
    assert operations[0]["outcome"] == "connectivity restored at 09:30"
    assert len(reviews) == 1
    assert reviews[0]["warning_reasons"] == ["ConnectivityOutageDetected"]


def test_empty_severity_lists_are_respected(tmp_path):
    """An explicit empty list is the operator's choice, not a missing value."""
    doc = _document(
        investigate={
            "demo/Pod/p#uid=1": _pod_entity(
                "Unhealthy", "2025-05-27T12:00:00", count=4, template_id=9
            ),
        }
    )
    doc["metadata"]["config"]["severity_rules"] = {
        "hard_failure_reasons": [],
        "warnings_ignore_after_terminal": [],
        "happy_ending_positive_reasons": [],
    }
    out, _summary = _run(doc, tmp_path)
    # Empty noise list: nothing is noise, so the pod is shown, not hidden.
    assert out["suppressed_count"]["investigate"] == 0
    assert [c["name"] for c in out["warnings_to_review"]] == ["p"]


def test_pod_name_masked_before_generic_masks(tmp_path):
    """Digit-bearing pod names cluster; <pod>/<ns> replace the identity first."""
    doc = _document(
        investigate={
            "demo/Pod/ip-10-0-1-2-ab12c#uid=1": _pod_entity(
                "NetworkNotReady",
                "2025-05-27T12:00:00",
                template_id=None,
                message="ip-10-0-1-2-ab12c not ready",
            ),
            "demo/Pod/ip-10-0-1-3-xy34z#uid=2": _pod_entity(
                "NetworkNotReady",
                "2025-05-27T12:05:00",
                template_id=None,
                message="ip-10-0-1-3-xy34z not ready",
            ),
        }
    )
    out, _summary = _run(doc, tmp_path)
    assert len(out["cascades"]) == 1
    assert out["cascades"][0]["count"] == 2
