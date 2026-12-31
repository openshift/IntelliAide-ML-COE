"""Tests for intelliaide.paths module."""

from pathlib import Path

from intelliaide import paths


class TestApplicationDir:
    """get_application_dir returns a usable Path."""

    def test_application_dir(self):
        app_dir = paths.get_application_dir()
        assert isinstance(app_dir, Path)


class TestResourceDir:
    """Resource directory points to bundled resources."""

    def test_resource_dir(self):
        res = paths.get_resource_dir()
        assert isinstance(res, Path)
        assert res.name == "resources"

    def test_resource_dir_has_config(self):
        res = paths.get_resource_dir()
        yaml_proc = res / "config" / "yaml_processing.yaml"
        assert yaml_proc.exists(), f"Expected {yaml_proc} to exist"

    def test_resource_dir_has_datasource(self):
        res = paths.get_resource_dir()
        ds = res / "datasource"
        assert ds.exists(), f"Expected {ds} to exist"

        md_files = list(ds.glob("*.md"))
        assert len(md_files) > 0, "datasource/ should contain .md files"
