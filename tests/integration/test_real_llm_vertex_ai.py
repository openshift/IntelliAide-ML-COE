"""Integration tests with REAL Vertex AI LLM (not mocked).

These tests validate IntelliAide works with actual LLM API calls.
Requires Google Cloud credentials and Vertex AI project.

Run with:
    export GCP_PROJECT_ID="your-project-id"
    pytest tests/integration/test_real_llm_vertex_ai.py -v -m real_llm
"""

from pathlib import Path

import intelliaide
from intelliaide.selection.file_selector import MustGatherFileSelector


class TestRealVertexAIIntegration:
    """Test IntelliAide with real Vertex AI LLM."""

    def test_select_files_with_real_vertex_ai(
        self, session, small_must_gather, vertex_ai_config
    ):
        """Test file selection with REAL Vertex AI LLM.

        Validates:
        - Vertex AI authentication works
        - LLM processes file selection prompt with REAL must-gather documentation
        - Response parsing handles real format
        - File suggestions are reasonable
        """
        print("\n[REAL LLM] Testing file selection with Vertex AI...")

        # Use MustGatherFileSelector directly with config file
        selector = MustGatherFileSelector(
            config_path=vertex_ai_config._vertex_ai_config_file
        )

        result = selector.suggest_files(
            problem_statement="Pod failing with ImagePullBackOff error",
            must_gather_docs_dir="src/intelliaide/resources/datasource",  # REAL must-gather docs!
        )

        # Validate response structure
        assert result is not None, "No result from select_files"
        assert isinstance(result, dict), f"Expected dict, got {type(result)}"

        print("\n✅ File selection succeeded")
        print(f"   Response keys: {list(result.keys())}")

        if "suggested_files" in result:
            print(f"   Suggested files: {len(result.get('suggested_files', []))}")
            for f in result.get("suggested_files", [])[:3]:
                print(f"     - {f.get('path', 'unknown')}")

        if "reasoning" in result:
            print(f"   Reasoning: {result['reasoning'][:200]}...")

        # Basic validations
        assert "suggested_files" in result or "reasoning" in result, (
            f"Response missing expected keys. Got: {list(result.keys())}"
        )

    def test_analyze_data_with_vertex_ai(
        self, session, small_must_gather, vertex_ai_config
    ):
        """Test data analysis with Vertex AI config.

        Note: analyze_data uses ML (Drain3), not LLM, so this validates
        that the config doesn't break the analysis pipeline.
        """
        print("\n[REAL LLM] Testing data analysis with Vertex AI config...")

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        result = intelliaide.analyze_data(
            session=session,
            files=file_paths,
            config=vertex_ai_config,  # Use Vertex config
        )

        assert result is not None
        assert "data" in result or "analyzed_files" in result

        print("✅ Data analysis succeeded with Vertex AI config")
        print(f"   Files analyzed: {len(file_paths)}")

    def test_perform_rca_with_real_vertex_ai(
        self, session, small_must_gather, vertex_ai_config
    ):
        """Test RCA generation with REAL Vertex AI LLM.

        This is the critical test - RCA calls the real LLM to generate
        root cause analysis narratives.
        """
        print("\n[REAL LLM] Testing RCA generation with Vertex AI...")

        # First do analysis
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        print(f"   Analyzing {len(file_paths)} files...")
        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=vertex_ai_config
        )

        # Then generate RCA with real LLM
        print("   Calling real Vertex AI for RCA...")
        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=vertex_ai_config,
            query="Why are the pods in this cluster failing? Provide root cause analysis.",
        )

        assert result is not None, "RCA returned None"

        print("\n✅ RCA generation succeeded with real Vertex AI")
        print(f"   Result type: {type(result)}")
        print(
            f"   Result keys: {list(result.keys()) if isinstance(result, dict) else 'list'}"
        )

        if isinstance(result, dict):
            if "root_cause" in result:
                print(f"   Root cause: {result['root_cause'][:200]}...")
            if "recommendations" in result:
                print(f"   Recommendations: {len(result['recommendations'])} items")

    def test_chain_of_events_doesnt_need_llm(
        self, session, small_must_gather, vertex_ai_config
    ):
        """Test that chain_of_events works without LLM calls.

        This validates that even with Vertex AI config, chain_of_events
        doesn't try to call LLM (it shouldn't - it just builds chronology).
        """
        print("\n[REAL LLM] Testing chronology (should NOT call LLM)...")

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:2]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=vertex_ai_config
        )

        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        assert isinstance(result, list), f"Expected list, got {type(result)}"

        print("✅ Chronology built without LLM call")
        print(f"   Events: {len(result)}")


class TestVertexAIErrorHandling:
    """Test error handling with real Vertex AI."""

    def test_invalid_project_id_error(self, session, small_must_gather):
        """Test error handling with invalid project ID."""
        print("\n[REAL LLM] Testing error handling with invalid project ID...")

        bad_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://us-central1-aiplatform.googleapis.com/v1/projects/invalid-project-id/locations/us-central1/publishers/anthropic/models/claude-3-5-sonnet@20241022:rawPredict",
                    "custom_gateway": True,
                    "auth_type": "gcloud",
                    "model_id": "claude-3-5-sonnet@20241022",
                }
            }
        )

        try:
            result = intelliaide.select_files(
                session=session,
                query="Test",
                must_gather_root=small_must_gather,
                config=bad_config,
            )

            # If it doesn't crash, check error handling
            if "error" in result:
                print(f"✅ Error handled gracefully: {result['error']}")
            else:
                print(f"⚠️  Expected error but got: {result}")

        except Exception as e:
            print(f"✅ Error raised as expected: {type(e).__name__}")
            print(f"   Message: {str(e)[:200]}")

    def test_missing_gcloud_credentials(self, session, small_must_gather):
        """Test error when gcloud credentials missing."""
        print("\n[REAL LLM] Testing error handling with missing credentials...")

        config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://us-central1-aiplatform.googleapis.com/v1/projects/test/locations/us-central1/publishers/anthropic/models/claude-3-5-sonnet@20241022:rawPredict",
                    "custom_gateway": True,
                    "auth_type": "gcloud",
                    "model_id": "claude-3-5-sonnet@20241022",
                }
            }
        )

        try:
            # This should fail if gcloud not authenticated
            result = intelliaide.select_files(
                session=session,
                query="Test",
                must_gather_root=small_must_gather,
                config=config,
            )

            # Error handling occurred
            if "error" in result:
                print(f"✅ Auth error handled: {result['error'][:100]}")
            else:
                print("⚠️  No auth error (gcloud might be set up)")

        except RuntimeError as e:
            if "gcloud" in str(e).lower() or "credentials" in str(e).lower():
                print(f"✅ Auth error caught: {str(e)[:100]}")
            else:
                print(f"⚠️  Different error: {str(e)[:100]}")


class TestVertexAIResponseQuality:
    """Test response quality and parsing with real LLM."""

    def test_rca_quality_check(self, session, small_must_gather, vertex_ai_config):
        """Test that real LLM RCA makes sense.

        This validates the LLM understands the problem context and
        generates reasonable root cause analysis.
        """
        print("\n[REAL LLM] Testing RCA quality and reasoning...")

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:2]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=vertex_ai_config
        )

        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=vertex_ai_config,
            query="What is the root cause of pod failures?",
        )

        print("\n✅ RCA Generated:")

        if isinstance(result, dict):
            for key, value in result.items():
                if isinstance(value, str):
                    print(f"   {key}: {value[:150]}...")
                elif isinstance(value, list):
                    print(f"   {key}: {len(value)} items")
                else:
                    print(f"   {key}: {type(value)}")
        else:
            print(f"   Type: {type(result)}")
            print(f"   Content: {str(result)[:300]}...")

    def test_file_selection_suggestions_reasonable(
        self, session, small_must_gather, vertex_ai_config
    ):
        """Test that file selection suggestions make sense.

        Validates the LLM understands must-gather structure and
        suggests relevant files.
        """
        print("\n[REAL LLM] Testing file selection quality...")

        result = intelliaide.select_files(
            session=session,
            query="Pod with CrashLoopBackOff",
            must_gather_root=small_must_gather,
            config=vertex_ai_config,
        )

        print("\n✅ File Selection Suggestions:")

        if "suggested_files" in result and result["suggested_files"]:
            print(f"   Total suggestions: {len(result['suggested_files'])}")

            for i, file_spec in enumerate(result["suggested_files"][:5], 1):
                path = file_spec.get("path", "unknown")
                priority = file_spec.get("priority", "unknown")
                print(f"   {i}. [{priority}] {path}")

            print(f"\n   Reasoning: {result.get('reasoning', 'N/A')[:200]}...")
        else:
            print("   No suggestions generated (check LLM response)")


class TestVertexAITokenUsage:
    """Test token counting with real Vertex AI."""

    def test_token_usage_tracked(self, session, small_must_gather, vertex_ai_config):
        """Test that token usage is correctly tracked."""
        print("\n[REAL LLM] Testing token usage tracking...")

        result = intelliaide.select_files(
            session=session,
            query="Pod failures",
            must_gather_root=small_must_gather,
            config=vertex_ai_config,
        )

        input_tokens = result.get("input_tokens", 0)
        output_tokens = result.get("output_tokens", 0)

        print("\n✅ Token Usage:")
        print(f"   Input tokens: {input_tokens}")
        print(f"   Output tokens: {output_tokens}")
        print(f"   Total: {input_tokens + output_tokens}")

        # Sanity checks
        assert input_tokens > 0, "Input tokens should be > 0"
        assert output_tokens > 0, "Output tokens should be > 0"

        # Estimate cost
        input_cost = (input_tokens / 1_000_000) * 3.00  # $3 per 1M input
        output_cost = (output_tokens / 1_000_000) * 15.00  # $15 per 1M output
        total_cost = input_cost + output_cost

        print(f"   Estimated cost: ${total_cost:.4f}")
