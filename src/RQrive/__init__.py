"""RQrive - a PySide6/QML Google Drive download manager."""

from __future__ import annotations

__version__ = "1.3.0"
__all__ = ["__version__"]


def main(argv: list[str] | None = None) -> int:
    import sys

    arguments = list(sys.argv if argv is None else argv)
    if len(arguments) > 1:
        from .cli import main as cli_main

        return cli_main(arguments[1:])
    from .app import main as _main

    return _main(arguments)
