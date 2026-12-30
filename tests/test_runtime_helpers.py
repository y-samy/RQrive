from __future__ import annotations

import pytest

from RQrive.logging_setup import is_benign_qt_message


def test_benign_qt_message_filter_matches_known_third_party_noise():
    assert is_benign_qt_message(
        "js: Failed to create WebGPU Context Provider"
    )
    assert is_benign_qt_message(
        "js: [DOM] Found 2 elements with non-unique id #ca: <div id=\"ca\">..."
    )
    assert not is_benign_qt_message("file:///Main.qml:19: TypeError: boom")


def test_merge_chromium_flags_preserves_existing_flags():
    pytest.importorskip("PySide6")
    from RQrive.app import _merge_chromium_flags

    merged = _merge_chromium_flags("--disable-gpu --disable-features=Foo")
    assert "--disable-gpu" in merged
    assert "--disable-features=Foo,WebGPU" in merged
    assert "--disable-blink-features=WebGPU" in merged

    already = _merge_chromium_flags(
        "--disable-features=WebGPU --disable-blink-features=Bar,WebGPU"
    )
    assert already.count("WebGPU") == 2
    assert "--disable-features=WebGPU" in already
    assert "--disable-blink-features=Bar,WebGPU" in already
