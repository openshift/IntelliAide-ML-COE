"""Shared test fixtures for intelliaide tests."""

import json
import os
from pathlib import Path

import pytest

from intelliaide.config import IntelliAideConfig
from intelliaide.session import AnalysisSession

LLM_MODEL = os.getenv("LLM_MODEL", "claude-haiku-4-5")
VERTEX_AI_REGION = os.getenv("VERTEX_AI_REGION", "global")


def _vertex_host(region: str) -> str:
    """Return the correct aiplatform hostname for the given region.

    'global' uses the unprefixed hostname; all other regions use
    '{region}-aiplatform.googleapis.com'.
    """
    if region == "global":
        return "aiplatform.googleapis.com"
    return f"{region}-aiplatform.googleapis.com"


def make_vertex_ai_config_dict(project_id: str) -> dict:
    """Build a Vertex AI config dict for Claude on GCP (anthropic publisher, rawPredict)."""
    host = _vertex_host(VERTEX_AI_REGION)
    return {
        "claude": {
            "auth_type": "gcloud",
            "api_key": "",
            "api_url": "https://aiplatform.googleapis.com",
            "model_id": LLM_MODEL,
            "max_tokens": 4096,
            "verify_ssl": True,
            "custom_gateway": True,
            "endpoint_pattern": (
                f"https://{host}/v1/projects/{{project_id}}/locations/{VERTEX_AI_REGION}/"
                f"publishers/anthropic/models/{{model_id}}:rawPredict"
            ),
            "project_id": project_id,
        }
    }


def make_vertex_ai_config(project_id: str, tmp_path: Path) -> IntelliAideConfig:
    """Create IntelliAideConfig with a temp vertex_ai config file for MustGatherFileSelector/RCA."""
    config_content = make_vertex_ai_config_dict(project_id)
    config_file = tmp_path / "vertex_ai_config.json"
    config_file.write_text(json.dumps(config_content))
    config = IntelliAideConfig.from_dict(config_content)
    config._vertex_ai_config_file = str(config_file)
    return config


@pytest.fixture
def tmp_workspace(tmp_path):
    """Temporary workspace directory for test sessions."""
    return tmp_path / "workspace"


@pytest.fixture
def sample_config(tmp_path):
    """Sample IntelliAideConfig from a minimal config file."""
    config_data = {
        "use_llm_file_selection": True,
        "file_selection_only": False,
        "exit_after_analysis": False,
        "quiet": True,
        "always_include_kubelet_files": False,
        "must_gather_docs_dir": "datasource",
        "must_gather_base_dir": "",
        "claude": {
            "api_key": "test-key-not-real",
            "api_url": "https://api.anthropic.com",
            "model_id": "claude-sonnet-4@20250514",
            "max_tokens": 16384,
            "verify_ssl": True,
            "endpoint_pattern": "",
            "custom_gateway": False,
            "price_per_1m_input_tokens": 3.0,
            "price_per_1m_output_tokens": 15.0,
        },
        "agent": {
            "max_iterations": 25,
            "max_deepening_rounds": 3,
        },
    }
    config_file = tmp_path / "config.json"
    config_file.write_text(json.dumps(config_data))
    return IntelliAideConfig.from_file(config_file)


@pytest.fixture
def session(tmp_workspace):
    """AnalysisSession in a temp workspace."""
    return AnalysisSession(workspace=tmp_workspace)


# ============================================================================
# NEW FIXTURES FOR INTEGRATION/E2E TESTS
# ============================================================================


@pytest.fixture
def small_must_gather():
    """Path to small must-gather fixture (50 files)."""
    fixture_path = Path(__file__).parent / "fixtures" / "must_gather" / "small"
    if not fixture_path.exists():
        pytest.skip("Small must-gather fixture not created yet")
    return str(fixture_path)


@pytest.fixture
def medium_must_gather():
    """Path to medium must-gather fixture (3000+ files - real must-gather)."""
    fixture_path = Path(__file__).parent / "fixtures" / "must_gather" / "medium"
    fixture_path = fixture_path.resolve()  # Resolve to absolute path

    # Handle symlinked directory
    if fixture_path.is_dir() and not list(fixture_path.glob("**/*.yaml")):
        # If medium is a symlink container, try the nested symlink target
        nested_path = fixture_path / "must-gather-Prashanth-Testcase-failure"
        nested_path = nested_path.resolve()  # Resolve symlink
        if nested_path.exists() and nested_path.is_dir():
            fixture_path = nested_path

    if not fixture_path.exists():
        pytest.skip("Medium must-gather fixture not available")

    # Verify there are actually files
    yaml_files = list(fixture_path.glob("**/*.yaml"))
    if not yaml_files:
        pytest.skip("Medium must-gather has no YAML files")

    return str(fixture_path)


@pytest.fixture
def test_config():
    """Test configuration file."""
    config_path = Path(__file__).parent / "fixtures" / "configs" / "test_config.json"
    if not config_path.exists():
        pytest.skip("Test config not created yet")
    return IntelliAideConfig.from_file(config_path)


@pytest.fixture
def mock_llm_file_selection():
    """Mock LLM response for file selection."""
    response_path = (
        Path(__file__).parent
        / "fixtures"
        / "llm_responses"
        / "file_selection_pod_crash.json"
    )
    if not response_path.exists():
        return {"files": [], "reasoning": "Mock response not available"}
    return json.loads(response_path.read_text())


@pytest.fixture
def mock_llm_rca():
    """Mock LLM response for RCA."""
    response_path = (
        Path(__file__).parent / "fixtures" / "llm_responses" / "rca_pod_crash.json"
    )
    if not response_path.exists():
        return {"root_cause": "Mock RCA", "recommendations": []}
    return json.loads(response_path.read_text())


@pytest.fixture
def mock_llm_chronology():
    """Mock LLM response for chronology."""
    response_path = (
        Path(__file__).parent / "fixtures" / "llm_responses" / "chronology_events.json"
    )
    if not response_path.exists():
        return {"chronology": {"events": []}}
    return json.loads(response_path.read_text())


@pytest.fixture
def real_vertex_config(tmp_path):
    """Real Vertex AI config with gcloud auth and temp config file."""
    project_id = os.getenv("GCP_PROJECT_ID")
    if not project_id:
        pytest.skip("GCP_PROJECT_ID required for real LLM tests")

    # If GOOGLE_APPLICATION_CREDENTIALS points to a file that doesn't exist,
    # unset it so google-auth falls back to user Application Default Credentials.
    gac = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    if gac and not os.path.isfile(gac):
        os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

    return make_vertex_ai_config(project_id, tmp_path)


@pytest.fixture
def vertex_ai_config(real_vertex_config):
    """Alias for real_vertex_config (used by test_real_llm_vertex_ai.py)."""
    return real_vertex_config


@pytest.fixture
def mock_llm_api(monkeypatch, mock_llm_rca):
    """
    Mock the LLM API calls to return canned responses.
    This patches the actual HTTP request to the LLM.
    """
    import requests

    original_post = requests.post

    def mock_post(url, *args, **kwargs):
        """Mock requests.post to return fake LLM responses."""
        # If it's an LLM API call, return mock response
        if "anthropic.com" in url or "googleapis.com" in url:
            from unittest.mock import Mock

            response = Mock()
            response.status_code = 200
            response.json.return_value = {
                "content": [{"text": json.dumps(mock_llm_rca)}],
                "usage": {"input_tokens": 100, "output_tokens": 50},
            }
            return response
        # Otherwise, use real requests
        return original_post(url, *args, **kwargs)

    monkeypatch.setattr(requests, "post", mock_post)
    return mock_post
