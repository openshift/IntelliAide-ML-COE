"""
Application paths for normal run vs PyInstaller frozen exe.

Bundled data is intelliaide.resources (config/, datasource/).
Runtime output is Results/ at project root.

- When frozen: APPLICATION_DIR = folder containing the .exe.
- When running as a package: APPLICATION_DIR = project root
  (three levels up from src/intelliaide/paths.py), unless
  IntelliAideConfig has set a workspace directory.
- Config: config.json, json_config.json, agent_memory.json
- datasource: keyfields_yaml_ml_input.odt, keyfields_json_ml_input.odt,
              MUST_GATHER_*.md
- Results: errors_aggregate.json, rca_summary.txt, ML output files

NOTE: This module must NOT import from intelliaide.config or
intelliaide.session to avoid circular imports.
"""

import importlib.resources
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Internal: optional workspace override (set by IntelliAideConfig)
# ---------------------------------------------------------------------------
_workspace_override: "Path | None" = None


def set_workspace_override(path: "str | Path") -> None:
    """Called by IntelliAideConfig to register a workspace root."""
    global _workspace_override
    _workspace_override = Path(path)


def _is_frozen() -> bool:
    return getattr(sys, "frozen", False)


# ---------------------------------------------------------------------------
# Core directories
# ---------------------------------------------------------------------------


def get_application_dir() -> Path:
    """Project root (or exe dir when frozen)."""
    if _is_frozen():
        return Path(sys.executable).resolve().parent
    if _workspace_override is not None:
        return _workspace_override
    # src/intelliaide/paths.py  ->  parent.parent.parent = project root
    return Path(__file__).resolve().parent.parent.parent


def get_resource_dir() -> Path:
    """Read-only bundled resources.

    When frozen  -> sys._MEIPASS
    When package -> importlib.resources (intelliaide.resources)
    """
    if _is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(str(importlib.resources.files("intelliaide.resources")))


def get_log_config_path() -> Path:
    """Path to log_config.json inside resources/config/."""
    return get_resource_dir() / "config" / "log_config.json"


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------


def get_config_dir() -> Path:
    """Config directory (config.json, agent_memory.json)."""
    return get_application_dir() / "Config"


def get_config_path() -> Path:
    """Config file: Config/config.json (or bundled)."""
    app = get_application_dir()
    cfg_dir = get_config_dir()
    res = get_resource_dir()
    for d in (cfg_dir, app, res / "config", res):
        p = d / "config.json"
        if p.exists():
            return p
    return cfg_dir / "config.json"


# ---------------------------------------------------------------------------
# DataSource helpers
# ---------------------------------------------------------------------------


def get_data_source_dir() -> Path:
    """datasource directory (keyfields, MUST_GATHER docs)."""
    app = get_application_dir()
    for name in ("datasource", "DataSource"):
        ds = app / name
        if ds.is_dir():
            return ds
    return get_resource_dir() / "datasource"


def get_keyfields_path() -> Path:
    """Path to keyfields_yaml_ml_input.odt (datasource or bundled)."""
    app_ds = get_data_source_dir() / "keyfields_yaml_ml_input.odt"
    if app_ds.exists():
        return app_ds
    res_ds = get_resource_dir() / "datasource" / "keyfields_yaml_ml_input.odt"
    if res_ds.exists():
        return res_ds
    return get_resource_dir() / "keyfields_yaml_ml_input.odt"


def get_json_keyfields_path() -> Path:
    """Path to keyfields_json_ml_input.odt (datasource or bundled)."""
    app_ds = get_data_source_dir() / "keyfields_json_ml_input.odt"
    if app_ds.exists():
        return app_ds
    res_ds = get_resource_dir() / "datasource" / "keyfields_json_ml_input.odt"
    if res_ds.exists():
        return res_ds
    return get_resource_dir() / "keyfields_json_ml_input.odt"


def get_json_config_path() -> Path:
    """JSON processing config: project override, else bundled resources/config."""
    app = get_application_dir()
    res = get_resource_dir()
    bundled = res / "config" / "json_config.json"
    for p in (
        app / "Config" / "json_config.json",
        app / "json_config.json",
        bundled,
        res / "json_config.json",
    ):
        if p.exists():
            return p
    return bundled


def get_memory_file_path() -> Path:
    """Agent memory file: Config/agent_memory.json."""
    return get_config_dir() / "agent_memory.json"


# ---------------------------------------------------------------------------
# Must-gather & results
# ---------------------------------------------------------------------------


def get_must_gather_docs_dir() -> Path:
    """MUST_GATHER topology docs: datasource (MUST_GATHER_*.md)."""
    return get_data_source_dir()


def get_results_dir() -> Path:
    """Results directory (errors_aggregate.json, rca_summary.txt, ML outputs)."""
    d = get_application_dir() / "Results"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_session_results_dir(session_id: str) -> Path:
    """Per-session snapshot directory: Results/<session_id>/

    RCA files are copied here after each analysis so that reports
    remain accessible even when a subsequent analysis overwrites the
    shared Results/ folder.
    """
    d = get_application_dir() / "Results" / session_id
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# Convenience module constants
# ---------------------------------------------------------------------------
APPLICATION_DIR = get_application_dir()
RESOURCE_DIR = get_resource_dir()
