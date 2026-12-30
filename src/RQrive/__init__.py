"""RQrive - a PySide6/QML Google Drive download manager."""

from __future__ import annotations

__version__ = "1.0.0"
__all__ = ["__version__"]


def main(argv: list[str] | None = None) -> int:
    from .app import main as _main

    return _main(argv)
