"""Filesystem-safe naming, collision handling, hash-named partials and shortcuts."""

from __future__ import annotations

import os
import re
import struct
import sys
from pathlib import Path, PurePosixPath
from xml.sax.saxutils import escape as _xml_escape

URL_SHORTCUT_FORMATS = (
    "windows_url",
    "linux_desktop",
    "macos_webloc",
)
URL_SHORTCUT_FORMAT_LABELS = {
    "windows_url": "Windows (.url)",
    "linux_desktop": "Linux (.desktop)",
    "macos_webloc": "macOS (.webloc)",
}
URL_SHORTCUT_EXTENSIONS = {
    "windows_url": ".url",
    "linux_desktop": ".desktop",
    "macos_webloc": ".webloc",
}
SHORTCUT_KINDS = ("symlink_fallback", "lnk")
SHORTCUT_EXTENSIONS = {
    "windows_lnk": ".lnk",
    **URL_SHORTCUT_EXTENSIONS,
}


def is_windows() -> bool:
    return os.name == "nt"


def current_platform_url_format() -> str:
    if sys.platform.startswith("win"):
        return "windows_url"
    if sys.platform == "darwin":
        return "macos_webloc"
    return "linux_desktop"


def default_url_shortcut_formats() -> list[str]:
    return [current_platform_url_format()]


def symlinks_available() -> bool:
    """Return True when this process can normally create symbolic links.

    On Windows creating symbolic links requires Administrator rights or
    Developer Mode; otherwise the UI disables the symlink option and the
    downloader uses ``.lnk`` shortcuts instead.
    """
    if not is_windows():
        return True
    try:
        import ctypes

        if bool(ctypes.windll.shell32.IsUserAnAdmin()):
            return True
    except Exception:
        pass
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "AllowDevelopmentWithoutDevLicense")
            return bool(value)
    except Exception:
        return False

_INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
MAX_COMPONENT_LENGTH = 180
_HASH_CLEAN = re.compile(r"[^0-9a-z]+")


def sanitize_filename(name: str, fallback: str = "download") -> str:
    """Return a single path component that is safe on Windows and POSIX."""
    cleaned = _INVALID_WINDOWS_CHARS.sub("_", str(name or ""))
    cleaned = cleaned.strip().rstrip(" .")
    if not cleaned or cleaned in (".", ".."):
        cleaned = fallback
    stem = cleaned.split(".", 1)[0].upper()
    if cleaned.upper() in _WINDOWS_RESERVED or stem in _WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    if len(cleaned) > MAX_COMPONENT_LENGTH:
        suffix = ""
        if "." in cleaned:
            maybe_suffix = "." + cleaned.rsplit(".", 1)[1]
            if len(maybe_suffix) <= 16:
                suffix = maybe_suffix
        cleaned = cleaned[: MAX_COMPONENT_LENGTH - len(suffix)].rstrip(" .") + suffix
    return cleaned or fallback


def sanitize_relative_path(relative_path: str, fallback: str = "download") -> list[str]:
    """Split a Drive-relative path into safe components (never escapes root)."""
    raw_parts = re.split(r"[\\/]+", str(relative_path or ""))
    parts: list[str] = []
    for raw in raw_parts:
        if not raw or raw in (".", ".."):
            continue
        parts.append(sanitize_filename(raw, fallback))
    if not parts:
        parts = [fallback]
    return parts


def safe_join(root: Path | str, relative_path: str, fallback: str = "download") -> Path:
    root_path = Path(root)
    return root_path.joinpath(*sanitize_relative_path(relative_path, fallback))


def unique_path(path: Path, is_dir: bool = False) -> Path:
    """Return ``path`` if free, otherwise ``name (1).ext``, ``name (2).ext`` ..."""
    path = Path(path)
    if not path.exists():
        return path
    parent = path.parent
    if is_dir:
        base, suffix = path.name, ""
    else:
        base, suffix = path.stem, path.suffix
    for counter in range(1, 100_000):
        candidate = parent / f"{base} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
    raise OSError(f"Could not find a free file name for {path}")


def resolve_collision(
    path: Path, policy: str, is_dir: bool = False, reserved: set[str] | None = None
) -> tuple[Path, bool]:
    """Apply a collision policy.

    Returns ``(target_path, skip)``.  ``reserved`` contains case-folded
    absolute paths currently being written by other jobs; ``rename`` and
    ``skip`` treat those as existing files so concurrent downloads never
    clobber each other.
    """
    path = Path(path)
    norm = normalize_key(path)

    def _taken(candidate: Path) -> bool:
        if candidate.exists():
            return True
        return reserved is not None and normalize_key(candidate) in reserved

    if not _taken(path):
        return path, False
    if policy == "overwrite":
        return path, False
    if policy == "skip":
        return path, True
    # rename
    parent = path.parent
    if is_dir:
        base, suffix = path.name, ""
    else:
        base, suffix = path.stem, path.suffix
    for counter in range(1, 100_000):
        candidate = parent / f"{base} ({counter}){suffix}"
        if not _taken(candidate):
            return candidate, False
    raise OSError(f"Could not find a free file name for {path}")


def normalize_key(path: Path | str) -> str:
    """Case-folded absolute path key (Windows file systems are case-insensitive)."""
    try:
        return str(Path(path).resolve(strict=False)).replace("\\", "/").casefold()
    except (OSError, RuntimeError):
        return str(path).replace("\\", "/").casefold()


def display_relative_path(relative_path: str) -> str:
    """Normalize a relative path for display/storage using forward slashes."""
    return PurePosixPath(*sanitize_relative_path(relative_path)).as_posix()


def normalize_part_hash(file_hash: str) -> str:
    """Return a filename-safe lowercase hash segment for ``.part`` files."""
    cleaned = _HASH_CLEAN.sub("", str(file_hash or "").lower())
    if len(cleaned) < 8:
        cleaned = (cleaned + "0" * 8)[:8]
    return cleaned[:64]


def part_file_path(target: Path, file_hash: str) -> Path:
    """Return ``FILENAME.FILEHASH.part`` for a download target.

    The hash comes from the Drive file information (MD5 checksum when
    available, otherwise a deterministic digest of immutable metadata), so a
    resumed download can only reuse bytes that belong to the same file.
    """
    target = Path(target)
    digest = normalize_part_hash(file_hash)
    return target.with_name(f"{target.name}.{digest}.part")


def normalize_url_shortcut_formats(formats: object) -> list[str]:
    """Return a non-empty, ordered list of supported Drive URL shortcut formats."""
    if isinstance(formats, str):
        raw = [formats]
    elif isinstance(formats, (list, tuple, set)):
        raw = list(formats)
    else:
        raw = []
    chosen = {str(value).strip().lower() for value in raw}
    ordered = [fmt for fmt in URL_SHORTCUT_FORMATS if fmt in chosen]
    return ordered or default_url_shortcut_formats()


def effective_local_shortcut_format(
    configured_kind: str,
    *,
    windows: bool | None = None,
    available: bool | None = None,
) -> str:
    """Return ``symlink`` or ``windows_lnk`` for local dedup shortcuts."""
    on_windows = is_windows() if windows is None else windows
    if not on_windows:
        return "symlink"
    if str(configured_kind or "").strip().lower() == "lnk":
        return "windows_lnk"
    can_symlink = symlinks_available() if available is None else available
    return "symlink" if can_symlink else "windows_lnk"


def local_shortcut_filename(name: str, shortcut_format: str) -> str:
    """Return the filename for a local dedup shortcut at a duplicate path."""
    base = sanitize_filename(name, "shortcut")
    if shortcut_format == "windows_lnk":
        return sanitize_filename(
            url_shortcut_filename(PurePosixPath(base), "windows_lnk").name,
            "shortcut.lnk",
        )
    return base


def url_shortcut_filename(target: Path, shortcut_format: str) -> Path:
    """Return ``NAME.EXT`` for the requested shortcut format."""
    target = Path(target)
    ext = SHORTCUT_EXTENSIONS.get(shortcut_format, ".url")
    name = target.name
    if not name.lower().endswith(ext):
        name = f"{name}{ext}"
    return target.with_name(name)


def relative_shortcut_target(target: Path, link_path: Path, *, posix: bool = False) -> str:
    """Return a path from ``link_path``'s folder to ``target``.

    Shortcuts are intentionally relative so moving or sharing a download tree
    keeps them working.  Windows Shell Links use backslashes; the other formats
    use forward slashes.
    """
    target_path = Path(target)
    link_parent = Path(link_path).parent
    try:
        relative = os.path.relpath(os.fspath(target_path), start=os.fspath(link_parent))
    except ValueError:
        # Different Windows drives cannot be expressed relatively.
        relative = os.fspath(target_path)
    if posix:
        return relative.replace("\\", "/")
    return relative.replace("/", "\\") if os.name == "nt" else relative


def build_lnk_shortcut(relative_target: str, name: str = "", *, is_dir: bool = False) -> bytes:
    """Build a minimal relative Windows Shell Link (``.lnk``) file.

    The link stores only the relative path string, never an absolute target, so
    the whole download tree can be moved together.
    """
    relative = str(relative_target or "").strip()
    clean_name = str(name or "").strip()
    flags = 0x00000008 | 0x00000080  # HasRelativePath | IsUnicode
    if clean_name:
        flags |= 0x00000004  # HasName
    link_clsid = bytes.fromhex("0114020000000000c000000000000046")
    header = struct.pack(
        "<I16sIIQQQIiIHHII",
        0x4C,
        link_clsid,
        flags,
        0x10 if is_dir else 0x20,
        0,
        0,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
    )

    def string_data(value: str) -> bytes:
        return struct.pack("<H", len(value)) + value.encode("utf-16le")

    body = bytearray(header)
    if clean_name:
        body.extend(string_data(clean_name))
    body.extend(string_data(relative))
    body.extend(b"\x00\x00\x00\x00")  # TerminalBlock
    return bytes(body)


def build_relative_url_shortcut(relative_target: str) -> bytes:
    """Build a relative Windows Internet Shortcut (``.url``) file body."""
    relative = str(relative_target or "").strip().replace("\r", "").replace("\n", "")
    return ("[InternetShortcut]\r\n" f"URL={relative}\r\n").encode("utf-8")


def build_desktop_shortcut(relative_target: str, name: str = "", *, is_dir: bool = False) -> bytes:
    """Build a relative freedesktop ``.desktop`` Link entry."""
    clean_name = str(name or "").strip().replace("\r", "").replace("\n", "") or "Shortcut"
    relative = str(relative_target or "").strip().replace("\r", "").replace("\n", "")
    kind = "folder" if is_dir else "file"
    lines = [
        "[Desktop Entry]",
        "Type=Link",
        f"Name={clean_name}",
        f"URL={relative}",
        f"X-RQrive-Target-Type={kind}",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_webloc_shortcut(relative_target: str, name: str = "", *, is_dir: bool = False) -> bytes:
    """Build a relative macOS ``.webloc`` property list."""
    relative = _xml_escape(str(relative_target or "").strip())
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "    <key>URL</key>\n"
        f"    <string>{relative}</string>\n"
        "</dict>\n"
        "</plist>\n"
    )
    return body.encode("utf-8")


def create_hardlink(target: Path, link_path: Path) -> None:
    """Create a hardlink at ``link_path`` pointing at ``target``."""
    target = Path(target)
    link = Path(link_path)
    link.parent.mkdir(parents=True, exist_ok=True)
    os.link(os.fspath(target), os.fspath(link))


def create_relative_symlink(target: Path, link_path: Path, *, is_dir: bool = False) -> str:
    """Create a symlink at ``link_path`` using a relative target string."""
    target = Path(target)
    link = Path(link_path)
    relative = relative_shortcut_target(target, link, posix=not is_windows())
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(relative, os.fspath(link), target_is_directory=is_dir)
    return relative


def write_relative_lnk_shortcut(
    link_path: Path, target: Path, name: str, *, is_dir: bool = False
) -> int:
    """Write a relative Windows ``.lnk`` at ``link_path`` pointing at ``target``."""
    link_path = Path(link_path)
    relative = relative_shortcut_target(target, link_path)
    body = build_lnk_shortcut(relative, name, is_dir=is_dir)
    link_path.parent.mkdir(parents=True, exist_ok=True)
    link_path.write_bytes(body)
    return len(body)


def build_url_shortcut(url: str) -> bytes:
    """Build a Windows Internet Shortcut (``.url``) file body."""
    clean_url = str(url or "").strip().replace("\r", "").replace("\n", "")
    return ("[InternetShortcut]\r\n" f"URL={clean_url}\r\n").encode("utf-8")


def build_formatted_url_shortcut(
    shortcut_format: str, url: str, name: str = "", *, is_dir: bool = False
) -> bytes:
    """Build a Drive URL shortcut body for one platform URL format."""
    fmt = str(shortcut_format or "").strip().lower()
    if fmt == "linux_desktop":
        return build_desktop_shortcut(url, name, is_dir=is_dir)
    if fmt == "macos_webloc":
        return build_webloc_shortcut(url, name, is_dir=is_dir)
    if fmt in ("", "windows_url"):
        return build_url_shortcut(url)
    raise ValueError(f"Unsupported URL shortcut format: {shortcut_format!r}")


def write_url_shortcut(
    path: Path,
    url: str,
    shortcut_format: str = "windows_url",
    name: str = "",
    *,
    is_dir: bool = False,
) -> int:
    """Write a Drive URL shortcut, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = build_formatted_url_shortcut(shortcut_format, url, name, is_dir=is_dir)
    path.write_bytes(body)
    return len(body)
