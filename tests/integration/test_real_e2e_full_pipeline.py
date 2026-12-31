"""Real E2E tests with actual Vertex AI LLM and Prashanth must-gather dump.

NO MOCKS - Uses:
- Real Vertex AI API calls
- Real Prashanth must-gather (3,099 YAML files)
- Real ML classification (Drain3)
- Real LLM for RCA generation

Run with:
    export GCP_PROJECT_ID="itpc-ca-b69e82dfde"
    pytest tests/integration/test_real_e2e_full_pipeline.py -v -m real_llm
"""

from datetime import datetime
from pathlib import Path

import pytest

import intelliaide


@pytest.fixture
def prashanth_dump():
    """Real Prashanth must-gather dump (3,099 YAML files)."""
    # The inner directory with actual files
    dump_base = Path("/home/skini/Intelliaide/must-gather-Prashanth-Testcase-failure")

    # Find the nested directory with actual must-gather files
    nested_dirs = list(dump_base.glob("quay-io-okd-scos-*"))

    if not nested_dirs:
        pytest.skip("Prashanth dump not found")

    dump_path = nested_dirs[0]

    # Verify structure
    yaml_files = list(dump_path.glob("**/*.yaml"))
    assert len(yaml_files) > 0, f"No YAML files in {dump_path}"

    print(f"\n[REAL DUMP] Using: {dump_path}")
    print(f"[REAL DUMP] YAML files: {len(yaml_files)}")

    return str(dump_path)


@pytest.mark.real_llm
@pytest.mark.slow
@pytest.mark.expensive
class TestRealE2EFullPipeline:
    """E2E pipeline tests with REAL Vertex AI LLM and Prashanth dump."""

    def test_complete_pipeline_pod_issues_real_llm(
        self, session, prashanth_dump, real_vertex_config
    ):
        """Full pipeline: select_files → analyze_data → chain_of_events → perform_rca.

        REAL: Vertex AI LLM + Prashanth dump + ML classification

        Problem: Pod CrashLoopBackOff errors
        Expected: LLM selects pod-related files, analysis detects issues, RCA explains cause
        """
        print("\n" + "=" * 80)
        print("TEST 1: FULL PIPELINE - POD ISSUES")
        print("=" * 80)
        print(
            f"[REAL LLM] Vertex AI project: {real_vertex_config.raw.get('claude', {}).get('api_url', 'N/A')[:60]}..."
        )
        print(f"[REAL DUMP] Source: {prashanth_dump}")

        query = "Pod CrashLoopBackOff errors in cluster"
        print(f"[QUERY] {query}")

        # Step 1: SELECT FILES (real LLM call)
        print("\n[STEP 1] Selecting files with REAL Vertex AI...")
        start_time = datetime.now()

        file_selection = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=real_vertex_config,
        )

        select_time = (datetime.now() - start_time).total_seconds()
        print(
            f"[RESULT] Selected {len(file_selection.get('files', []))} files in {select_time:.1f}s"
        )
        print(
            f"[TOKENS] Input: {file_selection.get('input_tokens', 0)}, Output: {file_selection.get('output_tokens', 0)}"
        )

        # Validate real LLM call happened
        assert file_selection.get("input_tokens", 0) > 0, (
            "No input tokens - LLM not called"
        )
        assert file_selection.get("output_tokens", 0) > 0, (
            "No output tokens - LLM not called"
        )
        assert len(file_selection.get("files", [])) > 0, "No files selected"

        selected_files = file_selection["files"]

        # Step 2: ANALYZE DATA (real ML classification)
        print("\n[STEP 2] Analyzing data with ML classification...")
        start_time = datetime.now()

        analysis = intelliaide.analyze_data(
            session=session,
            files=selected_files,
            must_gather_path=prashanth_dump,
            config=real_vertex_config,
        )

        analyze_time = (datetime.now() - start_time).total_seconds()
        print(f"[RESULT] Analyzed {len(analysis)} files in {analyze_time:.1f}s")

        assert analysis is not None
        assert len(analysis) > 0, "No analysis results"

        # Step 3: CHRONOLOGY (build timeline)
        print("\n[STEP 3] Building chronology from analysis...")
        start_time = datetime.now()

        chronology = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        chrono_time = (datetime.now() - start_time).total_seconds()
        print(f"[RESULT] {len(chronology)} events in timeline ({chrono_time:.1f}s)")

        assert isinstance(chronology, list)

        # Step 4: RCA GENERATION (real LLM call)
        print("\n[STEP 4] Generating RCA with REAL Vertex AI...")
        start_time = datetime.now()

        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=real_vertex_config,
            query=f"{query}. Based on the analysis, explain the root cause.",
        )

        rca_time = (datetime.now() - start_time).total_seconds()

        # Validate RCA
        assert rca is not None, "RCA generation failed"
        print(f"[RESULT] RCA generated in {rca_time:.1f}s")

        if isinstance(rca, dict):
            print(f"[RCA] Keys: {list(rca.keys())}")
            if "root_cause" in rca:
                print(f"[RCA] Root cause: {str(rca['root_cause'])[:150]}...")
            if "input_tokens" in rca:
                print(
                    f"[TOKENS] RCA - Input: {rca.get('input_tokens', 0)}, Output: {rca.get('output_tokens', 0)}"
                )
                assert rca.get("input_tokens", 0) > 0, "RCA: No input tokens"
                assert rca.get("output_tokens", 0) > 0, "RCA: No output tokens"

        # Summary
        total_time = select_time + analyze_time + chrono_time + rca_time
        print(f"\n[SUMMARY] Complete pipeline in {total_time:.1f}s")
        print(f"  - File selection: {select_time:.1f}s")
        print(f"  - Analysis: {analyze_time:.1f}s")
        print(f"  - Chronology: {chrono_time:.1f}s")
        print(f"  - RCA: {rca_time:.1f}s")
        print("=" * 80)

    def test_complete_pipeline_network_issues_real_llm(
        self, session, prashanth_dump, real_vertex_config
    ):
        """Full pipeline for network/networking problems.

        Different problem category to test diverse file selection
        """
        print("\n" + "=" * 80)
        print("TEST 2: FULL PIPELINE - NETWORK ISSUES")
        print("=" * 80)

        query = "Network connectivity failures between pods and services"

        # Step 1: File selection
        print(f"\n[QUERY] {query}")
        file_selection = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=real_vertex_config,
        )

        assert file_selection.get("input_tokens", 0) > 0, "No LLM call"
        files = file_selection.get("files", [])
        assert len(files) > 0, "No files selected"
        print(f"[SELECTED] {len(files)} files")

        # Step 2: Analysis
        print("\n[ANALYZING] Selected files...")
        analysis = intelliaide.analyze_data(
            session=session,
            files=files,
            must_gather_path=prashanth_dump,
            config=real_vertex_config,
        )

        assert len(analysis) > 0, "No analysis"
        print(f"[ANALYZED] {len(analysis)} files")

        # Step 3: Chronology
        chronology = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )
        print(f"[CHRONOLOGY] {len(chronology)} events")

        # Step 4: RCA
        print("\n[RCA] Generating...")
        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=real_vertex_config,
            query=f"{query}. Provide root cause analysis.",
        )

        assert rca is not None
        print("[RCA] ✅ Generated successfully")
        print("=" * 80)

    def test_complete_pipeline_storage_issues_real_llm(
        self, session, prashanth_dump, real_vertex_config
    ):
        """Full pipeline for storage/PersistentVolume issues.

        Tests storage-specific file selection patterns
        """
        print("\n" + "=" * 80)
        print("TEST 3: FULL PIPELINE - STORAGE ISSUES")
        print("=" * 80)

        query = "PersistentVolume and PersistentVolumeClaim mount failures"

        print(f"[QUERY] {query}")
        file_selection = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=real_vertex_config,
        )

        assert file_selection.get("input_tokens", 0) > 0
        files = file_selection.get("files", [])
        assert len(files) > 0
        print(f"[SELECTED] {len(files)} files")

        analysis = intelliaide.analyze_data(
            session=session,
            files=files,
            must_gather_path=prashanth_dump,
            config=real_vertex_config,
        )

        assert len(analysis) > 0
        print(f"[ANALYZED] {len(analysis)} files")

        chronology = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        print(f"[CHRONOLOGY] {len(chronology)} events")

        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=real_vertex_config,
            query="What is causing storage mount failures?",
        )

        assert rca is not None
        print("[RCA] ✅ Generated")
        print("=" * 80)

    def test_complete_pipeline_operator_degraded_real_llm(
        self, session, prashanth_dump, real_vertex_config
    ):
        """Full pipeline for cluster operator degradation issues.

        Tests operator monitoring and status files
        """
        print("\n" + "=" * 80)
        print("TEST 4: FULL PIPELINE - OPERATOR ISSUES")
        print("=" * 80)

        query = "Cluster operators in degraded state and why they are degraded"

        print(f"[QUERY] {query}")
        file_selection = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=real_vertex_config,
        )

        assert file_selection.get("input_tokens", 0) > 0
        files = file_selection.get("files", [])
        assert len(files) > 0
        print(f"[SELECTED] {len(files)} files")

        analysis = intelliaide.analyze_data(
            session=session,
            files=files,
            must_gather_path=prashanth_dump,
            config=real_vertex_config,
        )

        assert len(analysis) > 0
        print(f"[ANALYZED] {len(analysis)} files")

        chronology = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        print(f"[CHRONOLOGY] {len(chronology)} events")

        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=real_vertex_config,
            query="Explain which operators are degraded and why.",
        )

        assert rca is not None
        print("[RCA] ✅ Generated")
        print("=" * 80)
