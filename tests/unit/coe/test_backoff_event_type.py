"""Hard-failure reasons stay failures when Kubernetes reports them Normal.

The kubelet emits reason BackOff for two different events: image-pull
back-off with type Normal ("Back-off pulling image ...") and
container-restart back-off with type Warning ("Back-off restarting failed
container ...").  Classification must treat both as hard failures, the
exported step must keep the Kubernetes-reported event_type, and consumers
get ``hard_failure: True`` to render or count the step as a failure.
"""

from intelliaide.coe.pipeline import load_default_coe_config
from intelliaide.coe.step7_combine.combine_outputs import (
    _apply_sibling_suppression,
    _classify_entity,
    _clean_step,
    _flatten_for_csv,
    categorise_chains,
)
from intelliaide.coe.step9_export import html_report as report

CFG7 = {
    "hard_failure_reasons": ["BackOff"],
    "happy_ending_positive_reasons": ["Started", "Pulled"],
    "suppress_recovered_hard_failures": True,
}


def _chain(*steps):
    return {"chain": list(steps)}


def _step(reason, event_type="Normal"):
    return {
        "reason": reason,
        "event_type": event_type,
        "cluster_key": f"ns/Pod/pod-a|{reason}|{event_type}|tmpl",
    }


# ── Entity tiering ───────────────────────────────────────────────────────


def test_image_pull_backoff_normal_type_is_requires_attention():
    """An image-pull back-off (BackOff, type Normal) is not healthy."""
    data = _chain(_step("Pulling"), _step("BackOff"))
    tier, reasons, _suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "requires_attention"
    assert "BackOff" in reasons


def test_restart_backoff_warning_type_still_requires_attention():
    data = _chain(_step("BackOff", "Warning"))
    tier, reasons, _suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "requires_attention"
    assert "BackOff" in reasons


def test_recovered_image_pull_backoff_downgrades_to_normal():
    """A later Pulled happy ending still suppresses the hard failure."""
    data = _chain(_step("BackOff"), _step("Pulled"))
    tier, _reasons, suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "normal"
    assert "BackOff" in suppressed


def test_still_failing_image_pull_backoff_has_no_happy_ending():
    data = _chain(_step("BackOff"))
    tier, reasons, _suppressed, _resolution = _classify_entity(data, CFG7)
    assert tier == "requires_attention"
    assert reasons == ["BackOff"]


def test_packaged_config_classifies_image_pull_backoff():
    """End-to-end over the shipped rules, not a hand-built cfg."""
    cfg7 = load_default_coe_config()["step7_combine"]
    data = _chain(_step("Pulling"), _step("BackOff"))
    tier, reasons, _suppressed, _resolution = _classify_entity(data, cfg7)
    assert tier == "requires_attention"
    assert "BackOff" in reasons


# ── Exported step flag ───────────────────────────────────────────────────


def test_clean_step_flags_hard_failure_and_keeps_event_type():
    step = _clean_step(
        {
            "reason": "BackOff",
            "cluster_key": "ns/Pod/pod-a|BackOff|Normal|tmpl_2",
        },
        frozenset({"BackOff"}),
    )
    assert step["event_type"] == "Normal"
    assert step["hard_failure"] is True


def test_clean_step_flags_warning_backoff_too():
    step = _clean_step(
        {
            "reason": "BackOff",
            "cluster_key": "ns/Pod/pod-a|BackOff|Warning|tmpl_3",
        },
        frozenset({"BackOff"}),
    )
    assert step["event_type"] == "Warning"
    assert step["hard_failure"] is True


def test_clean_step_omits_flag_for_non_hard_reasons():
    step = _clean_step(
        {
            "reason": "Pulling",
            "cluster_key": "ns/Pod/pod-a|Pulling|Normal|tmpl_1",
        },
        frozenset({"BackOff"}),
    )
    assert step["event_type"] == "Normal"
    assert "hard_failure" not in step


def test_categorise_chains_exports_flag_and_tier():
    chains = {
        "ns/Pod/pod-a": {
            "chain": [
                {
                    "reason": "Pulling",
                    "cluster_key": "ns/Pod/pod-a|Pulling|Normal|tmpl_1",
                },
                {
                    "reason": "BackOff",
                    "cluster_key": "ns/Pod/pod-a|BackOff|Normal|tmpl_2",
                },
            ]
        }
    }
    result = categorise_chains(chains, {})
    entity = result["requires_attention"]["ns/Pod/pod-a"]
    assert entity["warning_reasons"] == ["BackOff"]
    pulling, backoff = entity["chain"]
    assert pulling["reason"] == "Pulling"
    assert "hard_failure" not in pulling
    assert backoff["event_type"] == "Normal"
    assert backoff["hard_failure"] is True


def test_csv_flatten_includes_hard_failure_column():
    categorised = {
        "requires_attention": {
            "ns/Pod/pod-a": {
                "chain": [
                    {
                        "reason": "BackOff",
                        "event_type": "Normal",
                        "hard_failure": True,
                        "first_seen": "2026-01-01T10:00:00",
                        "last_seen": "2026-01-01T10:00:00",
                        "total_count": 3,
                        "sample_message": "Back-off pulling image",
                    }
                ]
            }
        }
    }
    rows = _flatten_for_csv(categorised)
    assert rows[0]["event_type"] == "Normal"
    assert rows[0]["hard_failure"] is True


# ── Sibling supersession ─────────────────────────────────────────────────


def _deployment_owner(ns="demo", name="web", uid="dep-1"):
    return {"kind": "Deployment", "name": name, "uid": uid, "namespace": ns}


def _pod_entry(
    name,
    *,
    ns="demo",
    ready=True,
    terminated=True,
    owner=None,
    confidence="direct",
    uid=None,
):
    # uid defaults to a per-name value; tests that assert verified
    # ownership must pass the UID their entity key carries (#uid=...).
    return {
        "namespace": ns,
        "name": name,
        "uid": uid or f"uid-{name}",
        "phase": "Succeeded" if terminated else "Pending",
        "deletion_timestamp": "2026-01-01T10:05:00Z" if terminated else "",
        "ready": ready,
        "node_name": "",
        "owner_references": [],
        "owner": owner,
        "ownership_confidence": confidence,
        "ownership_evidence": "test fixture",
    }


def _deployment_workload(ns="demo", name="web", spec=2, available=2):
    return {
        "kind": "Deployment",
        "namespace": ns,
        "name": name,
        "uid": "dep-1",
        "owner": None,
        "spec_replicas": spec,
        "replicas": available,
        "available_replicas": available,
        "ready_replicas": available,
    }


def _ownership_index(pods, workloads):
    return {"pods": pods, "workloads": workloads, "report": {}}


def _supersession_buckets(started_at, *, terminated=True, available=2, spec=2):
    old_ek = "demo/Pod/web-7666b9ddd7-abcde#uid=old"
    new_ek = "demo/Pod/web-7666b9ddd7-vwxyz#uid=new"
    buckets = {
        "requires_attention": {
            old_ek: {
                "severity": "requires_attention",
                "warning_reasons": ["BackOff"],
                "chain": [
                    {
                        "reason": "BackOff",
                        "event_type": "Normal",
                        "first_seen": "2026-01-01T10:00:00",
                        "last_seen": "2026-01-01T10:00:00",
                    }
                ],
            }
        },
        "normal": {
            new_ek: {
                "severity": "normal",
                "chain": [
                    {
                        "reason": "Started",
                        "first_seen": started_at,
                        "last_seen": started_at,
                    }
                ],
            }
        },
        "investigate": {},
    }
    cfg7 = {
        "suppress_superseded_siblings": True,
        "supersede_terminal_reasons": ["BackOff"],
    }
    owner = _deployment_owner()
    ownership = _ownership_index(
        {
            ("demo", "web-7666b9ddd7-abcde"): _pod_entry(
                "web-7666b9ddd7-abcde",
                ready=False,
                terminated=terminated,
                owner=owner,
                uid="old",
            ),
            ("demo", "web-7666b9ddd7-vwxyz"): _pod_entry(
                "web-7666b9ddd7-vwxyz",
                ready=True,
                terminated=False,
                owner=owner,
                uid="new",
            ),
        },
        {
            ("Deployment", "demo", "web"): _deployment_workload(
                spec=spec, available=available
            )
        },
    )
    ns = {old_ek: "demo", new_ek: "demo"}
    return buckets, cfg7, ns, ownership, old_ek, new_ek


def test_started_sibling_supersedes_image_pull_backoff_pod():
    """A Normal-typed BackOff is superseded when every check is verified."""
    buckets, cfg7, ns, ownership, old_ek, new_ek = _supersession_buckets(
        "2026-01-01T10:05:00"
    )
    count = _apply_sibling_suppression(buckets, cfg7, ns, ownership)
    assert count == 1
    assert old_ek not in buckets["requires_attention"]
    assert buckets["normal"][old_ek]["superseded_by"] == new_ek
    evidence = buckets["normal"][old_ek]["resolution_evidence"]
    assert evidence["checks"] == {
        "pod_terminated": True,
        "replacement_ready": True,
        "workload_available": True,
    }


def test_live_backoff_pod_is_never_superseded():
    """An unterminated pod keeps its failure even with a healthy sibling.

    The gating is verified outcome, not event timing: without deletion or
    termination evidence the Normal-typed BackOff stays actionable.
    """
    buckets, cfg7, ns, ownership, old_ek, _new_ek = _supersession_buckets(
        "2026-01-01T10:05:00", terminated=False
    )
    count = _apply_sibling_suppression(buckets, cfg7, ns, ownership)
    assert count == 0
    assert old_ek in buckets["requires_attention"]


# ── HTML report ──────────────────────────────────────────────────────────


def _hard_failure_document():
    return {
        "metadata": {"generated_at": "2026-12-07T00:00:00"},
        "requires_attention": {
            "ns/Pod/pod-a": {
                "severity": "requires_attention",
                "warning_reasons": ["BackOff"],
                "chain": [
                    {
                        "reason": "BackOff",
                        "event_type": "Normal",
                        "hard_failure": True,
                        "total_count": 7,
                        "first_seen": "2026-12-07T03:00:00Z",
                        "last_seen": "2026-12-07T03:10:00Z",
                        "sample_message": 'Back-off pulling image "reg/app:1.0"',
                    }
                ],
            }
        },
        "investigate": {},
        "normal": {},
    }


def test_html_renders_hard_failure_step_as_warn():
    output = report.render_coe_chronology_html(_hard_failure_document())
    assert 'class="step warn"' in output
    assert "hard-failure reason" in output
    # event_type stays exactly as Kubernetes reported it
    assert "Event type: Normal" in output


def test_html_guide_mentions_normal_typed_hard_failures():
    output = report.render_coe_chronology_html(_hard_failure_document())
    assert "hard failure" in output
    assert "event type Normal" in output
