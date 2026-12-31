from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "deployment",
    "dist-nuitka",
    ".pytest_cache",
}
TEXT_SUFFIXES = {
    ".py",
    ".qml",
    ".md",
    ".json",
    ".ps1",
    ".spec",
    ".toml",
    ".txt",
    ".svg",
    ".cfg",
    ".ini",
}
FORBIDDEN_DASHES = {"\u2014", "\u2013", "\u2012", "\u2015", "\u2212", "\ufffd"}


def test_no_em_dashes_or_en_dashes_in_repository_text():
    offenders = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            bad = [char for char in line if char in FORBIDDEN_DASHES]
            if bad:
                offenders.append(f"{path.relative_to(ROOT)}:{lineno}")
    assert offenders == []


def test_pyproject_supports_cli_git_installs_without_qt():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    scripts = project["scripts"]
    assert scripts["rqrive-cli"] == "RQrive.cli:main"
    assert scripts["rqrive"] == "RQrive:main"

    # A plain pip/uvx install from a Git URL must only pull CLI runtime
    # dependencies. PySide6 stays in the installable desktop extra so both
    # pip and uv can request it explicitly.
    dependencies = [item.lower() for item in project["dependencies"]]
    assert not any(item.startswith("pyside6") for item in dependencies)
    assert any(item.startswith("gpsoauth") for item in dependencies)
    assert any(item.startswith("keyring") for item in dependencies)
    assert any(item.startswith("hurry-filesize") for item in dependencies)
    assert any(item.startswith("requests") for item in dependencies)

    extras = project["optional-dependencies"]
    assert any(item.lower().startswith("pyside6") for item in extras["desktop"])
    assert data["build-system"]["build-backend"] == "hatchling.build"
    assert data["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        "src/RQrive"
    ]
