"""Download domain models, status enum and formatting helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from hurry.filesize import alternative as _alternative_sizes
from hurry.filesize import size as _hurry_size

from .paths import (
    URL_SHORTCUT_FORMAT_LABELS,
    URL_SHORTCUT_FORMATS,
    default_url_shortcut_formats,
)

COLLISION_POLICY_LABELS = {
    "rename": "Rename (keep both)",
    "overwrite": "Overwrite",
    "skip": "Skip",
}

FILE_DEDUP_MODES = ("copy", "shortcut", "hardlink")
FILE_DEDUP_MODE_LABELS = {
    "copy": "Copy",
    "shortcut": "As Shortcut",
    "hardlink": "Hardlink",
}
FOLDER_DEDUP_MODES = ("no_recursion", "shortcut")
FOLDER_DEDUP_MODE_LABELS = {
    "no_recursion": "File Deduplication + No Recursion",
    "shortcut": "As Shortcut",
}
SHORTCUT_KIND_LABELS = {
    "symlink_fallback": "Symlink with .lnk fallback",
    "lnk": ".lnk (Windows-only)",
}


class JobStatus(str, Enum):
    QUEUED = "queued"
    RESOLVING = "resolving"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


ACTIVE_STATUSES = {JobStatus.QUEUED, JobStatus.RESOLVING, JobStatus.DOWNLOADING}
RUNNING_STATUSES = {JobStatus.RESOLVING, JobStatus.DOWNLOADING}
FINISHED_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELED}

STATUS_LABELS = {
    JobStatus.QUEUED: "Queued",
    JobStatus.RESOLVING: "Resolving",
    JobStatus.DOWNLOADING: "Downloading",
    JobStatus.PAUSED: "Paused",
    JobStatus.COMPLETED: "Completed",
    JobStatus.FAILED: "Failed",
    JobStatus.CANCELED: "Canceled",
}

STATUS_TONES = {
    JobStatus.QUEUED: "neutral",
    JobStatus.RESOLVING: "info",
    JobStatus.DOWNLOADING: "info",
    JobStatus.PAUSED: "warning",
    JobStatus.COMPLETED: "success",
    JobStatus.FAILED: "danger",
    JobStatus.CANCELED: "neutral",
}

ITEM_PENDING = "pending"
ITEM_DOWNLOADING = "downloading"
ITEM_PAUSED = "paused"
ITEM_DONE = "done"
ITEM_FAILED = "failed"
ITEM_SKIPPED = "skipped"
ITEM_UNSUPPORTED = "unsupported"
ITEM_CANCELED = "canceled"


def format_size(num_bytes: int | float | None) -> str:
    """Human-readable size using ``hurry-filesize`` (binary units)."""
    if num_bytes is None:
        return "-"
    try:
        value = int(max(0, num_bytes))
    except (TypeError, ValueError):
        return "-"
    try:
        return str(_hurry_size(value, system=_alternative_sizes))
    except Exception:  # pragma: no cover - defensive
        return f"{value} bytes"


def format_speed(bytes_per_second: float | None) -> str:
    if not bytes_per_second or bytes_per_second <= 0:
        return "-"
    return f"{format_size(bytes_per_second)}/s"


def format_eta(seconds: int | float | None) -> str:
    if seconds is None or seconds < 0:
        return "-"
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        minutes, secs = divmod(total, 60)
        return f"{minutes}m {secs:02d}s"
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    return f"{hours}h {minutes:02d}m"


def initials_from_name(name: str, email: str = "") -> str:
    source = (name or "").strip()
    if not source:
        source = (email or "").strip()
    if not source:
        return "?"
    parts = [
        part for part in source.replace("_", " ").replace(".", " ").split() if part
    ]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    local = source.split("@", 1)[0]
    return local[:2].upper() if local else "?"


@dataclass(slots=True)
class DownloadItem:
    item_id: str
    name: str
    relative_path: str
    size: int = 0
    size_known: bool = True
    mime_type: str = ""
    is_google_native: bool = False
    native_label: str = ""
    downloaded: int = 0
    status: str = ITEM_PENDING
    error: str = ""
    local_path: str = ""
    file_hash: str = ""
    is_link: bool = False
    link_url: str = ""
    is_shortcut: bool = False
    shortcut_kind: str = ""
    shortcut_format: str = ""
    dedup_action: str = ""
    dedup_target: str = ""
    dedup_is_directory: bool = False
    shortcut_formats: list[str] = field(default_factory=list)
    export_mime_type: str = ""
    export_extension: str = ""
    gdocs_fallback: bool = False
    fallback_original_active: bool = False
    fallback_original_name: str = ""
    fallback_original_mime_type: str = ""
    fallback_original_export_mime_type: str = ""
    fallback_original_export_extension: str = ""
    pause_requested: bool = False
    cancel_requested: bool = False

    def copy(self) -> "DownloadItem":
        return DownloadItem(
            item_id=self.item_id,
            name=self.name,
            relative_path=self.relative_path,
            size=self.size,
            size_known=self.size_known,
            mime_type=self.mime_type,
            is_google_native=self.is_google_native,
            native_label=self.native_label,
            downloaded=self.downloaded,
            status=self.status,
            error=self.error,
            local_path=self.local_path,
            file_hash=self.file_hash,
            is_link=self.is_link,
            link_url=self.link_url,
            is_shortcut=self.is_shortcut,
            shortcut_kind=self.shortcut_kind,
            shortcut_format=self.shortcut_format,
            dedup_action=self.dedup_action,
            dedup_target=self.dedup_target,
            dedup_is_directory=self.dedup_is_directory,
            shortcut_formats=list(self.shortcut_formats),
            export_mime_type=self.export_mime_type,
            export_extension=self.export_extension,
            gdocs_fallback=self.gdocs_fallback,
            fallback_original_active=self.fallback_original_active,
            fallback_original_name=self.fallback_original_name,
            fallback_original_mime_type=self.fallback_original_mime_type,
            fallback_original_export_mime_type=self.fallback_original_export_mime_type,
            fallback_original_export_extension=self.fallback_original_export_extension,
            pause_requested=self.pause_requested,
            cancel_requested=self.cancel_requested,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "itemId": self.item_id,
            "name": self.name,
            "path": self.relative_path,
            "relativePath": self.relative_path,
            "depth": self.relative_path.count("/"),
            "isFolder": False,
            "isSelectable": (not self.is_google_native) or bool(self.export_mime_type),
            "size": self.size,
            "sizeKnown": self.size_known,
            "sizeText": format_size(self.size) if self.size_known else "-",
            "downloaded": self.downloaded,
            "downloadedText": format_size(self.downloaded),
            "progressText": f"{format_size(self.downloaded)} / {format_size(self.size) if self.size_known else '-'}",
            "status": self.status,
            "error": self.error,
            "mimeType": self.mime_type,
            "localPath": self.local_path,
            "isGoogleNative": self.is_google_native,
            "nativeLabel": self.native_label,
            "isLink": self.is_link,
            "linkUrl": self.link_url,
            "isShortcut": self.is_shortcut,
            "shortcutKind": self.shortcut_kind,
            "shortcutFormat": self.shortcut_format,
            "dedupAction": self.dedup_action,
            "dedupIsDirectory": self.dedup_is_directory,
            "exportMimeType": self.export_mime_type,
            "exportExtension": self.export_extension,
            "gdocsFallback": self.gdocs_fallback,
            "isUnsupported": self.status == ITEM_UNSUPPORTED,
        }


@dataclass(slots=True)
class DownloadJob:
    id: str
    source_input: str
    item_id: str
    account_id: str
    account_email: str
    destination: str
    collision_policy: str
    status: JobStatus = JobStatus.QUEUED
    kind: str = ""
    title: str = ""
    resolved: bool = False
    items: list[DownloadItem] = field(default_factory=list)
    directories: list[str] = field(default_factory=list)
    total_bytes: int = 0
    downloaded_bytes: int = 0
    size_known: bool = False
    speed_bps: float = 0.0
    eta_seconds: int = -1
    current_file: str = ""
    error: str = ""
    destination_path: str = ""
    drive_folder_shortcut_mode: str = "follow"
    drive_file_shortcut_mode: str = "follow"
    url_shortcut_formats: list[str] = field(
        default_factory=default_url_shortcut_formats
    )
    file_dedup_mode: str = "copy"
    file_dedup_shortcut_kind: str = "symlink_fallback"
    folder_dedup_mode: str = "no_recursion"
    folder_dedup_shortcut_kind: str = "symlink_fallback"
    gdocs_export_format: str = "docx"
    gsheets_export_format: str = "xlsx"
    gslides_export_format: str = "pptx"
    gdocs_screenshot_fallback: bool = False
    gdocs_screenshot_dpi: int = 100
    gdocs_screenshot_compression_quality: int = 75
    gdocs_fallback_item_ids: list[str] = field(default_factory=list)
    fallback_original_title: str = ""
    selected_paths: list[str] | None = None
    notes: list[str] = field(default_factory=list)
    created_at: float = 0.0
    started_at: float = 0.0
    finished_at: float = 0.0
    pages_done: int = 0
    pages_total: int = 0
    pause_requested: bool = False
    cancel_requested: bool = False

    def copy(self) -> "DownloadJob":
        clone = DownloadJob(
            id=self.id,
            source_input=self.source_input,
            item_id=self.item_id,
            account_id=self.account_id,
            account_email=self.account_email,
            destination=self.destination,
            collision_policy=self.collision_policy,
            status=self.status,
            kind=self.kind,
            title=self.title,
            resolved=self.resolved,
            items=[item.copy() for item in self.items],
            directories=list(self.directories),
            total_bytes=self.total_bytes,
            downloaded_bytes=self.downloaded_bytes,
            size_known=self.size_known,
            speed_bps=self.speed_bps,
            eta_seconds=self.eta_seconds,
            current_file=self.current_file,
            error=self.error,
            destination_path=self.destination_path,
            drive_folder_shortcut_mode=self.drive_folder_shortcut_mode,
            drive_file_shortcut_mode=self.drive_file_shortcut_mode,
            url_shortcut_formats=list(self.url_shortcut_formats),
            file_dedup_mode=self.file_dedup_mode,
            file_dedup_shortcut_kind=self.file_dedup_shortcut_kind,
            folder_dedup_mode=self.folder_dedup_mode,
            folder_dedup_shortcut_kind=self.folder_dedup_shortcut_kind,
            gdocs_export_format=self.gdocs_export_format,
            gsheets_export_format=self.gsheets_export_format,
            gslides_export_format=self.gslides_export_format,
            gdocs_screenshot_fallback=self.gdocs_screenshot_fallback,
            gdocs_screenshot_dpi=self.gdocs_screenshot_dpi,
            gdocs_screenshot_compression_quality=self.gdocs_screenshot_compression_quality,
            gdocs_fallback_item_ids=list(self.gdocs_fallback_item_ids),
            fallback_original_title=self.fallback_original_title,
            selected_paths=list(self.selected_paths)
            if self.selected_paths is not None
            else None,
            notes=list(self.notes),
            created_at=self.created_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
            pages_done=self.pages_done,
            pages_total=self.pages_total,
            pause_requested=self.pause_requested,
            cancel_requested=self.cancel_requested,
        )
        return clone

    def to_snapshot(self) -> dict[str, Any]:
        """Flatten the job into the dict consumed by ``DownloadListModel``."""
        status = self.status
        completed = status == JobStatus.COMPLETED
        if completed:
            progress = 1.0
        elif self.pages_total > 0 and status in (
            JobStatus.DOWNLOADING,
            JobStatus.PAUSED,
        ):
            progress = max(0.0, min(1.0, self.pages_done / self.pages_total))
        elif not self.size_known:
            progress = (
                -1.0
                if status
                in (
                    JobStatus.RESOLVING,
                    JobStatus.DOWNLOADING,
                    JobStatus.PAUSED,
                    JobStatus.QUEUED,
                )
                else 0.0
            )
        elif self.total_bytes > 0:
            progress = max(0.0, min(1.0, self.downloaded_bytes / self.total_bytes))
        else:
            progress = 0.0

        done_items = sum(1 for item in self.items if item.status == ITEM_DONE)
        paused_items = sum(1 for item in self.items if item.status == ITEM_PAUSED)
        failed_items = sum(1 for item in self.items if item.status == ITEM_FAILED)
        skipped_items = sum(1 for item in self.items if item.status == ITEM_SKIPPED)
        canceled_items = sum(1 for item in self.items if item.status == ITEM_CANCELED)
        unsupported_items = sum(
            1 for item in self.items if item.status == ITEM_UNSUPPORTED
        )
        total_items = len(self.items)
        active_item_count = max(0, total_items - canceled_items)
        downloadable_items = total_items - unsupported_items
        original_items = [
            item
            for item in self.items
            if item.status not in (ITEM_SKIPPED, ITEM_UNSUPPORTED)
        ]
        original_total_bytes = sum(item.size for item in original_items)
        original_size_known = all(item.size_known for item in original_items)
        is_active = status in ACTIVE_STATUSES
        is_finished = status in FINISHED_STATUSES
        running = status in RUNNING_STATUSES

        speed = self.speed_bps if status == JobStatus.DOWNLOADING else 0.0
        eta = -1
        if (
            status == JobStatus.DOWNLOADING
            and speed > 0
            and self.size_known
            and self.total_bytes > 0
        ):
            remaining = max(0, self.total_bytes - self.downloaded_bytes)
            eta = int(remaining / speed) if remaining else 0
            if remaining == 0:
                eta = -1  # waiting for server-side finalization / rename

        if status == JobStatus.RESOLVING:
            detail = self.current_file or "Resolving link and folder contents..."
        elif status == JobStatus.DOWNLOADING:
            if self.pages_total > 0:
                detail = f"Capturing page {self.pages_done} of {self.pages_total}"
            else:
                detail = (
                    f"Downloading {self.current_file}"
                    if self.current_file
                    else "Downloading..."
                )
        elif status == JobStatus.QUEUED:
            detail = "Waiting for a free slot"
        elif status == JobStatus.PAUSED:
            detail = (
                f"Paused at {self.current_file}"
                if self.current_file
                else "Paused - resume to continue"
            )
        elif status == JobStatus.COMPLETED:
            if self.current_file:
                detail = self.current_file
            elif self.notes:
                detail = self.notes[-1]
            elif unsupported_items and unsupported_items == total_items:
                detail = f"Completed - skipped {unsupported_items} non-traditional Google file(s)"
            elif skipped_items and total_items and skipped_items == total_items:
                detail = "Skipped - destination already exists"
            elif self.kind == "folder" and total_items == 0:
                detail = "Folder is empty"
            else:
                detail = self.destination_path or self.destination
        elif status == JobStatus.FAILED:
            detail = self.error or "Download failed"
        else:  # CANCELED
            detail = "Canceled"

        return {
            "id": self.id,
            "title": self.title or self.item_id,
            "kind": self.kind or "file",
            "mimeType": (
                self.items[0].mime_type
                if self.kind == "file" and self.items
                else "application/vnd.google-apps.folder"
                if self.kind == "folder"
                else ""
            ),
            "status": status.value,
            "statusLabel": STATUS_LABELS[status],
            "statusTone": STATUS_TONES[status],
            "pagesDone": self.pages_done,
            "pagesTotal": self.pages_total,
            "sourceInput": self.source_input,
            "itemId": self.item_id,
            "accountId": self.account_id,
            "accountEmail": self.account_email,
            "destination": self.destination,
            "destinationPath": self.destination_path,
            "collisionPolicy": self.collision_policy,
            "progress": progress,
            "sizeKnown": self.size_known,
            "downloadedBytes": self.downloaded_bytes,
            "totalBytes": self.total_bytes,
            "originalTotalBytes": original_total_bytes,
            "downloadedText": format_size(self.downloaded_bytes)
            if (self.size_known or self.resolved)
            else "0 bytes",
            "totalText": format_size(self.total_bytes)
            if self.size_known and self.resolved
            else "-",
            "originalTotalText": format_size(original_total_bytes)
            if original_size_known and self.resolved
            else "-",
            "remainingText": format_size(
                max(0, self.total_bytes - self.downloaded_bytes)
            )
            if self.size_known and self.resolved
            else "-",
            "speedBps": speed,
            "speedText": format_speed(speed),
            "etaSeconds": eta,
            "etaText": format_eta(eta)
            if eta >= 0
            else ("-" if status != JobStatus.DOWNLOADING else "Calculating..."),
            "currentFile": self.current_file,
            "detailText": detail,
            "error": self.error,
            "resolved": self.resolved,
            "itemCount": total_items,
            "activeItemCount": active_item_count,
            "canceledItems": canceled_items,
            "downloadableItems": downloadable_items,
            "completedItems": done_items,
            "pausedItems": paused_items,
            "failedItems": failed_items,
            "skippedItems": skipped_items,
            "unsupportedItems": unsupported_items,
            "directories": list(self.directories),
            "driveFolderShortcutMode": self.drive_folder_shortcut_mode,
            "driveFileShortcutMode": self.drive_file_shortcut_mode,
            "urlShortcutFormats": list(self.url_shortcut_formats),
            "fileDedupMode": self.file_dedup_mode,
            "fileDedupShortcutKind": self.file_dedup_shortcut_kind,
            "folderDedupMode": self.folder_dedup_mode,
            "folderDedupShortcutKind": self.folder_dedup_shortcut_kind,
            "gdocsExportFormat": self.gdocs_export_format,
            "gsheetsExportFormat": self.gsheets_export_format,
            "gslidesExportFormat": self.gslides_export_format,
            "gdocsScreenshotFallback": self.gdocs_screenshot_fallback,
            "gdocsScreenshotDpi": self.gdocs_screenshot_dpi,
            "gdocsScreenshotCompressionQuality": self.gdocs_screenshot_compression_quality,
            "gdocsFallbackItemIds": list(self.gdocs_fallback_item_ids),
            "selectedPaths": list(self.selected_paths)
            if self.selected_paths is not None
            else [],
            "hasSelection": self.selected_paths is not None,
            "notes": list(self.notes),
            "canPause": status in ACTIVE_STATUSES
            and not self.pause_requested
            and not self.cancel_requested,
            "canResume": status == JobStatus.PAUSED,
            "canCancel": (status in ACTIVE_STATUSES or status == JobStatus.PAUSED)
            and not self.cancel_requested,
            "canRetry": status in (JobStatus.FAILED, JobStatus.CANCELED),
            "canRemove": is_finished or status == JobStatus.PAUSED,
            "canOpen": bool(self.destination_path)
            and status
            in (
                JobStatus.COMPLETED,
                JobStatus.FAILED,
                JobStatus.PAUSED,
                JobStatus.DOWNLOADING,
            ),
            "isActive": is_active,
            "isFinished": is_finished,
            "isRunning": running,
            "createdAt": self.created_at,
            "items": [item.to_dict() for item in self.items],
        }


SNAPSHOT_ROLES = (
    "id",
    "title",
    "kind",
    "mimeType",
    "status",
    "statusLabel",
    "statusTone",
    "pagesDone",
    "pagesTotal",
    "sourceInput",
    "itemId",
    "accountId",
    "accountEmail",
    "destination",
    "destinationPath",
    "collisionPolicy",
    "progress",
    "sizeKnown",
    "downloadedBytes",
    "totalBytes",
    "originalTotalBytes",
    "downloadedText",
    "totalText",
    "originalTotalText",
    "remainingText",
    "speedBps",
    "speedText",
    "etaSeconds",
    "etaText",
    "currentFile",
    "detailText",
    "error",
    "resolved",
    "itemCount",
    "activeItemCount",
    "canceledItems",
    "downloadableItems",
    "completedItems",
    "pausedItems",
    "failedItems",
    "skippedItems",
    "unsupportedItems",
    "directories",
    "driveFolderShortcutMode",
    "driveFileShortcutMode",
    "urlShortcutFormats",
    "fileDedupMode",
    "fileDedupShortcutKind",
    "folderDedupMode",
    "folderDedupShortcutKind",
    "gdocsExportFormat",
    "gsheetsExportFormat",
    "gslidesExportFormat",
    "gdocsScreenshotFallback",
    "gdocsScreenshotDpi",
    "gdocsScreenshotCompressionQuality",
    "gdocsFallbackItemIds",
    "selectedPaths",
    "hasSelection",
    "notes",
    "canPause",
    "canResume",
    "canCancel",
    "canRetry",
    "canRemove",
    "canOpen",
    "isActive",
    "isFinished",
    "isRunning",
    "createdAt",
    "items",
)
