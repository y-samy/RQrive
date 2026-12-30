"""Minimal Qt task runner: run blocking Python callables off the UI thread.

Results and errors are delivered back on the thread that owns the
``TaskRunner`` (the Qt main thread) via queued signals, so callbacks may
safely touch QObject state, models and the QML engine.
"""

from __future__ import annotations

import itertools
import logging
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

log = logging.getLogger(__name__)


class _WorkerSignals(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()


class _Worker(QRunnable):
    def __init__(self, fn: Callable[[], Any], signals: _WorkerSignals):
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._signals = signals

    @Slot()
    def run(self) -> None:  # executed on a pool thread
        try:
            result = self._fn()
        except BaseException as exc:  # noqa: BLE001 - reported to the UI
            try:
                self._signals.failed.emit(exc)
            except RuntimeError:
                pass
        else:
            try:
                self._signals.succeeded.emit(result)
            except RuntimeError:
                pass
        finally:
            try:
                self._signals.finished.emit()
            except RuntimeError:
                pass


class TaskRunner(QObject):
    """Submit blocking functions and receive callbacks on the owner thread."""

    _workerSuccess = Signal(int, object)
    _workerFailure = Signal(int, object)

    def __init__(self, parent: QObject | None = None, max_threads: int | None = None):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max_threads or max(4, QThreadPool.globalInstance().maxThreadCount()))
        self._ids = itertools.count(1)
        self._callbacks: dict[int, tuple[Callable[[Any], None] | None, Callable[[BaseException], None] | None]] = {}
        self._signals: dict[int, _WorkerSignals] = {}
        self._workerSuccess.connect(self._on_success)
        self._workerFailure.connect(self._on_failure)

    def submit(
        self,
        fn: Callable[[], Any],
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> int:
        task_id = next(self._ids)
        signals = _WorkerSignals()
        self._signals[task_id] = signals
        self._callbacks[task_id] = (on_success, on_error)
        if on_finished is not None:
            # Chain finish handling through the success/failure slots.
            original_success, original_error = on_success, on_error

            def _wrap_success(result: Any) -> None:
                try:
                    if original_success is not None:
                        original_success(result)
                finally:
                    on_finished()

            def _wrap_error(exc: BaseException) -> None:
                try:
                    if original_error is not None:
                        original_error(exc)
                finally:
                    on_finished()

            self._callbacks[task_id] = (_wrap_success, _wrap_error)

        signals.succeeded.connect(
            lambda result, tid=task_id: self._workerSuccess.emit(tid, result)
        )
        signals.failed.connect(
            lambda exc, tid=task_id: self._workerFailure.emit(tid, exc)
        )
        self._pool.start(_Worker(fn, signals))
        return task_id

    @Slot(int, object)
    def _on_success(self, task_id: int, result: Any) -> None:
        self._signals.pop(task_id, None)
        callbacks = self._callbacks.pop(task_id, None)
        if callbacks and callbacks[0] is not None:
            try:
                callbacks[0](result)
            except Exception:
                log.exception("Task success callback failed")

    @Slot(int, object)
    def _on_failure(self, task_id: int, error: Any) -> None:
        self._signals.pop(task_id, None)
        callbacks = self._callbacks.pop(task_id, None)
        exc = error if isinstance(error, BaseException) else RuntimeError(str(error))
        if callbacks and callbacks[1] is not None:
            try:
                callbacks[1](exc)
            except Exception:
                log.exception("Task error callback failed")

    def shutdown(self, wait: bool = False) -> None:
        self._pool.clear()
        self._pool.waitForDone(5000 if wait else 0)
