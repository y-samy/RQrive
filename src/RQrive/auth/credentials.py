"""OS-aided credential storage for Google master tokens.

Design
------
``CredentialBackend`` is the small interface every store implements.  The
default chain is:

1. **OS Keyring** (``keyring``) - cross-platform native credential store
   (Windows Credential Manager, macOS Keychain, Linux SecretService/KWallet).
   Primary store.
2. **DPAPI encrypted file** (Windows) - used automatically if the OS keyring is
   unavailable or rejects the secret (for example, blob size limits).  The
   file only ever contains DPAPI ciphertext, never a plaintext token.
3. **Session memory** - last-resort, non-persistent store so the application
   remains usable for the current session (the UI clearly reports this).

Raw tokens are never written to ``accounts.json``, settings, or logs.
"""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import sys
import threading
from abc import ABC, abstractmethod
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .errors import CredentialBackendError, CredentialError

log = logging.getLogger(__name__)

_DPAPI_ENTROPY = b"RQrive/credentials/v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168
_CREDENTIAL_BLOB_LIMIT = 5 * 512  # generic credential limit on Windows


class CredentialBackend(ABC):
    """Interface for a single secret store."""

    name: str = "Credential backend"

    def available(self) -> bool:
        return True

    @abstractmethod
    def get(self, key: str) -> str | None:
        """Return the secret for ``key`` or ``None`` when it does not exist."""

    @abstractmethod
    def set(self, key: str, secret: str) -> None:
        """Store (or replace) ``secret`` under ``key``."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete ``key``; deleting a missing key is not an error."""


class MemoryCredentialBackend(CredentialBackend):
    """In-memory backend for tests and the non-persistent session fallback."""

    def __init__(self, name: str = "Session memory (not persisted)"):
        self.name = name
        self._items: dict[str, str] = {}
        self._lock = threading.RLock()

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._items.get(key)

    def set(self, key: str, secret: str) -> None:
        with self._lock:
            self._items[key] = secret

    def delete(self, key: str) -> None:
        with self._lock:
            self._items.pop(key, None)


# ---------------------------------------------------------------------------
# Cross-platform OS keyring (pypi/keyring)
# ---------------------------------------------------------------------------


class KeyringCredentialBackend(CredentialBackend):
    """Cross-platform OS credential store powered by ``keyring``."""

    def __init__(self, service: str = "RQrive"):
        self._service = service
        self._keyring: Any | None = None
        self._errors: Any | None = None
        self._backend_name = "OS Keyring"
        self._available = False
        try:
            import keyring
            import keyring.errors
            from keyring.backends import fail, null

            backend = keyring.get_keyring()
            self._keyring = keyring
            self._errors = keyring.errors
            if isinstance(backend, (fail.Keyring, null.Keyring)):
                self._available = False
                self._backend_name = "OS Keyring (unavailable)"
            else:
                self._available = True
                self._backend_name = f"OS Keyring ({type(backend).__name__})"
        except Exception as exc:  # pragma: no cover - depends on OS / package
            log.warning("keyring backend unavailable: %s", exc)
            self._available = False

    @property
    def name(self) -> str:  # type: ignore[override]
        return self._backend_name

    def available(self) -> bool:
        return self._available and self._keyring is not None

    def get(self, key: str) -> str | None:
        if not self.available() or self._keyring is None:
            raise CredentialBackendError("OS keyring is unavailable")
        try:
            return self._keyring.get_password(self._service, key)
        except Exception as exc:
            raise CredentialBackendError(f"Keyring read failed for {key!r}: {exc}") from exc

    def set(self, key: str, secret: str) -> None:
        if not self.available() or self._keyring is None:
            raise CredentialBackendError("OS keyring is unavailable")
        try:
            self._keyring.set_password(self._service, key, secret)
        except Exception as exc:
            raise CredentialBackendError(f"Keyring write failed for {key!r}: {exc}") from exc

    def delete(self, key: str) -> None:
        if not self.available() or self._keyring is None:
            raise CredentialBackendError("OS keyring is unavailable")
        try:
            self._keyring.delete_password(self._service, key)
        except Exception as exc:
            if self._errors is not None and isinstance(exc, self._errors.PasswordDeleteError):
                return
            raise CredentialBackendError(f"Keyring delete failed for {key!r}: {exc}") from exc


# ---------------------------------------------------------------------------
# Windows Credential Manager (legacy direct ctypes backend)
# ---------------------------------------------------------------------------


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _load_advapi32() -> Any:
    if sys.platform != "win32":
        raise CredentialBackendError("Windows Credential Manager is only available on Windows")
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    advapi32.CredWriteW.restype = wintypes.BOOL
    advapi32.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
    ]
    advapi32.CredReadW.restype = wintypes.BOOL
    advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    advapi32.CredDeleteW.restype = wintypes.BOOL
    advapi32.CredFree.argtypes = [ctypes.c_void_p]
    advapi32.CredFree.restype = None
    return advapi32


class WindowsCredentialManagerBackend(CredentialBackend):
    """Windows Credential Manager generic credentials (per-user Windows vault)."""

    name = "Windows Credential Manager"

    def __init__(self, prefix: str = "RQrive/", username: str = "RQrive"):
        self._prefix = prefix
        self._username = username
        self._advapi32: Any | None = None
        self._load_error: str | None = None
        if sys.platform == "win32":
            try:
                self._advapi32 = _load_advapi32()
            except Exception as exc:  # pragma: no cover - defensive
                self._load_error = str(exc)

    def available(self) -> bool:
        return self._advapi32 is not None

    def _api(self) -> Any:
        if self._advapi32 is None:
            raise CredentialBackendError(
                self._load_error or "Windows Credential Manager is unavailable"
            )
        return self._advapi32

    def _target(self, key: str) -> str:
        return f"{self._prefix}{key}"

    def get(self, key: str) -> str | None:
        api = self._api()
        target = self._target(key)
        cred_ptr = ctypes.POINTER(_CREDENTIALW)()
        if not api.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(cred_ptr)):
            error = ctypes.get_last_error()
            if error == _ERROR_NOT_FOUND:
                return None
            raise CredentialBackendError(
                f"Credential Manager read failed for {key!r} (Windows error {error})"
            )
        try:
            credential = cred_ptr.contents
            size = int(credential.CredentialBlobSize)
            if size == 0 or not credential.CredentialBlob:
                return ""
            raw = ctypes.string_at(credential.CredentialBlob, size)
            return raw.decode("utf-8")
        finally:
            api.CredFree(ctypes.cast(cred_ptr, ctypes.c_void_p))

    def set(self, key: str, secret: str) -> None:
        api = self._api()
        encoded = secret.encode("utf-8")
        if len(encoded) > _CREDENTIAL_BLOB_LIMIT:
            raise CredentialBackendError(
                f"Secret is too large for Credential Manager ({len(encoded)} bytes)"
            )
        blob = (ctypes.c_ubyte * len(encoded)).from_buffer_copy(encoded)
        credential = _CREDENTIALW()
        credential.Flags = 0
        credential.Type = _CRED_TYPE_GENERIC
        credential.TargetName = self._target(key)
        credential.Comment = "RQrive Google account credential"
        credential.CredentialBlobSize = len(encoded)
        credential.CredentialBlob = blob
        credential.Persist = _CRED_PERSIST_LOCAL_MACHINE
        credential.AttributeCount = 0
        credential.Attributes = None
        credential.TargetAlias = None
        credential.UserName = self._username
        if not api.CredWriteW(ctypes.byref(credential), 0):
            error = ctypes.get_last_error()
            raise CredentialBackendError(
                f"Credential Manager write failed for {key!r} (Windows error {error})"
            )

    def delete(self, key: str) -> None:
        api = self._api()
        if not api.CredDeleteW(self._target(key), _CRED_TYPE_GENERIC, 0):
            error = ctypes.get_last_error()
            if error != _ERROR_NOT_FOUND:
                raise CredentialBackendError(
                    f"Credential Manager delete failed for {key!r} (Windows error {error})"
                )


# ---------------------------------------------------------------------------
# DPAPI encrypted file fallback
# ---------------------------------------------------------------------------


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _load_crypt32() -> Any:
    if sys.platform != "win32":
        raise CredentialBackendError("DPAPI is only available on Windows")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    return crypt32


def _dpapi_transform(data: bytes, protect: bool, entropy: bytes | None = None) -> bytes:
    """Encrypt/decrypt bytes for the current Windows user with DPAPI."""
    crypt32 = _load_crypt32()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    data_buffer = ctypes.create_string_buffer(data, max(len(data), 1))
    in_blob = _DATA_BLOB(
        len(data), ctypes.cast(data_buffer, ctypes.POINTER(ctypes.c_char))
    )
    entropy_buffer = None
    entropy_blob = None
    entropy_ptr = None
    if entropy:
        entropy_buffer = ctypes.create_string_buffer(entropy, len(entropy))
        entropy_blob = _DATA_BLOB(
            len(entropy), ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char))
        )
        entropy_ptr = ctypes.byref(entropy_blob)
    out_blob = _DATA_BLOB()
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "RQrive credential",
            entropy_ptr,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            entropy_ptr,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
    if not ok:
        raise CredentialBackendError(
            f"DPAPI {'protect' if protect else 'unprotect'} failed (Windows error {ctypes.get_last_error()})"
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def dpapi_protect(data: bytes, entropy: bytes | None = _DPAPI_ENTROPY) -> bytes:
    return _dpapi_transform(data, True, entropy)


def dpapi_unprotect(blob: bytes, entropy: bytes | None = _DPAPI_ENTROPY) -> bytes:
    return _dpapi_transform(blob, False, entropy)


class DpapiFileBackend(CredentialBackend):
    """Fallback backend storing DPAPI-encrypted values in one binary-safe JSON file."""

    name = "DPAPI-encrypted file"

    def __init__(self, path: str | os.PathLike[str], entropy: bytes | None = _DPAPI_ENTROPY):
        self._path = Path(path)
        self._entropy = entropy
        self._lock = threading.RLock()
        self._crypt32_ok = sys.platform == "win32"

    def available(self) -> bool:
        return self._crypt32_ok

    def _read_items(self) -> dict[str, str]:
        try:
            with self._path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("Could not read encrypted credential fallback file")
            return {}
        items = data.get("items", {}) if isinstance(data, dict) else {}
        if not isinstance(items, dict):
            return {}
        return {str(k): v for k, v in items.items() if isinstance(v, str)}

    def _write_items(self, items: dict[str, str]) -> None:
        from ..storage.atomic import atomic_write_json

        atomic_write_json(self._path, {"version": 1, "items": items})

    def get(self, key: str) -> str | None:
        if not self.available():
            raise CredentialBackendError("DPAPI is not available on this platform")
        with self._lock:
            encoded = self._read_items().get(key)
        if encoded is None:
            return None
        try:
            blob = base64.b64decode(encoded.encode("ascii"))
            return dpapi_unprotect(blob, self._entropy).decode("utf-8")
        except Exception as exc:
            log.warning("Could not decrypt credential for %r: %s", key, exc)
            return None

    def set(self, key: str, secret: str) -> None:
        if not self.available():
            raise CredentialBackendError("DPAPI is not available on this platform")
        blob = dpapi_protect(secret.encode("utf-8"), self._entropy)
        encoded = base64.b64encode(blob).decode("ascii")
        with self._lock:
            items = self._read_items()
            items[key] = encoded
            self._write_items(items)

    def delete(self, key: str) -> None:
        if not self.available():
            raise CredentialBackendError("DPAPI is not available on this platform")
        with self._lock:
            items = self._read_items()
            if key in items:
                del items[key]
                self._write_items(items)


# ---------------------------------------------------------------------------
# Fallback chain + vault
# ---------------------------------------------------------------------------


class FallbackCredentialBackend(CredentialBackend):
    """Tries backends in priority order, falling through on backend errors."""

    name = "Fallback credential chain"

    def __init__(self, backends: list[CredentialBackend]):
        if not backends:
            raise ValueError("At least one credential backend is required")
        self._backends = list(backends)
        self._active: CredentialBackend | None = None
        self._lock = threading.RLock()

    @property
    def backends(self) -> list[CredentialBackend]:
        return list(self._backends)

    def available(self) -> bool:
        return any(backend.available() for backend in self._backends)

    def _candidates(self) -> list[CredentialBackend]:
        with self._lock:
            active = self._active
        ordered = [b for b in self._backends if b.available()]
        if active is not None and active in ordered:
            ordered.remove(active)
            ordered.insert(0, active)
        return ordered

    def get(self, key: str) -> str | None:
        for backend in self._candidates():
            try:
                secret = backend.get(key)
            except CredentialBackendError as exc:
                log.warning("Credential backend %s failed on read: %s", backend.name, exc)
                continue
            except Exception as exc:  # pragma: no cover - defensive
                log.warning("Credential backend %s raised on read: %s", backend.name, exc)
                continue
            if secret is not None:
                with self._lock:
                    self._active = backend
                return secret
        return None

    def set(self, key: str, secret: str) -> None:
        errors: list[str] = []
        candidates = self._candidates()
        if not candidates:
            candidates = [b for b in self._backends if b.available()]
        for backend in candidates:
            try:
                backend.set(key, secret)
            except CredentialBackendError as exc:
                errors.append(f"{backend.name}: {exc}")
                log.warning("Credential backend %s failed on write: %s", backend.name, exc)
                continue
            except Exception as exc:  # pragma: no cover - defensive
                errors.append(f"{backend.name}: {exc}")
                log.warning("Credential backend %s raised on write: %s", backend.name, exc)
                continue
            with self._lock:
                self._active = backend
            return
        raise CredentialBackendError(
            "No credential backend could store the secret"
            + (f" ({'; '.join(errors)})" if errors else "")
        )

    def delete(self, key: str) -> None:
        for backend in self._backends:
            if not backend.available():
                continue
            try:
                backend.delete(key)
            except Exception as exc:  # deletion is best effort across the chain
                log.warning("Credential backend %s failed on delete: %s", backend.name, exc)

    @property
    def active_backend_name(self) -> str:
        with self._lock:
            active = self._active
        if active is not None:
            return active.name
        for backend in self._backends:
            if backend.available():
                return backend.name
        return "Unavailable"


class CredentialVault:
    """High-level, account-keyed secret store used by ``AuthService``."""

    KEY_PREFIX = "account:"

    def __init__(self, backend: CredentialBackend):
        self._backend = backend

    @property
    def backend(self) -> CredentialBackend:
        return self._backend

    @property
    def backend_label(self) -> str:
        if isinstance(self._backend, FallbackCredentialBackend):
            return self._backend.active_backend_name
        return self._backend.name

    @classmethod
    def _key(cls, account_id: str) -> str:
        if not account_id or ":" in account_id:
            raise CredentialError("Invalid account identifier")
        return f"{cls.KEY_PREFIX}{account_id}"

    def store_master_token(self, account_id: str, token: str) -> None:
        if not token:
            raise CredentialError("Refusing to store an empty token")
        try:
            self._backend.set(self._key(account_id), token)
        except CredentialError:
            raise
        except Exception as exc:
            raise CredentialError("Could not store credentials in the OS store") from exc

    def load_master_token(self, account_id: str) -> str | None:
        try:
            return self._backend.get(self._key(account_id))
        except CredentialError:
            raise
        except Exception as exc:
            raise CredentialError("Could not read credentials from the OS store") from exc

    def delete_master_token(self, account_id: str) -> None:
        try:
            self._backend.delete(self._key(account_id))
        except CredentialError:
            raise
        except Exception as exc:
            raise CredentialError("Could not delete credentials from the OS store") from exc

    def has_master_token(self, account_id: str) -> bool:
        try:
            return bool(self.load_master_token(account_id))
        except CredentialError:
            return False


def create_default_backend(fallback_file: str | os.PathLike[str]) -> CredentialBackend:
    """Build the platform-appropriate backend chain."""
    backends: list[CredentialBackend] = [KeyringCredentialBackend()]
    if sys.platform == "win32":
        backends.append(DpapiFileBackend(fallback_file))
    backends.append(MemoryCredentialBackend())
    return FallbackCredentialBackend(backends)


def create_default_vault(fallback_file: str | os.PathLike[str]) -> CredentialVault:
    return CredentialVault(create_default_backend(fallback_file))
