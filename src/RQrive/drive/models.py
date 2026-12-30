"""Drive domain models."""

from __future__ import annotations

import hashlib
import mimetypes
import re
from dataclasses import dataclass

FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
GDOCS_MIME = "application/vnd.google-apps.document"
GSHEETS_MIME = "application/vnd.google-apps.spreadsheet"
GSLIDES_MIME = "application/vnd.google-apps.presentation"

GDOCS_EXPORT_FORMATS: dict[str, tuple[str, str, str]] = {
    "pdf": ("application/pdf", ".pdf", "PDF (.pdf)"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx", "Word (.docx)"),
    "odt": ("application/vnd.oasis.opendocument.text", ".odt", "OpenDocument (.odt)"),
    "rtf": ("application/rtf", ".rtf", "Rich Text (.rtf)"),
    "txt": ("text/plain", ".txt", "Plain Text (.txt)"),
    "html": ("text/html", ".html", "HTML (.html)"),
    "epub": ("application/epub+zip", ".epub", "EPUB (.epub)"),
    "skip": ("", "", "Skip"),
}

GSHEETS_EXPORT_FORMATS: dict[str, tuple[str, str, str]] = {
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx", "Excel (.xlsx)"),
    "ods": ("application/x-vnd.oasis.opendocument.spreadsheet", ".ods", "OpenDocument (.ods)"),
    "pdf": ("application/pdf", ".pdf", "PDF (.pdf)"),
    "csv": ("text/csv", ".csv", "CSV (.csv)"),
    "tsv": ("text/tab-separated-values", ".tsv", "TSV (.tsv)"),
    "skip": ("", "", "Skip"),
}

GSLIDES_EXPORT_FORMATS: dict[str, tuple[str, str, str]] = {
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx", "PowerPoint (.pptx)"),
    "odp": ("application/vnd.oasis.opendocument.presentation", ".odp", "OpenDocument (.odp)"),
    "pdf": ("application/pdf", ".pdf", "PDF (.pdf)"),
    "txt": ("text/plain", ".txt", "Plain Text (.txt)"),
    "skip": ("", "", "Skip"),
}
COLAB_MIME_TYPES = frozenset(
    {
        "application/vnd.google.colaboratory",
        "application/vnd.google.colab",
        "application/vnd.google-apps.colab",
    }
)
_GOOGLE_APPS_PREFIX = "application/vnd.google-apps."
_HEX_RE = re.compile(r"[^0-9a-f]+")

NATIVE_LABELS = {
    "application/vnd.google-apps.document": "Google Doc",
    "application/vnd.google-apps.spreadsheet": "Google Sheet",
    "application/vnd.google-apps.presentation": "Google Slides",
    "application/vnd.google-apps.drawing": "Google Drawing",
    "application/vnd.google-apps.form": "Google Form",
    "application/vnd.google-apps.script": "Google Apps Script",
    "application/vnd.google-apps.site": "Google Site",
    "application/vnd.google-apps.jam": "Google Jamboard",
    "application/vnd.google-apps.map": "Google My Map",
    "application/vnd.google-apps.keep": "Google Keep note",
    "application/vnd.google.colaboratory": "Google Colab notebook",
    "application/vnd.google.colab": "Google Colab notebook",
    "application/vnd.google-apps.colab": "Google Colab notebook",
}


def is_exportable_google_native(mime_type: str) -> bool:
    """Return True for Google Docs, Sheets, and Slides MIME types."""
    return mime_type in (GDOCS_MIME, GSHEETS_MIME, GSLIDES_MIME)


def export_spec_for_mime(
    mime_type: str,
    gdocs_format: str = "docx",
    gsheets_format: str = "xlsx",
    gslides_format: str = "pptx",
) -> tuple[str, str, str] | None:
    """Return ``(export_mime, extension, label)`` for exportable Google-native files.

    Returns ``("", "", "Skip")`` when the user selected ``"skip"`` for that
    file type, or ``None`` for non-exportable Google-native files (Forms, Sites,
    Colab, Drawings, etc.).
    """
    if mime_type == GDOCS_MIME:
        key = gdocs_format if gdocs_format in GDOCS_EXPORT_FORMATS else "docx"
        return GDOCS_EXPORT_FORMATS[key]
    if mime_type == GSHEETS_MIME:
        key = gsheets_format if gsheets_format in GSHEETS_EXPORT_FORMATS else "xlsx"
        return GSHEETS_EXPORT_FORMATS[key]
    if mime_type == GSLIDES_MIME:
        key = gslides_format if gslides_format in GSLIDES_EXPORT_FORMATS else "pptx"
        return GSLIDES_EXPORT_FORMATS[key]
    return None


def append_export_extension(name: str, extension: str) -> str:
    """Append ``extension`` (e.g. ``".pdf"``) when ``name`` does not already end with it."""
    if not extension:
        return name
    ext = extension if extension.startswith(".") else f".{extension}"
    if name.lower().endswith(ext.lower()):
        return name
    return f"{name}{ext}"


def append_mime_extension(name: str, mime_type: str) -> str:
    """Add a known MIME extension when a Drive name has no suffix."""
    if not name or not mime_type or re.search(r"\.[^.]+$", name):
        return name
    mime = mime_type.split(";", 1)[0].strip().lower()
    if (
        not mime
        or mime == "application/octet-stream"
        or mime.startswith("application/vnd.google-apps.")
    ):
        return name
    extension = mimetypes.guess_extension(mime, strict=False) or ""
    extension = {".jpe": ".jpg", ".htm": ".html"}.get(extension, extension)
    if not re.fullmatch(r"\.[a-z0-9]{1,10}", extension, re.IGNORECASE):
        return name
    return f"{name}{extension}"


def native_label(mime_type: str) -> str:
    """Human label for non-traditional Google files that have no raw binary."""
    if mime_type in NATIVE_LABELS:
        return NATIVE_LABELS[mime_type]
    if mime_type in COLAB_MIME_TYPES or "colab" in mime_type.lower():
        return "Google Colab notebook"
    if mime_type.startswith(_GOOGLE_APPS_PREFIX):
        suffix = mime_type.split(".", 3)[-1]
        return f"Google {suffix.capitalize()}" if suffix else "Google native file"
    return "Non-traditional Google file"


def drive_open_url(item_id: str, *, is_folder: bool = False) -> str:
    """Canonical Drive web URL used for materialized ``.url`` shortcut files."""
    safe_id = str(item_id or "").strip()
    if is_folder:
        return f"https://drive.google.com/drive/folders/{safe_id}"
    return f"https://drive.google.com/open?id={safe_id}"


def content_hash(
    *,
    md5: str = "",
    item_id: str = "",
    name: str = "",
    size: int | None = None,
    modified_time: str = "",
    resource_key: str = "",
) -> str:
    """Stable hash for a Drive file derived from its file information.

    Prefers the Drive-supplied MD5 checksum.  Google-native files and some
    shared files have no MD5; for those we build a deterministic 32-hex digest
    from the immutable file metadata (id, size, modified time, resource key).
    """
    cleaned = _HEX_RE.sub("", (md5 or "").lower())
    if len(cleaned) >= 16:
        return cleaned
    seed = "\x1f".join(
        [
            str(item_id or ""),
            str(name or ""),
            "" if size is None else str(size),
            str(modified_time or ""),
            str(resource_key or ""),
        ]
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class DriveItem:
    id: str
    name: str
    mime_type: str = "application/octet-stream"
    size: int | None = None
    modified_time: str = ""
    md5: str = ""
    resource_key: str = ""
    shortcut_target_id: str = ""
    shortcut_target_mime_type: str = ""

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    @property
    def is_shortcut(self) -> bool:
        return self.mime_type == SHORTCUT_MIME

    @property
    def is_google_native(self) -> bool:
        """Docs/Sheets/Slides/Colab/etc. have no original binary to download."""
        if self.is_folder or self.is_shortcut:
            return False
        if self.mime_type in COLAB_MIME_TYPES:
            return True
        return self.mime_type.startswith(_GOOGLE_APPS_PREFIX)

    @property
    def is_non_traditional(self) -> bool:
        return self.is_google_native

    @property
    def native_label(self) -> str:
        return native_label(self.mime_type) if self.is_google_native else ""

    @property
    def file_hash(self) -> str:
        return content_hash(
            md5=self.md5,
            item_id=self.id,
            name=self.name,
            size=self.size,
            modified_time=self.modified_time,
            resource_key=self.resource_key,
        )

    @property
    def hash_source(self) -> tuple[str, str, int | None, str, str]:
        return (self.id, self.name, self.size, self.modified_time, self.resource_key)
