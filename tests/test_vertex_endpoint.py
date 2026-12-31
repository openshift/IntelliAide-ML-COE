"""Tests for Vertex AI endpoint resolution."""

from intelliaide.llm.rca import (
    get_llm_config,
    resolve_api_endpoint,
    resolve_project_id,
)
from intelliaide.selection.file_selector import (
    MustGatherFileSelector,
    _is_vertex_api_url,
)


def test_is_vertex_api_url_detects_full_endpoint():
    url = (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/"
        "us-central1/publishers/anthropic/models/claude-3-5-sonnet@20241022:rawPredict"
    )
    assert _is_vertex_api_url(url)


def test_resolve_api_endpoint_vertex_uses_url_as_is():
    cfg = {
        "api_url": (
            "https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/"
            "us-central1/publishers/anthropic/models/claude-3-5-sonnet@20241022:rawPredict"
        ),
        "model_id": "claude-3-5-sonnet@20241022",
    }
    assert resolve_api_endpoint(cfg) == cfg["api_url"]


def test_resolve_api_endpoint_with_project_id_pattern():
    cfg = {
        "api_url": "https://aiplatform.googleapis.com",
        "model_id": "claude-haiku-4-5",
        "project_id": "my-gcp-project",
        "endpoint_pattern": (
            "https://aiplatform.googleapis.com/v1/projects/{project_id}/locations/global/"
            "publishers/anthropic/models/{model_id}:rawPredict"
        ),
    }
    endpoint = resolve_api_endpoint(cfg)
    assert "projects/my-gcp-project" in endpoint
    assert "claude-haiku-4-5:rawPredict" in endpoint


def test_resolve_project_id_from_env(monkeypatch):
    monkeypatch.delenv("GCP_PROJECT_ID", raising=False)
    assert resolve_project_id({"project_id": "from-config"}) == "from-config"
    monkeypatch.setenv("GCP_PROJECT_ID", "from-env")
    assert resolve_project_id({}) == "from-env"


def test_resolve_api_endpoint_anthropic_appends_messages():
    cfg = {
        "api_url": "https://api.anthropic.com",
        "model_id": "claude-sonnet-4@20250514",
    }
    assert resolve_api_endpoint(cfg) == "https://api.anthropic.com/v1/messages"


def test_get_llm_config_prefers_vertex_ai_section():
    config = {
        "vertex_ai": {"model_id": "vertex-model"},
        "claude": {"model_id": "claude-model"},
    }
    assert get_llm_config(config)["model_id"] == "vertex-model"


def test_file_selector_does_not_append_messages_for_vertex(tmp_path):
    import json

    project_id = "test-project"
    api_url = (
        f"https://us-central1-aiplatform.googleapis.com/v1/projects/{project_id}/"
        f"locations/us-central1/publishers/anthropic/models/"
        f"claude-3-5-sonnet@20241022:rawPredict"
    )
    config_file = tmp_path / "vertex.json"
    config_file.write_text(
        json.dumps(
            {
                "vertex_ai": {
                    "api_url": api_url,
                    "auth_type": "gcloud",
                    "model_id": "claude-3-5-sonnet@20241022",
                    "max_tokens": 4096,
                    "custom_gateway": True,
                }
            }
        )
    )
    selector = MustGatherFileSelector(config_path=str(config_file))
    assert selector.api_endpoint == api_url
    assert "/v1/messages" not in selector.api_endpoint
