"""Shared taskbar controller and fallback backend."""

from __future__ import annotations

import logging
from typing import Any, Protocol

from .state import TaskbarState

log = logging.getLogger(__name__)


class TaskbarBackend(Protocol):
    """Minimal interface implemented by platform taskbar backends."""

    def apply(self, state: TaskbarState) -> None: ...

    def request_attention(self) -> None: ...

    def close(self) -> None: ...


class NoopTaskbarBackend:
    """Backend used on unsupported platforms or unavailable desktops."""

    def apply(self, state: TaskbarState) -> None:
        del state

    def request_attention(self) -> None:
        pass

    def close(self) -> None:
        pass


class CompositeTaskbarBackend:
    """Fan updates out to multiple taskbar backends."""

    def __init__(self, backends: list[Any] | tuple[Any, ...]):
        self._backends = [backend for backend in backends if backend is not None]

    def apply(self, state: TaskbarState) -> None:
        for backend in self._backends:
            try:
                backend.apply(state)
            except Exception:
                log.exception("Taskbar backend failed to apply state")

    def request_attention(self) -> None:
        for backend in self._backends:
            try:
                backend.request_attention()
            except Exception:
                log.exception("Taskbar backend failed to request attention")

    def close(self) -> None:
        for backend in self._backends:
            try:
                backend.close()
            except Exception:
                log.exception("Taskbar backend failed to close")


class TaskbarController:
    """Deduplicate state updates and shield callers from backend failures."""

    def __init__(self, backend: Any | None = None):
        self._backend = backend if backend is not None else NoopTaskbarBackend()
        self._last_state: TaskbarState | None = None
        self._closed = False

    @property
    def backend(self) -> Any:
        return self._backend

    @property
    def last_state(self) -> TaskbarState | None:
        return self._last_state

    def apply(self, state: TaskbarState, *, force: bool = False) -> None:
        if self._closed:
            return
        if not force and state == self._last_state:
            return
        try:
            self._backend.apply(state)
        except Exception:
            log.exception("Taskbar backend failed to apply state")
            return
        self._last_state = state

    def refresh(self) -> None:
        """Apply the last known state again, bypassing deduplication."""
        if self._closed or self._last_state is None:
            return
        self.apply(self._last_state, force=True)

    def request_attention(self) -> None:
        if self._closed:
            return
        try:
            self._backend.request_attention()
        except Exception:
            log.exception("Taskbar backend failed to request attention")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._backend.close()
        except Exception:
            log.exception("Taskbar backend failed to close")
