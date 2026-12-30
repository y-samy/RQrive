"""Account metadata models.

``AccountRecord`` only describes *non-secret* metadata.  Master tokens and
access tokens never live on this object and therefore can never leak into
``accounts.json`` or the debugger representation.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any


class AccountStatus(str, Enum):
    READY = "ready"
    REFRESHING = "refreshing"
    NEEDS_REAUTH = "needs_reauth"
    ERROR = "error"


PERSISTED_STATUSES = {
    AccountStatus.READY.value,
    AccountStatus.NEEDS_REAUTH.value,
    AccountStatus.ERROR.value,
}

# Whitelisted metadata keys.  Nothing else is ever written to disk.
METADATA_FIELDS = (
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
)


@dataclass(slots=True)
class AccountRecord:
    id: str
    email: str
    google_id: str = ""
    display_name: str = ""
    avatar_url: str = ""
    android_id: str = ""
    token_status: str = AccountStatus.READY.value
    token_expires_at: float = 0.0
    last_error: str = ""
    last_refreshed_at: float = 0.0
    web_session_enabled: bool = False
    web_session_email: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0

    def copy(self) -> "AccountRecord":
        return replace(self)

    def to_metadata(self) -> dict[str, Any]:
        """Non-secret representation suitable for ``accounts.json``."""
        data = {name: getattr(self, name) for name in METADATA_FIELDS}
        # Never persist the transient "refreshing" state.
        if data["token_status"] == AccountStatus.REFRESHING.value:
            data["token_status"] = AccountStatus.READY.value
        return data

    def to_public_dict(self) -> dict[str, Any]:
        return self.to_metadata()

    @classmethod
    def from_metadata(cls, data: Any) -> "AccountRecord | None":
        if not isinstance(data, dict):
            return None
        account_id = data.get("id")
        email = data.get("email")
        if not isinstance(account_id, str) or not account_id:
            return None
        if not isinstance(email, str) or not email:
            return None

        def _text(key: str) -> str:
            value = data.get(key, "")
            return value if isinstance(value, str) else ""

        def _number(key: str) -> float:
            value = data.get(key, 0)
            if isinstance(value, bool):
                return 0.0
            try:
                return float(value)
            except (TypeError, ValueError):
                return 0.0

        status = data.get("token_status", AccountStatus.READY.value)
        if status not in PERSISTED_STATUSES:
            status = AccountStatus.READY.value

        return cls(
            id=account_id,
            email=email,
            google_id=_text("google_id"),
            display_name=_text("display_name"),
            avatar_url=_text("avatar_url"),
            android_id=_text("android_id"),
            token_status=status,
            token_expires_at=_number("token_expires_at"),
            last_error=_text("last_error"),
            last_refreshed_at=_number("last_refreshed_at"),
            web_session_enabled=bool(data.get("web_session_enabled", False)),
            web_session_email=_text("web_session_email"),
            created_at=_number("created_at"),
            updated_at=_number("updated_at"),
        )


@dataclass(frozen=True, slots=True)
class AuthEvent:
    kind: str  # "updated" | "added" | "removed" | "default_changed"
    account_id: str | None = None


@dataclass(frozen=True, slots=True)
class AccountMetadataDocument:
    accounts: list[AccountRecord] = field(default_factory=list)
    default_account_id: str | None = None
