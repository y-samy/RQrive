from __future__ import annotations

from pathlib import Path

import pytest

from RQrive.auth.errors import AuthError
from RQrive.auth.gpsoauth_client import AccessTokenResult, MasterTokenResult
from RQrive.auth.service import AuthService
from RQrive.storage.metadata import MetadataStore


class _MemoryVault:
    backend_label = "Memory test vault"

    def __init__(self) -> None:
        self.tokens: dict[str, str] = {}

    def has_master_token(self, account_id: str) -> bool:
        return account_id in self.tokens

    def load_master_token(self, account_id: str) -> str | None:
        return self.tokens.get(account_id)

    def store_master_token(self, account_id: str, token: str) -> None:
        self.tokens[account_id] = token

    def delete_master_token(self, account_id: str) -> None:
        self.tokens.pop(account_id, None)


class _FakeOAuth:
    def exchange_token(self, oauth_token: str, android_id: str) -> MasterTokenResult:
        return MasterTokenResult(master_token=f"master_{oauth_token}", email="user@example.com")

    def perform_oauth(self, email: str, master_token: str, android_id: str) -> AccessTokenResult:
        return AccessTokenResult(token="access_tok", expires_at=9999999999.0)


def _make_service(tmp_path: Path) -> tuple[AuthService, _MemoryVault]:
    store = MetadataStore(tmp_path / "accounts.json")
    vault = _MemoryVault()
    service = AuthService(
        store,
        vault,
        _FakeOAuth(),
        web_profiles_dir=tmp_path / "web_profiles",
    )
    return service, vault


def test_web_capability_validates_matching_email_and_persists(tmp_path: Path):
    service, _vault = _make_service(tmp_path)
    account = service.exchange_oauth_token("tok1")
    assert account.web_session_enabled is False

    # Mismatched email is rejected.
    with pytest.raises(AuthError, match="does not match"):
        service.set_web_session(account.id, email="other@example.com")
    assert service.get_account(account.id).web_session_enabled is False

    # Missing/invalid email is rejected.
    with pytest.raises(AuthError, match="Could not verify"):
        service.set_web_session(account.id, email="")

    # Matching email (case-insensitive) succeeds.
    updated = service.set_web_session(account.id, email="USER@example.com")
    assert updated.web_session_enabled is True
    assert updated.web_session_email == "user@example.com"


def test_clear_web_session_and_remove_account_delete_both(tmp_path: Path):
    service, vault = _make_service(tmp_path)
    account = service.exchange_oauth_token("tok2")
    service.set_web_session(account.id, email="user@example.com")

    profile_dir = service.web_profile_path(account.id)
    assert profile_dir is not None
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "Cookies").write_bytes(b"sqlite-data")

    assert service.clear_web_session(account.id) is True
    assert not profile_dir.exists()
    assert service.get_account(account.id).web_session_enabled is False

    # Re-create web profile and verify remove_account deletes both token & profile dir.
    service.set_web_session(account.id, email="user@example.com")
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "Cookies").write_bytes(b"sqlite-data-2")
    assert vault.has_master_token(account.id) is True

    assert service.remove_account(account.id) is True
    assert vault.has_master_token(account.id) is False
    assert not profile_dir.exists()
    assert service.get_account(account.id) is None
