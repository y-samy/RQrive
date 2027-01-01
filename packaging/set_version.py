"""Update RQrive version strings across all project and packaging files.

Usage:
    uv run python packaging/set_version.py 1.2.3
    uv run python packaging/set_version.py 1.2.3 --dry-run
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def parse_version(raw: str) -> tuple[str, tuple[int, int, int, int]]:
    version = raw.strip().lstrip("vV")
    match = SEMVER_RE.match(version)
    if not match:
        raise ValueError(f"Expected version in MAJOR.MINOR.PATCH format, got: {raw!r}")
    major, minor, patch = (int(part) for part in match.groups())
    return version, (major, minor, patch, 0)


def update_file(
    rel_path: str,
    replacements: list[tuple[str, str]],
    *,
    dry_run: bool,
) -> str:
    path = ROOT / rel_path
    if not path.exists():
        return f"skip (missing): {rel_path}"

    original = path.read_text(encoding="utf-8")
    updated = original
    for pattern, replacement in replacements:
        updated, count = re.subn(pattern, replacement, updated, flags=re.MULTILINE)
        if count == 0:
            raise RuntimeError(f"Pattern not found in {rel_path}: {pattern}")

    if updated == original:
        return f"unchanged: {rel_path}"

    if not dry_run:
        path.write_text(updated, encoding="utf-8")
    return f"{'would update' if dry_run else 'updated'}: {rel_path}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Update RQrive version strings across package and packaging files."
    )
    parser.add_argument("version", help="New version in MAJOR.MINOR.PATCH format (for example 1.2.3).")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show which files would change without writing them.",
    )
    args = parser.parse_args(argv)

    try:
        version, (major, minor, patch, build) = parse_version(args.version)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    tuple_str = f"({major}, {minor}, {patch}, {build})"
    today = date.today().isoformat()

    targets: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "pyproject.toml",
            [(r'^version\s*=\s*"[^"]+"', f'version = "{version}"')],
        ),
        (
            "src/RQrive/__init__.py",
            [(r'^__version__\s*=\s*"[^"]+"', f'__version__ = "{version}"')],
        ),
        (
            "packaging/version_info.txt",
            [
                (r"filevers=\(\d+,\s*\d+,\s*\d+,\s*\d+\)", f"filevers={tuple_str}"),
                (r"prodvers=\(\d+,\s*\d+,\s*\d+,\s*\d+\)", f"prodvers={tuple_str}"),
                (
                    r'StringStruct\("FileVersion",\s*"[^"]+"\)',
                    f'StringStruct("FileVersion", "{version}")',
                ),
                (
                    r'StringStruct\("ProductVersion",\s*"[^"]+"\)',
                    f'StringStruct("ProductVersion", "{version}")',
                ),
            ],
        ),
        (
            "packaging/windows-installer/RQrive.wixproj",
            [
                (
                    r'(<Version Condition="\'\$\(Version\)\' == \'\'">)[^<]+(</Version>)',
                    rf"\g<1>{version}\g<2>",
                ),
            ],
        ),
        (
            "packaging/flatpak/io.github.y_samy.RQrive.metainfo.xml",
            [
                (
                    r'<release\s+version="[^"]+"\s+date="[^"]+"\s*/>',
                    f'<release version="{version}" date="{today}" />',
                ),
            ],
        ),
        (
            "packaging/flatpak/README.md",
            [
                (
                    r"RQrive-\d+\.\d+\.\d+-linux-x86_64\.flatpak",
                    f"RQrive-{version}-linux-x86_64.flatpak",
                ),
            ],
        ),
    ]

    for rel_path, replacements in targets:
        print(update_file(rel_path, replacements, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
