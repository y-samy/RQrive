"""Top-level application coordinator exposed to QML as ``App``.

It wires the pure-Python services to the Qt controllers, owns the startup
auth gate, and keeps the theme/density settings in sync with the download
engine.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import Property, QEvent, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

from .. import __version__
from ..taskbar import (
    TaskbarController,
    TaskbarStatus,
    create_gui_taskbar,
    resolve_gui_state,
)
from .controllers import (
    DownloadsController,
    LoginController,
    SettingsController,
)
from ..auth.controller import AccountsController
from .theme import ThemeManager

log = logging.getLogger(__name__)


class _TextInputFocusFilter(QObject):
    """Clear active text input focus when the user clicks outside it."""

    def eventFilter(self, watched: Any, event: Any) -> bool:
        try:
            if event.type() == QEvent.Type.MouseButtonPress and hasattr(watched, "activeFocusItem"):
                active = watched.activeFocusItem()
                if active is not None and active.inherits("QQuickTextInput"):
                    local = active.mapFromScene(event.position())
                    inside = (
                        0.0 <= local.x() <= active.width()
                        and 0.0 <= local.y() <= active.height()
                    )
                    if not inside:
                        active.setFocus(False)
        except Exception:
            pass
        return False


class AppController(QObject):
    startupCompleted = Signal()

    def __init__(
        self,
        paths: Any,
        accounts: AccountsController,
        downloads: DownloadsController,
        login: LoginController,
        settings: SettingsController,
        theme: ThemeManager,
        parent: QObject | None = None,
        taskbar: Any | None = None,
        taskbar_backend: Any | None = None,
    ):
        super().__init__(parent)
        self._paths = paths
        self._accounts = accounts
        self._downloads = downloads
        self._login = login
        self._settings = settings
        self._theme = theme
        self._started = False
        self._focus_filter: _TextInputFocusFilter | None = None
        self._failed_since_viewed = False
        self._failure_attention_sent = False
        self._window_active = False
        if taskbar is not None:
            self._taskbar = taskbar
        elif taskbar_backend is not None:
            self._taskbar = TaskbarController(taskbar_backend)
        else:
            self._taskbar = create_gui_taskbar()
        app = QGuiApplication.instance()
        if app is not None:
            self._focus_filter = _TextInputFocusFilter(self)
            app.installEventFilter(self._focus_filter)

        accounts.authRequired.connect(self._login.open)
        self._login.tokenCaptured.connect(self._accounts.submitLoginToken)
        self._accounts.loginSucceeded.connect(self._on_login_succeeded)
        self._accounts.loginFailed.connect(self._on_login_failed)
        self._accounts.reauthMismatch.connect(self._on_reauth_mismatch)
        self._accounts.refreshFinished.connect(self._on_refresh_finished)
        self._downloads.jobCompleted.connect(self._on_job_completed)
        self._downloads.jobFailed.connect(self._on_job_failed)
        self._downloads.jobsChanged.connect(self._refresh_taskbar)
        self._downloads.statsChanged.connect(self._refresh_taskbar)
        self._settings.concurrencyChanged.connect(
            self._downloads.sync_concurrency_from_settings
        )
        self._refresh_taskbar()

    # ------------------------------------------------------------- properties
    @Property(str, constant=True)
    def version(self) -> str:
        return __version__

    @Property(QObject, constant=True)
    def accounts(self) -> AccountsController:
        return self._accounts

    @Property(QObject, constant=True)
    def downloads(self) -> DownloadsController:
        return self._downloads

    @Property(QObject, constant=True)
    def login(self) -> LoginController:
        return self._login

    @Property(QObject, constant=True)
    def settings(self) -> SettingsController:
        return self._settings

    @Property(QObject, constant=True)
    def theme(self) -> ThemeManager:
        return self._theme

    @Property(bool, notify=startupCompleted)
    def started(self) -> bool:
        return self._started

    # ----------------------------------------------------------------- startup
    @Slot()
    def start(self) -> None:
        """Run the startup credential check / auth gate once the UI is up."""
        if self._started:
            return
        self._started = True

        def _bootstrap() -> None:
            try:
                self._accounts.bootstrap()
            finally:
                self.startupCompleted.emit()

        QTimer.singleShot(0, _bootstrap)

    def shutdown(self) -> None:
        if self._focus_filter is not None:
            app = QGuiApplication.instance()
            if app is not None:
                try:
                    app.removeEventFilter(self._focus_filter)
                except Exception:
                    pass
            self._focus_filter = None
        try:
            self._taskbar.close()
        except Exception:
            log.exception("Error while closing taskbar integration")
        self._accounts.shutdown()
        self._downloads.shutdown()

    # ------------------------------------------------------------- taskbar
    @Slot()
    def _refresh_taskbar(self) -> None:
        taskbar = getattr(self, "_taskbar", None)
        if taskbar is None:
            return
        try:
            snapshots = self._downloads.model.snapshots()
            state = resolve_gui_state(
                snapshots,
                failed_since_viewed=self._failed_since_viewed,
            )
            taskbar.apply(state)
            if (
                state.status == TaskbarStatus.ERROR
                and not self._failure_attention_sent
            ):
                taskbar.request_attention()
                self._failure_attention_sent = True
        except Exception:
            log.exception("Could not update taskbar state")

    @Slot(bool)
    def setWindowActive(self, active: bool) -> None:
        self._window_active = bool(active)
        if not self._window_active:
            return
        if self._failed_since_viewed:
            self.noteAppViewed()
        else:
            self._refresh_taskbar()
        # The QML window only exists after the controller is created. Re-apply
        # the current state now so platforms that need a window handle (Windows)
        # catch up with jobs that were already present at startup.
        refresh = getattr(getattr(self, "_taskbar", None), "refresh", None)
        if callable(refresh):
            refresh()

    @Slot()
    def noteAppViewed(self) -> None:
        if not self._failed_since_viewed:
            return
        self._failed_since_viewed = False
        self._failure_attention_sent = False
        self._refresh_taskbar()

    # ------------------------------------------------------------------- slots
    @Slot(str, result=bool)
    def openExternal(self, url: str) -> bool:
        target = (url or "").strip()
        if not target:
            return False
        parsed = QUrl(target)
        if not parsed.isValid() or parsed.scheme() not in ("https", "http"):
            return False
        return bool(QDesktopServices.openUrl(parsed))

    @Slot(str)
    def copyText(self, text: str) -> None:
        app = QGuiApplication.instance()
        if app is not None:
            try:
                app.clipboard().setText(text or "")
            except Exception:
                pass

    # -------------------------------------------------------------- reactions
    @Slot(str, str, bool)
    def _on_login_succeeded(self, _account_id: str, email: str, was_reauth: bool) -> None:
        self._login.login_succeeded()
        log.info(
            "%s Google account %s",
            "Re-authenticated" if was_reauth else "Added",
            email,
        )

    @Slot(str)
    def _on_login_failed(self, message: str) -> None:
        self._login.login_failed(message)
        log.warning("Google sign-in failed: %s", message)

    @Slot(str, str)
    def _on_reauth_mismatch(self, expected_email: str, actual_email: str) -> None:
        log.warning(
            "Re-authentication signed in as %s instead of %s; the original account remains flagged",
            actual_email,
            expected_email,
        )

    @Slot(str, bool, str)
    def _on_refresh_finished(self, account_id: str, ok: bool, message: str) -> None:
        if not ok and message:
            log.warning("Token refresh failed for %s: %s", account_id, message)

    @Slot(str, str)
    def _on_job_completed(self, job_id: str, title: str) -> None:
        log.info("Download %s completed: %s", job_id, title)

    @Slot(str, str, str)
    def _on_job_failed(self, job_id: str, title: str, error: str) -> None:
        log.warning("Download %s failed (%s): %s", job_id, title, error)
        if self._window_active:
            return
        self._failed_since_viewed = True
        self._failure_attention_sent = False
        self._refresh_taskbar()
