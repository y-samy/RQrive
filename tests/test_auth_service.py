from __future__ import annotations

import json
from pathlib import Path

import pytest

from RQrive.auth.credentials import CredentialVault, MemoryCredentialBackend
from RQrive.auth.errors import AuthError, ReauthRequiredError, TokenRefreshError
from RQrive.auth.gpsoauth_client import AccessTokenResult, IdentityResult, MasterTokenResult
from RQrive.auth.models import AccountStatus
from RQrive.auth.service import AuthService
from RQrive.storage.metadata import (
    MetadataStore,
    account_id_for_email,
    account_id_for_identity,
)


class FakeOAuth:
    def __init__(self, clock):
        self.clock = clock
        self.exchange_map: dict[str, MasterTokenResult] = {}
        self.valid_masters: set[str] = set()
        self.mint_count = 0
        self.exchange_calls: list[tuple[str, str]] = []
        self.refresh_calls: list[tuple[str, str, str]] = []
        self.refresh_error: BaseException | None = None
        self.identity: IdentityResult | None = None
        self.identity_calls: list[str] = []

    def fetch_identity(self, access_token: str) -> IdentityResult | None:
        self.identity_calls.append(access_token)
        return self.identity

    def exchange_token(self, oauth_token: str, android_id: str) -> MasterTokenResult:
        self.exchange_calls.append((oauth_token, android_id))
        result = self.exchange_map.get(oauth_token)
        if result is None:
            raise AuthError("Google rejected the sign-in token.")
        return result

    def perform_oauth(self, email: str, master_token: str, android_id: str) -> AccessTokenResult:
        self.refresh_calls.append((email, master_token, android_id))
        if self.refresh_error is not None:
            raise self.refresh_error
        if master_token not in self.valid_masters:
            raise ReauthRequiredError("Google no longer accepts the stored credentials.")
        self.mint_count += 1
        return AccessTokenResult(token=f"access-{self.mint_count}", expires_at=self.clock[0] + 3300)


@pytest.fixture()
def auth_env(tmp_path: Path):
    clock = [1_000_000.0]
    vault = CredentialVault(MemoryCredentialBackend())
    oauth = FakeOAuth(clock)
    metadata = MetadataStore(tmp_path / "accounts.json")
    service = AuthService(metadata, vault, oauth, clock=lambda: clock[0])
    return service, metadata, vault, oauth, clock, tmp_path / "accounts.json"


def add_account(service, oauth, token, email, master, name="User"):
    oauth.exchange_map[token] = MasterTokenResult(
        email=email, master_token=master, display_name=name, avatar_url=f"https://example.com/{name}.png"
    )
    oauth.valid_masters.add(master)
    return service.exchange_oauth_token(token)


def test_exchange_adds_account_and_never_writes_secret(auth_env):
    service, metadata, vault, oauth, clock, accounts_file = auth_env
    record = add_account(service, oauth, "oauth-alice", "Alice@Example.com", "master-alice", "Alice")
    assert record.email == "Alice@Example.com"
    assert record.id == account_id_for_email("alice@example.com")
    assert record.display_name == "Alice"
    assert record.avatar_url == "https://example.com/Alice.png"
    assert len(record.android_id) == 16
    assert record.token_status == AccountStatus.READY.value
    assert service.default_account_id == record.id
    assert service.account_count() == 1
    assert service.credential_backend_label == "Session memory (not persisted)"

    # Master token is only in the vault; metadata file has no secrets.
    assert vault.load_master_token(record.id) == "master-alice"
    text = accounts_file.read_text(encoding="utf-8")
    assert "master-alice" not in text
    assert "oauth-alice" not in text
    assert "access-1" not in text
    data = json.loads(text)
    assert data["accounts"][0]["email"] == "Alice@Example.com"
    assert set(data["accounts"][0]) == {
        "id",
        "google_id",
        "email",
        "display_name",
        "avatar_url",
        "android_id",
        "token_status",
        "token_expires_at",
        "last_error",
        "last_refreshed_at",
        "web_session_enabled",
        "web_session_email",
        "created_at",
        "updated_at",
    }


def test_token_caching_and_force_refresh(auth_env):
    service, *_rest = auth_env
    oauth = _rest[2]
    clock = _rest[3]
    record = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    assert oauth.mint_count == 1  # validated during exchange
    assert service.get_access_token(record.id) == "access-1"
    assert oauth.mint_count == 1
    assert service.get_access_token(record.id, force_refresh=True) == "access-2"
    assert oauth.mint_count == 2

    # Near expiry triggers a lazy refresh in the background of the next call.
    clock[0] += 3300 - 299
    assert service.invalidate_access_token(record.id) is None
    assert service.get_access_token(record.id) == "access-3"
    assert oauth.mint_count == 3
    account = service.get_account(record.id)
    assert account.token_expires_at == clock[0] + 3300
    assert account.last_refreshed_at == clock[0]
    assert account.token_status == AccountStatus.READY.value


def test_multiple_accounts_default_and_removal(auth_env):
    service, _metadata, vault, oauth, _clock, accounts_file = auth_env
    alice = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice", "Alice")
    bob = add_account(service, oauth, "oauth-bob", "bob@example.com", "master-bob", "Bob")
    assert service.default_account_id == alice.id
    assert service.account_count() == 2
    assert [a.id for a in service.accounts()] == [alice.id, bob.id]

    assert service.set_default(bob.id) is True
    assert service.default_account_id == bob.id
    assert service.set_default("acct_missing") is False

    assert service.remove_account(bob.id) is True
    assert service.default_account_id == alice.id
    assert vault.load_master_token(bob.id) is None
    assert vault.load_master_token(alice.id) == "master-alice"
    assert service.remove_account(bob.id) is False
    assert service.remove_account(alice.id) is True
    assert service.default_account_id is None
    assert vault.load_master_token(alice.id) is None
    assert json.loads(accounts_file.read_text(encoding="utf-8"))["accounts"] == []


def test_exchange_updates_existing_account_and_keeps_android_id(auth_env):
    service, _metadata, vault, oauth, _clock, _file = auth_env
    first = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice", "Alice")
    oauth.exchange_map["oauth-alice-2"] = MasterTokenResult(
        email="ALICE@example.com", master_token="master-alice-2", display_name="Alice Cooper"
    )
    oauth.valid_masters.add("master-alice-2")
    updated = service.exchange_oauth_token("oauth-alice-2", replace_account_id=first.id)
    assert updated.id == first.id
    assert updated.android_id == first.android_id
    assert updated.display_name == "Alice Cooper"
    assert vault.load_master_token(first.id) == "master-alice-2"
    assert service.account_count() == 1
    # Existing device id is reused for re-authentication.
    assert oauth.exchange_calls[-1][1] == first.android_id

    # Re-authenticating an existing e-mail without an explicit id still merges
    # into the same account instead of creating a duplicate.
    oauth.exchange_map["oauth-alice-3"] = MasterTokenResult(
        email="alice@example.com", master_token="master-alice-3", display_name="Alice C."
    )
    oauth.valid_masters.add("master-alice-3")
    merged = service.exchange_oauth_token("oauth-alice-3")
    assert merged.id == first.id
    assert service.account_count() == 1
    assert vault.load_master_token(first.id) == "master-alice-3"


def test_reauthentication_with_missing_secret_sets_needs_reauth(auth_env):
    service, metadata, vault, oauth, _clock, _file = auth_env
    record = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    vault.delete_master_token(record.id)
    with pytest.raises(ReauthRequiredError):
        service.refresh_account(record.id)
    account = service.get_account(record.id)
    assert account.token_status == AccountStatus.NEEDS_REAUTH.value
    assert "Re-authenticate" in account.last_error or "re-authenticate" in account.last_error.lower()

    # A fresh AuthService marks accounts whose secret disappeared as needing reauth.
    reloaded = AuthService(metadata, CredentialVault(MemoryCredentialBackend()), oauth)
    assert reloaded.get_account(record.id).token_status == AccountStatus.NEEDS_REAUTH.value


def test_rejected_master_token_requires_reauth(auth_env):
    service, _metadata, _vault, oauth, _clock, _file = auth_env
    record = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    oauth.valid_masters.discard("master-alice")
    with pytest.raises(ReauthRequiredError):
        service.refresh_account(record.id)
    account = service.get_account(record.id)
    assert account.token_status == AccountStatus.NEEDS_REAUTH.value
    assert "Re-authenticate" in account.last_error


def test_transient_refresh_failure_keeps_secret_and_sets_error(auth_env):
    service, _metadata, vault, oauth, _clock, _file = auth_env
    record = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    oauth.refresh_error = TokenRefreshError("Could not reach Google.")
    with pytest.raises(TokenRefreshError):
        service.refresh_account(record.id)
    account = service.get_account(record.id)
    assert account.token_status == AccountStatus.ERROR.value
    assert "Could not reach Google" in account.last_error
    assert vault.load_master_token(record.id) == "master-alice"

    oauth.refresh_error = None
    assert service.refresh_account(record.id).startswith("access-")
    assert service.get_account(record.id).token_status == AccountStatus.READY.value
    assert service.get_account(record.id).last_error == ""


def test_exchange_failure_does_not_create_account(auth_env):
    service, _metadata, _vault, _oauth, _clock, _file = auth_env
    with pytest.raises(AuthError):
        service.exchange_oauth_token("unknown-oauth")
    assert service.account_count() == 0
    with pytest.raises(AuthError):
        service.exchange_oauth_token("   ")
    with pytest.raises(AuthError):
        service.exchange_oauth_token("oauth-x", replace_account_id="acct_missing")


def test_service_events_reach_listener(auth_env):
    service, _metadata, _vault, oauth, _clock, _file = auth_env
    events = []
    service.set_listener(lambda event: events.append((event.kind, event.account_id)))
    alice = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    assert ("added", alice.id) in events
    bob = add_account(service, oauth, "oauth-bob", "bob@example.com", "master-bob")
    service.set_default(bob.id)
    assert ("default_changed", bob.id) in events
    service.remove_account(bob.id)
    assert ("removed", bob.id) in events


def _identity(google_id, email, name="User", avatar=""):
    return IdentityResult(
        google_id=google_id, email=email, display_name=name, avatar_url=avatar
    )


def test_identity_id_merges_email_change_instead_of_duplicating(auth_env):
    service, _metadata, vault, oauth, _clock, _file = auth_env
    oauth.identity = _identity("google-alice-1", "alice@example.com", "Alice", "https://a/1.png")
    first = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice", "Alice")
    assert first.id == account_id_for_identity("google-alice-1")
    assert first.google_id == "google-alice-1"
    assert oauth.identity_calls  # identity fetched dynamically during sign-in

    # Same durable Google id with a new e-mail address and display name.
    oauth.identity = _identity(
        "google-alice-1", "alice.new@example.com", "Alice Cooper", "https://a/2.png"
    )
    second = add_account(service, oauth, "oauth-alice-2", "alice.new@example.com", "master-alice-2")
    assert second.id == first.id
    assert second.email == "alice.new@example.com"
    assert second.display_name == "Alice Cooper"
    assert second.avatar_url == "https://a/2.png"
    assert second.google_id == "google-alice-1"
    assert service.account_count() == 1
    assert vault.load_master_token(first.id) == "master-alice-2"


def test_reauth_same_google_account_with_changed_email_updates_original(auth_env):
    service, _metadata, vault, oauth, _clock, _file = auth_env
    oauth.identity = _identity("google-alice-2", "alice@example.com", "Alice")
    record = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    service.require_reauth(record.id, "Revoked from Google account")
    assert service.get_account(record.id).token_status == AccountStatus.NEEDS_REAUTH.value

    oauth.identity = _identity("google-alice-2", "renamed@example.com", "Alice Renamed")
    oauth.exchange_map["oauth-alice-new"] = MasterTokenResult(
        email="renamed@example.com", master_token="master-alice-new", display_name="Alice Renamed"
    )
    oauth.valid_masters.add("master-alice-new")
    updated = service.exchange_oauth_token("oauth-alice-new", replace_account_id=record.id)
    assert updated.id == record.id
    assert updated.email == "renamed@example.com"
    assert updated.token_status == AccountStatus.READY.value
    assert updated.last_error == ""
    assert service.account_count() == 1
    assert vault.load_master_token(record.id) == "master-alice-new"


def test_reauth_with_different_google_account_keeps_original_needing_reauth(auth_env):
    service, _metadata, vault, oauth, _clock, _file = auth_env
    oauth.identity = _identity("google-alice-3", "alice@example.com", "Alice")
    alice = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    service.require_reauth(alice.id, "Revoked")

    # The user signs in with a different Google account while re-authenticating.
    oauth.identity = _identity("google-bob-3", "bob@example.com", "Bob")
    oauth.exchange_map["oauth-bob-mis"] = MasterTokenResult(
        email="bob@example.com", master_token="master-bob", display_name="Bob"
    )
    oauth.valid_masters.add("master-bob")
    result = service.exchange_oauth_token("oauth-bob-mis", replace_account_id=alice.id)

    assert result.id != alice.id
    assert result.id == account_id_for_identity("google-bob-3")
    assert result.email == "bob@example.com"
    assert result.token_status == AccountStatus.READY.value
    original = service.get_account(alice.id)
    assert original is not None
    assert original.token_status == AccountStatus.NEEDS_REAUTH.value
    assert original.email == "alice@example.com"
    assert service.account_count() == 2
    assert vault.load_master_token(alice.id) == "master-alice"
    assert vault.load_master_token(result.id) == "master-bob"


def test_refresh_reconciles_identity_and_merges_duplicate_google_id(auth_env):
    service, metadata, vault, oauth, _clock, _file = auth_env
    # First sign-in had no identity available -> legacy e-mail-derived account.
    oauth.identity = None
    legacy = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-legacy")
    assert legacy.id == account_id_for_email("alice@example.com")
    assert legacy.google_id == ""

    # Refresh later retrieves the durable identity and profile details.
    oauth.identity = _identity("google-alice-4", "alice@example.com", "Alice From Drive", "https://a/9.png")
    assert service.refresh_account(legacy.id).startswith("access-")
    updated = service.get_account(legacy.id)
    assert updated.id == legacy.id
    assert updated.google_id == "google-alice-4"
    assert updated.display_name == "Alice From Drive"
    assert updated.avatar_url == "https://a/9.png"
    assert updated.token_status == AccountStatus.READY.value

    # A second legacy record later resolves to the same durable Google id and
    # is merged into the existing account instead of remaining a duplicate.
    oauth.identity = None
    legacy_dup = add_account(service, oauth, "oauth-alice-dup", "alias@example.com", "master-alias")
    assert service.account_count() == 2
    service._vault.store_master_token(legacy_dup.id, "master-alias")
    oauth.identity = _identity("google-alice-4", "alice@example.com", "Alice Merged", "https://a/10.png")
    service.refresh_account(legacy_dup.id)
    assert service.account_count() == 1
    survivor = service.get_account(legacy.id)
    assert survivor is not None
    assert survivor.google_id == "google-alice-4"
    assert survivor.email == "alice@example.com"
    assert service.get_account(legacy_dup.id) is None
    assert vault.load_master_token(legacy.id) == "master-alias"
    assert vault.load_master_token(legacy_dup.id) is None
    assert json.loads(Path(metadata.path).read_text(encoding="utf-8"))["accounts"][0]["id"] == legacy.id


def test_require_reauth_marks_status_and_emits_event(auth_env):
    service, _metadata, _vault, oauth, _clock, _file = auth_env
    record = add_account(service, oauth, "oauth-alice", "alice@example.com", "master-alice")
    events = []
    service.set_listener(lambda event: events.append((event.kind, event.account_id)))
    service.require_reauth(record.id, "Google rejected the access token")
    account = service.get_account(record.id)
    assert account.token_status == AccountStatus.NEEDS_REAUTH.value
    assert "Google rejected the access token" in account.last_error
    assert "Re-authenticate" in account.last_error
    assert ("updated", record.id) in events
