"""Linux GUI taskbar backend using the Unity LauncherEntry D-Bus signal.

KDE Plasma's task manager listens for ``com.canonical.Unity.LauncherEntry.Update``
on the session bus. The signal itself is plain D-Bus, so this works in a
Flatpak sandbox as long as the application uses its Flatpak desktop id.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Callable

from ..paths import APP_ID
from .state import TaskbarState, TaskbarStatus, clamp_progress

log = logging.getLogger(__name__)

UNITY_INTERFACE = "com.canonical.Unity.LauncherEntry"
UNITY_SIGNAL = "Update"
UNITY_PATH = "/com/canonical/unity/launcherentry/1"
ANIMATION_INTERVAL_MS = 150


def normalize_desktop_id(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not text.endswith(".desktop"):
        text += ".desktop"
    return text


def resolve_desktop_id(app_id: str | None = None) -> str:
    """Resolve the installed desktop file id for Unity LauncherEntry."""
    if app_id:
        return normalize_desktop_id(app_id)
    flatpak_id = os.environ.get("FLATPAK_ID", "").strip()
    if flatpak_id:
        return normalize_desktop_id(flatpak_id)
    base = ""
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is not None:
            base = str(app.desktopFileName() or "").strip()
    except Exception:
        base = ""
    if not base:
        base = APP_ID
    return normalize_desktop_id(base)


def launcher_uri(app_id: str | None = None) -> str:
    return "application://" + resolve_desktop_id(app_id)


def _quantize_progress(value: float | None, default: float = 0.0) -> float:
    progress = clamp_progress(value)
    if progress is None:
        progress = default
    # Plasma's launcher entry stores progress at percent resolution.
    return round(progress, 2)


def unity_properties_for_state(
    state: TaskbarState, *, indeterminate_progress: float | None = None
) -> dict[str, Any]:
    """Build the Unity LauncherEntry property map for a taskbar state."""
    properties: dict[str, Any] = {}
    status = state.status
    if status == TaskbarStatus.NORMAL:
        properties["progress"] = _quantize_progress(state.progress)
        properties["progress-visible"] = True
    elif status == TaskbarStatus.PAUSED:
        properties["progress"] = _quantize_progress(state.progress)
        properties["progress-visible"] = True
    elif status == TaskbarStatus.INDETERMINATE:
        properties["progress"] = _quantize_progress(
            indeterminate_progress, default=0.05
        )
        properties["progress-visible"] = True
    else:
        properties["progress"] = 0.0
        properties["progress-visible"] = False

    count = max(0, int(state.count or 0))
    properties["count"] = count
    properties["count-visible"] = bool(state.count_visible and count > 0)
    properties["urgent"] = bool(state.alert or status == TaskbarStatus.ERROR)
    return properties


class LinuxUnityBackend:
    """Emit Unity LauncherEntry updates and animate indeterminate progress."""

    def __init__(
        self,
        app_id: str | None = None,
        *,
        emitter: Callable[[str, dict[str, Any]], Any] | None = None,
        animate: bool = True,
    ):
        self._desktop_id = resolve_desktop_id(app_id)
        self._uri = "application://" + self._desktop_id
        self._emitter = emitter
        self._animate = animate
        self._closed = False
        self._last_properties: dict[str, Any] = {}
        self._last_state: TaskbarState | None = None
        self._timer: Any | None = None
        self._phase = 0

    @property
    def desktop_id(self) -> str:
        return self._desktop_id

    @property
    def uri(self) -> str:
        return self._uri

    def _send(self, properties: dict[str, Any]) -> bool:
        if not properties:
            return False
        if self._emitter is not None:
            try:
                self._emitter(self._uri, properties)
                return True
            except Exception:
                log.debug("Unity LauncherEntry emitter failed", exc_info=True)
                return False
        if sys.platform != "linux":
            return False
        try:
            from PySide6.QtDBus import QDBusConnection, QDBusMessage
        except Exception:
            return False
        try:
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return False
            message = QDBusMessage.createSignal(
                UNITY_PATH, UNITY_INTERFACE, UNITY_SIGNAL
            )
            message.setArguments([self._uri, properties])
            return bool(bus.send(message))
        except Exception:
            log.debug("Could not emit Unity LauncherEntry update", exc_info=True)
            return False

    def _emit_properties(self, properties: dict[str, Any]) -> None:
        if properties == self._last_properties:
            return
        if self._send(properties):
            self._last_properties = dict(properties)

    def _emit_state(
        self, state: TaskbarState, *, indeterminate_progress: float | None = None
    ) -> None:
        properties = unity_properties_for_state(
            state, indeterminate_progress=indeterminate_progress
        )
        self._emit_properties(properties)

    def _animation_progress(self) -> float:
        step = self._phase if self._phase <= 10 else 20 - self._phase
        return 0.05 + 0.9 * (step / 10.0)

    def _start_timer(self) -> None:
        if not self._animate:
            return
        try:
            from PySide6.QtCore import QCoreApplication, QTimer
        except Exception:
            return
        if QCoreApplication.instance() is None:
            return
        if self._timer is None:
            self._timer = QTimer()
            self._timer.setInterval(ANIMATION_INTERVAL_MS)
            self._timer.timeout.connect(self._on_tick)
        if not self._timer.isActive():
            self._timer.start()

    def _stop_timer(self) -> None:
        if self._timer is not None:
            try:
                self._timer.stop()
            except Exception:
                pass

    def _on_tick(self) -> None:
        if (
            self._closed
            or self._last_state is None
            or self._last_state.status != TaskbarStatus.INDETERMINATE
        ):
            self._stop_timer()
            return
        self._phase = (self._phase + 1) % 21
        self._emit_state(
            self._last_state,
            indeterminate_progress=self._animation_progress(),
        )

    def apply(self, state: TaskbarState) -> None:
        if self._closed:
            return
        was_indeterminate = (
            self._last_state is not None
            and self._last_state.status == TaskbarStatus.INDETERMINATE
        )
        self._last_state = state
        if state.status == TaskbarStatus.INDETERMINATE:
            if not was_indeterminate:
                self._phase = 0
            self._emit_state(
                state, indeterminate_progress=self._animation_progress()
            )
            self._start_timer()
        else:
            self._stop_timer()
            self._emit_state(state)

    def _alert_window(self) -> None:
        if sys.platform != "linux":
            return
        try:
            from PySide6.QtGui import QGuiApplication

            app = QGuiApplication.instance()
            if app is None:
                return
            for window in app.topLevelWindows():
                try:
                    if window.isVisible() and not window.isActive():
                        window.alert(0)
                        return
                except Exception:
                    continue
        except Exception:
            log.debug("Could not request Linux window attention", exc_info=True)

    def request_attention(self) -> None:
        if self._closed:
            return
        self._alert_window()
        if self._last_properties:
            properties = dict(self._last_properties)
        else:
            properties = {
                "progress": 0.0,
                "progress-visible": False,
                "count": 0,
                "count-visible": False,
                "urgent": False,
            }
        properties["urgent"] = True
        self._emit_properties(properties)

    def close(self) -> None:
        if self._closed:
            return
        self._stop_timer()
        if self._last_properties:
            clear = {
                "progress": 0.0,
                "progress-visible": False,
                "count": 0,
                "count-visible": False,
                "urgent": False,
            }
            self._send(clear)
            self._last_properties = clear
        self._closed = True
        self._timer = None
