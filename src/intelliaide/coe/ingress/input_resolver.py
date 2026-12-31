"""Resolve must_gather_path to a COE pipeline input (glob or file path)."""

from pathlib import Path

from intelliaide.coe.ingress.mg_root import events_glob_for_mg_root, find_mg_root


def _yaml_files_in_directory(directory: Path) -> list[Path]:
    files = sorted(directory.glob("*.yaml")) + sorted(directory.glob("*.yml"))
    return files


def resolve_coe_input(must_gather_path: str) -> str:
    """Map MG root, YAML folder, file, or glob to pipeline.input_file value.

    - Must-gather root directory → glob for namespace events.yaml
    - Directory of loose event YAML files → ``{dir}/*.yaml``
    - Otherwise → file path or glob string (step1 behavior)
    """
    raw = must_gather_path.strip()
    if not raw:
        raise ValueError("must_gather_path must be a non-empty path")

    path = Path(raw)
    if path.is_dir():
        mg_root = find_mg_root(path)
        if mg_root is not None:
            return events_glob_for_mg_root(mg_root)

        yaml_files = _yaml_files_in_directory(path)
        if not yaml_files:
            raise ValueError(
                f"Directory is not a must-gather root and contains no "
                f"*.yaml or *.yml files: {path}. "
                "Expected namespaces/*/core/events.yaml under an MG root, "
                "or a folder of event YAML files."
            )
        return str(path / "*.yaml")

    if not path.exists() and not any(c in raw for c in "*?[]"):
        raise ValueError(f"Input path does not exist and is not a glob pattern: {raw}")

    return raw
