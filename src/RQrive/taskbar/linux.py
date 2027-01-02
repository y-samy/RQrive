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
ANIMATION_INTERVAL_MS = 100

JOBVIEW_SERVICE = "org.kde.JobViewServer"
JOBVIEW_PATH = "/JobViewServer"
JOBVIEW_SERVER_INTERFACE = "org.kde.JobViewServer"
JOBVIEW_INTERFACE = "org.kde.JobViewV2"
JOBVIEW_CAP_KILLABLE = 0x01
JOBVIEW_CAP_SUSPENDABLE = 0x02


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
        properties["urgent"] = True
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
    if status != TaskbarStatus.PAUSED:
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
        # Sawtooth sweep 0 -> 100% (~1 sweep/sec at 100ms intervals).
        return (self._phase % 11) / 10.0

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
        self._phase = (self._phase + 1) % 11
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


class LinuxKioJobViewBackend:
    """KDE Plasma taskbar/job progress backend using ``org.kde.JobViewV2``.

    Supports true paused (``setSuspended``) and indeterminate states via KIO's
    Job Tracking D-Bus API. Falls back cleanly to ``LinuxUnityBackend`` when
    ``org.kde.JobViewServer`` is not available on the session bus.
    """

    def __init__(
        self,
        app_id: str | None = None,
        *,
        app_name: str = "RQrive",
        on_pause: Callable[[], Any] | None = None,
        on_resume: Callable[[], Any] | None = None,
        on_cancel: Callable[[], Any] | None = None,
    ):
        self._app_name = app_name
        self._icon_name = resolve_desktop_id(app_id).removesuffix(".desktop")
        self._on_pause = on_pause
        self._on_resume = on_resume
        self._on_cancel = on_cancel
        self._view_path: str = ""
        self._signal_bridge: Any | None = None
        self._jeepney_conn: Any | None = None
        self._cancel_requested_by_widget = False
        self._closed = False
        self._last_state: TaskbarState | None = None
        self._last_info: str | None = None
        self._last_suspended: bool | None = None
        self._last_percent: int | None = None

    def is_available(self) -> bool:
        if sys.platform != "linux":
            return False
        try:
            from PySide6.QtDBus import QDBusConnection
        except Exception:
            return False
        try:
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return False
            iface = bus.interface()
            if iface is None:
                return False
            return bool(iface.isServiceRegistered(JOBVIEW_SERVICE).value())
        except Exception:
            log.debug("Could not probe %s", JOBVIEW_SERVICE, exc_info=True)
            return False

    def _call(
        self,
        path: str,
        interface: str,
        method: str,
        args: list[Any] | None = None,
        *,
        wait_for_reply: bool = False,
    ) -> Any:
        try:
            from PySide6.QtDBus import QDBusConnection, QDBusMessage
        except Exception:
            return None
        try:
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return None
            message = QDBusMessage.createMethodCall(
                JOBVIEW_SERVICE, path, interface, method
            )
            if args:
                message.setArguments(args)
            if wait_for_reply:
                reply = bus.call(message)
                if reply.type() == QDBusMessage.MessageType.ErrorMessage:
                    log.debug("KIO %s.%s error: %s", interface, method, reply.errorMessage())
                    return None
                return reply
            bus.send(message)
            return True
        except Exception:
            log.debug("KIO D-Bus call %s.%s failed", interface, method, exc_info=True)
            return None

    def _connect_view_signals(self, path: str) -> None:
        if not any((self._on_pause, self._on_resume, self._on_cancel)):
            return
        try:
            from PySide6.QtCore import SLOT, QObject, Slot
            from PySide6.QtDBus import QDBusConnection
        except Exception:
            return
        try:
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return
            backend = self

            class _JobViewSignalBridge(QObject):
                @Slot()
                def on_suspend(self) -> None:
                    log.debug("KIO JobViewV2 suspendRequested received")
                    if backend._on_pause is not None:
                        backend._on_pause()

                @Slot()
                def on_resume(self) -> None:
                    log.debug("KIO JobViewV2 resumeRequested received")
                    if backend._on_resume is not None:
                        backend._on_resume()

                @Slot()
                def on_cancel(self) -> None:
                    log.debug("KIO JobViewV2 cancelRequested received")
                    backend._cancel_requested_by_widget = True
                    if backend._on_cancel is not None:
                        backend._on_cancel()

            bridge = _JobViewSignalBridge()
            # PySide6's QDBusConnection.connect requires (receiver, SLOT("name()")).
            # Note: pass empty service string so signals match regardless of bus name owner.
            if self._on_pause is not None:
                ok = bus.connect(
                    "", path, JOBVIEW_INTERFACE, "suspendRequested", bridge, SLOT("on_suspend()")
                )
                log.debug("Connected KIO suspendRequested on %s: %s", path, ok)
            if self._on_resume is not None:
                ok = bus.connect(
                    "", path, JOBVIEW_INTERFACE, "resumeRequested", bridge, SLOT("on_resume()")
                )
                log.debug("Connected KIO resumeRequested on %s: %s", path, ok)
            if self._on_cancel is not None:
                ok = bus.connect(
                    "", path, JOBVIEW_INTERFACE, "cancelRequested", bridge, SLOT("on_cancel()")
                )
                log.debug("Connected KIO cancelRequested on %s: %s", path, ok)
            self._signal_bridge = bridge
        except Exception:
            log.warning("Could not connect KIO JobViewV2 signals", exc_info=True)

    def _disconnect_view_signals(self, path: str) -> None:
        bridge = self._signal_bridge
        self._signal_bridge = None
        if bridge is None or not path:
            return
        try:
            from PySide6.QtCore import SLOT
            from PySide6.QtDBus import QDBusConnection

            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return
            if self._on_pause is not None:
                bus.disconnect(
                    "", path, JOBVIEW_INTERFACE, "suspendRequested", bridge, SLOT("on_suspend()")
                )
            if self._on_resume is not None:
                bus.disconnect(
                    "", path, JOBVIEW_INTERFACE, "resumeRequested", bridge, SLOT("on_resume()")
                )
            if self._on_cancel is not None:
                bus.disconnect(
                    "", path, JOBVIEW_INTERFACE, "cancelRequested", bridge, SLOT("on_cancel()")
                )
        except Exception:
            pass

    def _ensure_view(self) -> bool:
        if self._view_path:
            return True
        capabilities = 0
        if self._on_cancel is not None:
            capabilities |= JOBVIEW_CAP_KILLABLE
        if self._on_pause is not None or self._on_resume is not None:
            capabilities |= JOBVIEW_CAP_SUSPENDABLE
        reply = self._call(
            JOBVIEW_PATH,
            JOBVIEW_SERVER_INTERFACE,
            "requestView",
            [self._app_name, self._icon_name, capabilities],
            wait_for_reply=True,
        )
        if reply is None:
            return False
        args = reply.arguments()
        if not args:
            return False
        raw = args[0]
        path = raw.path() if hasattr(raw, "path") else str(raw)
        if not path or not path.startswith("/"):
            return False
        self._view_path = path
        self._last_info = None
        self._last_suspended = None
        self._last_percent = None
        self._connect_view_signals(path)
        return True

    def _terminate_view(self, error_message: str = "") -> None:
        path = self._view_path
        if not path:
            return
        self._disconnect_view_signals(path)
        if not error_message:
            final_info = "Canceled" if self._cancel_requested_by_widget else "Completed"
            self._call(path, JOBVIEW_INTERFACE, "setInfoMessage", [final_info])
        self._cancel_requested_by_widget = False
        self._call(
            path,
            JOBVIEW_INTERFACE,
            "terminate",
            [error_message],
        )
        self._view_path = ""
        self._last_info = None
        self._last_suspended = None
        self._last_percent = None

    def _set_info(self, text: str) -> None:
        if text != self._last_info:
            self._call(self._view_path, JOBVIEW_INTERFACE, "setInfoMessage", [text])
            self._last_info = text

    def _set_suspended(self, suspended: bool) -> None:
        if suspended != self._last_suspended:
            self._call(self._view_path, JOBVIEW_INTERFACE, "setSuspended", [suspended])
            self._last_suspended = suspended

    def _send_uint32_jeepney(self, method: str, value: int) -> bool:
        """Send a single uint32 ('u') D-Bus method call via jeepney.

        PySide6's QDBusArgument has no .add() helper for explicit uint32 typing,
        whereas jeepney (already installed via keyring) supports exact signatures.
        """
        try:
            from jeepney import DBusAddress, new_method_call
            from jeepney.io.blocking import open_dbus_connection
        except Exception:
            return False
        try:
            if self._jeepney_conn is None:
                self._jeepney_conn = open_dbus_connection(bus="SESSION")
            addr = DBusAddress(
                self._view_path,
                bus_name=JOBVIEW_SERVICE,
                interface=JOBVIEW_INTERFACE,
            )
            msg = new_method_call(addr, method, "u", (value,))
            self._jeepney_conn.send(msg)
            return True
        except Exception:
            log.debug("jeepney KIO %s(%d) failed", method, value, exc_info=True)
            if self._jeepney_conn is not None:
                try:
                    self._jeepney_conn.close()
                except Exception:
                    pass
                self._jeepney_conn = None
            return False

    def _set_percent(self, percent: int) -> None:
        clamped = max(0, min(100, int(percent)))
        if clamped != self._last_percent:
            if self._send_uint32_jeepney("setPercent", clamped):
                self._last_percent = clamped
                return
            reply = self._call(
                self._view_path,
                JOBVIEW_INTERFACE,
                "setPercent",
                [clamped],
                wait_for_reply=True,
            )
            if reply is None:
                log.warning("KIO setPercent(%d) failed on %s", clamped, self._view_path)
                return
            self._last_percent = clamped

    def apply(self, state: TaskbarState) -> None:
        if self._closed or state == self._last_state:
            return
        self._last_state = state
        status = state.status

        if status == TaskbarStatus.IDLE:
            self._terminate_view("")
            return

        if status == TaskbarStatus.ERROR:
            if not self._ensure_view():
                return
            self._call(self._view_path, JOBVIEW_INTERFACE, "setError", [1])
            self._terminate_view(state.description or "Download failed")
            return

        if not self._ensure_view():
            return

        if status == TaskbarStatus.PAUSED:
            percent = int(round((clamp_progress(state.progress) or 0.0) * 100))
            self._set_percent(percent)
            self._set_info(state.description or "Paused")
            self._set_suspended(True)
        elif status == TaskbarStatus.INDETERMINATE:
            self._set_suspended(False)
            self._set_info(state.description or "Preparing...")
        elif status == TaskbarStatus.NORMAL:
            percent = int(round((clamp_progress(state.progress) or 0.0) * 100))
            self._set_suspended(False)
            self._set_info(state.description or f"Downloading ({percent}%)")
            self._set_percent(percent)

    def request_attention(self) -> None:
        if self._closed:
            return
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

    def close(self) -> None:
        if self._closed:
            return
        self._terminate_view("")
        if self._jeepney_conn is not None:
            try:
                self._jeepney_conn.close()
            except Exception:
                pass
            self._jeepney_conn = None
        self._closed = True
