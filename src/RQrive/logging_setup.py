"""Logging configuration.

Logs go to stderr and to a rotating file under ``<app home>/logs``.  Token
values are never logged by the application; messages only carry account
e-mails, item ids and error descriptions.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

_BENIGN_QT_MESSAGES = (
    "Failed to create WebGPU Context Provider",
    "Found 2 elements with non-unique id #ca",
)
_qt_message_handler = None


def is_benign_qt_message(message: str) -> bool:
    """Return True for known third-party Chromium/Google page log noise."""
    return any(marker in message for marker in _BENIGN_QT_MESSAGES)


def install_qt_message_filter() -> None:
    """Keep Qt's message routing but drop known harmless Chromium console noise."""
    global _qt_message_handler
    try:
        from PySide6.QtCore import qInstallMessageHandler
    except Exception:
        return

    def _handler(_mode, _context, message):  # pragma: no cover - Qt callback
        if is_benign_qt_message(str(message)):
            return
        try:
            if sys.stderr is not None:
                sys.stderr.write(str(message) + "\n")
                sys.stderr.flush()
        except Exception:
            pass

    _qt_message_handler = _handler
    qInstallMessageHandler(_qt_message_handler)


def configure_logging(log_file: Path, level: int = logging.INFO, console: bool = True) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(_FORMAT)

    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_file, maxBytes=512 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        # A read-only install location must not prevent startup.
        pass

    if console and sys.stderr is not None:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)

    # Third-party libraries are chatty and could include request URLs;
    # keep them at WARNING so routine logs stay small and secret-free.
    for noisy in ("urllib3", "requests", "PySide6"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
