# IntelliAide Python Library — Integration Guide

**Module:** `intelliaide`
**Version:** 0.1.0
**Python:** ≥ 3.11
**Wheel:** built with `python -m build` and not stored in git (pure Python — works on x86_64 and aarch64) **Last Updated:** September 2026

---

## Table of Contents

1. [Overview](#1-overview)
2. [Installation](#2-installation)
3. [API Reference](#3-api-reference)
4. [Usage Examples (with Real Output)](#4-usage-examples-with-real-output)
5. [Configuration](#5-configuration)
6. [Troubleshooting](#6-troubleshooting)

---

## 1. Overview

IntelliAide is an AI-powered Root Cause Analysis (RCA) library for OpenShift must-gather data. It is packaged as a `pip install`-able Python library for integration by **Pen Drive**, **Prodigy**, and other downstream tools.

### What It Does

1. `ml_compression()` — Compresses and classifies must-gather files (YAML manifests, container logs) using Drain3 template mining and critical-field extraction. **Runs fully offline — no LLM, no API key, no network.**
2. `chain_of_events()` — Builds a time-ordered event timeline from the classified data. **Also fully offline.**
3. `build_coe_chronology()` — ML COE pipeline: Kubernetes **Event** YAML → `chronology_chains.json` + offline `chronology_report.html`. **Offline.** *(Distinct from* `chain_of_events()` *— see §3.4.)*

3b. `export_coe_chronology_html()` — Regenerate `chronology_report.html` from an existing COE JSON document (no pipeline re-run). **Offline.**
4. `select_files()` — Uses an LLM to pick the most relevant files from a must-gather bundle. *(Requires LLM API key.)*
5. `perform_rca()` — Sends classified data to an LLM for root cause analysis. *(Requires LLM API key.)*
6. `generate_causal_dag()` — Extracts a causal graph from the RCA report. *(Requires LLM API key.)*
7. `run()` — Runs the full pipeline end-to-end (composes all of the above). *(Requires LLM API key.)*

### Pipeline Diagram

```
User Problem Statement
        │
        ▼
┌─────────────────────┐
│   select_files()    │  ← LLM picks relevant files from must-gather
└────────┬────────────┘
         │  List of file paths
         ▼
┌─────────────────────┐
│  ml_compression()   │  ← ML compression (Drain3 + YAML critical fields)  ⚡ OFFLINE
└────────┬────────────┘
         │  Classified data dict
         ▼
┌─────────────────────┐
│ chain_of_events()   │  ← Builds time-ordered event chronology  ⚡ OFFLINE
└────────┬────────────┘
         │  Event list
         ▼
┌─────────────────────┐
│   perform_rca()     │  ← LLM generates root cause analysis
└────────┬────────────┘
         │  RCA report dict
         ▼
┌─────────────────────────┐
│ generate_causal_dag()   │  ← LLM extracts causal DAG from RCA text
└─────────────────────────┘

Full pipeline shortcut: intelliaide.run()  (composes all of the above)
```

---



## 2. Installation



### From Wheel File (Recommended)

You will receive the wheel file `intelliaide-0.1.0-py3-none-any.whl` via shared drive.

```bash
# Install the wheel directly
pip install intelliaide-0.1.0-py3-none-any.whl
```



### Verify Installation

```bash
$ python -c "import intelliaide; print(intelliaide.__version__)"
0.1.0
```



### Offline / Air-Gapped Installation

For machines without internet access:

**Step 1** — On an internet-connected machine, download the wheel + all dependencies:

```bash
mkdir intelliaide-offline
pip download intelliaide-0.1.0-py3-none-any.whl -d ./intelliaide-offline/
```

**Step 2** — Transfer the `intelliaide-offline/` folder to the target machine (USB, SCP, etc.)

**Step 3** — Install on the target machine:

```bash
pip install --no-index --find-links ./intelliaide-offline/ intelliaide
```



### Prerequisites

- **Python 3.11+** (3.12 also supported)
- **OS:** Linux (Fedora, RHEL), macOS
- **Architecture:** The wheel is `py3-none-any` — same file works on x86_64 and aarch64



### Core Dependencies (auto-installed with the wheel)


| Package       | Purpose                                           |
| ------------- | ------------------------------------------------- |
| `PyYAML`      | YAML file parsing                                 |
| `drain3`      | Drain3 log template mining                        |
| `odfpy`       | ODF document parsing for keyfields reference data |
| `requests`    | HTTP client (for LLM API calls)                   |
| `google-auth` | GCP Vertex AI authentication                      |


---



## 3. API Reference

All functions are imported directly from `intelliaide`:

```python
import intelliaide
```



### 3.1 Core Classes


| Class               | Description                                                                            |
| ------------------- | -------------------------------------------------------------------------------------- |
| `IntelliAideConfig` | Configuration container. Load from JSON file, dict, or defaults.                       |
| `AnalysisSession`   | Isolated per-analysis workspace. Manages session ID, workspace, and results directory. |




### 3.2 Pipeline Functions


| Function                       | Needs LLM? | What It Does                                                                                                                                              |
| ------------------------------ | ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ml_compression()`             | ❌ No       | Compresses and classifies YAML manifests + logs using Drain3 + critical-field extraction. Returns structured JSON summary of errors, warnings, anomalies. |
| `chain_of_events()`            | ❌ No       | Builds a time-ordered event timeline from classified data + log timestamps.                                                                               |
| `build_coe_chronology()`       | ❌ No       | Full `chronology_chains.json`; optional `chronology_chains_ra_pods.json`, `chronology_report.html` (flags default **true**).                              |
| `export_coe_chronology_html()` | ❌ No       | Render/write HTML from an existing COE JSON dict (regenerate report only).                                                                                |
| `select_files()`               | ✅ Yes      | LLM picks relevant files from a must-gather bundle based on a problem statement.                                                                          |
| `perform_rca()`                | ✅ Yes      | Sends classified data to LLM for root cause analysis.                                                                                                     |
| `generate_causal_dag()`        | ✅ Yes      | Extracts a causal DAG (cause→effect graph) from the RCA report.                                                                                           |
| `run()`                        | ✅ Yes      | Full pipeline: select_files → ml_compression → chain_of_events → perform_rca → generate_causal_dag.                                                       |
| `continue_with_feedback()`     | ✅ Yes      | Deepens a previous RCA based on user feedback.                                                                                                            |




### 3.3 Utility Functions


| Function                   | What It Does                                                               |
| -------------------------- | -------------------------------------------------------------------------- |
| `check_llm_availability()` | Verifies LLM API endpoint is reachable.                                    |
| `validate_token_budget()`  | Pre-flight check: estimates if the request fits in the LLM context window. |




### 3.4 Hydra (must-gather download)


| Symbol                             | What It Does                                                  |
| ---------------------------------- | ------------------------------------------------------------- |
| `HydraClient`                      | Client for Red Hat Hydra support-case attachments API.        |
| `HydraAPIError`                    | Exception type for Hydra API failures.                        |
| `download_must_gather_from_case()` | Download must-gather archive for a case number to local disk. |




### 3.5 Function Signatures

`AnalysisSession` — per-run workspace:

```python
session = intelliaide.AnalysisSession(workspace="/tmp/my-run")
# session.session_id, session.workspace, session.results_dir
```

`IntelliAideConfig` — load once per run:

```python
config = intelliaide.IntelliAideConfig.from_file("config.json")
# or: from_dict({...}), from_defaults()
```

`select_files()` — LLM file picking:

```python
paths = intelliaide.select_files(
    session,
    query="Pod CrashLoopBackOff in namespace X",
    must_gather_root="/path/to/must-gather",
    config=config,
)
```

`ml_compression()` — the core offline function:

```python
result = intelliaide.ml_compression(
    session,  # AnalysisSession
    files=["pods.yaml", "app.log"],  # list of file paths (relative to must-gather root)
    must_gather_path="/path/to/dump",  # path to must-gather directory
    config=config,  # IntelliAideConfig (optional)
)
# Returns: dict with keys: data, ml_classification_result, log_processing_result, analyzed_files
```

`chain_of_events()` — build timeline from classified data:

```python
events = intelliaide.chain_of_events(
    yaml_payload=result.get(
        "data", {}
    ),  # classified YAML payload from ml_compression()
    log_entries=log_entries,  # optional list of {"file": ..., "content": ...}
)
# Returns: list[dict] — each entry has timestamp, source, description
```

`build_coe_chronology()` — COE entity chains from must-gather Event YAML (OAPE-1057):

```python
session = intelliaide.AnalysisSession(workspace="/tmp/my-run")
result = intelliaide.build_coe_chronology(
    session,
    must_gather_path="/path/to/must-gather-root",
    output_dir=None,
    export_html=None,  # default True (config step9_reports.export_html)
    export_ra_pods_json=None,  # default True (config step9_reports.export_ra_pods_json)
)
# Always: chronology_chains.json
# If export_ra_pods_json: chronology_chains_ra_pods.json (requires_attention Pod/* only)
# If export_html: chronology_report.html (summary of full JSON)
# Returns: output_path, optional ra_pods_output_path, optional html_output_path, data, ...
```

`export_coe_chronology_html()` — regenerate HTML from JSON (optional path):

```python
import json

with open(result["output_path"], encoding="utf-8") as f:
    doc = json.load(f)
intelliaide.export_coe_chronology_html(
    doc,
    "/path/to/chronology_report.html",
    kind="all",  # default; matches resources/coe/config.yaml html_kind
    samples=2,
    json_source_path=result["output_path"],
)
```

Or CLI: `python -m intelliaide.coe.step9_export.html_report --input chronology_chains.json --output chronology_report.html`


| `must_gather_path`                                  | Behavior                     |
| --------------------------------------------------- | ---------------------------- |
| MG directory (with `namespaces/*/core/events.yaml`) | Auto-expanded to events glob |
| Directory of `*.yaml` / `*.yml` event files         | Glob `dir/*.yaml`            |
| Single events YAML file or glob string              | Used as-is                   |


Pipeline is fixed to **hybrid clustering + n-gram sequence mining** (not configurable on the public API). Report exports run in **step 8** (`step9_reports` in config).

`perform_rca()` / `generate_causal_dag()` / `continue_with_feedback()`:

```python
rca = intelliaide.perform_rca(session, analysis=result, config=config, query="...")
dag = intelliaide.generate_causal_dag(
    session, rca_text=rca.get("report", ""), config=config
)
deep = intelliaide.continue_with_feedback(
    session, prior_session_id=..., feedback="...", config=config
)
```

`check_llm_availability()` / `validate_token_budget()`:

```python
intelliaide.check_llm_availability(config)
intelliaide.validate_token_budget(session, config=config, estimated_tokens=...)
```

`chain_of_events()` **vs** `build_coe_chronology()`**:** `chain_of_events()` uses `ml_compression()` output (RCA timeline). `build_coe_chronology()` runs the COE 7-step pipeline on Kubernetes **Event** YAML only and always emits JSON + HTML.

`run()` — full pipeline shortcut:

```python
full_result = intelliaide.run(
    session=session,
    user_query="Pod CrashLoopBackOff in namespace production",
    must_gather_root="/path/to/must-gather",
    config=config,
)
```

> **Note:** `analyze_data()` is a backward-compatible alias for `ml_compression()`. Both work identically.

---



## 4. Usage Examples (with Real Output)



### 4.1 Quick Verification — Import and Version Check

```
$ python3
>>> import intelliaide
>>> intelliaide.__version__
"0.1.0"

>>> session = intelliaide.AnalysisSession(workspace="/tmp/pendrive-demo")
>>> session.session_id
"a1d72206692680fb"
>>> session.workspace
"/tmp/pendrive-demo"

>>> config = intelliaide.IntelliAideConfig.from_dict({"quiet": True})
>>> config.quiet
True
>>> config.model_id
"claude-sonnet-4@20250514"
```



### 4.2 ML Compression — Real Terminal Output

This is the **offline ML stage** (no LLM needed). Using the bundled test fixture with pods in `ImagePullBackOff` state:

**Input files:**

- 5 pod YAML manifests (3 failing, 2 healthy)
- 5 event YAML manifests
- 3 container log files

**Command:**

From the repository root:

```bash
$ pip install -e .
```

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
```

**Actual output:**

```
============================================================
IntelliAide ML Demo (Drain3 + YAML classification)
============================================================
Must-gather : .../tests/fixtures/must_gather/small
Workspace   : /tmp/intelliaide-ml-demo

[1/2] Analyzing 13 files (ML only, no LLM)...
      • namespaces/test-namespace/core/pods/pod-1.yaml
      • namespaces/test-namespace/core/pods/pod-2.yaml
      • namespaces/test-namespace/core/pods/pod-3.yaml
      • namespaces/test-namespace/core/pods/pod-4.yaml
      • namespaces/test-namespace/core/pods/pod-10.yaml
      • namespaces/test-namespace/logs/test-pod-1-main.log
      • namespaces/test-namespace/logs/test-pod-2-main.log
      • namespaces/test-namespace/logs/test-pod-10-main.log
      • namespaces/test-namespace/core/events/event-1.yaml
      ... (5 event files)
```

**YAML ML Classification — identifies failing pods automatically:**

```
--- pod-1.yaml ---
Chunk    Lines    Classification    Reason
1        1-25     Error             Rare patterns (anomaly): failed

--- pod-2.yaml ---
Chunk    Lines    Classification    Reason
1        1-25     Error             Rare patterns (anomaly): failed

--- pod-3.yaml ---
Chunk    Lines    Classification    Reason
1        1-25     Error             Rare patterns (anomaly): failed

--- pod-4.yaml ---
Chunk    Lines    Classification    Reason
1        1-25     Majority          Normal/healthy status indicators

--- pod-10.yaml ---
Chunk    Lines    Classification    Reason
1        1-25     Majority          Normal/healthy status indicators
```

**Structured output for Error-classified pods (JSON):**

```json
{
  "pod-1.yaml": {
    "objects": [{
      "classification": "Error",
      "reason": "Rare patterns (anomaly): failed",
      "critical_fields": {
        "metadata": {"name": "test-pod-1", "namespace": "test-namespace"},
        "status": {
          "conditions": [{"type": "Ready", "status": "False", "reason": "ImagePullBackOff"}],
          "phase": "Failed"
        }
      }
    }]
  }
}
```

**Drain3 log template mining — classifies each log file by severity:**

```
Processing: test-pod-1-main.log (5 lines, 5 templates, 3.1 ms)
Processing: test-pod-10-main.log (5 lines, 5 templates, 1.4 ms)
Processing: test-pod-2-main.log (5 lines, 5 templates, 1.4 ms)
```

**Summary output:**

```
      ✅ Analysis complete
      Analyzed: 13 files

      --- YAML ML (error pattern detection) ---
      YAML files with Error classification: 3
        • test-pod-1: ImagePullBackOff
        • test-pod-2: ImagePullBackOff
        • test-pod-3: ImagePullBackOff

      --- Log ML (Drain3 template mining) ---
      Log files processed (Drain3): 3
        • test-pod-1-main.log: RareError, Warning, Information
        • test-pod-10-main.log: RareError, Warning, Information
        • test-pod-2-main.log: RareError, Warning, Information
```

**Chronology builder — time-ordered timeline:**

```
[2/2] Building chronology from classified data + log timestamps...
      ✅ 15 events

--- Timeline (first 8 events) ---
  2026-09-10T10:00:01Z  [test-pod-1-main.log]   INFO Starting application
  2026-09-10T10:00:01Z  [test-pod-1-main.log]   ERROR Failed to pull image: authentication required
  2026-09-10T10:00:01Z  [test-pod-1-main.log]   WARN Retrying in 10s
  2026-09-10T10:00:01Z  [test-pod-1-main.log]   ERROR ImagePullBackOff: registry.redhat.io/test:lat
  2026-09-10T10:00:01Z  [test-pod-1-main.log]   INFO Back-off pulling image "registry.redhat.io/tes
  2026-09-10T10:00:10Z  [test-pod-10-main.log]  INFO Starting application
  2026-09-10T10:00:10Z  [test-pod-10-main.log]  ERROR Failed to pull image: authentication require
  2026-09-10T10:00:10Z  [test-pod-10-main.log]  WARN Retrying in 10s
```



### 4.3 Programmatic Integration — How Pen Drive Would Use It

```python
import intelliaide

# Step 1: Create session and config
session = intelliaide.AnalysisSession(workspace="/tmp/my-analysis")
config = intelliaide.IntelliAideConfig.from_dict({"quiet": True})

# Step 2: List files you want to analyze (relative to must-gather root)
files = [
    "namespaces/openshift-etcd/core/pods/etcd-master-1.yaml",
    "namespaces/openshift-etcd/logs/etcd-main.log",
    "namespaces/openshift-etcd/core/events/event-1.yaml",
]

# Step 3: Run ML compression (offline, no LLM)
result = intelliaide.ml_compression(
    session=session,
    files=files,
    must_gather_path="/path/to/must-gather",
    config=config,
)

# Step 4: Access results
print(result["ml_classification_result"])  # YAML classification
print(result["log_processing_result"])  # Drain3 log results
print(result["analyzed_files"])  # List of files processed

# Step 5: Build timeline (offline, no LLM)
events = intelliaide.chain_of_events(
    yaml_payload=result.get("data", {}),
)
for event in events[:5]:
    print(f"{event['timestamp']}  [{event['source']}]  {event['description'][:80]}")
```



### 4.4 COE chronology only (offline JSON + HTML)

```python
import intelliaide

session = intelliaide.AnalysisSession(workspace="/tmp/coe-run")
result = intelliaide.build_coe_chronology(
    session,
    must_gather_path="tests/fixtures/coe/sample_events.yaml",
)
print(result["output_path"])  # .../coe/chronology_chains.json
print(result["html_output_path"])  # .../coe/chronology_report.html
# Open html_output_path in a browser (offline report)
```



### 4.5 Full Pipeline with LLM (Requires API Key)

```python
import intelliaide

session = intelliaide.AnalysisSession(workspace="/tmp/full-rca")
config = intelliaide.IntelliAideConfig.from_file("config.json")

# One call runs everything: file selection → ML → timeline → LLM RCA → causal DAG
result = intelliaide.run(
    session=session,
    user_query="Pod CrashLoopBackOff in namespace production",
    must_gather_root="/path/to/must-gather",
    config=config,
)
```

---



## 5. Configuration



### 5.1 Configuration File (config.json)

A template is bundled inside the wheel at `intelliaide/resources/config/config.json.template`.

```json
{
  "quiet": false,
  "must_gather_base_dir": "",
  "claude": {
    "auth_type": "gcloud",
    "api_key": "",
    "api_url": "https://aiplatform.googleapis.com",
    "model_id": "claude-haiku-4-5",
    "max_tokens": 4096,
    "verify_ssl": true,
    "custom_gateway": true,
    "endpoint_pattern": "https://aiplatform.googleapis.com/v1/projects/{project_id}/locations/global/publishers/anthropic/models/{model_id}:rawPredict",
    "project_id": "your-gcp-project-id"
  }
}
```



### 5.2 Loading Configuration

```python
# From a JSON file
config = intelliaide.IntelliAideConfig.from_file("config.json")

# From a dictionary (programmatic — no file needed)
config = intelliaide.IntelliAideConfig.from_dict(
    {
        "quiet": True,
        "claude": {
            "api_url": "https://api.anthropic.com",
            "api_key": "sk-ant-...",
            "model_id": "claude-sonnet-4@20250514",
            "max_tokens": 16384,
        },
    }
)

# From bundled defaults (no config needed for offline ML)
config = intelliaide.IntelliAideConfig.from_defaults()
```



### 5.3 Key Settings


| Setting                 | Default                       | Description                                   |
| ----------------------- | ----------------------------- | --------------------------------------------- |
| `quiet`                 | `false`                       | Suppress verbose ML output                    |
| `claude.api_key`        | `""`                          | LLM API key (only needed for LLM stages)      |
| `claude.api_url`        | `"https://api.anthropic.com"` | LLM API endpoint                              |
| `claude.model_id`       | `"claude-sonnet-4@20250514"`  | Claude model to use                           |
| `claude.max_tokens`     | `16384`                       | Maximum tokens for LLM response               |
| `claude.custom_gateway` | `false`                       | Set `true` for Vertex AI or internal gateways |
| `claude.project_id`     | `""`                          | GCP project ID (Vertex AI only)               |




### 5.4 LLM Provider Setup

> **For offline ML only** (`ml_compression` + `chain_of_events`): **No LLM config needed.** Just use `IntelliAideConfig.from_defaults()`.



#### Vertex AI (Red Hat internal)

```bash
gcloud auth application-default login
export GCP_PROJECT_ID="your-gcp-project-id"
```

```json
{
  "claude": {
    "auth_type": "gcloud",
    "api_url": "https://aiplatform.googleapis.com",
    "model_id": "claude-haiku-4-5",
    "custom_gateway": true,
    "endpoint_pattern": "https://aiplatform.googleapis.com/v1/projects/{project_id}/locations/global/publishers/anthropic/models/{model_id}:rawPredict",
    "project_id": "your-gcp-project-id"
  }
}
```



#### Anthropic Direct API

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

```json
{
  "claude": {
    "api_url": "https://api.anthropic.com",
    "model_id": "claude-sonnet-4@20250514",
    "custom_gateway": false
  }
}
```

---



## 6. Troubleshooting



### Common Issues


| Issue                                                | Solution                                                             |
| ---------------------------------------------------- | -------------------------------------------------------------------- |
| `ModuleNotFoundError: No module named 'intelliaide'` | Run `pip install intelliaide-0.1.0-py3-none-any.whl`                 |
| `ModuleNotFoundError: No module named 'drain3'`      | Reinstall the wheel — `drain3` is a core dependency                  |
| `FileNotFoundError: Config file not found`           | Use `IntelliAideConfig.from_dict({...})` instead of `from_file()`    |
| `RuntimeError: No Anthropic API key found`           | Only needed for LLM stages. For ML-only use, this error won't occur. |
| `google.auth.exceptions.DefaultCredentialsError`     | Run `gcloud auth application-default login` (Vertex AI only)         |




### Quick Smoke Test

```bash
# Verify the library loads
$ python -c "import intelliaide; print(intelliaide.__version__)"
0.1.0

# Verify ML functions are callable
$ python -c "
import intelliaide
print('ml_compression:', callable(intelliaide.ml_compression))
print('chain_of_events:', callable(intelliaide.chain_of_events))
print('AnalysisSession:', intelliaide.AnalysisSession)
print('IntelliAideConfig:', intelliaide.IntelliAideConfig)
"
ml_compression: True
chain_of_events: True
AnalysisSession: <class 'intelliaide.session.AnalysisSession'>
IntelliAideConfig: <class 'intelliaide.config.IntelliAideConfig'>
```

---

*Document for IntelliAide v0.1.0 — for Pen Drive / Prodigy integration team.*
