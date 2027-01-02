"""Platform taskbar backend selection."""

from __future__ import annotations

import sys
from typing import Any

from .base import CompositeTaskbarBackend, NoopTaskbarBackend, TaskbarController
from .state import TaskbarState
from .terminal import TerminalTaskbarBackend


def create_gui_taskbar(
    backend: Any | None = None,
    *,
    on_pause: Any | None = None,
    on_resume: Any | None = None,
    on_cancel: Any | None = None,
) -> TaskbarController:
    """Create the GUI taskbar controller for the current platform."""
    if backend is not None:
        return TaskbarController(backend)
    if sys.platform == "win32":
        from .windows import WindowsGuiTaskbarBackend

        return TaskbarController(WindowsGuiTaskbarBackend())
    if sys.platform.startswith("linux"):
        from .linux import LinuxKioJobViewBackend, LinuxUnityBackend

        unity = LinuxUnityBackend()
        kio = LinuxKioJobViewBackend(
            on_pause=on_pause,
            on_resume=on_resume,
            on_cancel=on_cancel,
        )
        if kio.is_available():
            return TaskbarController(CompositeTaskbarBackend([unity, kio]))
        return TaskbarController(unity)
    return TaskbarController(NoopTaskbarBackend())


def create_cli_taskbar(
    stream: Any | None = None,
    *,
    platform: str | None = None,
    backends: list[Any] | tuple[Any, ...] | None = None,
    is_tty: bool | None = None,
) -> TaskbarController:
    """Create the Qt-free CLI taskbar controller for the current platform."""
    if backends is not None:
        return TaskbarController(CompositeTaskbarBackend(list(backends)))
    selected = platform or sys.platform
    items: list[Any] = [TerminalTaskbarBackend(stream=stream, is_tty=is_tty)]
    if selected == "win32":
        from .windows import WindowsConsoleTaskbarBackend

        items.append(WindowsConsoleTaskbarBackend())
    return TaskbarController(CompositeTaskbarBackend(items))


class TaskbarBridge:
    """Small adapter for passing a raw backend into the GUI controller."""

    def __init__(self, backend: Any):
        self._controller = TaskbarController(backend)

    def apply(self, state: TaskbarState) -> None:
        self._controller.apply(state)

    def refresh(self) -> None:
        self._controller.refresh()

    def request_attention(self) -> None:
        self._controller.request_attention()

    def close(self) -> None:
        self._controller.close()
