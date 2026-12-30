"""Errors raised by the Drive client / download engine."""

from __future__ import annotations


class DriveError(Exception):
    """Base class for Drive-related failures."""


class InvalidDriveInput(DriveError):
    """The user supplied text that is not a Drive link or file id."""


class DriveApiError(DriveError):
    def __init__(self, message: str, status_code: int | None = None, reason: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason


class RateLimitError(DriveApiError):
    def __init__(
        self,
        message: str,
        status_code: int | None = 429,
        reason: str | None = "rateLimitExceeded",
        retry_after: float | None = None,
    ):
        super().__init__(message, status_code=status_code, reason=reason)
        self.retry_after = retry_after


class TransientDriveError(DriveApiError):
    """Timeout / connection failure / 5xx that may succeed when retried."""


class PermanentDriveError(DriveApiError):
    """4xx failure that will not succeed by retrying (except 416 handled by caller)."""


class DownloadAborted(DriveError):
    """The user paused or cancelled the job while an HTTP call was in flight."""
