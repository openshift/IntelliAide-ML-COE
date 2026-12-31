"""Tests for LLM auth/provider layer."""

import pytest

from intelliaide.config import IntelliAideConfig
from intelliaide.llm.auth import (
    AnthropicProvider,
    CustomGatewayProvider,
    LLMProvider,
    RESTProvider,
    VertexProvider,
    detect_provider,
    get_provider,
    register_provider,
)


def _make_config(**overrides):
    """Build a minimal IntelliAideConfig with optional overrides."""
    base = {
        "claude": {
            "api_key": "test-key",
            "api_url": "https://api.anthropic.com",
            "model_id": "test-model",
            "endpoint_pattern": "",
            "custom_gateway": False,
        },
    }
    base["claude"].update(overrides)
    return IntelliAideConfig.from_dict(base)


class TestDetectProvider:
    """detect_provider returns the right provider based on config."""

    def test_detect_provider_anthropic(self):
        cfg = _make_config(api_url="https://api.anthropic.com")
        provider = detect_provider(cfg)
        assert isinstance(provider, AnthropicProvider)

    def test_detect_provider_custom_gateway(self):
        cfg = _make_config(custom_gateway=True)
        provider = detect_provider(cfg)
        assert isinstance(provider, CustomGatewayProvider)

    def test_detect_provider_rest(self):
        cfg = _make_config(
            endpoint_pattern="{api_url}/v1/{model_id}",
            api_url="https://my-llm.example.com",
        )
        provider = detect_provider(cfg)
        assert isinstance(provider, RESTProvider)

    def test_detect_provider_vertex(self):
        cfg = _make_config(api_url="https://us-central1-aiplatform.googleapis.com")
        provider = detect_provider(cfg)
        assert isinstance(provider, VertexProvider)


class TestRegisterProvider:
    """register_provider + get_provider round-trip."""

    def test_register_provider(self):
        class DummyProvider:
            def resolve_token(self, config):
                return "dummy-token"

            def resolve_endpoint(self, config):
                return "https://dummy.example.com/v1/messages"

        dummy = DummyProvider()
        register_provider("dummy_test", dummy)
        assert get_provider("dummy_test") is dummy

    def test_get_provider_unknown(self):
        with pytest.raises(KeyError, match="Unknown LLM provider"):
            get_provider("nonexistent_provider_xyz")


class TestAnthropicEndpoint:
    """AnthropicProvider.resolve_endpoint returns correct URL."""

    def test_anthropic_endpoint(self):
        cfg = _make_config(api_url="https://api.anthropic.com")
        provider = AnthropicProvider()
        endpoint = provider.resolve_endpoint(cfg)
        assert endpoint == "https://api.anthropic.com/v1/messages"

    def test_anthropic_endpoint_trailing_slash(self):
        cfg = _make_config(api_url="https://api.anthropic.com/")
        provider = AnthropicProvider()
        endpoint = provider.resolve_endpoint(cfg)
        assert endpoint == "https://api.anthropic.com/v1/messages"


class TestProviderProtocol:
    """Built-in providers satisfy the LLMProvider protocol."""

    def test_provider_protocol(self):
        assert isinstance(VertexProvider(), LLMProvider)
        assert isinstance(AnthropicProvider(), LLMProvider)
        assert isinstance(RESTProvider(), LLMProvider)
        assert isinstance(CustomGatewayProvider(), LLMProvider)
