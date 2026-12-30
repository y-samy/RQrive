"""Authentication package: gpsoauth wrapper, AuthService, credential vault."""

from .errors import AuthError, CredentialBackendError, CredentialError, ReauthRequiredError, TokenRefreshError
from .models import AccountRecord, AccountStatus, AuthEvent
from .service import AuthService

__all__ = [
    "AccountRecord",
    "AccountStatus",
    "AuthError",
    "AuthEvent",
    "AuthService",
    "CredentialBackendError",
    "CredentialError",
    "ReauthRequiredError",
    "TokenRefreshError",
]
