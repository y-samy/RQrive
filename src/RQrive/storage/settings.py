"""Persistent, non-secret application settings.

Settings are stored as plain JSON because none of the values here are
sensitive.  Credentials live exclusively in :mod:`RQrive.auth.credentials`.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

from ..downloads.paths import (
    SHORTCUT_KINDS,
    URL_SHORTCUT_FORMATS,
    default_url_shortcut_formats,
    normalize_url_shortcut_formats,
)
from .atomic import atomic_write_json, read_json

from ..drive.models import (
    GDOCS_EXPORT_FORMATS,
    GSHEETS_EXPORT_FORMATS,
    GSLIDES_EXPORT_FORMATS,
)

log = logging.getLogger(__name__)

COLLISION_POLICIES = ("rename", "overwrite", "skip")
SHORTCUT_MODES = ("follow", "as_url", "ignore")
LEGACY_SHORTCUT_MODES = ("follow", "keep_url", "ignore")
FILE_DEDUP_MODES = ("copy", "shortcut", "hardlink")
FOLDER_DEDUP_MODES = ("no_recursion", "shortcut")
THEME_MODES = ("light", "dark", "system")
DENSITIES = ("comfortable", "compact")
MIN_CONCURRENCY = 1
MAX_CONCURRENCY = 8
MIN_SCREENSHOT_DPI = 20
MAX_SCREENSHOT_DPI = 200
MIN_SCREENSHOT_COMPRESSION_QUALITY = 1
MAX_SCREENSHOT_COMPRESSION_QUALITY = 100


def _default_download_dir() -> str:
    return str((Path.home() / "Downloads").resolve())


def _is_kde_environment() -> bool:
    for var in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
        value = os.environ.get(var, "").lower()
        if "kde" in value or "plasma" in value:
            return True
    return bool(
        os.environ.get("KDE_FULL_SESSION") or os.environ.get("KDE_SESSION_VERSION")
    )


def detect_default_theme_id() -> str:
    if sys.platform == "darwin":
        return "shadcn"
    if sys.platform == "win32":
        return "fluent11"
    if _is_kde_environment():
        return "breeze"
    return "libadwaita"


def default_settings() -> dict[str, Any]:
    return {
        "download_dir": _default_download_dir(),
        "concurrency": 3,
        "collision_policy": "rename",
        "drive_folder_shortcut_mode": "follow",
        "drive_file_shortcut_mode": "follow",
        "url_shortcut_formats": default_url_shortcut_formats(),
        "file_dedup_mode": "copy",
        "file_dedup_shortcut_kind": "symlink_fallback",
        "folder_dedup_mode": "no_recursion",
        "folder_dedup_shortcut_kind": "symlink_fallback",
        "gdocs_export_format": "docx",
        "gsheets_export_format": "xlsx",
        "gslides_export_format": "pptx",
        "gdocs_screenshot_fallback": True,
        "gdocs_screenshot_dpi": 100,
        "gdocs_screenshot_compression_quality": 85,
        "split_downloads_page": False,
        "hardware_acceleration": True,
        "theme_id": detect_default_theme_id(),
        "theme_mode": "system",
        "density": "comfortable",
        "window_geometry": "",
        "window_maximized": False,
        "confirm_exit_running_downloads": True,
        "exit_running_download_action": "pause",
    }


DEFAULT_SETTINGS: dict[str, Any] = default_settings()


def _normalize_download_dir(value: Any, fallback: str) -> str:
    if isinstance(value, os.PathLike):
        try:
            value = os.fspath(value)
        except TypeError:
            return fallback
    if not isinstance(value, str) or not value.strip():
        return fallback
    try:
        return str(Path(os.path.expandvars(value.strip())).expanduser().resolve())
    except (OSError, RuntimeError, ValueError):
        return fallback


def validate_settings(raw: Any) -> dict[str, Any]:
    """Return a complete, valid settings dictionary for arbitrary input."""
    defaults = default_settings()
    result = dict(defaults)
    if not isinstance(raw, dict):
        return result

    result["download_dir"] = _normalize_download_dir(
        raw.get("download_dir"), defaults["download_dir"]
    )

    concurrency = raw.get("concurrency", defaults["concurrency"])
    if isinstance(concurrency, bool):
        concurrency = defaults["concurrency"]
    try:
        concurrency = int(concurrency)
    except (TypeError, ValueError):
        concurrency = defaults["concurrency"]
    result["concurrency"] = max(MIN_CONCURRENCY, min(MAX_CONCURRENCY, concurrency))

    policy = raw.get("collision_policy", defaults["collision_policy"])
    result["collision_policy"] = (
        policy if policy in COLLISION_POLICIES else defaults["collision_policy"]
    )

    def _legacy_shortcut_mode() -> str | None:
        raw_mode = raw.get("shortcut_mode")
        if isinstance(raw_mode, str):
            if raw_mode in SHORTCUT_MODES:
                return raw_mode
            if raw_mode == "keep_url":
                return "as_url"
        follow = raw.get("follow_shortcuts")
        if isinstance(follow, bool):
            return "follow" if follow else "as_url"
        return None

    legacy_shortcut_mode = _legacy_shortcut_mode()
    for key in ("drive_folder_shortcut_mode", "drive_file_shortcut_mode"):
        value = raw.get(key)
        if isinstance(value, str) and value in SHORTCUT_MODES:
            result[key] = value
        elif legacy_shortcut_mode is not None:
            result[key] = legacy_shortcut_mode
        else:
            result[key] = defaults[key]

    raw_url_formats = raw.get("url_shortcut_formats")
    if raw_url_formats is None and "system_shortcut_formats" in raw:
        raw_url_formats = raw.get("system_shortcut_formats")
    result["url_shortcut_formats"] = normalize_url_shortcut_formats(
        raw_url_formats
        if raw_url_formats is not None
        else defaults["url_shortcut_formats"]
    )

    file_mode = raw.get("file_dedup_mode")
    if isinstance(file_mode, str) and file_mode in FILE_DEDUP_MODES:
        result["file_dedup_mode"] = file_mode
    elif file_mode == "off":
        result["file_dedup_mode"] = "copy"
    elif "dedup_level" in raw:
        legacy = raw.get("dedup_level")
        if legacy == "repeated":
            result["file_dedup_mode"] = "shortcut"
        else:
            result["file_dedup_mode"] = "copy"
    else:
        result["file_dedup_mode"] = defaults["file_dedup_mode"]

    file_kind = raw.get(
        "file_dedup_shortcut_kind", defaults["file_dedup_shortcut_kind"]
    )
    result["file_dedup_shortcut_kind"] = (
        file_kind
        if file_kind in SHORTCUT_KINDS
        else defaults["file_dedup_shortcut_kind"]
    )

    folder_mode = raw.get("folder_dedup_mode")
    if isinstance(folder_mode, str) and folder_mode in FOLDER_DEDUP_MODES:
        result["folder_dedup_mode"] = folder_mode
    elif folder_mode == "shortcut":
        result["folder_dedup_mode"] = "shortcut"
    elif folder_mode in ("off", "hardlink"):
        result["folder_dedup_mode"] = "no_recursion"
    else:
        result["folder_dedup_mode"] = defaults["folder_dedup_mode"]

    folder_kind = raw.get(
        "folder_dedup_shortcut_kind", defaults["folder_dedup_shortcut_kind"]
    )
    result["folder_dedup_shortcut_kind"] = (
        folder_kind
        if folder_kind in SHORTCUT_KINDS
        else defaults["folder_dedup_shortcut_kind"]
    )

    gdocs_fmt = raw.get("gdocs_export_format", defaults["gdocs_export_format"])
    result["gdocs_export_format"] = (
        gdocs_fmt
        if gdocs_fmt in GDOCS_EXPORT_FORMATS
        else defaults["gdocs_export_format"]
    )
    gsheets_fmt = raw.get("gsheets_export_format", defaults["gsheets_export_format"])
    result["gsheets_export_format"] = (
        gsheets_fmt
        if gsheets_fmt in GSHEETS_EXPORT_FORMATS
        else defaults["gsheets_export_format"]
    )
    gslides_fmt = raw.get("gslides_export_format", defaults["gslides_export_format"])
    result["gslides_export_format"] = (
        gslides_fmt
        if gslides_fmt in GSLIDES_EXPORT_FORMATS
        else defaults["gslides_export_format"]
    )

    sc_fb = raw.get("gdocs_screenshot_fallback", defaults["gdocs_screenshot_fallback"])
    result["gdocs_screenshot_fallback"] = (
        sc_fb if isinstance(sc_fb, bool) else defaults["gdocs_screenshot_fallback"]
    )

    sc_dpi = raw.get("gdocs_screenshot_dpi", defaults["gdocs_screenshot_dpi"])
    if isinstance(sc_dpi, bool):
        sc_dpi = defaults["gdocs_screenshot_dpi"]
    try:
        sc_dpi = int(sc_dpi)
    except (TypeError, ValueError):
        sc_dpi = defaults["gdocs_screenshot_dpi"]
    result["gdocs_screenshot_dpi"] = max(
        MIN_SCREENSHOT_DPI, min(MAX_SCREENSHOT_DPI, sc_dpi)
    )

    sc_comp = raw.get(
        "gdocs_screenshot_compression_quality",
        defaults["gdocs_screenshot_compression_quality"],
    )
    if isinstance(sc_comp, bool):
        sc_comp = defaults["gdocs_screenshot_compression_quality"]
    try:
        sc_comp = int(sc_comp)
    except (TypeError, ValueError):
        sc_comp = defaults["gdocs_screenshot_compression_quality"]
    result["gdocs_screenshot_compression_quality"] = max(
        MIN_SCREENSHOT_COMPRESSION_QUALITY,
        min(MAX_SCREENSHOT_COMPRESSION_QUALITY, sc_comp),
    )

    split_page = raw.get("split_downloads_page", defaults["split_downloads_page"])
    result["split_downloads_page"] = (
        split_page if isinstance(split_page, bool) else defaults["split_downloads_page"]
    )

    hw_accel = raw.get("hardware_acceleration", defaults["hardware_acceleration"])
    result["hardware_acceleration"] = (
        hw_accel if isinstance(hw_accel, bool) else defaults["hardware_acceleration"]
    )

    theme_id = raw.get("theme_id", defaults["theme_id"])
    result["theme_id"] = (
        theme_id.strip()
        if isinstance(theme_id, str) and theme_id.strip()
        else defaults["theme_id"]
    )

    mode = raw.get("theme_mode", defaults["theme_mode"])
    result["theme_mode"] = mode if mode in THEME_MODES else defaults["theme_mode"]

    density = raw.get("density", defaults["density"])
    result["density"] = density if density in DENSITIES else defaults["density"]

    geometry = raw.get("window_geometry", defaults["window_geometry"])
    if isinstance(geometry, dict):
        cleaned: dict[str, int] = {}
        for key in ("x", "y", "width", "height"):
            value = geometry.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                break
            cleaned[key] = int(value)
        if len(cleaned) == 4 and cleaned["width"] > 0 and cleaned["height"] > 0:
            result["window_geometry"] = cleaned
    elif isinstance(geometry, str):
        result["window_geometry"] = geometry

    maximized = raw.get("window_maximized", defaults["window_maximized"])
    if isinstance(maximized, bool):
        result["window_maximized"] = maximized
    elif isinstance(geometry, dict) and isinstance(geometry.get("maximized"), bool):
        result["window_maximized"] = geometry["maximized"]
    else:
        result["window_maximized"] = defaults["window_maximized"]

    confirm_exit = raw.get(
        "confirm_exit_running_downloads",
        defaults["confirm_exit_running_downloads"],
    )
    result["confirm_exit_running_downloads"] = (
        confirm_exit
        if isinstance(confirm_exit, bool)
        else defaults["confirm_exit_running_downloads"]
    )

    exit_action = raw.get(
        "exit_running_download_action",
        defaults["exit_running_download_action"],
    )
    result["exit_running_download_action"] = (
        exit_action
        if exit_action in ("pause", "cancel")
        else defaults["exit_running_download_action"]
    )

    return result


class SettingsStore:
    """Thread-safe JSON-backed key/value settings with validation."""

    def __init__(
        self, path: str | os.PathLike[str], initial: dict[str, Any] | None = None
    ):
        self._path = Path(path)
        self._lock = threading.RLock()
        self._values = self._load()
        if initial:
            for key, value in initial.items():
                if key in self._values:
                    self._values[key] = value
            self._values = validate_settings(self._values)

    def _load(self) -> dict[str, Any]:
        try:
            raw = read_json(self._path)
            return validate_settings(raw)
        except FileNotFoundError:
            return default_settings()
        except (OSError, ValueError, TypeError) as exc:
            log.warning(
                "Could not read settings from %s (%s); using defaults", self._path, exc
            )
            return default_settings()

    @property
    def path(self) -> Path:
        return self._path

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._values)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._values.get(key, default)

    def set(self, key: str, value: Any) -> Any:
        """Validate and persist a single setting; returns the stored value."""
        with self._lock:
            candidate = dict(self._values)
            candidate[key] = value
            validated = validate_settings(candidate)
            self._values = validated
            self._save_locked()
            return validated.get(key, value)

    def update(self, values: dict[str, Any]) -> None:
        with self._lock:
            candidate = dict(self._values)
            candidate.update(values)
            self._values = validate_settings(candidate)
            self._save_locked()

    def reset(self, key: str) -> Any:
        defaults = default_settings()
        return self.set(key, defaults[key])

    def _save_locked(self) -> None:
        atomic_write_json(self._path, self._values)
