"""
IntelliAide configuration — multi-LLM provider support.

Reads config.json (or config.json.template) and provides typed access
to all settings. Supports Vertex AI, REST API, and custom gateway LLM providers.
"""

import json
from pathlib import Path
from typing import Any, Dict


class IntelliAideConfig:
    """Configuration container for IntelliAide analysis sessions.

    Supports multiple LLM providers:
    - Vertex AI (GCP ADC / gcloud)
    - Anthropic direct API
    - REST API with bearer token
    - Custom gateway (Red Hat internal, etc.)
    """

    def __init__(self, data: Dict[str, Any]):
        self._data = data

    # -- Factory methods --

    @classmethod
    def from_file(cls, path: str | Path) -> "IntelliAideConfig":
        """Load config from a JSON file."""
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")
        with open(path) as f:
            return cls(json.load(f))

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "IntelliAideConfig":
        """Create config from a plain dict."""
        return cls(data)

    @classmethod
    def from_defaults(cls) -> "IntelliAideConfig":
        """Load config from the default bundled template."""
        from intelliaide.paths import get_config_path

        return cls.from_file(get_config_path())

    # -- LLM settings --

    @property
    def llm_section(self) -> Dict[str, Any]:
        """Return the LLM config section (claude.*, vertex_ai.*, etc.)."""
        # Check for Vertex AI first, then Claude, then empty dict
        return self._data.get("vertex_ai", self._data.get("claude", {}))

    @property
    def api_key(self) -> str:
        return self.llm_section.get("api_key", "")

    @property
    def api_url(self) -> str:
        return self.llm_section.get("api_url", "https://api.anthropic.com")

    @property
    def model_id(self) -> str:
        return self.llm_section.get("model_id", "claude-sonnet-4@20250514")

    @property
    def max_tokens(self) -> int:
        return self.llm_section.get("max_tokens", 16384)

    @property
    def verify_ssl(self) -> bool:
        return self.llm_section.get("verify_ssl", True)

    @property
    def endpoint_pattern(self) -> str:
        return self.llm_section.get("endpoint_pattern", "")

    @property
    def custom_gateway(self) -> bool:
        return self.llm_section.get("custom_gateway", False)

    # -- Behavior flags --

    @property
    def use_llm_file_selection(self) -> bool:
        return self._data.get("use_llm_file_selection", True)

    @property
    def file_selection_only(self) -> bool:
        return self._data.get("file_selection_only", False)

    @property
    def exit_after_analysis(self) -> bool:
        return self._data.get("exit_after_analysis", False)

    @property
    def quiet(self) -> bool:
        return self._data.get("quiet", False)

    @property
    def always_include_kubelet_files(self) -> bool:
        return self._data.get("always_include_kubelet_files", False)

    @property
    def must_gather_docs_dir(self) -> str:
        return self._data.get("must_gather_docs_dir", "datasource")

    @property
    def must_gather_base_dir(self) -> str:
        return self._data.get("must_gather_base_dir", "")

    # -- Hydra API settings --

    @property
    def hydra_api_key(self) -> str:
        """Hydra API key for downloading must-gather dumps from Red Hat support cases."""
        return self.llm_section.get("hydra_api_key", "") or self._data.get(
            "hydra_api_key", ""
        )

    @property
    def hydra_api_url(self) -> str:
        """Hydra API endpoint URL."""
        return self.llm_section.get(
            "hydra_api_url",
            self._data.get("hydra_api_url", "https://api.access.redhat.com/hydra"),
        )

    # -- Agent settings --

    @property
    def max_iterations(self) -> int:
        return self._data.get("agent", {}).get("max_iterations", 25)

    @property
    def max_deepening_rounds(self) -> int:
        return self._data.get("agent", {}).get("max_deepening_rounds", 3)

    # -- Price tracking --

    @property
    def price_per_1m_input_tokens(self) -> float:
        return self.llm_section.get("price_per_1m_input_tokens", 3.0)

    @property
    def price_per_1m_output_tokens(self) -> float:
        return self.llm_section.get("price_per_1m_output_tokens", 15.0)

    # -- Raw access --

    @property
    def raw(self) -> Dict[str, Any]:
        """Full underlying config dict."""
        return self._data

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __repr__(self) -> str:
        return (
            f"IntelliAideConfig(model={self.model_id!r}, gateway={self.custom_gateway})"
        )
