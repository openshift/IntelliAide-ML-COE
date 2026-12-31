"""Integration tests for multi-LLM provider support"""

from pathlib import Path

import pytest

import intelliaide
from intelliaide.llm.auth import (
    AnthropicProvider,
    CustomGatewayProvider,
    RESTProvider,
    VertexProvider,
    detect_provider,
    get_provider,
)


class TestProviderRegistry:
    """Test LLM provider registration and lookup."""

    def test_vertex_provider_registered(self):
        """Vertex provider is registered."""
        provider = get_provider("vertex")
        assert isinstance(provider, VertexProvider)
        print("✅ Vertex provider registered")

    def test_anthropic_provider_registered(self):
        """Anthropic provider is registered."""
        provider = get_provider("anthropic")
        assert isinstance(provider, AnthropicProvider)
        print("✅ Anthropic provider registered")

    def test_rest_provider_registered(self):
        """REST provider is registered."""
        provider = get_provider("rest")
        assert isinstance(provider, RESTProvider)
        print("✅ REST provider registered")

    def test_custom_gateway_provider_registered(self):
        """Custom gateway provider is registered."""
        provider = get_provider("custom_gateway")
        assert isinstance(provider, CustomGatewayProvider)
        print("✅ Custom gateway provider registered")

    def test_unknown_provider_raises_error(self):
        """Unknown provider raises KeyError."""
        with pytest.raises(KeyError):
            get_provider("unknown_provider")
        print("✅ Unknown provider raises appropriate error")


class TestProviderDetection:
    """Test automatic provider detection from config."""

    def test_detect_anthropic_provider(self, test_config):
        """Detect Anthropic provider from config."""
        # Create config with Anthropic API URL
        anthropic_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api.anthropic.com",
                    "api_key": "test-key",
                    "model_id": "claude-sonnet-4@20250514",
                }
            }
        )

        provider = detect_provider(anthropic_config)
        assert isinstance(provider, AnthropicProvider)
        print("✅ Anthropic provider detected from config")

    def test_detect_rest_provider(self, test_config):
        """Detect REST provider from config with endpoint_pattern."""
        rest_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://llm-api.example.com",
                    "api_key": "test-key",
                    "model_id": "custom-model",
                    "endpoint_pattern": "{api_url}/v1/messages",
                }
            }
        )

        provider = detect_provider(rest_config)
        assert isinstance(provider, RESTProvider)
        print("✅ REST provider detected from endpoint_pattern")

    def test_detect_custom_gateway_provider(self, test_config):
        """Detect custom gateway provider from config."""
        gateway_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://gateway.internal.redhat.com",
                    "model_id": "claude-sonnet",
                    "custom_gateway": True,
                }
            }
        )

        provider = detect_provider(gateway_config)
        assert isinstance(provider, CustomGatewayProvider)
        print("✅ Custom gateway provider detected from config")

    def test_detect_vertex_provider_default(self, test_config):
        """Vertex provider is default when no other config matches."""
        vertex_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://vertex.googleapis.com",
                    "model_id": "claude-sonnet",
                }
            }
        )

        provider = detect_provider(vertex_config)
        assert isinstance(provider, VertexProvider)
        print("✅ Vertex provider detected as default")


class TestProviderTokenResolution:
    """Test token/credential resolution for each provider."""

    def test_anthropic_provider_resolves_token(self):
        """Anthropic provider resolves token from config."""
        anthropic_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api.anthropic.com",
                    "api_key": "sk-test-key-12345",
                    "model_id": "claude-sonnet",
                }
            }
        )

        provider = AnthropicProvider()
        token = provider.resolve_token(anthropic_config)

        assert token == "sk-test-key-12345"
        print("✅ Anthropic provider resolves token")

    def test_rest_provider_resolves_token(self):
        """REST provider resolves token from config."""
        rest_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://llm-api.example.com",
                    "api_key": "bearer-token-xyz",
                    "model_id": "custom",
                }
            }
        )

        provider = RESTProvider()
        token = provider.resolve_token(rest_config)

        assert token == "bearer-token-xyz"
        print("✅ REST provider resolves token")

    def test_anthropic_provider_missing_token_raises(self):
        """Anthropic provider raises error when token is missing."""
        anthropic_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api.anthropic.com",
                    "api_key": "",  # No key
                    "model_id": "claude-sonnet",
                }
            }
        )

        provider = AnthropicProvider()
        with pytest.raises(RuntimeError):
            provider.resolve_token(anthropic_config)

        print("✅ Anthropic provider raises error for missing token")


class TestProviderEndpointResolution:
    """Test endpoint URL resolution for each provider."""

    def test_anthropic_provider_resolves_endpoint(self):
        """Anthropic provider resolves endpoint URL."""
        anthropic_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api.anthropic.com",
                    "api_key": "test-key",
                    "model_id": "claude-sonnet",
                }
            }
        )

        provider = AnthropicProvider()
        endpoint = provider.resolve_endpoint(anthropic_config)

        assert endpoint == "https://api.anthropic.com/v1/messages"
        print("✅ Anthropic provider resolves correct endpoint")

    def test_rest_provider_resolves_endpoint_with_pattern(self):
        """REST provider uses endpoint_pattern for URL."""
        rest_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://llm-api.example.com",
                    "api_key": "token",
                    "model_id": "custom-model",
                    "endpoint_pattern": "{api_url}/v1/messages?model={model_id}",
                }
            }
        )

        provider = RESTProvider()
        endpoint = provider.resolve_endpoint(rest_config)

        assert "custom-model" in endpoint
        assert "https://llm-api.example.com" in endpoint
        print("✅ REST provider formats endpoint with pattern")

    def test_rest_provider_resolves_endpoint_without_pattern(self):
        """REST provider uses api_url when no pattern specified."""
        rest_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://llm-api.example.com/v1/messages",
                    "api_key": "token",
                    "model_id": "custom",
                }
            }
        )

        provider = RESTProvider()
        endpoint = provider.resolve_endpoint(rest_config)

        assert endpoint == "https://llm-api.example.com/v1/messages"
        print("✅ REST provider uses api_url as endpoint")


class TestMultiProviderWorkflow:
    """Test workflows with different providers."""

    def test_file_selection_with_custom_provider(
        self, session, small_must_gather, mock_llm_api
    ):
        """File selection works with custom provider in config."""
        custom_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://custom-llm.example.com",
                    "api_key": "custom-key",
                    "model_id": "custom-model",
                    "max_tokens": 4096,
                    "endpoint_pattern": "{api_url}/v1/messages",
                }
            }
        )

        result = intelliaide.select_files(
            session=session,
            query="Pod failures",
            must_gather_root=small_must_gather,
            config=custom_config,
        )

        assert result is not None
        print("✅ File selection works with custom REST provider")

    def test_analyze_data_with_custom_provider(
        self, session, small_must_gather, test_config
    ):
        """Data analysis works with custom provider."""
        custom_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://custom-gateway.internal.com",
                    "model_id": "internal-model",
                    "custom_gateway": True,
                }
            }
        )

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        result = intelliaide.analyze_data(
            session=session, files=file_paths, config=custom_config
        )

        assert result is not None
        print("✅ Data analysis works with custom gateway provider")

    def test_chain_of_events_with_different_provider(
        self, session, small_must_gather, test_config
    ):
        """Chain of events works with different provider config."""
        provider_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api.anthropic.com",
                    "api_key": "sk-test-key",
                    "model_id": "claude-sonnet",
                }
            }
        )

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=provider_config
        )

        result = intelliaide.chain_of_events(
            yaml_payload=analysis.get("data", {}),
            log_entries=analysis.get("log_entries", []),
        )

        assert result is not None
        print("✅ Chain of events works with Anthropic provider config")

    def test_rca_with_different_provider(self, session, small_must_gather, test_config):
        """RCA works with different provider configuration."""
        provider_config = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://custom-api.example.com",
                    "api_key": "custom-key",
                    "model_id": "custom-llm",
                    "endpoint_pattern": "{api_url}/inference",
                }
            }
        )

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:3]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        analysis = intelliaide.analyze_data(
            session=session, files=file_paths, config=provider_config
        )

        result = intelliaide.perform_rca(
            session=session,
            analysis=analysis,
            config=provider_config,
            query="What caused the pod failures?",
        )

        assert result is not None
        print("✅ RCA works with REST provider config")


class TestProviderCompatibility:
    """Test compatibility and switching between providers."""

    def test_provider_protocol_implementation(self):
        """All providers implement the LLMProvider protocol."""

        providers = [
            VertexProvider(),
            AnthropicProvider(),
            RESTProvider(),
            CustomGatewayProvider(),
        ]

        for provider in providers:
            # Check that provider implements protocol methods
            assert hasattr(provider, "resolve_token")
            assert hasattr(provider, "resolve_endpoint")
            assert callable(provider.resolve_token)
            assert callable(provider.resolve_endpoint)

        print(f"✅ All {len(providers)} providers implement LLMProvider protocol")

    def test_switching_providers_same_session(self, session, small_must_gather):
        """Can switch between providers in the same session."""
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:2]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        providers_to_test = [
            (
                "anthropic",
                {
                    "claude": {
                        "api_url": "https://api.anthropic.com",
                        "api_key": "test",
                        "model_id": "test-model",
                    }
                },
            ),
            (
                "rest",
                {
                    "claude": {
                        "api_url": "https://api.example.com",
                        "api_key": "test",
                        "model_id": "test-model",
                        "endpoint_pattern": "{api_url}/v1",
                    }
                },
            ),
        ]

        results = []
        for provider_name, config_dict in providers_to_test:
            config = intelliaide.IntelliAideConfig.from_dict(config_dict)

            result = intelliaide.analyze_data(
                session=session, files=file_paths, config=config
            )

            results.append(result)
            assert result is not None

        print(
            f"✅ Successfully used {len(results)} different providers in same session"
        )

    def test_provider_config_isolation(self):
        """Different provider configs don't interfere with each other."""
        config1 = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api1.example.com",
                    "api_key": "key1",
                    "model_id": "model1",
                }
            }
        )

        config2 = intelliaide.IntelliAideConfig.from_dict(
            {
                "claude": {
                    "api_url": "https://api2.example.com",
                    "api_key": "key2",
                    "model_id": "model2",
                }
            }
        )

        # Each config should be independent
        assert config1.api_url != config2.api_url
        assert config1.api_key != config2.api_key
        assert config1.model_id != config2.model_id

        print("✅ Provider configs are properly isolated")
