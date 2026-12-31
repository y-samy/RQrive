"""Qt view-model layer for accounts and the embedded login exchange."""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QObject,
    Property,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtCore import Qt

from ..downloads.models import initials_from_name
from ..workers import TaskRunner
from .errors import AuthError, ReauthRequiredError
from .models import AccountRecord, AccountStatus, AuthEvent
from .service import AuthService

log = logging.getLogger(__name__)

ACCOUNT_ROLES = (
    "accountId",
    "email",
    "displayName",
    "initials",
    "avatarUrl",
    "avatarHue",
    "androidId",
    "isDefault",
    "tokenStatus",
    "tokenLabel",
    "tokenTone",
    "tokenExpiresAt",
    "lastError",
    "createdAt",
    "isBusy",
    "needsReauth",
    "hasWebCapability",
    "webSessionEmail",
)


def _token_label(status: str, expires_at: float, now: float) -> str:
    if status == AccountStatus.REFRESHING.value:
        return "Refreshing token..."
    if status == AccountStatus.NEEDS_REAUTH.value:
        return "Sign-in required"
    if status == AccountStatus.ERROR.value:
        return "Refresh failed"
    if status == AccountStatus.READY.value:
        if not expires_at:
            return "Ready - token on demand"
        remaining = expires_at - now
        if remaining <= 0:
            return "Expires on next request"
        if remaining < 60:
            return "Token valid - <1 min"
        minutes = int(remaining // 60)
        if minutes >= 120:
            return f"Token valid - {minutes // 60}h {minutes % 60:02d}m"
        return f"Token valid - {minutes} min"
    return status


def _token_tone(status: str) -> str:
    if status == AccountStatus.READY.value:
        return "success"
    if status == AccountStatus.REFRESHING.value:
        return "info"
    if status == AccountStatus.NEEDS_REAUTH.value:
        return "warning"
    if status == AccountStatus.ERROR.value:
        return "danger"
    return "neutral"


def _avatar_hue(account_id: str) -> int:
    digest = hashlib.sha256(account_id.encode("utf-8")).digest()
    return int(digest[0] * 360 / 256)


class AccountListModel(QAbstractListModel):
    countChanged = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._role_names = {Qt.ItemDataRole.UserRole + i: name for i, name in enumerate(ACCOUNT_ROLES)}
        self._role_index = {name: role for role, name in self._role_names.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict[int, bytes]:  # noqa: N802
        return {role: name.encode("utf-8") for role, name in self._role_names.items()}

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        name = self._role_names.get(role)
        if name is None:
            return None
        row = self._rows[index.row()]
        if name == "tokenLabel":
            return _token_label(row["tokenStatus"], row["tokenExpiresAt"], time.time())
        if name == "tokenTone":
            return _token_tone(row["tokenStatus"])
        if name == "isBusy":
            return row["tokenStatus"] == AccountStatus.REFRESHING.value
        if name == "needsReauth":
            return row["tokenStatus"] == AccountStatus.NEEDS_REAUTH.value
        return row.get(name)

    @Property(int, notify=countChanged)
    def accountCount(self) -> int:
        return len(self._rows)

    def set_accounts(self, rows: list[dict[str, Any]]) -> None:
        previous_count = len(self._rows)
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()
        if len(rows) != previous_count:
            self.countChanged.emit()

    def refresh_labels(self) -> None:
        timers = [self._role_index[key] for key in ("tokenLabel", "tokenTone", "tokenStatus", "isBusy", "needsReauth")]
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, 0), timers)


class AccountsController(QObject):
    """Owns account metadata, async login exchange and token refresh."""

    accountCountChanged = Signal()
    hasAccountsChanged = Signal()
    needsReauthChanged = Signal()
    defaultAccountChanged = Signal()
    accountsChanged = Signal()
    loginBusyChanged = Signal()
    credentialBackendChanged = Signal()
    loginSucceeded = Signal(str, str, bool)
    loginFailed = Signal(str)
    reauthMismatch = Signal(str, str)  # expected e-mail, actual e-mail
    authRequired = Signal(str, str, str)  # mode ("add"|"reauth"), accountId, email
    refreshFinished = Signal(str, bool, str)
    webSessionChanged = Signal(str, bool, str)  # accountId, enabled, error
    cookiesExported = Signal(str, bool, str)
    _serviceEvent = Signal(object)

    def __init__(self, service: AuthService, parent: QObject | None = None):
        super().__init__(parent)
        self._service = service
        self._runner = TaskRunner(self)
        self._model = AccountListModel(self)
        self._login_busy = False
        self._refreshing: set[str] = set()
        self._account_count = 0
        self._has_accounts = False
        self._needs_reauth_count = 0
        self._default_id: str | None = None
        self._default_email = ""
        self._backend_label = service.credential_backend_label

        self._serviceEvent.connect(self._on_service_event)
        self._service.set_listener(self._dispatch_service_event)
        self._reload_model()

        self._label_timer = QTimer(self)
        self._label_timer.setInterval(30_000)
        self._label_timer.timeout.connect(self._model.refresh_labels)
        self._label_timer.start()

    # ------------------------------------------------------------- properties
    @property
    def model(self) -> AccountListModel:
        return self._model

    @property
    def service(self) -> AuthService:
        return self._service

    def _dispatch_service_event(self, event: AuthEvent) -> None:
        # May be called from worker threads; emitting a Qt signal is thread-safe.
        try:
            self._serviceEvent.emit(event)
        except RuntimeError:  # controller already destroyed
            pass

    @Slot(object)
    def _on_service_event(self, _event: object) -> None:
        self._reload_model()

    def _reload_model(self) -> None:
        records = self._service.accounts()
        default_id = self._service.default_account_id
        rows: list[dict[str, Any]] = []
        for record in records:
            rows.append(self._row_for(record, record.id == default_id))
        self._model.set_accounts(rows)

        new_count = len(records)
        new_has = new_count > 0
        new_needs_reauth = sum(
            1 for record in records if record.token_status == AccountStatus.NEEDS_REAUTH.value
        )
        default = next((record for record in records if record.id == default_id), None)
        new_default_id = default.id if default else None
        new_default_email = default.email if default else ""
        new_backend = self._service.credential_backend_label

        self.accountsChanged.emit()
        if new_count != self._account_count:
            self._account_count = new_count
            self.accountCountChanged.emit()
        if new_has != self._has_accounts:
            self._has_accounts = new_has
            self.hasAccountsChanged.emit()
        if new_needs_reauth != self._needs_reauth_count:
            self._needs_reauth_count = new_needs_reauth
            self.needsReauthChanged.emit()
        if new_default_id != self._default_id or new_default_email != self._default_email:
            self._default_id = new_default_id
            self._default_email = new_default_email
            self.defaultAccountChanged.emit()
        if new_backend != self._backend_label:
            self._backend_label = new_backend
            self.credentialBackendChanged.emit()

    @staticmethod
    def _row_for(record: AccountRecord, is_default: bool) -> dict[str, Any]:
        display_name = record.display_name or record.email.split("@", 1)[0]
        return {
            "accountId": record.id,
            "email": record.email,
            "displayName": display_name,
            "initials": initials_from_name(display_name, record.email),
            "avatarUrl": record.avatar_url,
            "avatarHue": _avatar_hue(record.id),
            "androidId": record.android_id,
            "isDefault": is_default,
            "tokenStatus": record.token_status,
            "tokenExpiresAt": record.token_expires_at,
            "lastError": record.last_error,
            "createdAt": record.created_at,
            "hasWebCapability": bool(record.web_session_enabled),
            "webSessionEmail": record.web_session_email,
        }

    @Property(int, notify=accountCountChanged)
    def accountCount(self) -> int:
        return self._account_count

    @Property(bool, notify=hasAccountsChanged)
    def hasAccounts(self) -> bool:
        return self._has_accounts

    @Property(int, notify=needsReauthChanged)
    def needsReauthCount(self) -> int:
        return self._needs_reauth_count

    @Property(bool, notify=needsReauthChanged)
    def hasNeedsReauth(self) -> bool:
        return self._needs_reauth_count > 0

    @Property(bool, notify=accountsChanged)
    def hasUsableAccounts(self) -> bool:
        """True when at least one stored account does not need re-auth."""
        return any(
            account.token_status != AccountStatus.NEEDS_REAUTH.value
            for account in self._service.accounts()
        )

    @Property(str, notify=defaultAccountChanged)
    def defaultAccountId(self) -> str:
        return self._default_id or ""

    @Property(str, notify=defaultAccountChanged)
    def defaultAccountEmail(self) -> str:
        return self._default_email

    @Property("QVariantList", notify=accountsChanged)
    def accountOptions(self) -> list[dict[str, Any]]:
        """Lightweight summaries used by combo boxes and account pickers."""
        records = self._service.accounts()
        default_id = self._service.default_account_id
        options: list[dict[str, Any]] = []
        for record in records:
            is_default = record.id == default_id
            display_name = record.display_name or record.email.split("@", 1)[0]
            label = record.email
            if is_default:
                label += "  -  default"
            options.append(
                {
                    "value": record.id,
                    "label": label,
                    "accountId": record.id,
                    "email": record.email,
                    "displayName": display_name,
                    "initials": initials_from_name(display_name, record.email),
                    "hue": _avatar_hue(record.id),
                    "isDefault": is_default,
                    "tokenStatus": record.token_status,
                    "needsReauth": record.token_status == AccountStatus.NEEDS_REAUTH.value,
                }
            )
        return options

    @Property("QVariantMap", notify=accountsChanged)
    def defaultAccountInfo(self) -> dict[str, Any]:
        default_id = self._service.default_account_id
        if not default_id:
            return {}
        for option in self.accountOptions:
            if option["accountId"] == default_id:
                return option
        return {}

    @Property(bool, notify=loginBusyChanged)
    def loginBusy(self) -> bool:
        return self._login_busy

    @Property(str, notify=credentialBackendChanged)
    def credentialBackendLabel(self) -> str:
        return self._backend_label

    @Slot(str, result=str)
    def accountEmail(self, account_id: str) -> str:
        record = self._service.get_account(account_id)
        return record.email if record is not None else ""

    @Slot(str, result=str)
    def revealMasterToken(self, account_id: str) -> str:
        """Read a stored token only when the account manager requests it."""
        try:
            return self._service.reveal_master_token(account_id)
        except AuthError as exc:
            self.loginFailed.emit(str(exc))
            return ""

    @Slot(str, result=bool)
    def hasWebCapability(self, account_id: str) -> bool:
        record = self._service.get_account(account_id)
        return bool(record.web_session_enabled) if record is not None else False

    @Slot(str, result=str)
    def webProfilePath(self, account_id: str) -> str:
        path = self._service.web_profile_path(account_id)
        return str(path) if path is not None else ""

    @Slot(str, str, result=str)
    def attachWebSession(self, account_id: str, signed_in_email: str) -> str:
        """Validate and attach a Web capability to an existing account.

        Returns an empty string on success, or a user-facing error message.
        """
        try:
            self._service.set_web_session(account_id, email=signed_in_email)
        except AuthError as exc:
            message = str(exc) or "Could not verify web session."
            self.webSessionChanged.emit(account_id, False, message)
            return message
        self._reload_model()
        self.webSessionChanged.emit(account_id, True, "")
        return ""

    @Slot(str, result=bool)
    def removeWebSession(self, account_id: str) -> bool:
        """Remove an account's Web capability and delete its browser profile."""
        ok = self._service.clear_web_session(account_id)
        if ok:
            self._reload_model()
            self.webSessionChanged.emit(account_id, False, "")
        return ok

    @Slot(str, str, result=bool)
    def exportCookies(self, account_id: str, filename: str) -> bool:
        """Export this account's WebEngine cookies in Netscape cookie format."""
        from pathlib import Path
        from PySide6.QtWebEngineCore import QWebEngineProfile

        profile_path = self._service.web_profile_path(account_id)
        if profile_path is None or not self.hasWebCapability(account_id):
            self.cookiesExported.emit(account_id, False, "This account has no saved web session.")
            return False
        target = Path(filename).expanduser()
        try:
            profile = QWebEngineProfile(f"rqrive-cookie-export-{account_id}", self)
            profile.setPersistentStoragePath(str(profile_path))
            profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
            store = profile.cookieStore()
            cookies: list[Any] = []
            finished = False

            def save(_cookie: Any = None) -> None:
                nonlocal finished
                if finished:
                    return
                finished = True
                try:
                    rows = ["# Netscape HTTP Cookie File", "# Exported from RQrive for this account."]
                    def text(value: Any) -> str:
                        return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value or "")
                    for cookie in cookies:
                        domain = text(cookie.domain())
                        path = text(cookie.path()) or "/"
                        name = text(cookie.name())
                        value = text(cookie.value())
                        expires = int(cookie.expirationDate().toSecsSinceEpoch()) if not cookie.isSessionCookie() else 0
                        if cookie.isHttpOnly():
                            domain = "#HttpOnly_" + domain
                        rows.append("\t".join((domain, "TRUE" if domain.startswith(".") else "FALSE", path, "TRUE" if cookie.isSecure() else "FALSE", str(expires), name, value)))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text("\n".join(rows) + "\n", encoding="utf-8")
                    if __import__("os").name != "nt":
                        __import__("os").chmod(target, 0o600)
                    self.cookiesExported.emit(account_id, True, str(target))
                except Exception as exc:
                    self.cookiesExported.emit(account_id, False, str(exc))
                profile.deleteLater()

            store.cookiesAdded.connect(lambda cookie: cookies.append(cookie))
            store.loadAllCookies()
            QTimer.singleShot(1500, save)
            return True
        except Exception as exc:
            self.cookiesExported.emit(account_id, False, str(exc))
            return False

    # --------------------------------------------------------------- lifecycle
    @Slot()
    def bootstrap(self) -> None:
        """Startup auth gate: open login when no usable account exists."""
        accounts = self._service.accounts()
        if not accounts:
            self.authRequired.emit("add", "", "")
            return
        usable = [a for a in accounts if a.token_status != AccountStatus.NEEDS_REAUTH.value]
        default = self._service.default_account()
        if not usable:
            target = default or accounts[0]
            self.authRequired.emit("reauth", target.id, target.email)
            return
        target = default if (default is not None and default.token_status != AccountStatus.NEEDS_REAUTH.value) else usable[0]
        # Dynamically validate the default account first, then refresh the
        # remaining usable accounts in the background so revoked tokens and
        # changed profile details are detected on every launch.
        ordered = [target] + [account for account in usable if account.id != target.id]
        for account in ordered:
            self.refreshAccount(account.id)

    def shutdown(self) -> None:
        self._label_timer.stop()
        self._runner.shutdown(wait=False)

    # ------------------------------------------------------------------ actions
    @Slot(str, result=bool)
    def refreshAccount(self, account_id: str) -> bool:
        if self._service.get_account(account_id) is None:
            return False
        if account_id in self._refreshing:
            return False
        self._refreshing.add(account_id)
        self._serviceEvent.emit(AuthEvent("updated", account_id))  # refresh model state

        def work() -> None:
            self._service.refresh_account(account_id)

        def success(_result: Any) -> None:
            self._refreshing.discard(account_id)
            self._reload_model()
            self.refreshFinished.emit(account_id, True, "")

        def failure(exc: BaseException) -> None:
            self._refreshing.discard(account_id)
            self._reload_model()
            message = str(exc) or "Could not refresh the access token."
            self.refreshFinished.emit(account_id, False, message)
            if isinstance(exc, ReauthRequiredError):
                accounts = self._service.accounts()
                usable = [a for a in accounts if a.token_status != AccountStatus.NEEDS_REAUTH.value]
                if not usable:
                    target = self._service.get_account(account_id) or self._service.default_account()
                    if target is not None:
                        self.authRequired.emit("reauth", target.id, target.email)

        self._runner.submit(work, on_success=success, on_error=failure)
        return True

    @Slot(str, str)
    def submitLoginToken(self, oauth_token: str, replaceAccountId: str = "") -> None:
        """Exchange a captured ``oauth_token`` cookie off the UI thread."""
        if self._login_busy:
            return
        self._login_busy = True
        self.loginBusyChanged.emit()
        token = oauth_token
        replace_id = replaceAccountId or None
        expected = self._service.get_account(replace_id) if replace_id else None
        expected_email = expected.email if expected is not None else ""

        def work() -> AccountRecord:
            return self._service.exchange_oauth_token(token, replace_account_id=replace_id)

        def success(record: Any) -> None:
            self._login_busy = False
            self.loginBusyChanged.emit()
            self._reload_model()
            if isinstance(record, AccountRecord):
                was_reauth = bool(replace_id) and record.id == replace_id
                self.loginSucceeded.emit(record.id, record.email, was_reauth)
                if replace_id and record.id != replace_id:
                    self.reauthMismatch.emit(expected_email, record.email)
            else:
                self.loginFailed.emit("Google did not return an account.")

        def failure(exc: BaseException) -> None:
            self._login_busy = False
            self.loginBusyChanged.emit()
            self._reload_model()
            message = str(exc) if isinstance(exc, AuthError) else "Sign-in failed unexpectedly."
            if not isinstance(exc, AuthError):
                log.warning("Login exchange failed with %s", type(exc).__name__)
            self.loginFailed.emit(message or "Sign-in failed.")

        self._runner.submit(work, on_success=success, on_error=failure)

    @Slot(str, result=bool)
    def setDefault(self, account_id: str) -> bool:
        result = self._service.set_default(account_id)
        if result:
            self._reload_model()
        return result

    @Slot(str, result=bool)
    def removeAccount(self, account_id: str) -> bool:
        """Remove an account locally, deleting its stored token.

        Google access is not revoked remotely by this action. When no usable
        account remains, the login gate is reopened immediately.
        """
        result = self._service.remove_account(account_id)
        if not result:
            return False
        self._reload_model()
        accounts = self._service.accounts()
        usable = [
            account
            for account in accounts
            if account.token_status != AccountStatus.NEEDS_REAUTH.value
        ]
        if not usable:
            if not accounts:
                self.authRequired.emit("add", "", "")
            else:
                target = self._service.default_account() or accounts[0]
                self.authRequired.emit("reauth", target.id, target.email)
        return True
