# IntelliAide-ML-COE

AI-powered Root Cause Analysis for OpenShift must-gather data.

**Full Python API reference:** [INTELLIAIDE_TECHNICAL_DOCUMENTATION.md](docs/INTELLIAIDE_TECHNICAL_DOCUMENTATION.md) (signatures, LLM vs offline, examples).

## Installation

```bash
pip install -e .
```

With optional extras:

```bash
pip install intelliaide[export]   # PDF/Word/DAG export
pip install intelliaide[api]      # FastAPI server
pip install intelliaide[dev]      # Tests, lint, build (contributors)
pip install intelliaide[all]      # Everything
```

## Quick Start

```python
import intelliaide

session = intelliaide.AnalysisSession(workspace="/tmp/analysis-001")
config = intelliaide.IntelliAideConfig.from_file("config.json")

# Full pipeline (LLM)
result = intelliaide.run(
    session,
    user_query="Pod CrashLoopBackOff in namespace X",
    must_gather_root="/path/to/must-gather",
    config=config,
)

# Or call stages independently
files = intelliaide.select_files(
    session, query="...", must_gather_root="...", config=config
)
analysis = intelliaide.ml_compression(session, files=["file1.yaml"], config=config)
events = intelliaide.chain_of_events(yaml_payload=analysis, log_entries=[])
rca = intelliaide.perform_rca(session, analysis=analysis, config=config, query="...")

# COE chronology (offline) — always JSON + HTML
coe = intelliaide.build_coe_chronology(session, "/path/to/must-gather-or-events.yaml")
# coe["output_path"], coe["html_output_path"]
```

## Public API (`intelliaide.__all__`)

| Symbol | LLM? | Description |
|--------|------|-------------|
| `AnalysisSession` | — | Per-run workspace and results directory |
| `IntelliAideConfig` | — | Config from file, dict, or defaults |
| `select_files` | Yes | LLM-driven file selection |
| `ml_compression` | No | ML compression / classification (`analyze_data` alias) |
| `chain_of_events` | No | Time-ordered timeline from ML output |
| `build_coe_chronology` | No | Full JSON; optional RA Pod JSON + HTML (flags default on) |
| `export_coe_chronology_html` | No | Regenerate HTML from COE JSON |
| `perform_rca` | Yes | LLM root cause analysis |
| `generate_causal_dag` | Yes | Causal DAG from RCA |
| `run` | Yes | Full RCA pipeline |
| `continue_with_feedback` | Yes | Deeper analysis from user feedback |
| `check_llm_availability` | — | LLM health check |
| `validate_token_budget` | — | Token budget pre-flight |
| `HydraClient` | — | Red Hat Hydra API client |
| `HydraAPIError` | — | Hydra error type |
| `download_must_gather_from_case` | — | Download must-gather from case number |

Parameter details and copy-paste examples: **§3–§4** in [INTELLIAIDE_TECHNICAL_DOCUMENTATION.md](docs/INTELLIAIDE_TECHNICAL_DOCUMENTATION.md).

## Development

```bash
make install-dev   # pip install -e ".[dev]" + pre-commit install
make test          # offline unit suite (the openshift-ci scope)
make lint          # ruff check + format check
make build         # wheel + sdist
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the pull-request workflow (DCO
sign-off, prow `/lgtm` + `/approve`).
