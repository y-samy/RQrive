"""Swappable design-token layer exposed to QML as the ``Theme`` context object.

A theme pack is a JSON document under ``RQrive/ui/themes`` containing:

* ``colors.light`` / ``colors.dark`` - semantic color tokens
* ``radii``, ``space``, ``typography``, ``borders``
* ``densities`` -> per-density metrics (control height, row height, padding)

Views only reference semantic tokens (``Theme.colors.primary``,
``Theme.radii.md`` ...), so adding a theme pack or switching mode/density
never requires touching QML views.  The default pack is a shadcn/ui-inspired
zinc palette with crisp 1px borders and high-contrast neutrals.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import Qt

from ..storage.settings import (
    DENSITIES,
    THEME_MODES,
    SettingsStore,
    detect_default_theme_id,
)

log = logging.getLogger(__name__)

REQUIRED_SECTIONS = ("colors", "radii", "space", "typography", "borders", "densities")
REQUIRED_COLORS = (
    "background",
    "foreground",
    "card",
    "cardForeground",
    "popover",
    "popoverForeground",
    "primary",
    "primaryForeground",
    "secondary",
    "secondaryForeground",
    "muted",
    "mutedForeground",
    "accent",
    "accentForeground",
    "destructive",
    "destructiveForeground",
    "success",
    "successForeground",
    "warning",
    "warningForeground",
    "info",
    "infoForeground",
    "border",
    "input",
    "ring",
    "sidebar",
    "sidebarForeground",
    "sidebarAccent",
    "sidebarAccentForeground",
    "overlay",
)


def _load_theme_pack(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        log.warning("Skipping theme pack %s: %s", path.name, exc)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
        log.warning("Skipping malformed theme pack %s", path.name)
        return None
    for section in REQUIRED_SECTIONS:
        if not isinstance(data.get(section), dict):
            log.warning("Theme pack %s is missing section %r", path.name, section)
            return None
    colors = data["colors"]
    for mode in ("light", "dark"):
        palette = colors.get(mode)
        if not isinstance(palette, dict):
            log.warning("Theme pack %s is missing colors.%s", path.name, mode)
            return None
        missing = [key for key in REQUIRED_COLORS if key not in palette]
        if missing:
            log.warning("Theme pack %s/%s is missing colors: %s", path.name, mode, ", ".join(missing))
            return None
    for density in DENSITIES:
        if not isinstance(data["densities"].get(density), dict):
            log.warning("Theme pack %s is missing density %r", path.name, density)
            return None
    return data


class ThemeManager(QObject):
    """Central design-token provider. Exposed to QML as ``Theme``."""

    themeIdChanged = Signal()
    themeNameChanged = Signal()
    modeChanged = Signal()
    resolvedModeChanged = Signal()
    densityChanged = Signal()
    themesChanged = Signal()
    colorsChanged = Signal()
    radiiChanged = Signal()
    spaceChanged = Signal()
    typographyChanged = Signal()
    bordersChanged = Signal()
    metricsChanged = Signal()
    fontChanged = Signal()
    tokensChanged = Signal()
    systemPreferencesChanged = Signal()

    def __init__(
        self,
        settings: SettingsStore,
        themes_dir: Path,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._settings = settings
        self._themes: dict[str, dict[str, Any]] = {}
        self._load_packs(themes_dir)

        default_theme = detect_default_theme_id()
        stored_theme = str(settings.get("theme_id", default_theme))
        self._theme_id = (
            stored_theme
            if stored_theme in self._themes
            else (default_theme if default_theme in self._themes else next(iter(self._themes), "shadcn"))
        )
        stored_mode = str(settings.get("theme_mode", "system"))
        self._mode = stored_mode if stored_mode in THEME_MODES else "system"
        stored_density = str(settings.get("density", "comfortable"))
        self._density = stored_density if stored_density in DENSITIES else "comfortable"
        self._system_dark = self._detect_system_dark()
        self._system_animations = self._detect_system_animations()
        self._resolved_mode = self._compute_resolved_mode()

        hints = QGuiApplication.styleHints() if QGuiApplication.instance() else None
        if hints is not None and hasattr(hints, "colorSchemeChanged"):
            try:
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
            except Exception:  # pragma: no cover - platform dependent
                pass
        app = QGuiApplication.instance()
        if app is not None and hasattr(app, "paletteChanged"):
            try:
                app.paletteChanged.connect(self._on_system_color_scheme_changed)
            except Exception:  # pragma: no cover - platform dependent
                pass

    # --------------------------------------------------------------- loading
    def _load_packs(self, themes_dir: Path) -> None:
        packs: list[dict[str, Any]] = []
        try:
            paths = sorted(themes_dir.glob("*.json"))
        except OSError:
            paths = []
        for path in paths:
            pack = _load_theme_pack(path)
            if pack is not None and pack["id"] not in self._themes:
                packs.append(pack)
        # Keep shadcn first regardless of filename ordering.
        packs.sort(key=lambda pack: (0 if pack["id"] == "shadcn" else 1, pack.get("name", pack["id"])))
        for pack in packs:
            self._themes[pack["id"]] = pack
        if not self._themes:
            log.error("No valid theme packs found in %s; using built-in fallback", themes_dir)
            self._themes["shadcn"] = _builtin_fallback_pack()

    @staticmethod
    def _detect_system_dark() -> bool:
        app = QGuiApplication.instance()
        if app is None:
            return False
        try:
            hints = QGuiApplication.styleHints()
            return hints.colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            return False

    @staticmethod
    def _detect_system_animations() -> bool:
        if sys.platform == "win32":
            try:
                import ctypes

                SPI_GETCLIENTAREAANIMATION = 0x1042
                enabled = ctypes.c_bool(True)
                ok = ctypes.windll.user32.SystemParametersInfoW(
                    SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
                )
                if ok:
                    return bool(enabled.value)
            except Exception:
                return True
        if os.environ.get("GTK_ENABLE_ANIMATIONS") == "0":
            return False
        return True

    def _on_system_color_scheme_changed(self, *_args: Any) -> None:
        dark = self._detect_system_dark()
        if dark == self._system_dark:
            return
        self._system_dark = dark
        if self._mode == "system":
            self._apply_resolved_mode("dark" if dark else "light")

    # ---------------------------------------------------------------- helpers
    def _pack(self) -> dict[str, Any]:
        return self._themes.get(self._theme_id) or next(iter(self._themes.values()))

    def _compute_resolved_mode(self) -> str:
        if self._mode == "system":
            return "dark" if self._system_dark else "light"
        return self._mode

    def _apply_resolved_mode(self, resolved: str) -> None:
        if resolved == self._resolved_mode:
            return
        self._resolved_mode = resolved
        self.resolvedModeChanged.emit()
        self.colorsChanged.emit()
        self.tokensChanged.emit()

    def _emit_all_token_signals(self) -> None:
        self.colorsChanged.emit()
        self.radiiChanged.emit()
        self.spaceChanged.emit()
        self.typographyChanged.emit()
        self.bordersChanged.emit()
        self.metricsChanged.emit()
        self.fontChanged.emit()
        self.tokensChanged.emit()

    # -------------------------------------------------------------- properties
    @Property(str, notify=themeIdChanged)
    def themeId(self) -> str:
        return self._theme_id

    @Property(str, constant=True)
    def defaultThemeId(self) -> str:
        return detect_default_theme_id()

    @Property(str, notify=themeNameChanged)
    def themeName(self) -> str:
        return str(self._pack().get("name", self._theme_id))

    @Property(str, notify=modeChanged)
    def mode(self) -> str:
        return self._mode

    @Property(str, notify=resolvedModeChanged)
    def resolvedMode(self) -> str:
        return self._resolved_mode

    @Property(str, notify=densityChanged)
    def density(self) -> str:
        return self._density

    @Property("QVariantList", notify=themesChanged)
    def themes(self) -> list[dict[str, str]]:
        return [
            {"id": str(pack["id"]), "name": str(pack.get("name", pack["id"]))}
            for pack in self._themes.values()
        ]

    @Property("QVariantMap", notify=colorsChanged)
    def colors(self) -> dict[str, str]:
        return dict(self._pack()["colors"].get(self._resolved_mode, {}))

    @Property("QVariantMap", notify=radiiChanged)
    def radii(self) -> dict[str, Any]:
        return dict(self._pack()["radii"])

    @Property("QVariantMap", notify=spaceChanged)
    def space(self) -> dict[str, Any]:
        return dict(self._pack()["space"])

    @Property("QVariantMap", notify=typographyChanged)
    def typography(self) -> dict[str, Any]:
        return dict(self._pack()["typography"])

    @Property("QVariantMap", notify=bordersChanged)
    def borders(self) -> dict[str, Any]:
        return dict(self._pack()["borders"])

    @Property("QVariantMap", notify=metricsChanged)
    def metrics(self) -> dict[str, Any]:
        pack = self._pack()
        return dict(pack["densities"].get(self._density, pack["densities"]["comfortable"]))

    @Property(str, notify=fontChanged)
    def fontFamily(self) -> str:
        return str(self._pack()["typography"].get("fontFamily", "Segoe UI"))

    @Property(str, notify=fontChanged)
    def monoFontFamily(self) -> str:
        return str(self._pack()["typography"].get("monoFontFamily", "Consolas"))

    @Property(bool, notify=systemPreferencesChanged)
    def animationsEnabled(self) -> bool:
        return self._system_animations

    @Slot(int, result=int)
    def animDuration(self, ms: int) -> int:
        return int(ms) if self._system_animations else 0

    @Slot()
    def refreshSystemPreferences(self) -> None:
        anims = self._detect_system_animations()
        if anims == self._system_animations:
            return
        self._system_animations = anims
        self.systemPreferencesChanged.emit()

    @Property("QVariantMap", notify=tokensChanged)
    def tokens(self) -> dict[str, Any]:
        pack = self._pack()
        return {
            "id": self._theme_id,
            "name": str(pack.get("name", self._theme_id)),
            "mode": self._mode,
            "resolvedMode": self._resolved_mode,
            "density": self._density,
            "colors": dict(pack["colors"].get(self._resolved_mode, {})),
            "radii": dict(pack["radii"]),
            "space": dict(pack["space"]),
            "typography": dict(pack["typography"]),
            "borders": dict(pack["borders"]),
            "metrics": dict(pack["densities"].get(self._density, pack["densities"]["comfortable"])),
        }

    # ------------------------------------------------------------------ slots
    @Slot(str)
    def setTheme(self, theme_id: str) -> None:
        if theme_id == self._theme_id or theme_id not in self._themes:
            return
        self._theme_id = theme_id
        self._settings.set("theme_id", theme_id)
        self.themeIdChanged.emit()
        self.themeNameChanged.emit()
        self._emit_all_token_signals()

    @Slot()
    def reloadSettings(self) -> None:
        """Refresh theme settings after a settings file import."""
        theme_id = str(self._settings.get("theme_id", self.defaultThemeId))
        if theme_id not in self._themes:
            theme_id = self.defaultThemeId
        mode = str(self._settings.get("theme_mode", "system"))
        density = str(self._settings.get("density", "comfortable"))
        self.setTheme(theme_id)
        self.setMode(mode)
        self.setDensity(density)
        dark = self._detect_system_dark()
        if dark != self._system_dark:
            self._system_dark = dark
            if self._mode == "system":
                self._apply_resolved_mode("dark" if dark else "light")

    @Slot(str)
    def setMode(self, mode: str) -> None:
        if mode not in THEME_MODES:
            return
        if mode == self._mode:
            return
        self._mode = mode
        self._settings.set("theme_mode", mode)
        self.modeChanged.emit()
        self._apply_resolved_mode(self._compute_resolved_mode())

    @Slot(str)
    def setDensity(self, density: str) -> None:
        if density not in DENSITIES or density == self._density:
            return
        self._density = density
        self._settings.set("density", density)
        self.densityChanged.emit()
        self.metricsChanged.emit()
        self.tokensChanged.emit()

    @Slot()
    def toggleMode(self) -> None:
        self.setMode("dark" if self._resolved_mode == "light" else "light")


def _builtin_fallback_pack() -> dict[str, Any]:
    """Minimal shadcn/zinc pack used only if no JSON theme file is readable."""
    light = {
        "background": "#ffffff",
        "foreground": "#09090b",
        "card": "#ffffff",
        "cardForeground": "#09090b",
        "popover": "#ffffff",
        "popoverForeground": "#09090b",
        "primary": "#18181b",
        "primaryForeground": "#fafafa",
        "secondary": "#f4f4f5",
        "secondaryForeground": "#18181b",
        "muted": "#f4f4f5",
        "mutedForeground": "#71717a",
        "accent": "#f4f4f5",
        "accentForeground": "#18181b",
        "destructive": "#ef4444",
        "destructiveForeground": "#fafafa",
        "success": "#16a34a",
        "successForeground": "#fafafa",
        "warning": "#d97706",
        "warningForeground": "#fafafa",
        "info": "#2563eb",
        "infoForeground": "#fafafa",
        "border": "#e4e4e7",
        "input": "#e4e4e7",
        "ring": "#a1a1aa",
        "sidebar": "#fafafa",
        "sidebarForeground": "#09090b",
        "sidebarAccent": "#f4f4f5",
        "sidebarAccentForeground": "#18181b",
        "overlay": "#80000000",
    }
    dark = dict(light)
    dark.update(
        {
            "background": "#09090b",
            "foreground": "#fafafa",
            "card": "#09090b",
            "cardForeground": "#fafafa",
            "popover": "#09090b",
            "popoverForeground": "#fafafa",
            "primary": "#fafafa",
            "primaryForeground": "#18181b",
            "secondary": "#27272a",
            "secondaryForeground": "#fafafa",
            "muted": "#27272a",
            "mutedForeground": "#a1a1aa",
            "accent": "#27272a",
            "accentForeground": "#fafafa",
            "destructive": "#dc2626",
            "destructiveForeground": "#fafafa",
            "success": "#22c55e",
            "successForeground": "#052e16",
            "warning": "#f59e0b",
            "warningForeground": "#451a03",
            "info": "#3b82f6",
            "infoForeground": "#eff6ff",
            "border": "#27272a",
            "input": "#27272a",
            "ring": "#52525b",
            "sidebar": "#111113",
            "sidebarForeground": "#fafafa",
            "sidebarAccent": "#27272a",
            "sidebarAccentForeground": "#fafafa",
            "overlay": "#b3000000",
        }
    )
    return {
        "id": "shadcn",
        "name": "shadcn/ui",
        "colors": {"light": light, "dark": dark},
        "radii": {"none": 0, "sm": 4, "md": 6, "lg": 8, "xl": 12, "full": 9999},
        "space": {"0": 0, "1": 4, "2": 8, "3": 12, "4": 16, "5": 20, "6": 24, "8": 32, "10": 40, "12": 48},
        "typography": {
            "fontFamily": "Segoe UI",
            "monoFontFamily": "Consolas",
            "display": 28,
            "h1": 22,
            "h2": 18,
            "h3": 16,
            "body": 14,
            "sm": 13,
            "xs": 12,
            "mono": 12,
            "weightNormal": 400,
            "weightMedium": 500,
            "weightSemibold": 600,
            "weightBold": 700,
        },
        "borders": {"width": 1, "focus": 2, "block": 2},
        "densities": {
            "comfortable": {"controlHeight": 36, "rowHeight": 72, "padding": 16, "gap": 12},
            "compact": {"controlHeight": 30, "rowHeight": 56, "padding": 10, "gap": 8},
        },
    }
