"""Terminal progress and attention backend using OSC 9;4 and BEL."""

from __future__ import annotations

import sys
from typing import Any

from .state import TaskbarState, TaskbarStatus, clamp_progress

OSC_BEL = "\x07"
CLEAR_SEQUENCE = "\x1b]9;4;0\x07"


def osc_sequence_for_state(state: TaskbarState) -> str | None:
    """Build an OSC 9;4 sequence for a taskbar state."""
    if state.status == TaskbarStatus.NORMAL:
        progress = clamp_progress(state.progress)
        percent = int(round((progress if progress is not None else 0.0) * 100))
        return f"\x1b]9;4;1;{percent}\x07"
    if state.status == TaskbarStatus.ERROR:
        return "\x1b]9;4;2;100\x07"
    if state.status == TaskbarStatus.INDETERMINATE:
        return "\x1b]9;4;3\x07"
    if state.status == TaskbarStatus.PAUSED:
        progress = clamp_progress(state.progress)
        percent = int(round((progress if progress is not None else 0.0) * 100))
        return f"\x1b]9;4;4;{percent}\x07"
    return CLEAR_SEQUENCE


class TerminalTaskbarBackend:
    """Write progress sequences to a terminal stream when it is a TTY."""

    def __init__(self, stream: Any | None = None, is_tty: bool | None = None):
        self._stream = stream if stream is not None else sys.stderr
        if is_tty is None:
            try:
                self._is_tty = bool(self._stream is not None and self._stream.isatty())
            except Exception:
                self._is_tty = False
        else:
            self._is_tty = bool(is_tty)
        self._last_sequence: str | None = None
        self._closed = False

    @property
    def enabled(self) -> bool:
        return self._is_tty and self._stream is not None

    def _write(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            self._stream.write(text)
            self._stream.flush()
        except (OSError, ValueError):
            pass

    def apply(self, state: TaskbarState) -> None:
        if self._closed or not self.enabled:
            return
        sequence = osc_sequence_for_state(state)
        if sequence is None or sequence == self._last_sequence:
            return
        self._last_sequence = sequence
        self._write(sequence)

    def request_attention(self) -> None:
        if self._closed or not self.enabled:
            return
        self._write(OSC_BEL)

    def close(self) -> None:
        if self._closed:
            return
        if self.enabled and self._last_sequence is not None:
            if self._last_sequence != CLEAR_SEQUENCE:
                self._write(CLEAR_SEQUENCE)
            self._last_sequence = CLEAR_SEQUENCE
        self._closed = True
