"""Frozen-app entry point used by PyInstaller and Nuitka.

Running ``src/RQrive/__main__.py`` directly as a script would lose its package
context (relative imports), so frozen builds start from this small wrapper.
"""

from __future__ import annotations

import sys

from RQrive.app import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
