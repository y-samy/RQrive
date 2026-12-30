"""Thin wrapper around ``gpsoauth``.

The wrapper is injectable (module + clock) so the authentication logic can
be unit tested without touching the network.  It never logs or embeds
tokens in exception messages.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

from .errors import AuthError, ReauthRequiredError, TokenRefreshError

log = logging.getLogger(__name__)

DRIVE_SCOPE = "oauth2:https://www.googleapis.com/auth/drive"
DRIVE_APP = "com.google.android.apps.docs"
CLIENT_SIG = "38918a453d07199354f8b19af05ec6562ced5788"

# Access token lifetime assumed when Google omits the Expiry field.
DEFAULT_ACCESS_TOKEN_TTL = 3300


@dataclass(frozen=True, slots=True)
class MasterTokenResult:
    email: str
    master_token: str
    display_name: str = ""
    avatar_url: str = ""


@dataclass(frozen=True, slots=True)
class AccessTokenResult:
    token: str
    expires_at: float


@dataclass(frozen=True, slots=True)
class IdentityResult:
    """Durable Google account identity fetched from Drive ``about``."""

    google_id: str
    email: str = ""
    display_name: str = ""
    avatar_url: str = ""


IDENTITY_URL = "https://www.googleapis.com/drive/v3/about"
IDENTITY_FIELDS = "user(permissionId,emailAddress,displayName,photoLink)"


def _error_text(response: Any) -> str:
    if isinstance(response, dict):
        for key in ("Error", "error", "ErrorDetail", "error_description"):
            value = response.get(key)
            if value:
                return str(value)
    return "Unknown authentication error"


def _is_network_error(exc: BaseException) -> bool:
    try:
        import requests

        return isinstance(exc, requests.RequestException)
    except Exception:  # pragma: no cover
        return False


class GpsoauthClient:
    """Real ``gpsoauth`` implementation of the OAuth operations we need."""

    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        module: Any | None = None,
        http_get: Callable[..., Any] | None = None,
    ):
        self._clock = clock
        self._module = module
        self._http_get = http_get

    def _gpsoauth(self) -> Any:
        if self._module is None:
            import gpsoauth  # imported lazily so tests can inject a fake

            self._module = gpsoauth
        return self._module

    def exchange_token(self, oauth_token: str, android_id: str) -> MasterTokenResult:
        """Exchange the browser ``oauth_token`` cookie for a master token."""
        try:
            response = self._gpsoauth().exchange_token("", oauth_token, android_id)
        except Exception as exc:
            if _is_network_error(exc):
                raise AuthError("Could not reach Google to exchange the sign-in token. Check your connection and try again.") from exc
            raise AuthError("Google sign-in token exchange failed.") from exc

        if not isinstance(response, dict) or not response.get("Token") or not response.get("Email"):
            message = _error_text(response)
            raise AuthError(f"Google rejected the sign-in token ({message}).")

        first = str(response.get("firstName") or "").strip()
        last = str(response.get("lastName") or "").strip()
        display_name = " ".join(part for part in (first, last) if part)
        if not display_name:
            display_name = str(response.get("PicasaUser") or "").strip()
        avatar_url = str(response.get("Photo") or response.get("photoUrl") or "").strip()
        return MasterTokenResult(
            email=str(response["Email"]).strip(),
            master_token=str(response["Token"]),
            display_name=display_name,
            avatar_url=avatar_url,
        )

    def perform_oauth(self, email: str, master_token: str, android_id: str) -> AccessTokenResult:
        """Mint a short-lived Drive access token from the master token."""
        try:
            response = self._gpsoauth().perform_oauth(
                email,
                master_token,
                android_id,
                DRIVE_SCOPE,
                app=DRIVE_APP,
                client_sig=CLIENT_SIG,
            )
        except Exception as exc:
            if _is_network_error(exc):
                raise TokenRefreshError(
                    "Could not reach Google to refresh the access token. Check your connection."
                ) from exc
            raise TokenRefreshError("Google token refresh failed unexpectedly.") from exc

        if not isinstance(response, dict) or not response.get("Auth"):
            message = _error_text(response)
            lowered = message.lower()
            if any(word in lowered for word in ("auth", "credential", "token", "expired", "revoked", "signin", "permission")):
                raise ReauthRequiredError(
                    "Google no longer accepts the stored credentials. Re-authenticate this account."
                )
            raise ReauthRequiredError(
                "Google did not issue an access token. Re-authenticate this account."
            )

        now = self._clock()
        expires_at = now + DEFAULT_ACCESS_TOKEN_TTL
        raw_expiry = response.get("Expiry")
        if raw_expiry is not None:
            try:
                parsed = float(raw_expiry)
                if parsed > now:
                    expires_at = parsed
                elif parsed > 1_000_000_000:  # already in the past
                    expires_at = parsed
            except (TypeError, ValueError):
                pass
        return AccessTokenResult(token=str(response["Auth"]), expires_at=float(expires_at))

    def fetch_identity(self, access_token: str) -> IdentityResult | None:
        """Dynamically fetch the durable Google user identity for an access token.

        Uses Drive ``about.user.permissionId`` (the stable account identifier
        shared across e-mail changes) plus current e-mail/display name/avatar.
        Returns ``None`` on any failure so a network hiccup never blocks a
        token refresh or a fresh sign-in; the next refresh retries.
        """
        token = (access_token or "").strip()
        if not token:
            return None
        getter = self._http_get
        if getter is None:
            import requests

            getter = requests.get
        response: Any = None
        try:
            response = getter(
                IDENTITY_URL,
                params={"fields": IDENTITY_FIELDS},
                headers={"Authorization": f"Bearer {token}"},
                timeout=(10.0, 20.0),
            )
            if int(getattr(response, "status_code", 0)) != 200:
                return None
            try:
                data = response.json()
            except Exception:
                return None
            if not isinstance(data, dict):
                return None
            user = data.get("user")
            if not isinstance(user, dict):
                return None
            google_id = str(user.get("permissionId") or "").strip()
            email = str(user.get("emailAddress") or "").strip()
            display_name = str(user.get("displayName") or "").strip()
            avatar_url = str(user.get("photoLink") or "").strip()
            if not google_id and not email:
                return None
            return IdentityResult(
                google_id=google_id,
                email=email,
                display_name=display_name,
                avatar_url=avatar_url,
            )
        except Exception as exc:
            log.debug("Could not fetch Google identity: %s", type(exc).__name__)
            return None
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
