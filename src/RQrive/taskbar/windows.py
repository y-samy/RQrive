"""Windows taskbar backends based on ``ITaskbarList3`` and ``FlashWindowEx``.

The module is import-safe on non-Windows platforms: ctypes Windows APIs and
PySide6 are only touched when a backend is actually used on Windows.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import uuid
from typing import Any, Callable

from .state import TaskbarState, TaskbarStatus, clamp_progress

log = logging.getLogger(__name__)

CLSID_TASKBAR_LIST = "56FDF344-FD6D-11D0-958A-006097C9A090"
IID_ITASKBAR_LIST3 = "EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF"

TBPF_NOPROGRESS = 0x0
TBPF_INDETERMINATE = 0x1
TBPF_NORMAL = 0x2
TBPF_ERROR = 0x4
TBPF_PAUSED = 0x8

FLASHW_ALL = 0x3
FLASHW_TIMERNOFG = 0xC

_CLSCTX_INPROC_SERVER = 0x1
_COINIT_APARTMENTTHREADED = 0x2
_COINIT_DISABLE_OLE1DDE = 0x4
_RPC_E_CHANGED_MODE = 0x80010106
_DIB_RGB_COLORS = 0
_DLLS: dict[str, Any] | None = None


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> _GUID:
    value = uuid.UUID(text)
    return _GUID(
        value.time_low,
        value.time_mid,
        value.time_hi_version,
        (ctypes.c_ubyte * 8)(*value.bytes[8:]),
    )


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", ctypes.c_uint32 * 3),
    ]


class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", ctypes.c_int),
        ("xHotspot", ctypes.c_uint32),
        ("yHotspot", ctypes.c_uint32),
        ("hbmMask", ctypes.c_void_p),
        ("hbmColor", ctypes.c_void_p),
    ]


class _FLASHWINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("hwnd", ctypes.c_void_p),
        ("dwFlags", ctypes.c_uint32),
        ("uCount", ctypes.c_uint32),
        ("dwTimeout", ctypes.c_uint32),
    ]


def _load_dlls() -> dict[str, Any]:
    global _DLLS
    if _DLLS is not None:
        return _DLLS
    if sys.platform != "win32":
        raise OSError("Windows taskbar APIs are only available on Windows")
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long

    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(_ICONINFO)]
    user32.CreateIconIndirect.restype = ctypes.c_void_p
    user32.DestroyIcon.argtypes = [ctypes.c_void_p]
    user32.DestroyIcon.restype = ctypes.c_int
    kernel32.GetConsoleWindow.argtypes = []
    kernel32.GetConsoleWindow.restype = ctypes.c_void_p
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_int
    user32.FlashWindowEx.argtypes = [ctypes.POINTER(_FLASHWINFO)]
    user32.FlashWindowEx.restype = ctypes.c_int

    gdi32.CreateDIBSection.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    gdi32.CreateDIBSection.restype = ctypes.c_void_p
    gdi32.CreateBitmap.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    gdi32.CreateBitmap.restype = ctypes.c_void_p
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.restype = ctypes.c_int

    _DLLS = {
        "ole32": ole32,
        "user32": user32,
        "gdi32": gdi32,
        "kernel32": kernel32,
    }
    return _DLLS


def progress_request_for_state(state: TaskbarState) -> tuple[int, int | None, int | None]:
    """Map a taskbar state to ``(TBPF flag, completed, total)``."""
    status = state.status
    if status == TaskbarStatus.NORMAL:
        progress = clamp_progress(state.progress)
        if progress is None:
            return TBPF_INDETERMINATE, None, None
        return TBPF_NORMAL, int(round(progress * 10000)), 10000
    if status == TaskbarStatus.INDETERMINATE:
        return TBPF_INDETERMINATE, None, None
    if status == TaskbarStatus.PAUSED:
        progress = clamp_progress(state.progress)
        value = progress if progress is not None else 0.0
        return TBPF_PAUSED, int(round(value * 10000)), 10000
    if status == TaskbarStatus.ERROR:
        return TBPF_ERROR, 10000, 10000
    return TBPF_NOPROGRESS, None, None


class _TaskbarList3:
    """Small COM wrapper around the ``ITaskbarList3`` vtable."""

    def __init__(self) -> None:
        dlls = _load_dlls()
        self._ole32 = dlls["ole32"]
        self._ptr = ctypes.c_void_p()
        self._com_initialized = False
        hr = self._ole32.CoInitializeEx(
            None, _COINIT_APARTMENTTHREADED | _COINIT_DISABLE_OLE1DDE
        )
        if hr in (0, 1):
            self._com_initialized = True
        elif (int(hr) & 0xFFFFFFFF) != _RPC_E_CHANGED_MODE:
            raise OSError(f"CoInitializeEx failed: 0x{int(hr) & 0xFFFFFFFF:08X}")

        clsid = _guid(CLSID_TASKBAR_LIST)
        iid = _guid(IID_ITASKBAR_LIST3)
        hr = self._ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            _CLSCTX_INPROC_SERVER,
            ctypes.byref(iid),
            ctypes.byref(self._ptr),
        )
        if hr < 0 or not self._ptr.value:
            self._uninitialize()
            raise OSError(f"CoCreateInstance(ITaskbarList3) failed: 0x{int(hr) & 0xFFFFFFFF:08X}")

        hr = self._call(3, ctypes.c_long)
        if hr < 0:
            self.release()
            raise OSError(f"ITaskbarList3::HrInit failed: 0x{int(hr) & 0xFFFFFFFF:08X}")

    def _vtable_function(self, index: int, restype: Any, *argtypes: Any) -> Any:
        object_ptr = ctypes.cast(self._ptr, ctypes.POINTER(ctypes.c_void_p))
        vtable_address = object_ptr[0]
        if not vtable_address:
            raise OSError("Invalid ITaskbarList3 vtable")
        vtable = ctypes.cast(
            ctypes.c_void_p(vtable_address), ctypes.POINTER(ctypes.c_void_p)
        )
        prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return prototype(vtable[index])

    def _call(self, index: int, restype: Any, *args: Any, argtypes: tuple[Any, ...] = ()) -> Any:
        function = self._vtable_function(index, restype, *argtypes)
        return function(self._ptr, *args)

    def set_progress_value(self, hwnd: int, completed: int, total: int) -> int:
        return int(
            self._call(
                9,
                ctypes.c_long,
                hwnd,
                int(completed),
                int(total),
                argtypes=(ctypes.c_void_p, ctypes.c_ulonglong, ctypes.c_ulonglong),
            )
        )

    def set_progress_state(self, hwnd: int, flags: int) -> int:
        return int(
            self._call(
                10,
                ctypes.c_long,
                hwnd,
                int(flags),
                argtypes=(ctypes.c_void_p, ctypes.c_int),
            )
        )

    def set_overlay_icon(self, hwnd: int, hicon: int | None, description: str | None) -> int:
        return int(
            self._call(
                18,
                ctypes.c_long,
                hwnd,
                hicon,
                description,
                argtypes=(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p),
            )
        )

    def release(self) -> None:
        if self._ptr and self._ptr.value:
            try:
                function = self._vtable_function(2, ctypes.c_ulong)
                function(self._ptr)
            except Exception:
                pass
            self._ptr = ctypes.c_void_p()
        self._uninitialize()

    def _uninitialize(self) -> None:
        if self._com_initialized:
            self._com_initialized = False
            try:
                self._ole32.CoUninitialize()
            except Exception:
                pass


def badge_text(count: int) -> str:
    """Format the overlay badge label, capping displayed counts at 99+."""
    try:
        value = max(0, int(count))
    except (TypeError, ValueError):
        value = 0
    if value > 99:
        return "99+"
    return str(value)


def create_badge_hicon(count: int, size: int = 32) -> int | None:
    """Render a numbered circular badge into a Windows ``HICON``."""
    if sys.platform != "win32":
        return None
    try:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
    except Exception:
        return None
    if QGuiApplication.instance() is None:
        return None

    image = QImage(size, size, QImage.Format.Format_ARGB32)
    if image.isNull():
        return None
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(22, 163, 74))
        painter.drawEllipse(QRectF(0.5, 0.5, size - 1.0, size - 1.0))
        text = badge_text(max(1, count))
        font = QFont()
        font.setBold(True)
        if len(text) == 1:
            font.setPixelSize(19)
        elif len(text) == 2:
            font.setPixelSize(15)
        else:
            font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, text)
    finally:
        painter.end()

    raw = bytes(image.constBits())
    expected = image.bytesPerLine() * size
    if len(raw) < expected:
        return None

    dlls = _load_dlls()
    user32 = dlls["user32"]
    gdi32 = dlls["gdi32"]
    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0

    hdc = user32.GetDC(None)
    if not hdc:
        return None
    hbmp_color = None
    hbmp_mask = None
    try:
        bits = ctypes.c_void_p()
        hbmp_color = gdi32.CreateDIBSection(
            hdc, ctypes.byref(bmi), _DIB_RGB_COLORS, ctypes.byref(bits), None, 0
        )
        if not hbmp_color or not bits.value:
            return None
        ctypes.memmove(bits.value, raw, expected)
        hbmp_mask = gdi32.CreateBitmap(size, size, 1, 1, None)
        if not hbmp_mask:
            return None
        info = _ICONINFO()
        info.fIcon = 1
        info.xHotspot = 0
        info.yHotspot = 0
        info.hbmMask = hbmp_mask
        info.hbmColor = hbmp_color
        hicon = user32.CreateIconIndirect(ctypes.byref(info))
        return int(hicon) if hicon else None
    finally:
        if hbmp_color:
            gdi32.DeleteObject(hbmp_color)
        if hbmp_mask:
            gdi32.DeleteObject(hbmp_mask)
        user32.ReleaseDC(None, hdc)


def _destroy_icon(hicon: int | None) -> None:
    if not hicon or sys.platform != "win32":
        return
    try:
        _load_dlls()["user32"].DestroyIcon(hicon)
    except Exception:
        pass


def _flash_window(hwnd: int) -> None:
    if not hwnd or sys.platform != "win32":
        return
    try:
        info = _FLASHWINFO()
        info.cbSize = ctypes.sizeof(_FLASHWINFO)
        info.hwnd = hwnd
        info.dwFlags = FLASHW_ALL | FLASHW_TIMERNOFG
        info.uCount = 5
        info.dwTimeout = 0
        _load_dlls()["user32"].FlashWindowEx(ctypes.byref(info))
    except Exception:
        pass


def _console_window_handle() -> int:
    if sys.platform != "win32":
        return 0
    try:
        dlls = _load_dlls()
        kernel32 = dlls["kernel32"]
        user32 = dlls["user32"]
        hwnd = kernel32.GetConsoleWindow()
        if not hwnd:
            return 0
        handle = int(hwnd)
        if not user32.IsWindowVisible(handle):
            return 0
        return handle
    except Exception:
        return 0


def _find_qt_window() -> Any | None:
    if sys.platform != "win32":
        return None
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is None:
            return None
        if str(app.platformName()).lower() in ("offscreen", "minimal", "minimalegl"):
            return None
        windows = list(app.topLevelWindows())
        for window in windows:
            try:
                if window.isVisible():
                    return window
            except Exception:
                continue
        return windows[0] if windows else None
    except Exception:
        return None


def _window_handle(window: Any | None) -> int:
    if window is None:
        return 0
    if isinstance(window, int):
        return window
    try:
        return int(window.winId())
    except Exception:
        return 0


def _alert_qt_window(window: Any | None, hwnd: int = 0) -> None:
    if window is not None and not isinstance(window, int):
        try:
            window.alert(0)
            return
        except Exception:
            pass
    if hwnd:
        _flash_window(hwnd)


class WindowsGuiTaskbarBackend:
    """Windows GUI taskbar progress, overlay badge, and attention."""

    def __init__(
        self,
        *,
        window_provider: Callable[[], Any | None] | None = None,
        hicon_factory: Callable[[int], int | None] | None = None,
    ):
        self._window_provider = window_provider
        self._hicon_factory = hicon_factory or create_badge_hicon
        self._taskbar: _TaskbarList3 | None = None
        self._taskbar_failed = False
        self._closed = False
        self._last_hwnd = 0
        self._overlay_icon: int | None = None
        self._overlay_count = 0
        self._overlay_hwnd = 0
        self._overlay_visible = False

    def _find_window(self) -> Any | None:
        if self._window_provider is not None:
            try:
                return self._window_provider()
            except Exception:
                return None
        return _find_qt_window()

    def _ensure_taskbar(self) -> _TaskbarList3 | None:
        if sys.platform != "win32" or self._taskbar_failed:
            return None
        if self._taskbar is None:
            try:
                self._taskbar = _TaskbarList3()
            except Exception:
                self._taskbar_failed = True
                log.debug("Windows taskbar API unavailable", exc_info=True)
                return None
        return self._taskbar

    def _clear_overlay(self, taskbar: _TaskbarList3 | None, hwnd: int) -> None:
        if taskbar is not None and hwnd:
            taskbar.set_overlay_icon(hwnd, None, None)
        _destroy_icon(self._overlay_icon)
        self._overlay_icon = None
        self._overlay_count = 0
        self._overlay_hwnd = 0
        self._overlay_visible = False

    def _apply_overlay(
        self, taskbar: _TaskbarList3, hwnd: int, state: TaskbarState
    ) -> None:
        count = max(0, int(state.count or 0))
        want_visible = bool(state.count_visible and count > 0)
        if not want_visible:
            if self._overlay_visible:
                self._clear_overlay(
                    taskbar, self._overlay_hwnd or self._last_hwnd or hwnd
                )
            return
        if (
            self._overlay_visible
            and self._overlay_hwnd
            and self._overlay_hwnd != hwnd
        ):
            self._clear_overlay(taskbar, self._overlay_hwnd)
        if (
            self._overlay_visible
            and self._overlay_count == count
            and self._overlay_hwnd == hwnd
            and self._overlay_icon is not None
        ):
            return
        try:
            hicon = self._hicon_factory(count)
        except Exception:
            log.debug("Could not render taskbar badge", exc_info=True)
            hicon = None
        if not hicon:
            return
        description = (
            f"{count} successful download"
            if count == 1
            else f"{count} successful downloads"
        )
        hr = taskbar.set_overlay_icon(hwnd, hicon, description)
        if hr < 0:
            _destroy_icon(hicon)
            return
        old_icon = self._overlay_icon
        self._overlay_icon = int(hicon)
        self._overlay_count = count
        self._overlay_hwnd = hwnd
        self._overlay_visible = True
        if old_icon and old_icon != int(hicon):
            _destroy_icon(old_icon)

    def apply(self, state: TaskbarState) -> None:
        if self._closed or sys.platform != "win32":
            return
        try:
            window = self._find_window()
            hwnd = _window_handle(window)
            if not hwnd:
                return
            taskbar = self._ensure_taskbar()
            if taskbar is None:
                return
            self._last_hwnd = hwnd
            flags, completed, total = progress_request_for_state(state)
            # SetProgressValue resets the button to TBPF_NORMAL, so it must be
            # called before applying blocked states such as PAUSED or ERROR.
            if completed is not None and total:
                taskbar.set_progress_value(hwnd, completed, total)
            taskbar.set_progress_state(hwnd, flags)
            self._apply_overlay(taskbar, hwnd, state)
        except Exception:
            log.debug("Could not update Windows taskbar", exc_info=True)

    def request_attention(self) -> None:
        if self._closed or sys.platform != "win32":
            return
        try:
            window = self._find_window()
            hwnd = _window_handle(window)
            _alert_qt_window(window, hwnd)
        except Exception:
            log.debug("Could not request Windows attention", exc_info=True)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._taskbar is not None and self._last_hwnd:
                self._taskbar.set_progress_state(self._last_hwnd, TBPF_NOPROGRESS)
            if self._taskbar is not None and self._overlay_visible:
                self._clear_overlay(
                    self._taskbar, self._overlay_hwnd or self._last_hwnd
                )
            else:
                _destroy_icon(self._overlay_icon)
                self._overlay_icon = None
        except Exception:
            log.debug("Could not clear Windows taskbar", exc_info=True)
        finally:
            if self._taskbar is not None:
                self._taskbar.release()
                self._taskbar = None


class WindowsConsoleTaskbarBackend:
    """Windows conhost taskbar progress and flash attention for the CLI."""

    def __init__(self, hwnd: int | Callable[[], int] | None = None):
        self._hwnd_source = hwnd
        self._hwnd: int | None = None
        self._taskbar: _TaskbarList3 | None = None
        self._taskbar_failed = False
        self._closed = False
        self._last_hwnd = 0

    def _resolve_hwnd(self) -> int:
        if self._hwnd is not None:
            return self._hwnd
        if callable(self._hwnd_source):
            try:
                self._hwnd = int(self._hwnd_source() or 0)
            except Exception:
                self._hwnd = 0
        elif self._hwnd_source is not None:
            self._hwnd = int(self._hwnd_source or 0)
        else:
            self._hwnd = _console_window_handle()
        return self._hwnd

    def _ensure_taskbar(self) -> _TaskbarList3 | None:
        if sys.platform != "win32" or self._taskbar_failed:
            return None
        if self._taskbar is None:
            try:
                self._taskbar = _TaskbarList3()
            except Exception:
                self._taskbar_failed = True
                log.debug("Windows console taskbar API unavailable", exc_info=True)
                return None
        return self._taskbar

    def apply(self, state: TaskbarState) -> None:
        if self._closed or sys.platform != "win32":
            return
        try:
            hwnd = self._resolve_hwnd()
            if not hwnd:
                return
            taskbar = self._ensure_taskbar()
            if taskbar is None:
                return
            self._last_hwnd = hwnd
            flags, completed, total = progress_request_for_state(state)
            # SetProgressValue resets the button to TBPF_NORMAL, so it must be
            # called before applying blocked states such as PAUSED or ERROR.
            if completed is not None and total:
                taskbar.set_progress_value(hwnd, completed, total)
            taskbar.set_progress_state(hwnd, flags)
        except Exception:
            log.debug("Could not update Windows console taskbar", exc_info=True)

    def request_attention(self) -> None:
        if self._closed or sys.platform != "win32":
            return
        hwnd = self._resolve_hwnd()
        if hwnd:
            _flash_window(hwnd)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._taskbar is not None and self._last_hwnd:
                self._taskbar.set_progress_state(self._last_hwnd, TBPF_NOPROGRESS)
        except Exception:
            log.debug("Could not clear Windows console taskbar", exc_info=True)
        finally:
            if self._taskbar is not None:
                self._taskbar.release()
                self._taskbar = None
