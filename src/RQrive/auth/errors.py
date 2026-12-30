"""Authentication-related exception hierarchy."""

from __future__ import annotations


class AuthError(Exception):
    """Base class for authentication failures that can be shown to the user."""


class ReauthRequiredError(AuthError):
    """The stored credentials are missing or rejected; interactive sign-in is required."""


class TokenRefreshError(AuthError):
    """A transient failure while minting an access token (network, timeout, ...)."""


class CredentialError(Exception):
    """Raised when a credential backend cannot read or write a secret."""


class CredentialBackendError(CredentialError):
    """A single credential backend failed and the vault should try the next one."""
