"""Cluster-state files must be read once per archive, not once per event file.

A must-gather holds a separate events.yaml per namespace, and all of them
resolve to the same archive root. Deduplicating only *after* loading meant
the disk reads and YAML parsing had already happened N times.
"""

from unittest import mock

from intelliaide.coe import pipeline
from intelliaide.coe.step0_cluster_state import discover as discover_module

NODE_YAML = """\
apiVersion: v1
kind: Node
metadata:
  name: worker-0
  uid: 11111111-2222-3333-4444-555555555555
status:
  conditions:
    - type: Ready
      status: "True"
      lastTransitionTime: "2025-01-01T10:00:00Z"
"""

CV_YAML = """\
apiVersion: v1
kind: ClusterVersionList
items:
  - kind: ClusterVersion
    metadata:
      name: version
      uid: 99999999-8888-7777-6666-555555555555
    status:
      conditions:
        - type: Failing
          status: "False"
          lastTransitionTime: "2025-01-01T09:00:00Z"
"""


def _build_archive(root, namespaces):
    """Create one archive with *namespaces* event files. Returns event dicts."""
    csr = root / "cluster-scoped-resources"
    (csr / "core" / "nodes").mkdir(parents=True)
    (csr / "config.openshift.io").mkdir(parents=True)
    (csr / "core" / "nodes" / "worker-0.yaml").write_text(NODE_YAML)
    (csr / "config.openshift.io" / "clusterversions.yaml").write_text(CV_YAML)

    events = []
    for index in range(namespaces):
        ns_dir = root / "namespaces" / f"ns{index}" / "core"
        ns_dir.mkdir(parents=True)
        events_file = ns_dir / "events.yaml"
        events_file.write_text("apiVersion: v1\nkind: EventList\nitems: []\n")
        # Several events per file, as a real archive would have.
        events.append({"_source_file": str(events_file)})
        events.append({"_source_file": str(events_file)})
    return events


def test_ten_event_files_cause_one_scan(tmp_path):
    root = tmp_path / "mg"
    root.mkdir()
    events = _build_archive(root, namespaces=10)

    real_loader = discover_module.load_resource_documents
    with mock.patch.object(
        discover_module, "load_resource_documents", side_effect=real_loader
    ) as loader:
        cfg = {"cluster_state": {"enabled": True}}
        cs_events = pipeline.run_cluster_state(cfg, events)

    # Two cluster-scoped files exist; each is read exactly once however
    # many namespace event files point at them.
    assert loader.call_count == 2
    assert cs_events
    assert cfg["_cluster_state_report"]["found"] is True


def test_roots_are_deduplicated_before_fetch(tmp_path):
    root = tmp_path / "mg"
    root.mkdir()
    events = _build_archive(root, namespaces=5)

    assert len(pipeline._cluster_state_roots({}, events)) == 1


def test_two_distinct_archives_are_both_scanned(tmp_path):
    """Deduplication must not collapse genuinely different archives."""
    root_a = tmp_path / "mg-a"
    root_b = tmp_path / "mg-b"
    root_a.mkdir()
    root_b.mkdir()
    events = _build_archive(root_a, namespaces=3)
    events += _build_archive(root_b, namespaces=3)

    assert len(pipeline._cluster_state_roots({}, events)) == 2


def test_explicit_archive_root_still_wins():
    cfg = {"cluster_state": {"archive_root": "/explicit/path"}}
    events = [{"_source_file": "/somewhere/else/events.yaml"}]
    assert pipeline._cluster_state_roots(cfg, events) == ["/explicit/path"]


def test_unresolvable_path_is_kept_not_dropped():
    """A path outside any archive must still be attempted."""
    events = [{"_source_file": "/nonexistent/loose-events.yaml"}]
    assert pipeline._cluster_state_roots({}, events) == [
        "/nonexistent/loose-events.yaml"
    ]


def test_redacted_snapshot_files_are_reported(tmp_path):
    """Collector-redacted pool files count as redacted, not missing."""
    root = tmp_path / "mg"
    root.mkdir()
    events = _build_archive(root, namespaces=1)
    pools = (
        root
        / "cluster-scoped-resources"
        / "machineconfiguration.openshift.io"
        / "machineconfigpools"
    )
    pools.mkdir(parents=True)
    (pools / "master.yaml.redacted").write_text("REDACTED\n")

    cfg = {"cluster_state": {"enabled": True}}
    cs_events = pipeline.run_cluster_state(cfg, events)
    report = cfg["_cluster_state_report"]

    assert any(f.endswith("master.yaml.redacted") for f in report["files_redacted"])
    assert (
        "machineconfiguration.openshift.io/machineconfigpools/*.yaml"
        not in report["missing_resources"]
    )
    # REDACTED content yields no documents, so no pool events appear.
    assert not any(
        str(e.get("reason", "")).startswith("MachineConfigPool") for e in cs_events
    )
