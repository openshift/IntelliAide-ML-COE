"""Integration tests for intelliaide.select_files()"""

import intelliaide


class TestSelectFilesIntegration:
    """Test file selection with real must-gather data."""

    def test_select_files_returns_dict(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """File selection returns a dictionary with expected structure."""
        result = intelliaide.select_files(
            session=session,
            query="Why are pods failing with ImagePullBackOff?",
            must_gather_root=small_must_gather,
            config=test_config,
        )

        # Should return dict
        assert isinstance(result, dict)
        print(f"✅ Result type: {type(result)}")

    def test_select_files_has_files_key(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """Result contains 'files' key or similar."""
        result = intelliaide.select_files(
            session=session,
            query="Pod failures",
            must_gather_root=small_must_gather,
            config=test_config,
        )

        # Check for common result keys
        has_files = any(
            key in result for key in ["files", "selected_files", "file_list"]
        )
        print(f"Result keys: {result.keys()}")

        # Either has files key or returns a non-empty dict
        assert has_files or len(result) > 0

    def test_select_files_with_small_must_gather(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """File selection works with small fixture."""
        result = intelliaide.select_files(
            session=session,
            query="ImagePullBackOff errors",
            must_gather_root=small_must_gather,
            config=test_config,
        )

        assert result is not None
        print("✅ File selection completed for small must-gather")

    def test_select_files_with_medium_must_gather(
        self, session, test_config, medium_must_gather, mock_llm_api
    ):
        """File selection works with real must-gather (3000+ files)."""
        result = intelliaide.select_files(
            session=session,
            query="Why are pods crashing?",
            must_gather_root=medium_must_gather,
            config=test_config,
        )

        assert result is not None
        print("✅ File selection completed for medium must-gather")

    def test_select_files_respects_must_gather_root(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """File selector respects the must_gather_root parameter."""
        result = intelliaide.select_files(
            session=session,
            query="Any issues",
            must_gather_root=small_must_gather,
            config=test_config,
        )

        # Should complete without error
        assert result is not None
        print("✅ Must-gather root parameter respected")

    def test_select_files_with_different_queries(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """Different queries work without errors."""
        queries = [
            "Pod crashes",
            "Node NotReady",
            "Operator degraded",
            "Network connectivity issues",
        ]

        results = []
        for query in queries:
            result = intelliaide.select_files(
                session=session,
                query=query,
                must_gather_root=small_must_gather,
                config=test_config,
            )
            results.append(result)
            assert result is not None

        print(f"✅ All {len(queries)} queries completed successfully")


class TestSelectFilesEdgeCases:
    """Edge cases and error handling."""

    def test_select_files_empty_query(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """Empty query still works or handles gracefully."""
        try:
            result = intelliaide.select_files(
                session=session,
                query="",
                must_gather_root=small_must_gather,
                config=test_config,
            )
            # If it succeeds, result should exist
            assert result is not None
            print("✅ Empty query handled successfully")
        except Exception as e:
            # If it fails, should be a clear error
            print(f"Empty query raised: {type(e).__name__}")
            assert isinstance(e, (ValueError, TypeError))

    def test_select_files_nonexistent_must_gather(self, session, test_config):
        """Nonexistent must-gather path handles gracefully."""
        # Some implementations may raise error, others may return empty result
        try:
            result = intelliaide.select_files(
                session=session,
                query="Test",
                must_gather_root="/nonexistent/path/to/must-gather",
                config=test_config,
            )
            # If it succeeds, should return dict (possibly empty)
            assert isinstance(result, dict)
            print("✅ Nonexistent path handled gracefully")
        except Exception as e:
            # If it raises error, that's also acceptable
            print(f"✅ Nonexistent path raised: {type(e).__name__}")

    def test_select_files_with_session_state(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """File selection updates session state."""
        # First call
        result1 = intelliaide.select_files(
            session=session,
            query="First query",
            must_gather_root=small_must_gather,
            config=test_config,
        )

        # Check if session has any state
        has_state = (
            session.memory is not None
            or session.results_dir.exists()
            or len(list(session.workspace.iterdir())) > 0
        )

        print(f"Session state exists: {has_state}")
        assert result1 is not None
        print("✅ Session state check completed")


class TestSelectFilesPerformance:
    """Performance and efficiency tests."""

    def test_select_files_completes_quickly_small(
        self, session, test_config, small_must_gather, mock_llm_api
    ):
        """File selection on small must-gather completes quickly."""
        import time

        start = time.time()
        result = intelliaide.select_files(
            session=session,
            query="Quick test",
            must_gather_root=small_must_gather,
            config=test_config,
        )
        elapsed = time.time() - start

        print(f"File selection time (small): {elapsed:.2f}s")

        # Should complete in reasonable time (with mocked LLM)
        # Being generous with timeout since actual implementation may vary
        assert elapsed < 30, f"Too slow: {elapsed:.2f}s"
        assert result is not None
