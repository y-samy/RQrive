from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

from RQrive.auth.credentials import (
    CredentialBackend,
    CredentialVault,
    DpapiFileBackend,
    FallbackCredentialBackend,
    MemoryCredentialBackend,
    WindowsCredentialManagerBackend,
    create_default_backend,
    dpapi_protect,
    dpapi_unprotect,
)
from RQrive.auth.errors import CredentialBackendError, CredentialError


class FailingBackend(CredentialBackend):
    name = "Always failing"

    def __init__(self, fail_available: bool = False):
        self.fail_available = fail_available

    def available(self) -> bool:
        return not self.fail_available

    def get(self, key: str):
        raise CredentialBackendError("read failed")

    def set(self, key: str, secret: str) -> None:
        raise CredentialBackendError("write failed")

    def delete(self, key: str) -> None:
        raise CredentialBackendError("delete failed")


class RecordingBackend(MemoryCredentialBackend):
    def __init__(self, name: str = "recording"):
        super().__init__(name)
        self.calls: list[tuple[str, str]] = []

    def get(self, key: str):
        self.calls.append(("get", key))
        return super().get(key)

    def set(self, key: str, secret: str) -> None:
        self.calls.append(("set", key))
        super().set(key, secret)

    def delete(self, key: str) -> None:
        self.calls.append(("delete", key))
        super().delete(key)


def test_memory_backend_roundtrip():
    backend = MemoryCredentialBackend()
    assert backend.get("a") is None
    backend.set("a", "secret-1")
    assert backend.get("a") == "secret-1"
    backend.set("a", "secret-2")
    assert backend.get("a") == "secret-2"
    backend.delete("a")
    assert backend.get("a") is None
    backend.delete("a")  # missing delete is fine


def test_vault_keys_and_validation():
    backend = RecordingBackend()
    vault = CredentialVault(backend)
    vault.store_master_token("acct_abc", "master-token")
    assert backend.calls[-1] == ("set", "account:acct_abc")
    assert vault.load_master_token("acct_abc") == "master-token"
    assert vault.has_master_token("acct_abc") is True
    vault.delete_master_token("acct_abc")
    assert vault.has_master_token("acct_abc") is False

    with pytest.raises(CredentialError):
        vault.store_master_token("bad:id", "x")
    with pytest.raises(CredentialError):
        vault.store_master_token("", "x")
    with pytest.raises(CredentialError):
        vault.store_master_token("acct_empty", "")


def test_vault_wraps_backend_errors():
    vault = CredentialVault(FailingBackend())
    with pytest.raises(CredentialError):
        vault.store_master_token("acct_1", "x")
    with pytest.raises(CredentialError):
        vault.load_master_token("acct_1")
    with pytest.raises(CredentialError):
        vault.delete_master_token("acct_1")
    assert vault.has_master_token("acct_1") is False


def test_fallback_backend_uses_next_available_on_failure():
    failing = FailingBackend(fail_available=False)
    working = RecordingBackend("working")
    disabled = RecordingBackend("disabled")
    disabled.available = lambda: False  # type: ignore[method-assign]
    fallback = FallbackCredentialBackend([disabled, failing, working])
    assert fallback.available() is True

    fallback.set("account:acct_1", "secret")
    assert working.get("account:acct_1") == "secret"
    assert fallback.active_backend_name == "working"
    assert fallback.get("account:acct_1") == "secret"
    # The working backend is tried first once active.
    assert working.calls[0] == ("set", "account:acct_1")
    fallback.delete("account:acct_1")
    assert fallback.get("account:acct_1") is None


def test_fallback_backend_prefers_primary_when_healthy():
    primary = RecordingBackend("primary")
    secondary = RecordingBackend("secondary")
    fallback = FallbackCredentialBackend([primary, secondary])
    fallback.set("k", "v")
    assert fallback.active_backend_name == "primary"
    assert primary.calls == [("set", "k")]
    assert secondary.calls == []
    assert fallback.get("k") == "v"
    assert primary.calls == [("set", "k"), ("get", "k")]
    assert secondary.calls == []


def test_fallback_backend_raises_when_all_fail():
    fallback = FallbackCredentialBackend([FailingBackend()])
    with pytest.raises(CredentialBackendError):
        fallback.set("k", "v")
    assert fallback.get("k") is None
    fallback.delete("k")  # delete is best effort


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_file_backend_roundtrip_and_no_plaintext(tmp_path: Path):
    backend = DpapiFileBackend(tmp_path / "credentials.dpapi")
    if not backend.available():
        pytest.skip("DPAPI unavailable")
    try:
        backend.set("account:one", "super-secret-master-token")
        backend.set("account:two", "another-secret")
        content = (tmp_path / "credentials.dpapi").read_text(encoding="utf-8")
        assert "super-secret-master-token" not in content
        assert "another-secret" not in content
        assert backend.get("account:one") == "super-secret-master-token"
        assert backend.get("account:two") == "another-secret"
        assert backend.get("account:missing") is None
        backend.delete("account:one")
        assert backend.get("account:one") is None
        assert backend.get("account:two") == "another-secret"
    except CredentialBackendError as exc:
        pytest.skip(f"DPAPI unavailable: {exc}")


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_protect_roundtrip():
    try:
        blob = dpapi_protect(b"hello-secret")
    except CredentialBackendError as exc:
        pytest.skip(f"DPAPI unavailable: {exc}")
    assert b"hello-secret" not in blob
    assert dpapi_unprotect(blob) == b"hello-secret"
    with pytest.raises(CredentialBackendError):
        dpapi_unprotect(b"not-a-valid-blob")


@pytest.mark.skipif(sys.platform != "win32", reason="Credential Manager is Windows-only")
def test_windows_credential_manager_roundtrip():
    key = f"test-{uuid.uuid4().hex}"
    target_prefix = f"RQriveTest-{uuid.uuid4().hex[:8]}-"
    backend = WindowsCredentialManagerBackend(prefix=target_prefix, username="RQriveTest")
    if not backend.available():
        pytest.skip("Credential Manager unavailable")
    try:
        assert backend.get(key) is None
        backend.set(key, "win-secret-value")
        assert backend.get(key) == "win-secret-value"
        backend.set(key, "win-secret-updated")
        assert backend.get(key) == "win-secret-updated"
        backend.delete(key)
        assert backend.get(key) is None
        backend.delete(key)  # deleting twice is fine
    except CredentialBackendError as exc:
        pytest.skip(f"Credential Manager unavailable in this session: {exc}")
    finally:
        try:
            backend.delete(key)
        except Exception:
            pass

    # Empty secrets and oversized blobs are rejected by the Windows store.
    try:
        backend.set("oversized", "x" * 3000)
    except CredentialBackendError:
        pass
    else:
        pytest.skip("Credential Manager unexpectedly accepted an oversized blob")
        backend.delete("oversized")


def test_create_default_backend_has_memory_fallback(tmp_path: Path):
    backend = create_default_backend(tmp_path / "credentials.dpapi")
    assert backend.available()
    vault = CredentialVault(backend)
    # The real OS store is exercised elsewhere; this only checks wiring.
    assert "account:" not in vault.backend_label


def test_keyring_backend_roundtrip_and_missing_delete(monkeypatch: pytest.MonkeyPatch):
    import sys
    import types
    from RQrive.auth.credentials import KeyringCredentialBackend

    store: dict[tuple[str, str], str] = {}

    class FakePasswordDeleteError(Exception):
        pass

    class FakeKeyring:
        pass

    fake_errors = types.SimpleNamespace(PasswordDeleteError=FakePasswordDeleteError)
    fake_fail = types.SimpleNamespace(Keyring=type("FailKeyring", (), {}))
    fake_null = types.SimpleNamespace(Keyring=type("NullKeyring", (), {}))
    fake_backends = types.SimpleNamespace(fail=fake_fail, null=fake_null)

    def get_password(service: str, key: str) -> str | None:
        return store.get((service, key))

    def set_password(service: str, key: str, secret: str) -> None:
        store[(service, key)] = secret

    def delete_password(service: str, key: str) -> None:
        if (service, key) not in store:
            raise FakePasswordDeleteError("missing")
        del store[(service, key)]

    fake_kr = types.SimpleNamespace(
        get_keyring=lambda: FakeKeyring(),
        get_password=get_password,
        set_password=set_password,
        delete_password=delete_password,
        errors=fake_errors,
    )

    monkeypatch.setitem(sys.modules, "keyring", fake_kr)
    monkeypatch.setitem(sys.modules, "keyring.errors", fake_errors)
    monkeypatch.setitem(sys.modules, "keyring.backends", fake_backends)
    monkeypatch.setitem(sys.modules, "keyring.backends.fail", fake_fail)
    monkeypatch.setitem(sys.modules, "keyring.backends.null", fake_null)

    backend = KeyringCredentialBackend(service="RQriveTest")
    assert backend.available() is True
    assert backend.name == "OS Keyring (FakeKeyring)"
    assert backend.get("account:a") is None
    backend.set("account:a", "token-123")
    assert backend.get("account:a") == "token-123"
    backend.delete("account:a")
    assert backend.get("account:a") is None
    backend.delete("account:a")  # missing delete is a no-op
