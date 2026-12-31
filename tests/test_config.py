"""Tests for intelliaide.config.IntelliAideConfig."""

import json

import pytest

from intelliaide.config import IntelliAideConfig


class TestFromFile:
    """Loading config from a JSON file."""

    def test_from_file(self, tmp_path):
        data = {
            "quiet": True,
            "claude": {"api_key": "sk-test", "model_id": "test-model"},
        }
        cfg_file = tmp_path / "config.json"
        cfg_file.write_text(json.dumps(data))

        cfg = IntelliAideConfig.from_file(cfg_file)

        assert cfg.quiet is True
        assert cfg.api_key == "sk-test"
        assert cfg.model_id == "test-model"

    def test_from_file_missing(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            IntelliAideConfig.from_file(tmp_path / "nonexistent.json")


class TestFromDict:
    """Creating config from a plain dict."""

    def test_from_dict(self):
        cfg = IntelliAideConfig.from_dict(
            {
                "quiet": False,
                "claude": {"api_key": "dict-key", "api_url": "https://example.com"},
            }
        )
        assert cfg.api_key == "dict-key"
        assert cfg.api_url == "https://example.com"
        assert cfg.quiet is False


class TestDefaultValues:
    """Verify defaults when keys are absent."""

    def test_default_values(self):
        cfg = IntelliAideConfig.from_dict({})

        assert cfg.api_key == ""
        assert cfg.api_url == "https://api.anthropic.com"
        assert cfg.model_id == "claude-sonnet-4@20250514"
        assert cfg.max_tokens == 16384
        assert cfg.verify_ssl is True
        assert cfg.endpoint_pattern == ""
        assert cfg.custom_gateway is False
        assert cfg.use_llm_file_selection is True
        assert cfg.file_selection_only is False
        assert cfg.exit_after_analysis is False
        assert cfg.quiet is False
        assert cfg.always_include_kubelet_files is False
        assert cfg.must_gather_docs_dir == "datasource"
        assert cfg.must_gather_base_dir == ""
        assert cfg.max_iterations == 25
        assert cfg.max_deepening_rounds == 3
        assert cfg.price_per_1m_input_tokens == 3.0
        assert cfg.price_per_1m_output_tokens == 15.0


class TestLLMProperties:
    """Verify LLM-specific properties."""

    def test_llm_properties(self, sample_config):
        cfg = sample_config

        assert cfg.api_key == "test-key-not-real"
        assert cfg.api_url == "https://api.anthropic.com"
        assert cfg.model_id == "claude-sonnet-4@20250514"
        assert cfg.max_tokens == 16384
        assert cfg.verify_ssl is True
        assert cfg.endpoint_pattern == ""
        assert cfg.custom_gateway is False
        assert cfg.price_per_1m_input_tokens == 3.0
        assert cfg.price_per_1m_output_tokens == 15.0

    def test_llm_section(self, sample_config):
        section = sample_config.llm_section
        assert isinstance(section, dict)
        assert "api_key" in section


class TestBehaviorFlags:
    """Verify behaviour flag properties."""

    def test_behavior_flags(self, sample_config):
        cfg = sample_config

        assert cfg.use_llm_file_selection is True
        assert cfg.file_selection_only is False
        assert cfg.exit_after_analysis is False
        assert cfg.quiet is True
        assert cfg.always_include_kubelet_files is False
        assert cfg.must_gather_docs_dir == "datasource"
        assert cfg.must_gather_base_dir == ""

    def test_agent_settings(self, sample_config):
        assert sample_config.max_iterations == 25
        assert sample_config.max_deepening_rounds == 3


class TestRepr:
    """Verify __repr__ output."""

    def test_repr(self, sample_config):
        r = repr(sample_config)
        assert "IntelliAideConfig" in r
        assert "model=" in r
        assert "gateway=" in r

    def test_repr_defaults(self):
        cfg = IntelliAideConfig.from_dict({})
        r = repr(cfg)
        assert "gateway=False" in r


class TestRawAccess:
    """Verify raw dict and .get() helper."""

    def test_raw(self, sample_config):
        assert isinstance(sample_config.raw, dict)
        assert "claude" in sample_config.raw

    def test_get(self, sample_config):
        assert sample_config.get("quiet") is True
        assert sample_config.get("nonexistent", 42) == 42
