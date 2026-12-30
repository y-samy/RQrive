from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

from RQrive.downloads import paths
from RQrive.downloads.paths import (
    build_desktop_shortcut,
    build_formatted_url_shortcut,
    build_lnk_shortcut,
    build_url_shortcut,
    build_webloc_shortcut,
    create_relative_symlink,
    default_url_shortcut_formats,
    effective_local_shortcut_format,
    local_shortcut_filename,
    normalize_url_shortcut_formats,
    relative_shortcut_target,
    url_shortcut_filename,
    write_relative_lnk_shortcut,
    write_url_shortcut,
)

LNK_HEADER = struct.Struct("<I16sIIQQQIiIHHII")


def _read_string_data(body: bytes, offset: int) -> tuple[str, int]:
    (count,) = struct.unpack_from("<H", body, offset)
    offset += 2
    text = body[offset : offset + count * 2].decode("utf-16le")
    return text, offset + count * 2


def test_lnk_shortcut_has_valid_76_byte_header_and_string_data():
    relative = "..\\Original\\report.pdf"
    body = build_lnk_shortcut(relative, "Duplicate", is_dir=False)

    assert LNK_HEADER.size == 76
    header_size, clsid, flags, attributes, *_rest = LNK_HEADER.unpack_from(body, 0)
    assert header_size == 0x4C
    assert clsid == bytes.fromhex("0114020000000000c000000000000046")
    assert flags & 0x00000004  # HasName
    assert flags & 0x00000008  # HasRelativePath
    assert flags & 0x00000080  # IsUnicode
    assert attributes == 0x20

    expected_length = (
        LNK_HEADER.size
        + (2 + len("Duplicate") * 2)
        + (2 + len(relative) * 2)
        + 4
    )
    assert len(body) == expected_length
    name, offset = _read_string_data(body, LNK_HEADER.size)
    target, offset = _read_string_data(body, offset)
    assert name == "Duplicate"
    assert target == relative
    assert body[offset:] == b"\x00\x00\x00\x00"
    assert body[offset - len(relative) * 2 : offset].decode("utf-16le") == relative


def test_lnk_shortcut_directory_attributes_and_optional_name():
    body = build_lnk_shortcut("Folder", "", is_dir=True)
    header_size, _clsid, flags, attributes, *_rest = LNK_HEADER.unpack_from(body, 0)
    assert header_size == 0x4C
    assert flags & 0x00000008
    assert not flags & 0x00000004
    assert attributes == 0x10
    assert len(body) == LNK_HEADER.size + (2 + len("Folder") * 2) + 4


def test_url_shortcut_formats_generate_absolute_drive_url_bodies(tmp_path: Path):
    url = "https://drive.google.com/open?id=abc123"

    url_body = build_formatted_url_shortcut("windows_url", url, "Target")
    assert url_body == build_url_shortcut(url)
    assert url_body.decode("utf-8") == (
        "[InternetShortcut]\r\nURL=https://drive.google.com/open?id=abc123\r\n"
    )
    # CR/LF injection is stripped so the URL stays on one line.
    sanitized = build_url_shortcut("line1\r\nURL=evil").decode("utf-8")
    assert "[InternetShortcut]" in sanitized
    assert sanitized.splitlines() == ["[InternetShortcut]", "URL=line1URL=evil"]

    desktop = build_formatted_url_shortcut(
        "linux_desktop", url, "Folder Link", is_dir=True
    ).decode("utf-8")
    assert "[Desktop Entry]" in desktop
    assert "Type=Link" in desktop
    assert "Name=Folder Link" in desktop
    assert f"URL={url}" in desktop
    assert "X-RQrive-Target-Type=folder" in desktop

    webloc = build_desktop_shortcut("a&b", "Target").decode("utf-8")
    assert "URL=a&b" in webloc
    mac_webloc = build_formatted_url_shortcut(
        "macos_webloc", "https://drive.google.com/drive/folders/f&g", "Folder"
    ).decode("utf-8")
    assert "<key>URL</key>" in mac_webloc
    assert "<string>https://drive.google.com/drive/folders/f&amp;g</string>" in mac_webloc

    with pytest.raises(ValueError):
        build_formatted_url_shortcut("unknown", url)

    written = tmp_path / "nested" / "link.desktop"
    length = write_url_shortcut(
        written, url, "linux_desktop", "Folder Link", is_dir=True
    )
    assert written.exists()
    assert length == written.stat().st_size
    assert f"URL={url}" in written.read_text(encoding="utf-8")
    assert "X-RQrive-Target-Type=folder" in written.read_text(encoding="utf-8")


def test_shortcut_filenames_keep_or_add_platform_extension():
    assert url_shortcut_filename(Path("report.pdf"), "windows_url").name == "report.pdf.url"
    assert url_shortcut_filename(Path("report.pdf.url"), "windows_url").name == "report.pdf.url"
    assert url_shortcut_filename(Path("folder"), "windows_url").name == "folder.url"
    assert url_shortcut_filename(Path("folder"), "linux_desktop").name == "folder.desktop"
    assert url_shortcut_filename(Path("folder"), "macos_webloc").name == "folder.webloc"
    assert url_shortcut_filename(Path("report.pdf"), "windows_lnk").name == "report.pdf.lnk"
    assert local_shortcut_filename("a.txt", "windows_lnk") == "a.txt.lnk"
    assert local_shortcut_filename("a.txt", "symlink") == "a.txt"
    assert local_shortcut_filename("Folder Link", "symlink") == "Folder Link"


def test_normalize_url_shortcut_formats_orders_filters_and_defaults():
    assert normalize_url_shortcut_formats([]) == default_url_shortcut_formats()
    assert normalize_url_shortcut_formats("") == default_url_shortcut_formats()
    assert normalize_url_shortcut_formats(
        ["bogus", "macos_webloc", "WINDOWS_URL"]
    ) == ["windows_url", "macos_webloc"]
    assert normalize_url_shortcut_formats("linux_desktop") == ["linux_desktop"]
    assert default_url_shortcut_formats() in (
        ["windows_url"],
        ["linux_desktop"],
        ["macos_webloc"],
    )


def test_effective_local_shortcut_format_respects_platform_and_symlink_availability():
    assert effective_local_shortcut_format("lnk", windows=False, available=False) == "symlink"
    assert effective_local_shortcut_format("symlink_fallback", windows=False) == "symlink"
    assert effective_local_shortcut_format("lnk", windows=True, available=True) == "windows_lnk"
    assert (
        effective_local_shortcut_format("symlink_fallback", windows=True, available=True)
        == "symlink"
    )
    assert (
        effective_local_shortcut_format("symlink_fallback", windows=True, available=False)
        == "windows_lnk"
    )


def test_symlinks_available_is_true_off_windows(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths, "is_windows", lambda: False)
    assert paths.symlinks_available() is True


def test_relative_shortcut_target_is_relative_with_platform_or_posix_slashes(tmp_path: Path):
    link = tmp_path / "tree" / "duplicate" / "file.lnk"
    target = tmp_path / "tree" / "original" / "file.txt"
    native = relative_shortcut_target(target, link)
    if os.name == "nt":
        assert native == "..\\original\\file.txt"
    else:
        assert native == "../original/file.txt"
    assert relative_shortcut_target(target, link, posix=True) == "../original/file.txt"

    sibling = tmp_path / "tree" / "duplicate" / "other.txt"
    assert relative_shortcut_target(sibling, link, posix=True) == "other.txt"


def test_relative_shortcut_target_falls_back_to_absolute_across_drives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    link = tmp_path / "a" / "link.lnk"
    target = tmp_path / "b" / "target.txt"

    def _raise_value_error(*args, **kwargs):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(paths.os.path, "relpath", _raise_value_error)
    native = relative_shortcut_target(target, link)
    assert Path(native) == target
    posix = relative_shortcut_target(target, link, posix=True)
    assert posix.replace("\\", "/") == str(target).replace("\\", "/")


def test_write_relative_lnk_shortcut_creates_parent_and_writes_relative_target(tmp_path: Path):
    target = tmp_path / "tree" / "original" / "target.txt"
    target.parent.mkdir(parents=True)
    target.write_text("data", encoding="utf-8")
    link = tmp_path / "tree" / "other" / "duplicate.txt.lnk"
    length = write_relative_lnk_shortcut(link, target, "target")
    assert link.exists()
    assert length == link.stat().st_size
    name, offset = _read_string_data(link.read_bytes(), LNK_HEADER.size)
    relative, _ = _read_string_data(link.read_bytes(), offset)
    assert name == "target"
    assert Path(target.parent / relative).resolve() == target.resolve()


def test_create_relative_symlink_uses_relative_target_and_reports_directory_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    target = tmp_path / "tree" / "original"
    link = tmp_path / "tree" / "other" / "duplicate"
    calls: list[tuple[str, str, bool]] = []

    def _fake_symlink(src, dst, target_is_directory=False):
        calls.append((src, dst, target_is_directory))
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_text("link", encoding="utf-8")

    monkeypatch.setattr(paths.os, "symlink", _fake_symlink)
    relative = create_relative_symlink(target, link, is_dir=True)
    assert calls == [(relative, os.fspath(link), True)]
    assert relative == relative_shortcut_target(target, link, posix=not paths.is_windows())
