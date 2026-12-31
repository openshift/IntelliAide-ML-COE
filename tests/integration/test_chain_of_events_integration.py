"""Integration tests for intelliaide.chain_of_events() with real must-gather data"""

from pathlib import Path

import pytest

import intelliaide


class TestChainOfEventsWithRealData:
    """Test chronology building with real must-gather analysis."""

    def test_chain_of_events_from_real_small_analysis(
        self, session, test_config, small_must_gather
    ):
        """Chain of events from real small must-gather analysis."""
        # Analyze real must-gather files
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:5]
        log_files = list(mg_path.glob("namespaces/*/logs/*.log"))[:3]

        all_files = yaml_files + log_files
        file_paths = [str(f.relative_to(mg_path)) for f in all_files]

        # Run real analysis
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        print(f"Analysis keys: {list(analysis.keys())}")

        # Build chronology from real analysis
        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        assert result is not None
        assert isinstance(result, list), f"Expected list, got {type(result)}"
        print(f"✅ Chain of events from {len(file_paths)} real files")
        print(f"   Result type: {type(result)}")
        print(f"   Number of events: {len(result)}")

    def test_chain_of_events_from_medium_must_gather(
        self, session, test_config, medium_must_gather
    ):
        """Chain of events from real production must-gather (3099 files)."""
        # Use real production dump
        mg_path = Path(medium_must_gather)

        # Get a sample of real files
        yaml_files = list(mg_path.glob("**/pods/*.yaml"))[:10]

        if not yaml_files:
            pytest.skip("No pod files found in medium must-gather")

        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        # Analyze real production data
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        # Build chronology from real production data
        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        assert result is not None
        print(f"✅ Chain of events from {len(yaml_files)} real production files")
        print(f"   Must-gather: {medium_must_gather}")

    def test_chain_of_events_with_events_files(
        self, session, test_config, small_must_gather
    ):
        """Chain of events including event files."""
        mg_path = Path(small_must_gather)

        # Get pods and events
        pod_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        event_files = list(mg_path.glob("namespaces/*/core/events/*.yaml"))[:5]

        all_files = pod_files + event_files
        file_paths = [str(f.relative_to(mg_path)) for f in all_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        assert result is not None
        print(f"✅ Chronology from {len(pod_files)} pods + {len(event_files)} events")

    def test_chain_of_events_with_node_data(
        self, session, test_config, small_must_gather
    ):
        """Chain of events with node status data."""
        mg_path = Path(small_must_gather)

        # Get nodes and pods
        node_files = list(mg_path.glob("cluster-scoped-resources/core/nodes/*.yaml"))
        pod_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]

        all_files = node_files + pod_files
        file_paths = [str(f.relative_to(mg_path)) for f in all_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        assert result is not None
        print(f"✅ Chronology from {len(node_files)} nodes + {len(pod_files)} pods")


class TestChainOfEventsEdgeCases:
    """Edge cases for chain of events."""

    def test_chain_of_events_with_empty_data(self, session):
        """Chain of events handles empty data gracefully."""
        result = intelliaide.chain_of_events(yaml_payload={}, log_entries=[])

        # Should handle gracefully - returns empty list
        assert isinstance(result, list)
        print(f"✅ Empty data handled gracefully (returned {len(result)} events)")

    def test_chain_of_events_with_only_yaml(
        self, session, test_config, small_must_gather
    ):
        """Chain of events with only YAML, no logs."""
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=[],  # No logs
        )

        assert result is not None
        print("✅ Handles YAML-only input from real data")


class TestChainOfEventsPerformance:
    """Performance tests for chain of events."""

    def test_chain_of_events_completes_quickly(
        self, session, test_config, small_must_gather
    ):
        """Chain of events completes in reasonable time."""
        import time

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("**/*.yaml"))[:10]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        # Analyze
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        # Time chronology building
        start = time.time()
        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )
        elapsed = time.time() - start

        print(f"Chain of events time: {elapsed:.2f}s")

        # Should complete quickly
        assert elapsed < 30, f"Too slow: {elapsed:.2f}s"
        assert result is not None
        print("✅ Performance acceptable")
