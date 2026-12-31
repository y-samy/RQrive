"""Console entry point for the GUI-free RQrive CLI executable."""

from __future__ import annotations

import sys

from RQrive.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
