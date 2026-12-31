"""Thread-safe account + token service.

This module is pure Python (no Qt) so it can be unit tested and reused from
worker threads.  It owns:

* the non-secret account metadata (``accounts.json`` via ``MetadataStore``)
* master tokens (via ``CredentialVault`` -> OS credential store)
* a *memory-only* cache of short-lived Drive access tokens
* the durable Google user id (``permissionId``) used for account identity so
  re-logins and e-mail changes merge into the same account instead of creating
  duplicates.

All network calls happen in the caller's thread.  Qt controllers dispatch
them to a ``QThreadPool`` so the QML thread is never blocked.
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from ..storage.metadata import (
    MetadataStore,
    account_id_for_email,
    account_id_for_identity,
)
from .errors import AuthError, CredentialError, ReauthRequiredError, TokenRefreshError
from .gpsoauth_client import AccessTokenResult, MasterTokenResult
from .models import AccountRecord, AccountStatus, AuthEvent

log = logging.getLogger(__name__)

AuthListener = Callable[[AuthEvent], None]


class OAuthClient(Protocol):
    def exchange_token(self, oauth_token: str, android_id: str) -> MasterTokenResult: ...

    def perform_oauth(self, email: str, master_token: str, android_id: str) -> AccessTokenResult: ...


class AuthService:
    def __init__(
        self,
        metadata_store: MetadataStore,
        vault: Any,
        oauth_client: OAuthClient,
        clock: Callable[[], float] = time.time,
        refresh_margin: float = 300.0,
        listener: AuthListener | None = None,
        web_profiles_dir: Path | None = None,
    ):
        self._metadata = metadata_store
        self._vault = vault
        self._oauth = oauth_client
        self._clock = clock
        self._refresh_margin = refresh_margin
        self._listener = listener
        self._web_profiles_dir = Path(web_profiles_dir) if web_profiles_dir is not None else None

        self._lock = threading.RLock()
        self._account_locks: dict[str, threading.RLock] = {}
        self._access: dict[str, AccessTokenResult] = {}
        self._accounts: list[AccountRecord] = []
        self._default_id: str | None = None
        self._load()

    # ------------------------------------------------------------------ setup
    def set_listener(self, listener: AuthListener | None) -> None:
        self._listener = listener

    def _emit(self, kind: str, account_id: str | None = None) -> None:
        listener = self._listener
        if listener is None:
            return
        try:
            listener(AuthEvent(kind=kind, account_id=account_id))
        except Exception:  # pragma: no cover - listener must never break auth
            log.exception("Auth listener failed")

    def _load(self) -> None:
        accounts, default_id = self._metadata.load()
        changed = False
        # Defensive de-duplication by durable Google id (older metadata may
        # have been written before identities were tracked).
        deduped: list[AccountRecord] = []
        seen_google: set[str] = set()
        for account in accounts:
            google_key = account.google_id.strip().lower()
            if google_key and google_key in seen_google:
                log.warning("Ignoring duplicate account metadata for the same Google user")
                changed = True
                continue
            if google_key:
                seen_google.add(google_key)
            deduped.append(account)
        accounts = deduped

        for account in accounts:
            try:
                has_secret = self._vault.has_master_token(account.id)
            except Exception as exc:
                log.warning("Credential lookup failed during startup: %s", exc)
                has_secret = False
            if not has_secret:
                if account.token_status != AccountStatus.NEEDS_REAUTH.value or not account.last_error:
                    changed = True
                account.token_status = AccountStatus.NEEDS_REAUTH.value
                account.last_error = (
                    "Stored credentials were not found in the OS credential store. "
                    "Re-authenticate to restore access."
                )
            elif account.token_status not in (
                AccountStatus.READY.value,
                AccountStatus.NEEDS_REAUTH.value,
                AccountStatus.ERROR.value,
            ):
                account.token_status = AccountStatus.READY.value
                changed = True
            if not account.display_name:
                account.display_name = account.email.split("@", 1)[0]

        with self._lock:
            self._accounts = accounts
            valid_ids = {a.id for a in accounts}
            if default_id not in valid_ids:
                default_id = accounts[0].id if accounts else None
            self._default_id = default_id
        if changed:
            self._persist_best_effort()

    # --------------------------------------------------------------- accessors
    @property
    def vault(self) -> Any:
        return self._vault

    @property
    def credential_backend_label(self) -> str:
        return str(getattr(self._vault, "backend_label", "Credential store"))

    def accounts(self) -> list[AccountRecord]:
        with self._lock:
            return [account.copy() for account in self._accounts]

    def get_account(self, account_id: str | None) -> AccountRecord | None:
        if not account_id:
            return None
        with self._lock:
            for account in self._accounts:
                if account.id == account_id:
                    return account.copy()
        return None

    @property
    def default_account_id(self) -> str | None:
        with self._lock:
            return self._default_id

    def default_account(self) -> AccountRecord | None:
        return self.get_account(self.default_account_id)

    def account_count(self) -> int:
        with self._lock:
            return len(self._accounts)

    def _lock_for(self, account_id: str) -> threading.RLock:
        with self._lock:
            lock = self._account_locks.get(account_id)
            if lock is None:
                lock = threading.RLock()
                self._account_locks[account_id] = lock
            return lock

    def _persist_locked(self) -> None:
        accounts = [account.copy() for account in self._accounts]
        default_id = self._default_id
        self._metadata.save(accounts, default_id)

    def _persist_best_effort(self) -> None:
        with self._lock:
            try:
                self._persist_locked()
            except Exception as exc:
                log.warning("Could not persist account metadata: %s", exc)

    # ---------------------------------------------------------------- identity
    def _fetch_identity(self, access_token: str) -> Any | None:
        """Best-effort dynamic identity lookup through the OAuth client."""
        fetcher = getattr(self._oauth, "fetch_identity", None)
        if not callable(fetcher):
            return None
        try:
            return fetcher(access_token)
        except Exception as exc:  # pragma: no cover - defensive
            log.debug("Identity lookup failed: %s", type(exc).__name__)
            return None

    def _reconcile_identity_locked(
        self, account_id: str, identity: Any, now: float
    ) -> str:
        """Apply dynamically fetched identity fields and merge duplicates.

        Returns the surviving account id (may differ if ``account_id`` was a
        duplicate of an already known Google user and got merged into it).
        """
        if identity is None:
            return account_id
        google_id = str(getattr(identity, "google_id", "") or "").strip()
        email = str(getattr(identity, "email", "") or "").strip()
        display_name = str(getattr(identity, "display_name", "") or "").strip()
        avatar_url = str(getattr(identity, "avatar_url", "") or "").strip()
        record = next((a for a in self._accounts if a.id == account_id), None)
        if record is None:
            return account_id
        if google_id:
            record.google_id = google_id
        if email:
            record.email = email
        if display_name:
            record.display_name = display_name
        if avatar_url:
            record.avatar_url = avatar_url
        if google_id:
            duplicate = next(
                (
                    a
                    for a in self._accounts
                    if a.id != account_id and a.google_id.strip().lower() == google_id.lower()
                ),
                None,
            )
            if duplicate is not None:
                return self._merge_duplicate_locked(keep_id=duplicate.id, drop_id=account_id, now=now)
        record.updated_at = now
        return account_id

    def _merge_duplicate_locked(self, keep_id: str, drop_id: str, now: float) -> str:
        keep = next((a for a in self._accounts if a.id == keep_id), None)
        drop = next((a for a in self._accounts if a.id == drop_id), None)
        if keep is None or drop is None or keep is drop:
            return keep_id
        # Prefer the older account's id/default status, but carry over the
        # newer login's secret and fresh profile information.
        master: str | None = None
        try:
            master = self._vault.load_master_token(drop_id)
        except Exception as exc:
            log.warning("Could not read duplicate account credential while merging: %s", exc)
        if master:
            try:
                self._vault.store_master_token(keep_id, master)
            except CredentialError as exc:
                log.warning("Could not move credential while merging accounts: %s", exc)
        try:
            self._vault.delete_master_token(drop_id)
        except Exception:
            pass
        if drop.email:
            keep.email = drop.email
        if drop.display_name:
            keep.display_name = drop.display_name
        if drop.avatar_url:
            keep.avatar_url = drop.avatar_url
        if drop.google_id:
            keep.google_id = drop.google_id
        keep.android_id = keep.android_id or drop.android_id
        keep.token_status = AccountStatus.READY.value
        keep.last_error = ""
        keep.token_expires_at = max(keep.token_expires_at, drop.token_expires_at)
        keep.last_refreshed_at = max(keep.last_refreshed_at, drop.last_refreshed_at)
        keep.updated_at = now
        if self._default_id == drop_id:
            self._default_id = keep_id
        self._accounts = [a for a in self._accounts if a.id != drop_id]
        self._access.pop(drop_id, None)
        self._account_locks.pop(drop_id, None)
        return keep_id

    # ---------------------------------------------------------------- exchange
    def exchange_oauth_token(
        self, oauth_token: str, replace_account_id: str | None = None
    ) -> AccountRecord:
        """Exchange a browser ``oauth_token`` for master credentials and save them.

        Account matching prefers the durable Google user id (``permissionId``)
        retrieved after minting a token, so a login for the same Google account
        (even after an e-mail change) updates the existing account instead of
        creating a duplicate.  E-mail matching remains as a fallback when the
        identity endpoint is temporarily unreachable.
        """
        token = (oauth_token or "").strip()
        if not token:
            raise AuthError("No sign-in token was captured from the Google page.")

        existing: AccountRecord | None = None
        if replace_account_id:
            existing = self.get_account(replace_account_id)
            if existing is None:
                raise AuthError("The account being re-authenticated no longer exists.")

        android_id = existing.android_id if existing and existing.android_id else self._new_android_id()
        try:
            result = self._oauth.exchange_token(token, android_id)
        except (AuthError, ReauthRequiredError, TokenRefreshError):
            raise
        except Exception as exc:
            log.warning("Token exchange failed: %s", type(exc).__name__)
            raise AuthError("Google sign-in token exchange failed.") from exc

        email = (result.email or "").strip()
        master_token = result.master_token or ""
        if not email or not master_token:
            raise AuthError("Google did not return a complete account credential.")

        # Mint a token and fetch the durable identity before choosing the
        # account id.  A transient network failure defers validation; a
        # rejected master credential fails the sign-in cleanly.
        access_result: AccessTokenResult | None = None
        identity: Any | None = None
        try:
            access_result = self._oauth.perform_oauth(email, master_token, android_id)
            identity = self._fetch_identity(access_result.token)
        except ReauthRequiredError as exc:
            message = str(exc).strip() or "Google rejected the sign-in credentials."
            raise AuthError(message) from exc
        except TokenRefreshError as exc:
            log.info("Access token check deferred during sign-in: %s", exc)
        except AuthError as exc:
            log.info("Access token check deferred during sign-in: %s", exc)
        except Exception as exc:  # noqa: BLE001
            log.warning("Unexpected token check failure during sign-in: %s", type(exc).__name__)

        identity_email = str(getattr(identity, "email", "") or "").strip()
        google_id = str(getattr(identity, "google_id", "") or "").strip()
        effective_email = identity_email or email
        email_key = effective_email.lower()
        effective_name = (
            str(getattr(identity, "display_name", "") or "").strip()
            or (result.display_name or "").strip()
        )
        effective_avatar = (
            str(getattr(identity, "avatar_url", "") or "").strip()
            or (result.avatar_url or "").strip()
        )
        now = self._clock()

        with self._lock:
            by_google = (
                next(
                    (
                        a
                        for a in self._accounts
                        if google_id and a.google_id.strip().lower() == google_id.lower()
                    ),
                    None,
                )
                if google_id
                else None
            )
            email_candidate = next(
                (a for a in self._accounts if a.email.lower() == email_key), None
            )
            # A legacy metadata record may predate stored Google ids; only
            # reuse it by e-mail if it has no conflicting durable id.
            by_email = (
                email_candidate
                if email_candidate is not None
                and (
                    not google_id
                    or not email_candidate.google_id
                    or email_candidate.google_id.strip().lower() == google_id.lower()
                )
                else None
            )

            if identity is not None:
                if existing is not None:
                    if google_id and existing.google_id.strip():
                        same_account = existing.google_id.strip().lower() == google_id.lower()
                    elif google_id:
                        other = next(
                            (
                                a
                                for a in self._accounts
                                if a.id != existing.id
                                and a.google_id.strip().lower() == google_id.lower()
                            ),
                            None,
                        )
                        same_account = other is None
                    elif identity_email:
                        same_account = existing.email.lower() == email_key
                    else:
                        same_account = True
                    current = existing if same_account else (by_google or by_email)
                else:
                    current = by_google or by_email
            else:
                # Identity lookup is best-effort; when unavailable fall back to
                # the explicit re-auth target, then e-mail matching.
                current = existing or by_google or by_email

            if current is not None:
                target_id = current.id
                is_new = False
            else:
                seed = google_id if google_id else effective_email
                target_id = (
                    account_id_for_identity(seed)
                    if google_id
                    else account_id_for_email(effective_email)
                )
                while any(a.id == target_id for a in self._accounts):
                    target_id = f"acct_{secrets.token_hex(8)}"
                is_new = True

        # Store the secret first; if the OS store fails nothing is saved.
        try:
            self._vault.store_master_token(target_id, master_token)
        except CredentialError as exc:
            raise AuthError(f"Could not store the account securely: {exc}") from exc

        with self._lock:
            current = next((a for a in self._accounts if a.id == target_id), None)
            if current is None:
                current = AccountRecord(id=target_id, email=effective_email, created_at=now)
                self._accounts.append(current)
            current.email = effective_email
            if google_id:
                current.google_id = google_id
            if effective_name:
                current.display_name = effective_name
            elif not current.display_name:
                current.display_name = effective_email.split("@", 1)[0]
            if effective_avatar:
                current.avatar_url = effective_avatar
            current.android_id = android_id
            current.token_status = AccountStatus.READY.value
            current.last_error = ""
            current.updated_at = now
            if access_result is not None:
                self._access[target_id] = access_result
                current.token_expires_at = access_result.expires_at
                current.last_refreshed_at = now
            else:
                self._access.pop(target_id, None)
            if self._default_id is None or self._default_id not in {a.id for a in self._accounts}:
                self._default_id = target_id
            # Persist metadata before announcing the change.
            self._persist_locked()
            snapshot = current.copy()

        self._emit("added" if is_new else "updated", target_id)
        final = self.get_account(target_id)
        return final or snapshot

    def import_master_token(
        self, email: str, master_token: str, *, android_id: str = ""
    ) -> AccountRecord:
        """Store a supplied master token under a known or newly created account."""
        normalized = (email or "").strip()
        token = (master_token or "").strip()
        if not normalized or not token:
            raise AuthError("An account email and master token are required.")
        now = self._clock()
        with self._lock:
            current = next((a for a in self._accounts if a.email.lower() == normalized.lower()), None)
            account_id = current.id if current else account_id_for_email(normalized)
            is_new = current is None
        try:
            self._vault.store_master_token(account_id, token)
        except CredentialError as exc:
            raise AuthError(f"Could not store the account credential: {exc}") from exc
        with self._lock:
            current = next((a for a in self._accounts if a.id == account_id), None)
            if current is None:
                current = AccountRecord(
                    id=account_id,
                    email=normalized,
                    android_id=android_id or self._new_android_id(),
                    created_at=now,
                )
                self._accounts.append(current)
            current.email = normalized
            current.token_status = AccountStatus.READY.value
            current.last_error = ""
            current.updated_at = now
            if self._default_id is None:
                self._default_id = current.id
            self._persist_locked()
            snapshot = current.copy()
        self._emit("added" if is_new else "updated", snapshot.id)
        return snapshot

    # ------------------------------------------------------------- token mint
    def get_access_token(self, account_id: str, force_refresh: bool = False) -> str:
        """Return a valid Drive access token, minting/refreshing in this thread."""
        lock = self._lock_for(account_id)
        with lock:
            now = self._clock()
            account = self.get_account(account_id)
            if account is None:
                raise ReauthRequiredError("This account no longer exists.")

            cached = self._access.get(account_id)
            if (
                cached is not None
                and not force_refresh
                and cached.expires_at - self._refresh_margin > now
            ):
                return cached.token

            try:
                master_token = self._vault.load_master_token(account_id)
            except CredentialError as exc:
                self._set_status(account_id, AccountStatus.ERROR, str(exc))
                raise TokenRefreshError(str(exc)) from exc
            if not master_token:
                message = (
                    "Stored credentials were not found in the OS credential store. "
                    "Re-authenticate this account."
                )
                self._set_status(account_id, AccountStatus.NEEDS_REAUTH, message)
                raise ReauthRequiredError(message)

            self._set_status(account_id, AccountStatus.REFRESHING, "", persist=False)
            try:
                result = self._oauth.perform_oauth(
                    account.email, master_token, account.android_id
                )
            except ReauthRequiredError as exc:
                self._access.pop(account_id, None)
                message = str(exc).strip() or "Google rejected the stored credentials."
                if "re-authenticate" not in message.lower():
                    message = f"{message} Re-authenticate this account to restore access."
                self._set_status(account_id, AccountStatus.NEEDS_REAUTH, message)
                raise
            except TokenRefreshError as exc:
                self._set_status(account_id, AccountStatus.ERROR, str(exc))
                raise
            except Exception as exc:
                message = "Google token refresh failed unexpectedly."
                log.warning("Unexpected token refresh failure: %s", type(exc).__name__)
                self._set_status(account_id, AccountStatus.ERROR, message)
                raise TokenRefreshError(message) from exc

            # Dynamically refresh identity / contact details every time a
            # token is minted (including startup bootstrap validation).
            identity = self._fetch_identity(result.token)
            surviving_id = account_id
            with self._lock:
                record = next((a for a in self._accounts if a.id == account_id), None)
                if record is not None:
                    record.token_status = AccountStatus.READY.value
                    record.token_expires_at = result.expires_at
                    record.last_refreshed_at = now
                    record.last_error = ""
                    record.updated_at = now
                    surviving_id = self._reconcile_identity_locked(account_id, identity, now)
                    try:
                        self._persist_locked()
                    except Exception as exc:
                        log.warning("Could not persist token metadata: %s", exc)
                self._access.pop(account_id, None)
                self._access[surviving_id] = result
            self._emit("updated", surviving_id)
            return result.token

    def reveal_master_token(self, account_id: str) -> str:
        """Return a stored master token for an explicit user-initiated export."""
        if self.get_account(account_id) is None:
            raise AuthError("This account no longer exists.")
        token = self._vault.load_master_token(account_id)
        if not token:
            raise AuthError("No stored master token is available for this account.")
        return token

    def require_reauth(self, account_id: str, message: str = "") -> None:
        """Mark an account as needing interactive re-authentication.

        Called by the Drive client when a freshly refreshed token is still
        rejected (revoked access, password change, removed device, ...).
        """
        text = (message or "").strip() or "Google no longer accepts the stored credentials. Re-authenticate this account."
        if "re-authenticate" not in text.lower():
            text = f"{text} Re-authenticate this account to restore access."
        self._access.pop(account_id, None)
        self._set_status(account_id, AccountStatus.NEEDS_REAUTH, text)

    def _set_status(
        self,
        account_id: str,
        status: AccountStatus,
        error: str,
        persist: bool = True,
    ) -> None:
        with self._lock:
            record = next((a for a in self._accounts if a.id == account_id), None)
            if record is None:
                return
            record.token_status = status.value
            record.last_error = error
            record.updated_at = self._clock()
            if persist and status != AccountStatus.REFRESHING:
                try:
                    self._persist_locked()
                except Exception as exc:
                    log.warning("Could not persist account status: %s", exc)
        self._emit("updated", account_id)

    def invalidate_access_token(self, account_id: str) -> None:
        self._access.pop(account_id, None)

    def refresh_account(self, account_id: str) -> str:
        """Force a token refresh (validates stored credentials + identity)."""
        return self.get_access_token(account_id, force_refresh=True)

    # ----------------------------------------------------------- account admin
    def set_default(self, account_id: str) -> bool:
        with self._lock:
            if not any(a.id == account_id for a in self._accounts):
                return False
            if self._default_id == account_id:
                return True
            self._default_id = account_id
            self._persist_locked()
        self._emit("default_changed", account_id)
        return True

    def web_profile_path(self, account_id: str) -> Path | None:
        """Return the persistent WebEngine storage directory for ``account_id``."""
        if self._web_profiles_dir is None:
            return None
        safe = "".join(ch for ch in str(account_id or "") if ch.isalnum() or ch in ("_", "-"))
        if not safe:
            return None
        return self._web_profiles_dir / safe

    def _delete_web_profile_dir(self, account_id: str) -> None:
        profile_dir = self.web_profile_path(account_id)
        if profile_dir is not None and profile_dir.exists():
            try:
                shutil.rmtree(profile_dir, ignore_errors=True)
            except Exception as exc:
                log.warning("Could not delete web profile for %s: %s", account_id, exc)

    def set_web_session(self, account_id: str, *, email: str) -> AccountRecord:
        """Attach a verified Web login capability to an existing account.

        Raises ``AuthError`` if the account does not exist or if ``email`` does
        not match the account's email address.
        """
        cleaned_email = (email or "").strip()
        if not cleaned_email or "@" not in cleaned_email:
            raise AuthError(
                "Could not verify the signed-in Google email for the web session."
            )
        with self._lock:
            record = next((a for a in self._accounts if a.id == account_id), None)
            if record is None:
                raise AuthError("This account no longer exists.")
            if record.email.strip().lower() != cleaned_email.lower():
                raise AuthError(
                    f"Web login is signed in as {cleaned_email}, which does not match "
                    f"{record.email}. Sign in with {record.email} instead."
                )
            record.web_session_enabled = True
            record.web_session_email = record.email
            record.updated_at = self._clock()
            self._persist_locked()
            snapshot = record.copy()
        self._emit("updated", account_id)
        return snapshot

    def clear_web_session(self, account_id: str) -> bool:
        """Remove the Web login capability and its stored browser profile."""
        with self._lock:
            record = next((a for a in self._accounts if a.id == account_id), None)
            if record is None:
                return False
            record.web_session_enabled = False
            record.web_session_email = ""
            record.updated_at = self._clock()
            self._persist_locked()
        self._delete_web_profile_dir(account_id)
        self._emit("updated", account_id)
        return True

    def remove_account(self, account_id: str) -> bool:
        with self._lock:
            index = next(
                (i for i, a in enumerate(self._accounts) if a.id == account_id), None
            )
            if index is None:
                return False
            self._accounts.pop(index)
            self._access.pop(account_id, None)
            self._account_locks.pop(account_id, None)
            if self._default_id == account_id:
                self._default_id = self._accounts[0].id if self._accounts else None
            self._persist_locked()

        try:
            self._vault.delete_master_token(account_id)
        except Exception as exc:
            log.warning("Could not delete stored credential for removed account: %s", exc)
        self._delete_web_profile_dir(account_id)
        self._emit("removed", account_id)
        return True

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _new_android_id() -> str:
        # 16 hex characters, matching the Android ID shape gpsoauth expects.
        return secrets.token_hex(8)
