"""Parse Google Drive links and raw IDs into a Drive target."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse

from .errors import InvalidDriveInput

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,}$")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")

_ALLOWED_HOSTS = {
    "drive.google.com",
    "docs.google.com",
    "drive.usercontent.google.com",
    "drive.googleusercontent.com",
}
_GOOGLE_HOST_SUFFIXES = (".google.com",)


@dataclass(frozen=True, slots=True)
class DriveTarget:
    id: str
    kind_hint: str | None = None  # "file" | "folder" | None


def _valid_id(value: str | None) -> str | None:
    if not value:
        return None
    candidate = unquote(value).strip()
    return candidate if _ID_RE.match(candidate) else None


def _host_allowed(host: str) -> bool:
    host = host.lower().split(":", 1)[0]
    if host in _ALLOWED_HOSTS:
        return True
    # Regional / workspace Drive hosts such as drive.google.co.uk are not used,
    # but docs.google.com and drive.google.com subdomains are covered above.
    return any(host.endswith(suffix) for suffix in _GOOGLE_HOST_SUFFIXES) and host in _ALLOWED_HOSTS


def parse_drive_input(text: str) -> DriveTarget:
    """Accept a raw Drive ID or a share link and return ``DriveTarget``.

    Raises :class:`InvalidDriveInput` with a user-presentable message.
    """
    raw = (text or "").strip()
    if not raw:
        raise InvalidDriveInput("Paste a Google Drive link or file ID.")

    # Raw ID.
    if "/" not in raw and "?" not in raw and " " not in raw:
        candidate = _valid_id(raw)
        if candidate:
            return DriveTarget(id=candidate)
        raise InvalidDriveInput("That does not look like a Google Drive file ID or link.")

    url = raw
    if not _SCHEME_RE.match(url):
        if url.startswith("www.") or "drive.google.com" in url or "docs.google.com" in url or "googleusercontent.com" in url:
            url = "https://" + url
        else:
            raise InvalidDriveInput("That does not look like a Google Drive link or file ID.")

    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise InvalidDriveInput("That Google Drive link could not be parsed.") from exc

    host = parsed.netloc.lower()
    if not _host_allowed(host):
        raise InvalidDriveInput("Only drive.google.com, docs.google.com and drive.usercontent.google.com links are supported.")

    path = parsed.path or ""
    segments = [segment for segment in path.split("/") if segment]
    query = parse_qs(parsed.query)

    # /drive/folders/<id>, /drive/u/0/folders/<id>, /drive/mobile/folders/<id>
    for index, segment in enumerate(segments):
        if segment == "folders" and index + 1 < len(segments):
            candidate = _valid_id(segments[index + 1])
            if candidate:
                return DriveTarget(id=candidate, kind_hint="folder")

    # /file/d/<id>, /file/u/0/d/<id>, /document/d/<id>, /spreadsheets/d/<id> ...
    for index, segment in enumerate(segments):
        if segment == "d" and index + 1 < len(segments):
            candidate = _valid_id(segments[index + 1])
            if candidate:
                # docs.google.com/document/d/<id> is a native Google Doc; still
                # extract the id so metadata can explain why it is unsupported.
                hint = "file" if "file" in segments else None
                return DriveTarget(id=candidate, kind_hint=hint)

    # ?id=<id> (open?id=, uc?id=, thumbnail?id=, usercontent download?id=)
    for key in ("id", "fileId"):
        values = query.get(key)
        if values:
            candidate = _valid_id(values[0])
            if candidate:
                return DriveTarget(id=candidate)

    raise InvalidDriveInput("That link does not contain a Google Drive file or folder ID.")
