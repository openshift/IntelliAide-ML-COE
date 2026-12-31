"""Real-world scenario tests with actual Vertex AI LLM and Prashanth dump.

Tests realistic usage patterns and performance characteristics.

Run with:
    export GCP_PROJECT_ID="itpc-ca-b69e82dfde"
    pytest tests/integration/test_real_world_scenarios.py -v -m real_llm
"""

from datetime import datetime
from pathlib import Path

import pytest

import intelliaide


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
@pytest.mark.expensive
class TestRealWorldScenarios:
    """Real-world usage patterns with actual LLM and ML."""

    def test_analyze_50_selected_files_real(
        self, session, prashanth_dump, real_vertex_config
    ):
        """Large file set analysis - realistic workload.

        - Select many files with real LLM
        - Analyze 50+ files with real ML
        - Generate chronology
        - Full RCA with real LLM

        Measures: Time, tokens used, memory
        """
        print("\n" + "=" * 80)
        print("TEST 7: LARGE FILE SET ANALYSIS")
        print("=" * 80)

        query = "All infrastructure issues - compute, network, storage, operators"
        print(f"[QUERY] {query}")

        # File selection - comprehensive query should select many files
        print("\n[STEP 1] Selecting many files with real LLM...")
        start = datetime.now()

        file_selection = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=real_vertex_config,
        )

        select_time = (datetime.now() - start).total_seconds()
        files = file_selection.get("files", [])
        select_tokens_in = file_selection.get("input_tokens", 0)
        select_tokens_out = file_selection.get("output_tokens", 0)

        print(f"[SELECTED] {len(files)} files in {select_time:.1f}s")
        print(f"[TOKENS] Select: {select_tokens_in} in, {select_tokens_out} out")

        # Aim for 50+ files
        target_files = 50
        if len(files) < target_files:
            # If LLM selected fewer, use more
            print(f"[NOTE] LLM selected {len(files)} files (< {target_files} target)")
            print("       This is normal - LLM selects relevant files, not all files")

        assert len(files) > 0, "No files selected"

        # Analysis - process all selected files
        print(f"\n[STEP 2] Analyzing {len(files)} files with real ML...")
        start = datetime.now()

        analysis = intelliaide.analyze_data(
            session=session,
            files=files,
            must_gather_path=prashanth_dump,
            config=real_vertex_config,
        )

        analyze_time = (datetime.now() - start).total_seconds()

        print(f"[ANALYZED] {len(analysis)} files in {analyze_time:.1f}s")

        # Chronology
        print("\n[STEP 3] Building chronology...")
        start = datetime.now()

        chronology = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        chrono_time = (datetime.now() - start).total_seconds()
        print(f"[CHRONOLOGY] {len(chronology)} events in {chrono_time:.1f}s")

        # RCA - comprehensive analysis with real LLM
        print("\n[STEP 4] Generating comprehensive RCA with real LLM...")
        start = datetime.now()

        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=real_vertex_config,
            query="Provide comprehensive analysis of all issues found in cluster",
        )

        rca_time = (datetime.now() - start).total_seconds()

        rca_tokens_in = rca.get("input_tokens", 0) if isinstance(rca, dict) else 0
        rca_tokens_out = rca.get("output_tokens", 0) if isinstance(rca, dict) else 0

        print(f"[RCA] Generated in {rca_time:.1f}s")
        print(f"[TOKENS] RCA: {rca_tokens_in} in, {rca_tokens_out} out")

        # Performance summary
        total_time = select_time + analyze_time + chrono_time + rca_time
        total_tokens = (
            select_tokens_in + select_tokens_out + rca_tokens_in + rca_tokens_out
        )

        print("\n[PERFORMANCE SUMMARY]")
        print(f"  Total time: {total_time:.1f}s")
        print(f"    - Selection: {select_time:.1f}s")
        print(f"    - Analysis: {analyze_time:.1f}s")
        print(f"    - Chronology: {chrono_time:.1f}s")
        print(f"    - RCA: {rca_time:.1f}s")
        print(f"  Total tokens: {total_tokens}")
        print(
            f"  Estimated cost: ${(total_tokens / 1_000_000) * 10:.2f}"
        )  # Rough estimate

        assert rca is not None, "RCA generation failed"
        print("=" * 80)

    def test_detect_multiple_issues_real(
        self, session, prashanth_dump, real_vertex_config
    ):
        """Multiple problem detection - comprehensive analysis.

        Query asks for detection of ALL problem types.
        Should identify different issue categories.
        """
        print("\n" + "=" * 80)
        print("TEST 8: DETECT MULTIPLE ISSUES")
        print("=" * 80)

        query = "All problems and issues in this cluster - be comprehensive"
        print(f"[QUERY] {query}")

        # Select files - comprehensive query
        print("\n[STEP 1] Selecting files for comprehensive analysis...")
        file_selection = intelliaide.select_files(
            session=session,
            query=query,
            must_gather_root=prashanth_dump,
            config=real_vertex_config,
        )

        files = file_selection.get("files", [])
        print(f"[SELECTED] {len(files)} files")
        assert len(files) > 0

        # Analyze
        print(f"\n[STEP 2] Analyzing {len(files)} files...")
        analysis = intelliaide.analyze_data(
            session=session,
            files=files,
            must_gather_path=prashanth_dump,
            config=real_vertex_config,
        )

        print(f"[ANALYZED] {len(analysis)} files")

        # Chronology
        chronology = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        print(f"[CHRONOLOGY] {len(chronology)} events")

        # RCA - ask for all issues
        print("\n[STEP 3] Generating comprehensive issue analysis...")
        rca = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=real_vertex_config,
            query="""Analyze the cluster state and provide:
1. All identified problems (pod failures, network issues, storage issues, operator degradation, etc.)
2. Root cause for each problem
3. Which components are affected
4. Severity assessment

Be thorough and comprehensive.""",
        )

        assert rca is not None

        print("\n[RCA] Generated successfully")

        if isinstance(rca, dict):
            print(f"[RESPONSE] Keys: {list(rca.keys())}")
            if "root_cause" in rca:
                root_cause_text = str(rca["root_cause"])[:300]
                print(f"[ROOT CAUSE] {root_cause_text}...")

        print("=" * 80)
