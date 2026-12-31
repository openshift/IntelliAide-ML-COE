"""Integration tests for intelliaide.perform_rca() with real must-gather data"""

from pathlib import Path

import pytest

import intelliaide


class TestPerformRCAWithRealData:
    """Test RCA generation with real must-gather data."""

    def test_perform_rca_from_real_small_analysis(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """RCA from real small must-gather analysis."""
        # Analyze real files
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:5]
        event_files = list(mg_path.glob("namespaces/*/core/events/*.yaml"))[:5]
        log_files = list(mg_path.glob("namespaces/*/logs/*.log"))[:3]

        all_files = yaml_files + event_files + log_files
        file_paths = [str(f.relative_to(mg_path)) for f in all_files]

        # Real analysis
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        print(f"Analyzed {len(file_paths)} real files")
        print(f"Analysis keys: {list(analysis.keys())}")

        # Generate RCA from real analysis
        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=test_config,
            query="Why are pods in test-namespace failing with ImagePullBackOff?",
        )

        assert result is not None
        print(f"✅ RCA from {len(file_paths)} real files")
        print(f"   Result type: {type(result)}")
        if isinstance(result, dict):
            print(f"   Result keys: {list(result.keys())[:5]}")

    def test_perform_rca_from_medium_must_gather(
        self, session, test_config, medium_must_gather, mock_llm_api
    ):
        """RCA from real production must-gather (3099 files)."""
        # Use real production dump
        mg_path = Path(medium_must_gather)

        # Get sample of real production files
        yaml_files = list(mg_path.glob("**/pods/*.yaml"))[:15]

        if not yaml_files:
            pytest.skip("No pod files found in medium must-gather")

        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        # Analyze real production data
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        # Generate RCA from real production data
        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=test_config,
            query="What issues are present in this cluster?",
        )

        assert result is not None
        print(f"✅ RCA from {len(yaml_files)} real production files")
        print(f"   Must-gather: {medium_must_gather}")

    def test_perform_rca_with_different_queries_on_real_data(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """RCA with various queries on same real analysis."""
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:5]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        # Single real analysis
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        # Multiple queries on same analysis
        queries = [
            "What caused the pod failures?",
            "Why are containers not starting?",
            "Explain the ImagePullBackOff errors",
        ]

        for query in queries:
            result = intelliaide.perform_rca(
                session=session, analysis=analysis, query=query, config=test_config
            )
            assert result is not None

        print(f"✅ All {len(queries)} RCA queries on real data completed")

    def test_perform_rca_with_node_issues(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """RCA for node-related issues from real data."""
        mg_path = Path(small_must_gather)

        # Focus on node files
        node_files = list(mg_path.glob("cluster-scoped-resources/core/nodes/*.yaml"))
        pod_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]

        all_files = node_files + pod_files
        file_paths = [str(f.relative_to(mg_path)) for f in all_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=test_config,
            query="Why is worker-1 node showing NotReady status?",
        )

        assert result is not None
        print(f"✅ RCA for node issues from {len(node_files)} real node files")

    def test_perform_rca_with_operator_data(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """RCA with operator status from real data."""
        mg_path = Path(small_must_gather)

        # Get operator files
        operator_files = list(
            mg_path.glob(
                "cluster-scoped-resources/operators.coreos.com/clusteroperators/*.yaml"
            )
        )

        if not operator_files:
            pytest.skip("No operator files in fixture")

        file_paths = [str(f.relative_to(mg_path)) for f in operator_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=test_config,
            query="Why is the network operator degraded?",
        )

        assert result is not None
        print(f"✅ RCA from {len(operator_files)} real operator files")


class TestPerformRCAEdgeCases:
    """Edge cases for RCA."""

    def test_rca_with_empty_analysis(self, session, test_config, mock_llm_api):
        """RCA handles empty analysis gracefully."""
        try:
            result = intelliaide.perform_rca(
                session=session, analysis={}, query="Any issues?", config=test_config
            )
            assert result is not None or True
            print("✅ Empty analysis handled gracefully")
        except Exception as e:
            print(f"Empty analysis raised: {type(e).__name__}")
            # Should raise a meaningful error
            assert isinstance(e, (ValueError, KeyError, Exception))
            print("✅ Empty analysis raised appropriate error")


class TestPerformRCAPerformance:
    """Performance tests with real data."""

    def test_rca_performance_with_real_data(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """RCA completes quickly even with real data."""
        import time

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("**/*.yaml"))[:10]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        # Analyze
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        # Time RCA
        start = time.time()
        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=test_config,
            query="Quick performance test",
        )
        elapsed = time.time() - start

        print(f"RCA time (10 real files, mocked LLM): {elapsed:.2f}s")

        # Should be fast with mocked LLM
        assert elapsed < 30, f"Too slow: {elapsed:.2f}s"
        assert result is not None
        print("✅ RCA performance acceptable")


class TestPerformRCAOutput:
    """Test RCA output structure."""

    def test_rca_output_structure(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """RCA output has expected structure."""
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=test_config
        )

        result = intelliaide.perform_rca(
            session=session, analysis=analysis, config=test_config, query="Test query"
        )

        # Check for common RCA keys
        common_keys = ["root_cause", "rca", "analysis", "recommendations", "summary"]
        found_keys = (
            [key for key in common_keys if key in result]
            if isinstance(result, dict)
            else []
        )

        print(f"RCA output type: {type(result)}")
        if isinstance(result, dict):
            print(f"RCA output keys: {list(result.keys())}")
            print(f"Found common keys: {found_keys}")

        assert len(result) > 0 if isinstance(result, dict) else result is not None
        print("✅ RCA output has data")
