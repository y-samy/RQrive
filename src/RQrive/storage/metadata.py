"""Persistence for non-secret account metadata.

The file layout is::

    {
      "version": 1,
      "default_account_id": "acct_...",
      "accounts": [{ "id": ..., "email": ..., "android_id": ... }]
    }

Only whitelisted, non-secret fields are written.  Secrets are handled by
:class:`RQrive.auth.credentials.CredentialVault`.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Any

from ..auth.models import AccountRecord
from .atomic import atomic_write_json, read_json

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1


def account_id_for_identity(identity: str) -> str:
    """Stable account id derived from the durable Google user id (or e-mail fallback)."""
    normalized = (identity or "").strip().lower()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return f"acct_{digest}"


def account_id_for_email(email: str) -> str:
    """Backwards-compatible id derivation for accounts created before Google IDs."""
    return account_id_for_identity(email)


class MetadataStore:
    """Thread-safe reader/writer for ``accounts.json`` (metadata only)."""

    def __init__(self, path: str | os.PathLike[str]):
        self._path = Path(path)
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> tuple[list[AccountRecord], str | None]:
        with self._lock:
            try:
                raw: Any = read_json(self._path)
            except FileNotFoundError:
                return [], None
            except (OSError, ValueError, TypeError) as exc:
                log.warning("Could not read account metadata from %s (%s)", self._path, exc)
                return [], None

        if not isinstance(raw, dict):
            return [], None

        accounts: list[AccountRecord] = []
        seen_ids: set[str] = set()
        seen_emails: set[str] = set()
        seen_google_ids: set[str] = set()
        raw_accounts = raw.get("accounts", [])
        if isinstance(raw_accounts, list):
            for item in raw_accounts:
                record = AccountRecord.from_metadata(item)
                if record is None:
                    continue
                email_key = record.email.lower()
                google_key = record.google_id.lower()
                if record.id in seen_ids or email_key in seen_emails:
                    continue
                if google_key and google_key in seen_google_ids:
                    continue
                seen_ids.add(record.id)
                seen_emails.add(email_key)
                if google_key:
                    seen_google_ids.add(google_key)
                accounts.append(record)

        default_id = raw.get("default_account_id")
        if not isinstance(default_id, str) or default_id not in seen_ids:
            default_id = accounts[0].id if accounts else None
        return accounts, default_id

    def save(self, accounts: list[AccountRecord], default_account_id: str | None) -> None:
        ids = {account.id for account in accounts}
        if default_account_id not in ids:
            default_account_id = accounts[0].id if accounts else None
        document = {
            "version": SCHEMA_VERSION,
            "default_account_id": default_account_id,
            "accounts": [account.to_metadata() for account in accounts],
        }
        with self._lock:
            atomic_write_json(self._path, document)
