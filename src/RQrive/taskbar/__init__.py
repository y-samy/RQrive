"""Taskbar progress, badge, and attention support.

The package root avoids importing Qt or platform-specific modules so the CLI
can import it safely in a Qt-free installation.
"""

from .base import (
    CompositeTaskbarBackend,
    NoopTaskbarBackend,
    TaskbarController,
)
from .factory import TaskbarBridge, create_cli_taskbar, create_gui_taskbar
from .state import (
    TaskbarState,
    TaskbarStatus,
    clamp_progress,
    resolve_cli_state,
    resolve_gui_state,
)
from .terminal import TerminalTaskbarBackend, osc_sequence_for_state

__all__ = [
    "CompositeTaskbarBackend",
    "NoopTaskbarBackend",
    "TaskbarBridge",
    "TaskbarController",
    "TaskbarState",
    "TaskbarStatus",
    "TerminalTaskbarBackend",
    "clamp_progress",
    "create_cli_taskbar",
    "create_gui_taskbar",
    "osc_sequence_for_state",
    "resolve_cli_state",
    "resolve_gui_state",
]
