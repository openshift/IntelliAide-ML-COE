"""Unquoted YAML timestamps must survive step 1 into step 2.

PyYAML resolves an unquoted ``2025-01-01T10:00:00Z`` to a ``datetime``,
whose ``str()`` is ``"2025-01-01 10:00:00+00:00"`` — a format
``parse_ts_utc_naive`` rejects, which left first_seen/last_seen empty.
"""

import datetime

import pytest
import yaml

from intelliaide.coe.step1_parse import parse_cluster_state as pcs
from intelliaide.coe.step2_features.timestamps import parse_ts_utc_naive


def _node_docs(condition_yaml):
    doc = yaml.safe_load(
        "kind: Node\n"
        "metadata:\n"
        "  name: worker-0\n"
        "  uid: aaaa-bbbb\n"
        "status:\n"
        "  conditions:\n" + condition_yaml
    )
    return [
        {
            "resource_kind": "Node",
            "doc": doc,
            "_source_file": "/archive/Node.yaml",
            "_ingest_file": "/archive/Node.yaml",
            "_collection_id": "archive-1",
        }
    ]


def test_pyyaml_really_produces_datetime():
    """Guard the premise: unquoted scalars are not strings."""
    loaded = yaml.safe_load("a: 2025-01-01T10:00:00Z\nb: '2025-01-01T10:00:00Z'\n")
    assert isinstance(loaded["a"], datetime.datetime)
    assert isinstance(loaded["b"], str)


def test_unquoted_condition_timestamp_is_parseable():
    docs = _node_docs(
        "    - type: DiskPressure\n"
        "      status: 'True'\n"
        "      lastTransitionTime: 2025-01-01T09:30:00Z\n"
        "      message: disk usage high\n"
    )
    events, _idx, _rep = pcs.run(docs)
    event = next(e for e in events if e["reason"] == "NodeDiskPressure")
    assert event["firstTimestamp"] == "2025-01-01T09:30:00Z"
    assert parse_ts_utc_naive(event["firstTimestamp"]) is not None


def test_quoted_and_unquoted_agree():
    """Both spellings must produce identical timestamps."""

    def first_ts(raw):
        docs = _node_docs(
            "    - type: Ready\n"
            "      status: 'True'\n"
            f"      lastTransitionTime: {raw}\n"
        )
        events, _idx, _rep = pcs.run(docs)
        return next(e for e in events if e["reason"] == "NodeReadyTransition")[
            "firstTimestamp"
        ]

    assert first_ts("2025-01-01T10:00:00Z") == first_ts("'2025-01-01T10:00:00Z'")


def test_unquoted_clusterversion_history_is_parseable():
    doc = yaml.safe_load(
        "kind: ClusterVersion\n"
        "metadata:\n"
        "  name: version\n"
        "  uid: cccc-dddd\n"
        "status:\n"
        "  history:\n"
        "    - version: 4.19.18\n"
        "      startedTime: 2025-01-01T08:00:00Z\n"
        "      completionTime: 2025-01-01T08:45:00Z\n"
        "      state: Completed\n"
    )
    docs = [
        {
            "resource_kind": "ClusterVersion",
            "doc": doc,
            "_source_file": "/archive/cv.yaml",
            "_ingest_file": "/archive/cv.yaml",
            "_collection_id": "archive-1",
        }
    ]
    events, _idx, _rep = pcs.run(docs)
    assert events
    for event in events:
        assert parse_ts_utc_naive(event["firstTimestamp"]) is not None, (
            f"{event['reason']} has an unparseable timestamp"
        )


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, ""),
        ("", ""),
        # Already-correct strings pass through untouched.
        ("2025-01-01T10:00:00Z", "2025-01-01T10:00:00Z"),
        # Naive and UTC-aware datetimes.
        (datetime.datetime(2025, 1, 1, 10, 0), "2025-01-01T10:00:00Z"),
        (
            datetime.datetime(2025, 1, 1, 10, 0, tzinfo=datetime.timezone.utc),
            "2025-01-01T10:00:00Z",
        ),
        # A non-UTC offset is converted, not truncated.
        (
            datetime.datetime(
                2025,
                1,
                1,
                15,
                30,
                tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30)),
            ),
            "2025-01-01T10:00:00Z",
        ),
        # Sub-second precision is preserved.
        (
            datetime.datetime(2025, 1, 1, 10, 0, 0, 123456),
            "2025-01-01T10:00:00.123456Z",
        ),
        # A bare date (no time) is still usable.
        (datetime.date(2025, 1, 1), "2025-01-01T00:00:00Z"),
    ],
)
def test_rfc3339_normalisation(value, expected):
    assert pcs._rfc3339(value) == expected
