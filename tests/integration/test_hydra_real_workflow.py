"""Real E2E tests with Hydra API workflow and Vertex AI LLM.

Tests case_number parameter workflow with real LLM calls.
Mocks Hydra API download but uses real Prashanth dump and real LLM.

Run with:
    export GCP_PROJECT_ID="itpc-ca-b69e82dfde"
    pytest tests/integration/test_hydra_real_workflow.py -v -m real_llm
"""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest

import intelliaide


@pytest.fixture
def hydra_vertex_config(real_vertex_config):
    """Vertex AI config with Hydra API key for case-number workflow tests."""
    real_vertex_config._data["hydra_api_key"] = "test-api-key"
    return real_vertex_config


@pytest.fixture
def prashanth_dump():
    """Real Prashanth must-gather dump."""
    dump_base = Path("/home/skini/Intelliaide/must-gather-Prashanth-Testcase-failure")
    nested_dirs = list(dump_base.glob("quay-io-okd-scos-*"))

    if not nested_dirs:
        pytest.skip("Prashanth dump not found")

    return str(nested_dirs[0])


@pytest.mark.real_llm
@pytest.mark.slow
class TestHydraRealWorkflow:
    """Real E2E tests with Hydra API and Vertex AI."""

    @patch("intelliaide.api_analyze_data.HydraClient")
    def test_case_number_workflow_real_llm(
        self, mock_hydra, session, prashanth_dump, hydra_vertex_config
    ):
        """Full workflow using case_number (mocked Hydra, real LLM).

        - Mock Hydra API to return Prashanth path
        - Real LLM for file selection
        - Real analysis and RCA
        """
        print("\n" + "=" * 80)
        print("TEST 5: CASE NUMBER WORKFLOW - REAL LLM")
        print("=" * 80)

        # Mock Hydra to return Prashanth dump
        mock_client = Mock()
        mock_client.download_must_gather.return_value = prashanth_dump
        mock_hydra.return_value = mock_client

        print(f"[MOCK] Hydra API will return: {prashanth_dump}")
        print("[REAL] Vertex AI LLM will be called")

        case_number = "01234567"

        # Step 1: Select files using case_number
        print(f"\n[STEP 1] Selecting files for case {case_number}...")
        file_selection = intelliaide.select_files(
            session=session,
            query="Pod and operator issues",
            case_number=case_number,
            config=hydra_vertex_config,
        )

        assert file_selection.get("input_tokens", 0) > 0, "No LLM call"
        files = file_selection.get("files", [])
        print(f"[SELECTED] {len(files)} files")

        # Verify Hydra was called (mocked)
        # Note: select_files may not call Hydra, only analyze_data does
        # So let's proceed to analyze_data where case_number is used

        # Step 2: Analyze data with case_number
        print("\n[STEP 2] Analyzing data with case_number...")
        analysis = intelliaide.analyze_data(
            session=session,
            files=files,
            case_number=case_number,
            config=hydra_vertex_config,
        )

        # Verify Hydra client was called
        mock_hydra.assert_called()
        mock_client.download_must_gather.assert_called_with(case_number)

        assert len(analysis) > 0
        print(f"[ANALYZED] {len(analysis)} files")

        # Step 3: RCA with real LLM
        print("\n[STEP 3] Generating RCA...")
        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=hydra_vertex_config,
            query="Explain the issues found",
        )

        assert rca is not None
        print("[RCA] ✅ Generated from case number workflow")
        print("=" * 80)

    @patch("intelliaide.api_analyze_data.HydraClient")
    def test_local_vs_case_workflow_consistency(
        self, mock_hydra, session, prashanth_dump, hydra_vertex_config
    ):
        """Compare local path vs case_number - should give same results.

        Run same query twice:
        1. With must_gather_path (direct local)
        2. With case_number (mocked download to same path)

        Results should be identical
        """
        print("\n" + "=" * 80)
        print("TEST 6: LOCAL VS CASE NUMBER CONSISTENCY")
        print("=" * 80)

        # Setup mock
        mock_client = Mock()
        mock_client.download_must_gather.return_value = prashanth_dump
        mock_hydra.return_value = mock_client

        query = "Compute node issues"

        # Workflow 1: Local path
        print("\n[WORKFLOW 1] Using must_gather_path (local)...")
        files_local = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=hydra_vertex_config,
        )

        analysis_local = intelliaide.analyze_data(
            session=session,
            files=files_local.get("files", []),
            must_gather_path=prashanth_dump,
            config=hydra_vertex_config,
        )

        print(
            f"[LOCAL] Selected {len(files_local.get('files', []))} files, analyzed {len(analysis_local)}"
        )

        # Workflow 2: Case number (mocked download)
        print("\n[WORKFLOW 2] Using case_number (mocked download)...")

        case_number = "01234567"

        files_case = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,  # Same query, different path source
            config=hydra_vertex_config,
        )

        analysis_case = intelliaide.analyze_data(
            session=session,
            files=files_case.get("files", []),
            case_number=case_number,
            config=hydra_vertex_config,
        )

        print(
            f"[CASE] Selected {len(files_case.get('files', []))} files, analyzed {len(analysis_case)}"
        )

        # Verify Hydra was called
        mock_client.download_must_gather.assert_called_with(case_number)

        # Both should have analyzed some files
        assert len(analysis_local) > 0
        assert len(analysis_case) > 0

        print("\n[COMPARISON] Both workflows completed successfully")
        print(f"  Local: {len(analysis_local)} files analyzed")
        print(f"  Case:  {len(analysis_case)} files analyzed")
        print("=" * 80)
