"""Google Drive HTTP client used by the download engine.

* Metadata + media downloads use the same internal v2 endpoints the original
  RQrive application used, which return read-only shared files as-is.
* Folder listing uses the public Drive v3 API (covered by the same ``drive``
  OAuth scope).
* Every request asks ``AuthService`` for a valid access token.  Tokens are
  refreshed lazily when near expiry and forced on HTTP 401, which is what
  keeps very large folder downloads alive when an access token expires.
* 429 / 5xx / rate-limit 403 responses are retried with ``Retry-After``
  awareness and exponential backoff.  ``abort`` callbacks let pause/cancel
  interrupt retry sleeps.
"""

from __future__ import annotations

import json
import logging
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import requests

from ..auth.errors import AuthError, ReauthRequiredError, TokenRefreshError
from .errors import (
    DownloadAborted,
    DriveApiError,
    PermanentDriveError,
    RateLimitError,
    TransientDriveError,
)
from .models import FOLDER_MIME, DriveItem

log = logging.getLogger(__name__)

V2_FILE_URL = "https://www.googleapis.com/drive/v2internal/files/{item_id}"
V2_DOWNLOAD_URL = "https://www.googleapis.com/download/drive/v2internal/files/{item_id}?alt=media"
V3_FILES_URL = "https://www.googleapis.com/drive/v3/files"
V3_FILE_URL = "https://www.googleapis.com/drive/v3/files/{item_id}"

V2_FIELDS = "id,title,mimeType,fileSize,downloadUrl,md5Checksum,modifiedDate,resourceKey"
V3_FIELDS = "id,name,mimeType,size,md5Checksum,modifiedTime,resourceKey,shortcutDetails(targetId,targetMimeType)"
V3_INSPECT_FIELDS = (
    "id,name,mimeType,size,md5Checksum,createdTime,modifiedTime,description,webViewLink,"
    "shared,starred,owners(displayName,emailAddress,me),"
    "permissions(id,type,role,emailAddress,displayName,domain,allowFileDiscovery,deleted),"
    "shortcutDetails(targetId,targetMimeType)"
)
V3_LIST_FIELDS = f"nextPageToken,files({V3_FIELDS})"

_RETRYABLE_403_REASONS = {
    "rateLimitExceeded",
    "userRateLimitExceeded",
    "sharingRateLimitExceeded",
    "dailyLimitExceeded",
    "backendError",
}
_RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}

AbortFn = Callable[[], bool]


def _header(response: Any, name: str) -> str | None:
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get(name)
        if value is not None:
            return str(value)
    except Exception:
        pass
    lowered = name.lower()
    try:
        for key, value in headers.items():
            if str(key).lower() == lowered:
                return str(value)
    except Exception:
        pass
    return None


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Parse a Retry-After header (delta seconds or HTTP date) into seconds."""
    if not value:
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            target = parsedate_to_datetime(text)
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            base = time.time() if now is None else now
            seconds = target.timestamp() - base
        except (TypeError, ValueError, IndexError):
            return None
    if seconds != seconds:  # NaN
        return None
    return max(0.0, min(seconds, 3600.0))


def _parse_json(response: Any) -> dict[str, Any]:
    try:
        data = response.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _error_details(response: Any) -> tuple[str, str | None]:
    data = _parse_json(response)
    error = data.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or "Google Drive request failed.")
        reason: str | None = None
        errors = error.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            reason = errors[0].get("reason")
        if reason is None:
            reason = error.get("status")
        return message, str(reason) if reason else None
    if isinstance(error, str):
        return error, None
    return "Google Drive request failed.", None


def _parse_size(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        size = int(value)
    except (TypeError, ValueError):
        return None
    return size if size >= 0 else None


class DriveClient:
    def __init__(
        self,
        auth_service: Any,
        account_id: str,
        session: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        max_retries: int = 5,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        timeout: tuple[float, float] = (15.0, 60.0),
        user_agent: str = "RQrive/0.2",
    ):
        self._auth = auth_service
        self._account_id = account_id
        self._session = session if session is not None else requests.Session()
        self._sleep = sleep
        self._clock = clock
        self._max_retries = max(0, int(max_retries))
        self._base_delay = float(base_delay)
        self._max_delay = float(max_delay)
        self._timeout = timeout
        self._user_agent = user_agent
        headers = getattr(self._session, "headers", None)
        if headers is not None:
            try:
                headers.setdefault("User-Agent", user_agent)
            except Exception:
                pass

    # ------------------------------------------------------------- plumbing
    def _mark_reauth(self, message: str) -> None:
        """Record a revoked/rejected credential on the shared auth service.

        Called when a freshly minted access token is still rejected (for
        example after the user revoked access from their Google Account or a
        password/device change).  Keeping this inside the auth service lets the
        Accounts model show the "Sign-in required" indicator and lets the user
        re-login without losing downloads or settings.
        """
        notifier = getattr(self._auth, "require_reauth", None)
        if callable(notifier):
            try:
                notifier(self._account_id, message)
            except Exception:  # pragma: no cover - never mask the auth failure
                log.debug("Could not mark account as requiring re-authentication", exc_info=True)

    def _get_token(self, force_refresh: bool = False) -> str:
        return self._auth.get_access_token(self._account_id, force_refresh=force_refresh)

    @staticmethod
    def _check_abort(abort: AbortFn | None) -> None:
        if abort is not None and abort():
            raise DownloadAborted("Operation aborted by user")

    def _interruptible_sleep(self, seconds: float, abort: AbortFn | None) -> None:
        if seconds <= 0:
            self._check_abort(abort)
            return
        if abort is None:
            self._sleep(seconds)
            return
        deadline = self._clock() + seconds
        while True:
            self._check_abort(abort)
            remaining = deadline - self._clock()
            if remaining <= 0:
                return
            self._sleep(min(0.1, remaining))

    def _backoff_delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return max(0.0, min(self._max_delay, retry_after)) if self._max_delay else max(0.0, retry_after)
        base = min(self._max_delay, self._base_delay * (2 ** attempt))
        return base * random.uniform(0.75, 1.0)

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        stream: bool = False,
        abort: AbortFn | None = None,
    ) -> Any:
        refreshed = False
        attempt = 0
        while True:
            self._check_abort(abort)
            try:
                token = self._get_token(force_refresh=False)
            except ReauthRequiredError:
                raise
            except TokenRefreshError:
                raise
            request_headers = dict(headers or {})
            request_headers["Authorization"] = f"Bearer {token}"
            try:
                response = self._session.request(
                    method,
                    url,
                    params=params,
                    headers=request_headers,
                    stream=stream,
                    timeout=self._timeout,
                )
            except requests.RequestException as exc:
                if attempt >= self._max_retries:
                    raise TransientDriveError(
                        "Network error while contacting Google Drive. Check your connection."
                    ) from exc
                delay = self._backoff_delay(attempt)
                attempt += 1
                self._interruptible_sleep(delay, abort)
                continue

            status = int(getattr(response, "status_code", 0))

            if status == 401:
                self._close_quietly(response)
                if refreshed:
                    message = "Google rejected the access token. Re-authenticate this account."
                    self._mark_reauth(message)
                    raise ReauthRequiredError(message)
                refreshed = True
                self._auth.invalidate_access_token(self._account_id)
                try:
                    self._get_token(force_refresh=True)
                except ReauthRequiredError:
                    raise
                except TokenRefreshError:
                    raise
                continue

            if status == 403:
                message, reason = _error_details(response)
                if reason in _RETRYABLE_403_REASONS:
                    retry_after = parse_retry_after(_header(response, "Retry-After"))
                    self._close_quietly(response)
                    if attempt >= self._max_retries:
                        raise RateLimitError(
                            message or "Google Drive rate limit reached.",
                            status_code=403,
                            reason=reason,
                            retry_after=retry_after,
                        )
                    delay = self._backoff_delay(attempt, retry_after)
                    attempt += 1
                    self._interruptible_sleep(delay, abort)
                    continue
                self._close_quietly(response)
                raise PermanentDriveError(message, status_code=status, reason=reason)

            if status in _RETRYABLE_STATUSES:
                retry_after = parse_retry_after(_header(response, "Retry-After"))
                if status == 429 and attempt >= self._max_retries:
                    message, reason = _error_details(response)
                    self._close_quietly(response)
                    raise RateLimitError(
                        message or "Google Drive rate limit reached.",
                        status_code=429,
                        reason=reason or "rateLimitExceeded",
                        retry_after=retry_after,
                    )
                self._close_quietly(response)
                if attempt >= self._max_retries:
                    raise TransientDriveError(
                        f"Google Drive is temporarily unavailable (HTTP {status})."
                    )
                delay = self._backoff_delay(attempt, retry_after)
                attempt += 1
                self._interruptible_sleep(delay, abort)
                continue

            if status >= 400:
                message, reason = _error_details(response)
                self._close_quietly(response)
                if status == 404:
                    message = "The file or folder was not found, or this account cannot access it."
                elif status == 416:
                    message = "Requested byte range is not satisfiable."
                raise PermanentDriveError(message, status_code=status, reason=reason)

            return response

    @staticmethod
    def _close_quietly(response: Any) -> None:
        try:
            response.close()
        except Exception:
            pass

    # ------------------------------------------------------------ metadata
    def get_metadata(self, item_id: str, abort: AbortFn | None = None) -> DriveItem:
        try:
            response = self._request(
                "GET",
                V2_FILE_URL.format(item_id=item_id),
                params={"supportsAllDrives": "true", "fields": V2_FIELDS},
                abort=abort,
            )
            data = _parse_json(response)
            self._close_quietly(response)
            item = self._item_from_v2(data, item_id)
            if not item.is_shortcut or item.shortcut_target_id:
                return item
            # v2internal does not expose shortcutDetails; fall through to v3.
        except PermanentDriveError as exc:
            if exc.status_code not in (400, 404):
                raise
            log.info("v2internal metadata unavailable (%s); falling back to Drive v3", exc.status_code)
        else:
            log.info("Shortcut metadata incomplete; falling back to Drive v3")

        response = self._request(
            "GET",
            V3_FILE_URL.format(item_id=item_id),
            params={"supportsAllDrives": "true", "fields": V3_FIELDS},
            abort=abort,
        )
        data = _parse_json(response)
        self._close_quietly(response)
        return self._item_from_v3(data, item_id)

    def get_inspect_details(self, item_id: str, abort: AbortFn | None = None) -> dict[str, Any]:
        """Fetch API-backed file details and permission entries for Inspect."""
        response = self._request(
            "GET",
            V3_FILE_URL.format(item_id=item_id),
            params={"supportsAllDrives": "true", "fields": V3_INSPECT_FIELDS},
            abort=abort,
        )
        data = _parse_json(response)
        self._close_quietly(response)
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _shortcut_fields(data: dict[str, Any]) -> tuple[str, str]:
        details = data.get("shortcutDetails")
        if not isinstance(details, dict):
            return "", ""
        return (
            str(details.get("targetId") or ""),
            str(details.get("targetMimeType") or ""),
        )

    @classmethod
    def _item_from_v2(cls, data: dict[str, Any], fallback_id: str) -> DriveItem:
        if not data.get("id") and not data.get("title"):
            raise PermanentDriveError("Google Drive returned no metadata for this item.", status_code=404)
        target_id, target_mime = cls._shortcut_fields(data)
        return DriveItem(
            id=str(data.get("id") or fallback_id),
            name=str(data.get("title") or data.get("name") or "Untitled"),
            mime_type=str(data.get("mimeType") or "application/octet-stream"),
            size=_parse_size(data.get("fileSize")),
            modified_time=str(data.get("modifiedDate") or data.get("modifiedTime") or ""),
            md5=str(data.get("md5Checksum") or ""),
            resource_key=str(data.get("resourceKey") or ""),
            shortcut_target_id=target_id,
            shortcut_target_mime_type=target_mime,
        )

    @classmethod
    def _item_from_v3(cls, data: dict[str, Any], fallback_id: str) -> DriveItem:
        if not data.get("id") and not data.get("name"):
            raise PermanentDriveError("Google Drive returned no metadata for this item.", status_code=404)
        target_id, target_mime = cls._shortcut_fields(data)
        return DriveItem(
            id=str(data.get("id") or fallback_id),
            name=str(data.get("name") or "Untitled"),
            mime_type=str(data.get("mimeType") or "application/octet-stream"),
            size=_parse_size(data.get("size")),
            modified_time=str(data.get("modifiedTime") or ""),
            md5=str(data.get("md5Checksum") or ""),
            resource_key=str(data.get("resourceKey") or ""),
            shortcut_target_id=target_id,
            shortcut_target_mime_type=target_mime,
        )

    def list_folder(self, folder_id: str, abort: AbortFn | None = None) -> list[DriveItem]:
        """Return all direct children of ``folder_id`` across all pages."""
        escaped = folder_id.replace("\\", "\\\\").replace("'", "\\'")
        items: list[DriveItem] = []
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "q": f"'{escaped}' in parents and trashed = false",
                "fields": V3_LIST_FIELDS,
                "pageSize": 1000,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            response = self._request("GET", V3_FILES_URL, params=params, abort=abort)
            data = _parse_json(response)
            self._close_quietly(response)
            for raw in data.get("files", []) or []:
                if isinstance(raw, dict):
                    try:
                        items.append(self._item_from_v3(raw, str(raw.get("id") or "")))
                    except PermanentDriveError:
                        continue
            next_token = data.get("nextPageToken")
            if not next_token or not isinstance(next_token, str):
                break
            page_token = next_token
        items.sort(key=lambda item: (not item.is_folder, item.name.lower()))
        return items

    # ------------------------------------------------------------ downloads
    def open_download(self, item_id: str, offset: int = 0, abort: AbortFn | None = None) -> Any:
        """Open a streaming media response starting at byte ``offset``."""
        headers: dict[str, str] = {}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
        try:
            return self._request(
                "GET",
                V2_DOWNLOAD_URL.format(item_id=item_id),
                headers=headers,
                stream=True,
                abort=abort,
            )
        except PermanentDriveError as exc:
            if exc.status_code not in (400, 404):
                raise
            log.info("v2internal download unavailable (%s); falling back to Drive v3 media", exc.status_code)
        return self._request(
            "GET",
            V3_FILE_URL.format(item_id=item_id),
            params={"alt": "media", "supportsAllDrives": "true"},
            headers=headers,
            stream=True,
            abort=abort,
        )

    def open_export(self, item_id: str, mime_type: str, abort: AbortFn | None = None) -> Any:
        """Open a streaming export response for a Google-native file."""
        return self._request(
            "GET",
            f"{V3_FILE_URL.format(item_id=item_id)}/export",
            params={"mimeType": mime_type},
            stream=True,
            abort=abort,
        )

    def close(self) -> None:
        try:
            self._session.close()
        except Exception:
            pass


__all__ = [
    "DriveClient",
    "FOLDER_MIME",
    "parse_retry_after",
    "DriveApiError",
    "AuthError",
]
