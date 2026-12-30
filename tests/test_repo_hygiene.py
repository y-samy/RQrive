from __future__ import annotations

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
