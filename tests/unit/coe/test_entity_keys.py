"""Tests for COE entity_key parsing."""

import pytest

from intelliaide.coe.entity_keys import (
    is_pod_entity_key,
    kind_from_entity_key,
    parse_entity_key,
    pod_name_from_entity_key,
)


def test_parse_legacy_pod_key():
    parsed = parse_entity_key("Pod/web-7666b9ddd7-abcde")
    assert parsed is not None
    assert parsed.kind == "Pod"
    assert parsed.name == "web-7666b9ddd7-abcde"
    assert is_pod_entity_key("Pod/web-7666b9ddd7-abcde")


def test_parse_namespace_kind_uid_key():
    ek = "demo/Pod/web-7666b9ddd7-abcde#uid=abc-123"
    parsed = parse_entity_key(ek)
    assert parsed is not None
    assert parsed.namespace == "demo"
    assert parsed.kind == "Pod"
    assert parsed.name == "web-7666b9ddd7-abcde"
    assert parsed.uid == "abc-123"
    assert is_pod_entity_key(ek)
    assert pod_name_from_entity_key(ek) == "web-7666b9ddd7-abcde"


def test_parse_with_cluster_prefix():
    ek = "prod|demo/Pod/web-7666b9ddd7-abcde#uid=old"
    parsed = parse_entity_key(ek)
    assert parsed is not None
    assert parsed.cluster_id == "prod"
    assert parsed.namespace == "demo"
    assert is_pod_entity_key(ek)


def test_ev_suffix_is_not_part_of_the_name():
    """Step 2 appends '#ev=' when a novuid key collides within a collection."""
    ek = "demo/Pod/web-7666b9ddd7-abcde#ev=abc12345"
    assert pod_name_from_entity_key(ek) == "web-7666b9ddd7-abcde"
    assert is_pod_entity_key(ek)


@pytest.mark.parametrize(
    "entity_key,expected",
    [
        # Namespaced keys as step 2 emits them, with each suffix form.
        ("default/Pod/my-pod-abc123#novuid", "Pod"),
        ("demo/Pod/web-7666b9ddd7-abcde#uid=abc-123", "Pod"),
        ("demo/Pod/web-7666b9ddd7-abcde#ev=abc12345", "Pod"),
        # Cluster-scoped kinds use the fixed "cluster" scope segment.
        ("cluster/Node/worker-0#uid=n-1", "Node"),
        ("cluster/ClusterVersion/version#uid=v-1", "ClusterVersion"),
        ("cluster/MachineConfigPool/worker#uid=p-1", "MachineConfigPool"),
        # cluster_id prefix.
        ("prod|demo/Pod/web-abc#uid=old", "Pod"),
        ("prod|cluster/ClusterOperator/dns#uid=o-1", "ClusterOperator"),
        # Legacy two-segment form.
        ("Pod/web-7666b9ddd7-abcde", "Pod"),
        ("Node/worker-0", "Node"),
        # Unparseable input must not raise.
        ("", ""),
        ("justaname", ""),
        (None, ""),
    ],
)
def test_kind_from_entity_key(entity_key, expected):
    assert kind_from_entity_key(entity_key) == expected


def test_kind_filter_matches_namespaced_pods():
    """Regression: a 'Pod/' prefix filter matched nothing on real keys."""
    ek = "default/Pod/my-pod-abc123#novuid"
    assert not ek.startswith("Pod/")
    assert kind_from_entity_key(ek) == "Pod"
    assert is_pod_entity_key(ek)
