"""The version number lives in two files, so a test keeps them equal."""

import tomllib
from pathlib import Path

from lamarin import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_pyproject_and_package_agree():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["version"] == __version__


def test_changelog_has_the_current_version():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{__version__}]" in text


def test_changelog_section_script_prints_one_section():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "changelog_section", ROOT / "scripts" / "changelog_section.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    body = module.section(__version__, text)
    assert "### Added" in body
    assert "## [0.1.0]" not in body
