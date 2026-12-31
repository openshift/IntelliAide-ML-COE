"""Step 5 sample_message must be the plain event message.

Step 2 builds ``text`` as ``"<reason> <message>"`` so Drain3 template
mining keeps the reason as a structured anchor. Step 5 used to source
``sample_message`` from that mining text, so every exported step carried
the reason twice whenever the Kubernetes message itself starts with the
reason word (kubelet's ``Failed Failed to pull image ...``,
``BackOff Back-off restarting failed container ...``, ...).
"""

from intelliaide.coe.step5_merge.merge_clusters import run


def _cluster(events):
    return [
        {
            "cluster_key": "ns/Pod/p|Failed|Warning|tmpl_1",
            "entity_key": "ns/Pod/p",
            "reason": "Failed",
            "template_id": 1,
            "template": "Failed Failed to pull image <IMAGE>",
            "events": events,
        }
    ]


def _event(message, **extra):
    reason = extra.pop("reason", "Failed")
    event = {
        "reason": reason,
        "message": message,
        "text": f"{reason} {message}".strip(),
        "masked_text": f"{reason} Failed to pull image <IMAGE>",
        "log_count": 3,
        "firstTimestamp": "2025-05-27T19:02:12Z",
        "lastTimestamp": "2025-05-27T19:57:06Z",
    }
    event.update(extra)
    return event


def test_sample_message_is_the_plain_event_message():
    """No reason prefix even when the message starts with the reason word."""
    merged = run(
        _cluster([_event('Failed to pull image "reg/app:1.0": toomanyrequests')]),
        {},
    )
    assert (
        merged[0]["sample_message"]
        == 'Failed to pull image "reg/app:1.0": toomanyrequests'
    )


def test_sample_message_for_synthetic_cluster_state_rows():
    """Snapshot-derived rows export their own message, not reason + message."""
    merged = run(
        _cluster(
            [
                _event(
                    "Pool master updated: 3/3 machines on rendered-master",
                    reason="MachineConfigPoolUpdated",
                    _synthetic=True,
                    _synthetic_confidence="explicit",
                )
            ]
        ),
        {},
    )
    row = merged[0]
    assert (
        row["sample_message"] == "Pool master updated: 3/3 machines on rendered-master"
    )
    assert row["synthetic"] is True
    assert row["confidence"] == "explicit"


def test_sample_message_falls_back_when_message_missing():
    """Empty message falls back to masked_text, then mining text."""
    merged = run(_cluster([_event("")]), {})
    assert merged[0]["sample_message"] == "Failed Failed to pull image <IMAGE>"

    bare = _event("")
    del bare["masked_text"]
    merged = run(_cluster([bare]), {})
    assert merged[0]["sample_message"] == "Failed"


def test_first_event_message_is_the_representative():
    merged = run(
        _cluster(
            [
                _event("first representative message"),
                _event("second message"),
            ]
        ),
        {},
    )
    assert merged[0]["sample_message"] == "first representative message"
    assert merged[0]["total_count"] == 6


def test_counts_and_timestamps_are_unchanged():
    merged = run(
        _cluster(
            [
                _event(
                    "Failed to pull image",
                    log_count=22,
                    firstTimestamp="2025-05-27T19:02:12Z",
                    lastTimestamp="2025-05-27T19:57:06Z",
                )
            ]
        ),
        {},
    )
    row = merged[0]
    assert row["total_count"] == 22
    assert row["first_seen"] == "2025-05-27T19:02:12"
    assert row["last_seen"] == "2025-05-27T19:57:06"
