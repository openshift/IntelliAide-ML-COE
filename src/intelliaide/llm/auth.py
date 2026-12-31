"""
LLM authentication and endpoint resolution — pluggable provider layer.

Supports multiple LLM providers via a simple Protocol interface:
- Vertex AI (GCP ADC / gcloud auth)
- Anthropic direct API
- REST API with bearer token / API key
- Custom gateway (Red Hat internal, etc.)

Existing resolve_api_token() and resolve_api_endpoint() in llm/rca.py
become the *vertex* and *anthropic* provider implementations. This module
provides the interface and registry; no behavior change for the current
Vertex code path.
"""

from typing import Dict, Protocol, runtime_checkable

from intelliaide.config import IntelliAideConfig

# ---------------------------------------------------------------------------
# Provider Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class LLMProvider(Protocol):
    """Interface that each LLM backend must implement."""

    def resolve_token(self, config: IntelliAideConfig) -> str:
        """Return an authentication token or API key."""
        ...

    def resolve_endpoint(self, config: IntelliAideConfig) -> str:
        """Return the full endpoint URL for chat/messages."""
        ...


# ---------------------------------------------------------------------------
# Built-in providers
# ---------------------------------------------------------------------------


class VertexProvider:
    """GCP Vertex AI via google-auth ADC or gcloud CLI."""

    def resolve_token(self, config: IntelliAideConfig) -> str:
        from intelliaide.llm.rca import resolve_api_token

        return resolve_api_token(config.raw)

    def resolve_endpoint(self, config: IntelliAideConfig) -> str:
        from intelliaide.llm.rca import resolve_api_endpoint

        return resolve_api_endpoint(config.raw)


class AnthropicProvider:
    """Direct Anthropic API (api.anthropic.com)."""

    def resolve_token(self, config: IntelliAideConfig) -> str:
        import os

        key = config.api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError(
                "No Anthropic API key found. Set api_key in config "
                "or ANTHROPIC_API_KEY environment variable."
            )
        return key

    def resolve_endpoint(self, config: IntelliAideConfig) -> str:
        base = config.api_url.rstrip("/")
        return f"{base}/v1/messages"


class RESTProvider:
    """Generic REST endpoint with bearer token or API key header."""

    def resolve_token(self, config: IntelliAideConfig) -> str:
        import os

        return config.api_key or os.environ.get("LLM_API_KEY", "")

    def resolve_endpoint(self, config: IntelliAideConfig) -> str:
        pattern = config.endpoint_pattern
        if pattern:
            return pattern.format(
                api_url=config.api_url.rstrip("/"),
                model_id=config.model_id,
            )
        return config.api_url.rstrip("/")


class CustomGatewayProvider:
    """Red Hat or other internal gateway — uses endpoint_pattern + gateway token."""

    def resolve_token(self, config: IntelliAideConfig) -> str:
        from intelliaide.llm.rca import resolve_api_token

        return resolve_api_token(config.raw)

    def resolve_endpoint(self, config: IntelliAideConfig) -> str:
        from intelliaide.llm.rca import resolve_api_endpoint

        return resolve_api_endpoint(config.raw)


# ---------------------------------------------------------------------------
# Provider registry
# ---------------------------------------------------------------------------

_PROVIDERS: Dict[str, LLMProvider] = {
    "vertex": VertexProvider(),
    "anthropic": AnthropicProvider(),
    "rest": RESTProvider(),
    "custom_gateway": CustomGatewayProvider(),
}


def register_provider(name: str, provider: LLMProvider) -> None:
    """Register a custom LLM provider."""
    _PROVIDERS[name] = provider


def get_provider(name: str) -> LLMProvider:
    """Look up a registered provider by name."""
    if name not in _PROVIDERS:
        raise KeyError(
            f"Unknown LLM provider {name!r}. Available: {list(_PROVIDERS.keys())}"
        )
    return _PROVIDERS[name]


def detect_provider(config: IntelliAideConfig) -> LLMProvider:
    """Auto-detect the appropriate provider from config settings."""
    if config.custom_gateway:
        return _PROVIDERS["custom_gateway"]
    if config.endpoint_pattern:
        return _PROVIDERS["rest"]
    api_url = config.api_url.lower()
    if "anthropic.com" in api_url:
        return _PROVIDERS["anthropic"]
    return _PROVIDERS["vertex"]
