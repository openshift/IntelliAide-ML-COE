# IntelliAide — Quick Start

Install from the repository root:

```bash
pip install -e .
```

## Analyze a must-gather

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

# COE chronology (offline) — always JSON + HTML
coe = intelliaide.build_coe_chronology(session, "/path/to/must-gather-or-events.yaml")
# coe["output_path"], coe["html_output_path"]
```

## Download must-gather from a Red Hat case

```python
import intelliaide

client = intelliaide.HydraClient()
must_gather_root = client.download_must_gather("01234567")

# or
must_gather_root = intelliaide.download_must_gather_from_case("01234567")
```

Pass `must_gather_root` to `intelliaide.run` or `intelliaide.build_coe_chronology`.

API details: [INTELLIAIDE_TECHNICAL_DOCUMENTATION.md](INTELLIAIDE_TECHNICAL_DOCUMENTATION.md). Hydra authentication: [OAUTH2_AUTHENTICATION.md](OAUTH2_AUTHENTICATION.md).
