"""Helpers for the read-only Google Docs screenshot-to-PDF fallback."""

from __future__ import annotations

from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
SCROLLGDOC_SCRIPT_PATH = ASSETS_DIR / "scrollgdoc.js"


def preview_url(doc_id: str) -> str:
    """Return the minimal preview URL used by ``scrollgdoc.js``."""
    return f"https://docs.google.com/document/d/{doc_id}/preview?rm=minimal&tab=t.0"


def build_capture_script(*, dpi: int = 100, compression: int = 75) -> str:
    """Load the bundled renderer with source quality and compression injected."""
    source_quality = max(20, min(200, int(dpi)))
    clamped_quality = max(1, min(100, int(compression)))
    body = SCROLLGDOC_SCRIPT_PATH.read_text(encoding="utf-8")
    header = (
        f"window.__RQRIVE_SOURCE_QUALITY = {source_quality};\n"
        f"window.__RQRIVE_QUALITY = {clamped_quality};\n"
    )
    return header + body
