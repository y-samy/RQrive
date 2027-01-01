"""Concurrent download queue engine (pure Python, no Qt).

Features
--------
* bounded concurrency (dynamically adjustable)
* per-job account selection (the Drive client is built per ``account_id``)
* single files and recursive folders with preserved structure
* collision policies: rename / overwrite / skip, with in-memory reservations
  so concurrent jobs cannot clobber each other
* pause (frees the worker thread, keeps ``.part``) and resume via Range
* cancel (removes the current ``.part``, keeps already completed files)
* retry for failed / canceled jobs (resumes partial files when possible)
* retry with backoff / Retry-After for rate limits and transient errors
* live speed (sliding window) and ETA reporting, coalesced progress events

The manager emits plain dict events to ``listener``; the Qt layer converts
them into model updates on the UI thread.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import random
import threading
import time
import uuid
from collections import deque
from concurrent.futures import (
    FIRST_COMPLETED,
    Future,
    ThreadPoolExecutor,
    wait as wait_futures,
)
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import requests

from ..auth.errors import AuthError, ReauthRequiredError, TokenRefreshError
from ..drive.errors import (
    DownloadAborted,
    DriveApiError,
    InvalidDriveInput,
    PermanentDriveError,
    RateLimitError,
    TransientDriveError,
)
from ..drive.models import (
    GDOCS_EXPORT_FORMATS,
    GDOCS_MIME,
    GSHEETS_EXPORT_FORMATS,
    GSLIDES_EXPORT_FORMATS,
)
from ..drive.urls import DriveTarget, parse_drive_input
from .gdocs_fallback import build_capture_script, preview_url
from .models import (
    ACTIVE_STATUSES,
    FILE_DEDUP_MODES,
    FINISHED_STATUSES,
    FOLDER_DEDUP_MODES,
    ITEM_CANCELED,
    ITEM_DONE,
    ITEM_DOWNLOADING,
    ITEM_FAILED,
    ITEM_PAUSED,
    ITEM_PENDING,
    ITEM_SKIPPED,
    ITEM_UNSUPPORTED,
    RUNNING_STATUSES,
    DownloadItem,
    DownloadJob,
    JobStatus,
)
from .paths import (
    SHORTCUT_KINDS,
    build_formatted_url_shortcut,
    create_hardlink,
    create_relative_symlink,
    default_url_shortcut_formats,
    local_shortcut_filename,
    normalize_key,
    normalize_url_shortcut_formats,
    part_file_path,
    resolve_collision,
    safe_join,
    sanitize_filename,
    write_relative_lnk_shortcut,
)
from .traversal import (
    TraversalOptions,
    build_file_plan,
    resolve_folder,
    resolve_root_shortcut,
)

log = logging.getLogger(__name__)

Event = dict[str, Any]
Listener = Callable[[Event], None]


@dataclass
class ManagerOptions:
    max_workers: int = 16
    max_retries: int = 3
    retry_base_delay: float = 1.0
    retry_max_delay: float = 60.0
    chunk_size: int = 256 * 1024
    progress_interval: float = 0.1
    speed_window: float = 3.0
    drive_folder_shortcut_mode: str = "follow"
    drive_file_shortcut_mode: str = "follow"
    url_shortcut_formats: tuple[str, ...] = tuple(default_url_shortcut_formats())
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


def _normalize_shortcut_mode(value: Any, fallback: str) -> str:
    if value in ("follow", "as_url", "ignore"):
        return str(value)
    return fallback if fallback in ("follow", "as_url", "ignore") else "follow"


def _resolve_dedup_options(
    defaults: ManagerOptions,
    *,
    drive_folder_shortcut_mode: str | None = None,
    drive_file_shortcut_mode: str | None = None,
    url_shortcut_formats: Any = None,
    file_dedup_mode: str | None = None,
    file_dedup_shortcut_kind: str | None = None,
    folder_dedup_mode: str | None = None,
    folder_dedup_shortcut_kind: str | None = None,
) -> dict[str, Any]:
    folder_shortcut_mode = _normalize_shortcut_mode(
        drive_folder_shortcut_mode
        if drive_folder_shortcut_mode is not None
        else defaults.drive_folder_shortcut_mode,
        "follow",
    )
    file_shortcut_mode = _normalize_shortcut_mode(
        drive_file_shortcut_mode
        if drive_file_shortcut_mode is not None
        else defaults.drive_file_shortcut_mode,
        "follow",
    )

    formats = normalize_url_shortcut_formats(
        url_shortcut_formats
        if url_shortcut_formats is not None
        else defaults.url_shortcut_formats
    )

    file_mode = (
        file_dedup_mode
        if file_dedup_mode in FILE_DEDUP_MODES
        else defaults.file_dedup_mode
    )
    if file_mode not in FILE_DEDUP_MODES:
        file_mode = "copy"

    file_kind = (
        file_dedup_shortcut_kind
        if file_dedup_shortcut_kind in SHORTCUT_KINDS
        else defaults.file_dedup_shortcut_kind
    )
    if file_kind not in SHORTCUT_KINDS:
        file_kind = "symlink_fallback"

    folder_mode = (
        folder_dedup_mode
        if folder_dedup_mode in FOLDER_DEDUP_MODES
        else defaults.folder_dedup_mode
    )
    if folder_mode not in FOLDER_DEDUP_MODES or folder_shortcut_mode != "follow":
        folder_mode = "no_recursion"

    folder_kind = (
        folder_dedup_shortcut_kind
        if folder_dedup_shortcut_kind in SHORTCUT_KINDS
        else defaults.folder_dedup_shortcut_kind
    )
    if folder_kind not in SHORTCUT_KINDS:
        folder_kind = "symlink_fallback"

    return {
        "drive_folder_shortcut_mode": folder_shortcut_mode,
        "drive_file_shortcut_mode": file_shortcut_mode,
        "url_shortcut_formats": formats,
        "file_dedup_mode": file_mode,
        "file_dedup_shortcut_kind": file_kind,
        "folder_dedup_mode": folder_mode,
        "folder_dedup_shortcut_kind": folder_kind,
    }


def _resolve_google_options(
    defaults: ManagerOptions,
    *,
    gdocs_export_format: str | None = None,
    gsheets_export_format: str | None = None,
    gslides_export_format: str | None = None,
    gdocs_screenshot_fallback: bool | None = None,
    gdocs_screenshot_dpi: int | None = None,
    gdocs_screenshot_compression_quality: int | None = None,
) -> dict[str, Any]:
    gdocs_fmt = (
        gdocs_export_format
        if gdocs_export_format in GDOCS_EXPORT_FORMATS
        else defaults.gdocs_export_format
    )
    if gdocs_fmt not in GDOCS_EXPORT_FORMATS:
        gdocs_fmt = "docx"

    gsheets_fmt = (
        gsheets_export_format
        if gsheets_export_format in GSHEETS_EXPORT_FORMATS
        else defaults.gsheets_export_format
    )
    if gsheets_fmt not in GSHEETS_EXPORT_FORMATS:
        gsheets_fmt = "xlsx"

    gslides_fmt = (
        gslides_export_format
        if gslides_export_format in GSLIDES_EXPORT_FORMATS
        else defaults.gslides_export_format
    )
    if gslides_fmt not in GSLIDES_EXPORT_FORMATS:
        gslides_fmt = "pptx"

    fallback = (
        bool(gdocs_screenshot_fallback)
        if gdocs_screenshot_fallback is not None
        else bool(defaults.gdocs_screenshot_fallback)
    )
    try:
        dpi = int(
            gdocs_screenshot_dpi
            if gdocs_screenshot_dpi is not None
            else defaults.gdocs_screenshot_dpi
        )
    except (TypeError, ValueError):
        dpi = 100
    dpi = max(20, min(200, dpi))

    try:
        compression = int(
            gdocs_screenshot_compression_quality
            if gdocs_screenshot_compression_quality is not None
            else defaults.gdocs_screenshot_compression_quality
        )
    except (TypeError, ValueError):
        compression = 75
    compression = max(1, min(100, compression))

    return {
        "gdocs_export_format": gdocs_fmt,
        "gsheets_export_format": gsheets_fmt,
        "gslides_export_format": gslides_fmt,
        "gdocs_screenshot_fallback": fallback,
        "gdocs_screenshot_dpi": dpi,
        "gdocs_screenshot_compression_quality": compression,
    }


class DownloadManager:
    def __init__(
        self,
        drive_factory: Callable[[str], Any],
        listener: Listener | None = None,
        concurrency: int = 3,
        options: ManagerOptions | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        screenshot_fallback: Callable[
            [str, str, str, Path, Callable[[], bool]], int | None
        ]
        | None = None,
    ):
        self._drive_factory = drive_factory
        self._listener = listener
        self._options = options or ManagerOptions()
        self._concurrency = max(1, min(8, int(concurrency)))
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._screenshot_fallback = screenshot_fallback

        self._lock = threading.RLock()
        self._jobs: dict[str, DownloadJob] = {}
        self._queued: deque[str] = deque()
        self._running: set[str] = set()
        self._reserved: set[str] = set()
        self._job_reservations: dict[str, set[str]] = {}
        self._samples: dict[str, deque[tuple[float, int]]] = {}
        self._last_emit: dict[str, float] = {}
        self._priority_items: dict[str, list[str]] = {}
        self._shutdown = False
        self._executor = ThreadPoolExecutor(
            max_workers=max(self._options.max_workers, self._concurrency, 1),
            thread_name_prefix="rqrive-dl",
        )

    # =============================================================== public API
    @property
    def concurrency(self) -> int:
        with self._lock:
            return self._concurrency

    def set_concurrency(self, value: int) -> None:
        try:
            new_value = max(1, min(8, int(value)))
        except (TypeError, ValueError):
            return
        with self._lock:
            if new_value == self._concurrency:
                return
            self._concurrency = new_value
            self._pump_locked()

    def add_job(
        self,
        source_input: str,
        *,
        account_id: str,
        account_email: str = "",
        destination: str,
        collision_policy: str = "rename",
        target: DriveTarget | None = None,
        drive_folder_shortcut_mode: str | None = None,
        drive_file_shortcut_mode: str | None = None,
        url_shortcut_formats: Any = None,
        file_dedup_mode: str | None = None,
        file_dedup_shortcut_kind: str | None = None,
        folder_dedup_mode: str | None = None,
        folder_dedup_shortcut_kind: str | None = None,
        gdocs_export_format: str | None = None,
        gsheets_export_format: str | None = None,
        gslides_export_format: str | None = None,
        gdocs_screenshot_fallback: bool | None = None,
        gdocs_screenshot_dpi: int | None = None,
        gdocs_screenshot_compression_quality: int | None = None,
        gdocs_fallback_item_ids: list[str] | None = None,
        selected_paths: list[str] | None = None,
        start_paused: bool = False,
    ) -> dict[str, Any]:
        """Queue a new download job; returns its initial snapshot."""
        parsed = target if target is not None else parse_drive_input(source_input)
        if not account_id:
            raise InvalidDriveInput("Choose an account for this download.")
        if not destination or not str(destination).strip():
            raise InvalidDriveInput("Choose a destination folder.")
        try:
            destination_path = str(
                Path(os.path.expandvars(str(destination).strip()))
                .expanduser()
                .resolve(strict=False)
            )
        except (OSError, RuntimeError, ValueError) as exc:
            raise InvalidDriveInput(
                "The destination folder path is not valid."
            ) from exc
        policy = (
            collision_policy
            if collision_policy in ("rename", "overwrite", "skip")
            else "rename"
        )
        resolved = _resolve_dedup_options(
            self._options,
            drive_folder_shortcut_mode=drive_folder_shortcut_mode,
            drive_file_shortcut_mode=drive_file_shortcut_mode,
            url_shortcut_formats=url_shortcut_formats,
            file_dedup_mode=file_dedup_mode,
            file_dedup_shortcut_kind=file_dedup_shortcut_kind,
            folder_dedup_mode=folder_dedup_mode,
            folder_dedup_shortcut_kind=folder_dedup_shortcut_kind,
        )
        google_opts = _resolve_google_options(
            self._options,
            gdocs_export_format=gdocs_export_format,
            gsheets_export_format=gsheets_export_format,
            gslides_export_format=gslides_export_format,
            gdocs_screenshot_fallback=gdocs_screenshot_fallback,
            gdocs_screenshot_dpi=gdocs_screenshot_dpi,
            gdocs_screenshot_compression_quality=gdocs_screenshot_compression_quality,
        )
        selection = (
            [str(path) for path in selected_paths]
            if selected_paths is not None
            else None
        )
        fallback_item_ids: list[str] = []
        for raw_item_id in gdocs_fallback_item_ids or []:
            item_id = str(raw_item_id or "").strip()
            if item_id and item_id not in fallback_item_ids:
                fallback_item_ids.append(item_id)

        with self._lock:
            job_id = uuid.uuid4().hex[:12]
            while job_id in self._jobs:
                job_id = uuid.uuid4().hex[:12]
            job = DownloadJob(
                id=job_id,
                source_input=(source_input or "").strip(),
                item_id=parsed.id,
                account_id=account_id,
                account_email=account_email,
                destination=destination_path,
                collision_policy=policy,
                drive_folder_shortcut_mode=resolved["drive_folder_shortcut_mode"],
                drive_file_shortcut_mode=resolved["drive_file_shortcut_mode"],
                url_shortcut_formats=list(resolved["url_shortcut_formats"]),
                file_dedup_mode=resolved["file_dedup_mode"],
                file_dedup_shortcut_kind=resolved["file_dedup_shortcut_kind"],
                folder_dedup_mode=resolved["folder_dedup_mode"],
                folder_dedup_shortcut_kind=resolved["folder_dedup_shortcut_kind"],
                gdocs_export_format=google_opts["gdocs_export_format"],
                gsheets_export_format=google_opts["gsheets_export_format"],
                gslides_export_format=google_opts["gslides_export_format"],
                gdocs_screenshot_fallback=google_opts["gdocs_screenshot_fallback"],
                gdocs_screenshot_dpi=google_opts["gdocs_screenshot_dpi"],
                gdocs_screenshot_compression_quality=google_opts[
                    "gdocs_screenshot_compression_quality"
                ],
                gdocs_fallback_item_ids=fallback_item_ids,
                selected_paths=selection,
                created_at=self._wall_clock(),
                status=JobStatus.PAUSED if start_paused else JobStatus.QUEUED,
            )
            self._jobs[job_id] = job
            if not start_paused:
                self._queued.append(job_id)
            snapshot = job.to_snapshot()
            self._emit({"type": "job_added", "job": snapshot})
            if not start_paused:
                self._pump_locked()
            return snapshot

    def restore_jobs(self, path: str | os.PathLike[str]) -> list[dict[str, Any]]:
        """Restore persisted job inputs as paused jobs; resolution happens on resume."""
        state_path = Path(path)
        try:
            records = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        restored = []
        if not isinstance(records, list):
            return restored
        for record in records:
            if not isinstance(record, dict):
                continue
            try:
                fallback_item_ids: list[str] = []
                raw_ids = record.get("gdocsFallbackItemIds")
                if isinstance(raw_ids, list):
                    fallback_item_ids.extend(str(value) for value in raw_ids if value)
                raw_items = record.get("items")
                if isinstance(raw_items, list):
                    for raw_item in raw_items:
                        if (
                            isinstance(raw_item, dict)
                            and raw_item.get("gdocsFallback") is True
                            and raw_item.get("itemId")
                        ):
                            fallback_item_ids.append(str(raw_item["itemId"]))
                snap = self.add_job(
                    str(record.get("sourceInput", "")),
                    account_id=str(record.get("accountId", "")),
                    account_email=str(record.get("accountEmail", "")),
                    destination=str(record.get("destination", "")),
                    collision_policy=str(record.get("collisionPolicy", "rename")),
                    drive_folder_shortcut_mode=record.get("driveFolderShortcutMode"),
                    drive_file_shortcut_mode=record.get("driveFileShortcutMode"),
                    url_shortcut_formats=record.get("urlShortcutFormats"),
                    file_dedup_mode=record.get("fileDedupMode"),
                    file_dedup_shortcut_kind=record.get("fileDedupShortcutKind"),
                    folder_dedup_mode=record.get("folderDedupMode"),
                    folder_dedup_shortcut_kind=record.get("folderDedupShortcutKind"),
                    gdocs_export_format=record.get("gdocsExportFormat"),
                    gsheets_export_format=record.get("gsheetsExportFormat"),
                    gslides_export_format=record.get("gslidesExportFormat"),
                    gdocs_screenshot_fallback=record.get("gdocsScreenshotFallback"),
                    gdocs_screenshot_dpi=record.get("gdocsScreenshotDpi"),
                    gdocs_screenshot_compression_quality=record.get("gdocsScreenshotCompressionQuality"),
                    gdocs_fallback_item_ids=fallback_item_ids,
                    selected_paths=record.get("selectedPaths") if record.get("hasSelection") else None,
                    start_paused=True,
                )
                restored.append(snap)
            except Exception as exc:
                failed = dict(record)
                failed.update(status="failed", error=f"Could not restore queued download: {exc}")
                restored.append(failed)
        return restored

    def export_recoverable(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                job.to_snapshot() for job in self._jobs.values()
                if job.status in (JobStatus.PAUSED, JobStatus.QUEUED, JobStatus.RESOLVING, JobStatus.DOWNLOADING)
                and not job.cancel_requested
            ]

    def pause(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.cancel_requested:
                return False
            if job.status == JobStatus.QUEUED:
                job.pause_requested = True
                for entry in job.items:
                    if entry.status == ITEM_PENDING:
                        entry.status = ITEM_PAUSED
                job.status = JobStatus.PAUSED
                self._drop_pending_queue_entry_locked(job_id)
                self._reset_speed_locked(job_id)
                self._emit_job_locked("job_updated", job)
                return True
            if job.status in RUNNING_STATUSES:
                if job.pause_requested:
                    return False
                job.pause_requested = True
                for entry in job.items:
                    if entry.status == ITEM_DOWNLOADING:
                        entry.pause_requested = True
                    elif entry.status == ITEM_PENDING:
                        entry.status = ITEM_PAUSED
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return True
            return False

    def resume(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != JobStatus.PAUSED:
                return False
            job.pause_requested = False
            job.cancel_requested = False
            for entry in job.items:
                if entry.status == ITEM_PAUSED:
                    entry.status = ITEM_PENDING
                    entry.pause_requested = False
            job.status = JobStatus.QUEUED
            job.speed_bps = 0.0
            job.eta_seconds = -1
            self._reset_speed_locked(job_id)
            self._queued.append(job_id)
            self._emit_job_locked("job_updated", job)
            self._pump_locked()
            return True

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in FINISHED_STATUSES:
                return False
            job.cancel_requested = True
            if job.status in (JobStatus.QUEUED, JobStatus.PAUSED):
                # No worker owns this job right now (or it has not started yet).
                self._finalize_locked(job, JobStatus.CANCELED)
                return True
            # Mark any pending/queued subitems canceled right away so big folders
            # reflect cancellation immediately even while resolving or unwinding.
            for entry in job.items:
                if entry.status in (ITEM_PENDING, ITEM_PAUSED):
                    entry.status = ITEM_CANCELED
                    entry.downloaded = 0
                elif entry.status == ITEM_DOWNLOADING:
                    entry.cancel_requested = True
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return True

    def retry(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in (JobStatus.FAILED, JobStatus.CANCELED):
                return False
            job.error = ""
            job.finished_at = 0.0
            job.speed_bps = 0.0
            job.eta_seconds = -1
            job.pause_requested = False
            job.cancel_requested = False
            if not job.resolved:
                job.items = []
                job.directories = []
                job.notes = []
                job.total_bytes = 0
                job.downloaded_bytes = 0
                job.destination_path = ""
            else:
                for item in job.items:
                    if item.status in (ITEM_FAILED, ITEM_CANCELED, ITEM_DOWNLOADING):
                        item.status = ITEM_PENDING
                        item.error = ""
            job.status = JobStatus.QUEUED
            self._reset_speed_locked(job_id)
            self._queued.append(job_id)
            self._emit_job_locked("job_updated", job)
            self._pump_locked()
            return True

    def remove_job(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            if job.status not in FINISHED_STATUSES and job.status != JobStatus.PAUSED:
                return False
            if job.status == JobStatus.PAUSED:
                # Clean partial .part files belonging to this paused job.
                self._cleanup_partials_locked(job)
                self._release_job_reservations_locked(job_id)
                self._drop_pending_queue_entry_locked(job_id)
            self._release_job_reservations_locked(job_id)
            self._jobs.pop(job_id, None)
            self._samples.pop(job_id, None)
            self._last_emit.pop(job_id, None)
            self._emit({"type": "job_removed", "jobId": job_id})
            return True

    def clear_finished(self) -> int:
        with self._lock:
            ids = [
                job_id
                for job_id, job in self._jobs.items()
                if job.status in FINISHED_STATUSES
            ]
            for job_id in ids:
                self._release_job_reservations_locked(job_id)
                self._jobs.pop(job_id, None)
                self._samples.pop(job_id, None)
                self._last_emit.pop(job_id, None)
                self._emit({"type": "job_removed", "jobId": job_id})
            return len(ids)

    def get_snapshot(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_snapshot() if job is not None else None

    def job_snapshot(self, job_id: str) -> dict[str, Any] | None:
        """Alias used by the CLI polling loop."""
        return self.get_snapshot(job_id)

    def snapshots(self) -> list[dict[str, Any]]:
        with self._lock:
            return [job.to_snapshot() for job in self._jobs.values()]

    def preview(
        self,
        item_id: str,
        account_id: str,
        *,
        drive_folder_shortcut_mode: str | None = None,
        drive_file_shortcut_mode: str | None = None,
        url_shortcut_formats: Any = None,
        file_dedup_mode: str | None = None,
        file_dedup_shortcut_kind: str | None = None,
        folder_dedup_mode: str | None = None,
        folder_dedup_shortcut_kind: str | None = None,
        gdocs_export_format: str | None = None,
        gsheets_export_format: str | None = None,
        gslides_export_format: str | None = None,
        abort: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Resolve a folder/file tree for pre-download exploration (blocking)."""
        from .traversal import build_preview

        resolved = _resolve_dedup_options(
            self._options,
            drive_folder_shortcut_mode=drive_folder_shortcut_mode,
            drive_file_shortcut_mode=drive_file_shortcut_mode,
            url_shortcut_formats=url_shortcut_formats,
            file_dedup_mode=file_dedup_mode,
            file_dedup_shortcut_kind=file_dedup_shortcut_kind,
            folder_dedup_mode=folder_dedup_mode,
            folder_dedup_shortcut_kind=folder_dedup_shortcut_kind,
        )
        google_opts = _resolve_google_options(
            self._options,
            gdocs_export_format=gdocs_export_format,
            gsheets_export_format=gsheets_export_format,
            gslides_export_format=gslides_export_format,
        )
        opts = TraversalOptions(
            drive_folder_shortcut_mode=resolved["drive_folder_shortcut_mode"],
            drive_file_shortcut_mode=resolved["drive_file_shortcut_mode"],
            url_shortcut_formats=resolved["url_shortcut_formats"],
            file_dedup_mode=resolved["file_dedup_mode"],
            file_dedup_shortcut_kind=resolved["file_dedup_shortcut_kind"],
            folder_dedup_mode=resolved["folder_dedup_mode"],
            folder_dedup_shortcut_kind=resolved["folder_dedup_shortcut_kind"],
            gdocs_export_format=google_opts["gdocs_export_format"],
            gsheets_export_format=google_opts["gsheets_export_format"],
            gslides_export_format=google_opts["gslides_export_format"],
        )
        client = self._drive_factory(account_id)
        try:
            return build_preview(client, item_id, opts, abort=abort)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    def set_item_included(
        self, job_id: str, relative_path: str, included: bool
    ) -> bool:
        """Toggle a not-yet-finished item's inclusion (exploration during download)."""
        target = str(relative_path or "").replace("\\", "/").strip("/").casefold()
        if not target:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or not job.resolved or job.status in FINISHED_STATUSES:
                return False
            item = next(
                (
                    entry
                    for entry in job.items
                    if entry.relative_path.replace("\\", "/").strip("/").casefold()
                    == target
                ),
                None,
            )
            if item is None:
                return False
            if item.status == ITEM_UNSUPPORTED or item.status in (
                ITEM_DONE,
                ITEM_DOWNLOADING,
            ):
                return False
            if included:
                if item.status not in (
                    ITEM_SKIPPED,
                    ITEM_PAUSED,
                    ITEM_CANCELED,
                    ITEM_FAILED,
                ):
                    return False
                item.status = ITEM_PENDING
                item.pause_requested = False
                item.cancel_requested = False
                item.error = ""
            else:
                if item.status in (ITEM_SKIPPED, ITEM_CANCELED):
                    return False
                item.status = ITEM_SKIPPED
                item.pause_requested = False
                item.downloaded = 0
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return True

    def pause_item(self, job_id: str, relative_path: str) -> bool:
        """Pause a single subitem (keeping .part) without stopping other included files."""
        target = str(relative_path or "").replace("\\", "/").strip("/").casefold()
        if not target:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or not job.resolved or job.status in FINISHED_STATUSES:
                return False
            item = next(
                (
                    entry
                    for entry in job.items
                    if entry.relative_path.replace("\\", "/").strip("/").casefold()
                    == target
                ),
                None,
            )
            if item is None or item.status in (
                ITEM_DONE,
                ITEM_UNSUPPORTED,
                ITEM_PAUSED,
                ITEM_CANCELED,
            ):
                return False
            if item.status == ITEM_DOWNLOADING:
                item.pause_requested = True
                self._emit_job_locked("job_updated", job)
                return True
            item.status = ITEM_PAUSED
            item.pause_requested = False
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return True

    def resume_item(self, job_id: str, relative_path: str) -> bool:
        """Resume a single paused/skipped/failed/canceled subitem."""
        target = str(relative_path or "").replace("\\", "/").strip("/").casefold()
        if not target:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
            if (
                job is None
                or not job.resolved
                or job.status in (JobStatus.COMPLETED, JobStatus.FAILED)
            ):
                return False
            item = next(
                (
                    entry
                    for entry in job.items
                    if entry.relative_path.replace("\\", "/").strip("/").casefold()
                    == target
                ),
                None,
            )
            if item is None or item.status not in (
                ITEM_PAUSED,
                ITEM_SKIPPED,
                ITEM_FAILED,
                ITEM_CANCELED,
            ):
                return False
            item.status = ITEM_PENDING
            item.pause_requested = False
            item.cancel_requested = False
            item.error = ""
            if job.status in (JobStatus.PAUSED, JobStatus.CANCELED):
                job.pause_requested = False
                job.cancel_requested = False
                job.error = ""
                job.finished_at = 0.0
                job.status = JobStatus.QUEUED
                job.speed_bps = 0.0
                job.eta_seconds = -1
                self._reset_speed_locked(job_id)
                self._queued.append(job_id)
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                self._pump_locked()
            else:
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
            return True

    def resume_items(self, job_id: str, relative_paths: list[str]) -> bool:
        """Atomically resume multiple paused/skipped/failed/canceled subitems."""
        targets: set[str] = set()
        for raw in relative_paths or []:
            norm = str(raw or "").replace("\\", "/").strip("/").casefold()
            if norm:
                targets.add(norm)
        if not targets:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
            if (
                job is None
                or not job.resolved
                or job.status in (JobStatus.COMPLETED, JobStatus.FAILED)
            ):
                return False
            resumed_any = False
            for entry in job.items:
                norm = entry.relative_path.replace("\\", "/").strip("/").casefold()
                if norm not in targets:
                    continue
                if entry.status in (
                    ITEM_PAUSED,
                    ITEM_SKIPPED,
                    ITEM_FAILED,
                    ITEM_CANCELED,
                ):
                    entry.status = ITEM_PENDING
                    entry.pause_requested = False
                    entry.cancel_requested = False
                    entry.error = ""
                    resumed_any = True
            if not resumed_any:
                return False
            if job.status in (JobStatus.PAUSED, JobStatus.CANCELED):
                job.pause_requested = False
                job.cancel_requested = False
                job.error = ""
                job.finished_at = 0.0
                job.status = JobStatus.QUEUED
                job.speed_bps = 0.0
                job.eta_seconds = -1
                self._reset_speed_locked(job_id)
                self._queued.append(job_id)
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                self._pump_locked()
            else:
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
            return True

    def resume_items_now(self, job_id: str, relative_paths: list[str]) -> bool:
        """Immediately prioritize selected paused/canceled subitems within concurrency."""
        targets: list[str] = []
        seen: set[str] = set()
        for raw in relative_paths or []:
            norm = str(raw or "").replace("\\", "/").strip("/").casefold()
            if norm and norm not in seen:
                seen.add(norm)
                targets.append(norm)
        if not targets:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
            if (
                job is None
                or not job.resolved
                or job.status in (JobStatus.COMPLETED, JobStatus.FAILED)
            ):
                return False
            max_slots = max(1, self._concurrency)
            if len(targets) > max_slots:
                return False
            by_norm = {
                entry.relative_path.replace("\\", "/").strip("/").casefold(): entry
                for entry in job.items
            }
            selected_items = [by_norm[norm] for norm in targets if norm in by_norm]
            resumable = [
                entry
                for entry in selected_items
                if entry.status in (ITEM_PAUSED, ITEM_CANCELED)
            ]
            if not resumable:
                return False
            for entry in resumable:
                entry.status = ITEM_PENDING
                entry.pause_requested = False
                entry.cancel_requested = False
                entry.error = ""
            # Track priority order so the dynamic scheduler picks these first.
            priority_norms = [
                entry.relative_path.replace("\\", "/").strip("/").casefold()
                for entry in resumable
            ]
            existing = self._priority_items.get(job_id, [])
            merged = priority_norms + [p for p in existing if p not in priority_norms]
            self._priority_items[job_id] = merged
            # Pause enough unrelated downloading items to free slots immediately.
            target_ids = {id(entry) for entry in selected_items}
            active_others = [
                entry
                for entry in job.items
                if entry.status == ITEM_DOWNLOADING
                and not entry.pause_requested
                and id(entry) not in target_ids
            ]
            active_selected = sum(
                1
                for entry in selected_items
                if entry.status == ITEM_DOWNLOADING and not entry.pause_requested
            )
            needed = active_selected + len(resumable) + len(active_others) - max_slots
            for entry in active_others:
                if needed <= 0:
                    break
                entry.pause_requested = True
                needed -= 1
            if job.status in (JobStatus.PAUSED, JobStatus.CANCELED):
                job.pause_requested = False
                job.cancel_requested = False
                job.error = ""
                job.finished_at = 0.0
                job.status = JobStatus.QUEUED
                job.speed_bps = 0.0
                job.eta_seconds = -1
                self._reset_speed_locked(job_id)
                self._queued.append(job_id)
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                self._pump_locked()
            else:
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
            return True

    def cancel_item(self, job_id: str, relative_path: str) -> bool:
        """Cancel a single subitem without stopping other included files."""
        target = str(relative_path or "").replace("\\", "/").strip("/").casefold()
        if not target:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or not job.resolved or job.status in FINISHED_STATUSES:
                return False
            item = next(
                (
                    entry
                    for entry in job.items
                    if entry.relative_path.replace("\\", "/").strip("/").casefold()
                    == target
                ),
                None,
            )
            if item is None or item.status in (
                ITEM_DONE,
                ITEM_UNSUPPORTED,
                ITEM_CANCELED,
            ):
                return False
            if item.status == ITEM_DOWNLOADING:
                item.cancel_requested = True
                self._emit_job_locked("job_updated", job)
                return True
            item.status = ITEM_CANCELED
            item.cancel_requested = False
            item.downloaded = 0
            item.error = ""
            if job.items and all(entry.status == ITEM_CANCELED for entry in job.items):
                job.current_file = ""
                self._finalize_locked(job, JobStatus.CANCELED)
            else:
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
            return True

    def set_listener(self, listener: Listener | None) -> None:
        self._listener = listener

    def shutdown(self, wait: bool = False) -> None:
        with self._lock:
            self._shutdown = True
            self._queued.clear()
            for job_id in list(self._running):
                job = self._jobs.get(job_id)
                if job is not None:
                    job.pause_requested = True
                    for item in job.items:
                        if item.status == ITEM_DOWNLOADING:
                            item.pause_requested = True
                        elif item.status == ITEM_PENDING:
                            item.status = ITEM_PAUSED
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def wait_for_idle(self, timeout: float = 15.0) -> bool:
        """Test helper: wait until no job is queued/resolving/downloading."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                busy = bool(self._running) or any(
                    job.status
                    in (JobStatus.QUEUED, JobStatus.RESOLVING, JobStatus.DOWNLOADING)
                    for job in self._jobs.values()
                )
            if not busy:
                return True
            time.sleep(0.01)
        return False

    # ============================================================== event emitters
    def _emit(self, event: Event) -> None:
        listener = self._listener
        if listener is None:
            return
        try:
            listener(event)
        except Exception:  # pragma: no cover - listener must not break downloads
            log.exception("Download listener raised")

    def _emit_job_locked(self, kind: str, job: DownloadJob) -> None:
        self._emit({"type": kind, "job": job.to_snapshot()})

    # ================================================================= scheduler
    def _pump_locked(self) -> None:
        if self._shutdown:
            return
        while len(self._running) < self._concurrency and self._queued:
            job_id = self._queued.popleft()
            job = self._jobs.get(job_id)
            if job is None or job.status != JobStatus.QUEUED or job_id in self._running:
                continue
            self._running.add(job_id)
            try:
                self._executor.submit(self._run_job_wrapper, job_id)
            except RuntimeError:
                self._running.discard(job_id)
                return

    def _drop_pending_queue_entry_locked(self, job_id: str) -> None:
        try:
            while True:
                self._queued.remove(job_id)
        except ValueError:
            pass

    def _run_job_wrapper(self, job_id: str) -> None:
        try:
            self._execute_job(job_id)
        except BaseException as exc:  # noqa: BLE001 - convert to job failure
            log.exception("Unhandled error while executing download job %s", job_id)
            with self._lock:
                job = self._jobs.get(job_id)
                if (
                    job is not None
                    and job.status not in FINISHED_STATUSES
                    and job.status != JobStatus.PAUSED
                ):
                    self._finalize_locked(
                        job, JobStatus.FAILED, self._friendly_error(exc)
                    )
        finally:
            with self._lock:
                self._running.discard(job_id)
                self._pump_locked()

    # ============================================================== job execution
    def _execute_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != JobStatus.QUEUED:
                return
            if job.cancel_requested:
                self._finalize_locked(job, JobStatus.CANCELED)
                return
            job.started_at = job.started_at or self._wall_clock()
            job.error = ""
            job.pause_requested = False
            self._reset_speed_locked(job_id)

        try:
            client = self._drive_factory(job.account_id)
        except BaseException as exc:  # noqa: BLE001
            if not isinstance(exc, Exception):
                raise
            self._fail_job(job_id, self._friendly_error(exc))
            return

        if not job.resolved:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return
                job.status = JobStatus.RESOLVING
                job.current_file = ""
                self._emit_job_locked("job_updated", job)
            try:
                resolved = self._resolve_job(job_id, client)
            except DownloadAborted:
                self._handle_abort(job_id)
                return
            except ReauthRequiredError as exc:
                self._fail_job(job_id, str(exc) or "Re-authentication required.")
                return
            except (AuthError, DriveApiError) as exc:
                self._fail_job(job_id, self._friendly_error(exc))
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("Unexpected error while resolving job %s", job_id)
                self._fail_job(job_id, self._friendly_error(exc))
                return
            if not resolved:
                return
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return
                if job.cancel_requested or job.pause_requested:
                    self._handle_abort(job_id)
                    return
                job.status = JobStatus.DOWNLOADING
                job.speed_bps = 0.0
                self._emit_job_locked("job_updated", job)

        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if job.cancel_requested or job.pause_requested:
                self._handle_abort(job_id)
                return
            if job.status != JobStatus.DOWNLOADING:
                job.status = JobStatus.DOWNLOADING
                job.speed_bps = 0.0
                self._emit_job_locked("job_updated", job)
            folder_to_prepare = (
                job.kind == "folder"
                and job.destination_path
                and not (
                    job.items and all(item.status == ITEM_SKIPPED for item in job.items)
                )
            )
            root_dir = Path(job.destination_path) if folder_to_prepare else None
            directories = list(job.directories) if folder_to_prepare else []
            dedup_items = [entry for entry in job.items if entry.dedup_action]

        if root_dir is not None:
            try:
                root_dir.mkdir(parents=True, exist_ok=True)
                for relative in directories:
                    if relative:
                        safe_join(root_dir, relative).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._fail_job(
                    job_id, f"Couldn't create destination folder: {exc.strerror or exc}"
                )
                return

        # Run normal items dynamically bounded by self._concurrency so any
        # subitem resumed or re-included while the job is running is picked up
        # immediately when a worker slot is available. Dedup placeholders run
        # after normal copies finish so hardlinks/shortcuts see the first copy.
        stop_job_reason: str | None = None
        auth_failed_item: DownloadItem | None = None
        pool_workers = max(1, self._concurrency)

        def run_one(entry: DownloadItem) -> str:
            nonlocal stop_job_reason, auth_failed_item
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return "canceled"
                job_abort = self._abort_kind_locked(job)
                if job_abort == "cancel":
                    stop_job_reason = "cancel"
                    return "canceled"
                if job_abort == "pause":
                    stop_job_reason = "pause"
                    return "paused"
                if entry.status in (
                    ITEM_DONE,
                    ITEM_SKIPPED,
                    ITEM_PAUSED,
                    ITEM_CANCELED,
                    ITEM_UNSUPPORTED,
                ):
                    return "done"
                if entry.cancel_requested:
                    entry.status = ITEM_CANCELED
                    entry.cancel_requested = False
                    entry.downloaded = 0
                    self._recalc_locked(job)
                    self._emit_job_locked("job_updated", job)
                    return "item_canceled"
                if entry.pause_requested:
                    entry.status = ITEM_PAUSED
                    entry.pause_requested = False
                    self._recalc_locked(job)
                    self._emit_job_locked("job_updated", job)
                    return "item_paused"
            result = self._download_item(job_id, client, entry)
            if result == "auth_failed":
                auth_failed_item = entry
                stop_job_reason = "auth_failed"
            elif result in ("paused", "canceled"):
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        job_abort = self._abort_kind_locked(job)
                        if job_abort:
                            stop_job_reason = job_abort
            return result

        with ThreadPoolExecutor(
            max_workers=pool_workers, thread_name_prefix=f"rqrive-item-{job_id}"
        ) as pool:
            in_flight: dict[Future[str], int] = {}
            in_flight_ids: set[int] = set()
            while True:
                if stop_job_reason is None:
                    with self._lock:
                        job = self._jobs.get(job_id)
                        if job is None:
                            stop_job_reason = "cancel"
                        else:
                            job_abort = self._abort_kind_locked(job)
                            if job_abort is not None:
                                stop_job_reason = job_abort
                            else:
                                max_slots = max(1, min(pool_workers, self._concurrency))
                                priority_list = self._priority_items.get(job_id, [])
                                priority_rank = {
                                    p: idx for idx, p in enumerate(priority_list)
                                }
                                pending_entries = [
                                    entry
                                    for entry in job.items
                                    if not entry.dedup_action
                                    and entry.status == ITEM_PENDING
                                    and id(entry) not in in_flight_ids
                                ]
                                if priority_rank and pending_entries:
                                    pending_entries.sort(
                                        key=lambda entry: priority_rank.get(
                                            entry.relative_path.replace("\\", "/")
                                            .strip("/")
                                            .casefold(),
                                            len(priority_rank),
                                        )
                                    )
                                while pending_entries and len(in_flight) < max_slots:
                                    next_entry = pending_entries.pop(0)
                                    norm_key = (
                                        next_entry.relative_path.replace("\\", "/")
                                        .strip("/")
                                        .casefold()
                                    )
                                    if norm_key in priority_rank:
                                        remaining = [
                                            p
                                            for p in self._priority_items.get(
                                                job_id, []
                                            )
                                            if p != norm_key
                                        ]
                                        if remaining:
                                            self._priority_items[job_id] = remaining
                                        else:
                                            self._priority_items.pop(job_id, None)
                                    entry_key = id(next_entry)
                                    in_flight_ids.add(entry_key)
                                    fut = pool.submit(run_one, next_entry)
                                    in_flight[fut] = entry_key
                if not in_flight:
                    break
                done, _ = wait_futures(
                    list(in_flight.keys()),
                    timeout=0.05,
                    return_when=FIRST_COMPLETED,
                )
                for fut in done:
                    entry_key = in_flight.pop(fut)
                    in_flight_ids.discard(entry_key)
                    fut.result()

        if stop_job_reason is None:
            for entry in dedup_items:
                if stop_job_reason is not None:
                    break
                run_one(entry)

        if stop_job_reason == "auth_failed":
            with self._lock:
                job = self._jobs.get(job_id)
                if job is not None:
                    err_src = (
                        auth_failed_item.error if auth_failed_item is not None else ""
                    )
                    message = job.error or err_src or "Re-authentication required."
                    self._finalize_locked(job, JobStatus.FAILED, message)
            return
        if stop_job_reason in ("paused", "canceled", "pause", "cancel"):
            self._handle_abort(job_id)
            return

        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            abort = self._abort_kind_locked(job)
            if abort == "pause":
                self._finalize_locked(job, JobStatus.PAUSED)
                return
            if abort == "cancel":
                self._finalize_locked(job, JobStatus.CANCELED)
                return
            failed = [item for item in job.items if item.status == ITEM_FAILED]
            paused_or_pending = [
                item for item in job.items if item.status in (ITEM_PAUSED, ITEM_PENDING)
            ]
            if failed:
                if len(failed) == 1:
                    message = failed[0].error or "Download failed."
                else:
                    first = failed[0]
                    message = (
                        f"{len(failed)} of {len(job.items)} files failed. "
                        f"{first.name}: {first.error or 'Download failed.'}"
                    )
                job.current_file = ""
                self._finalize_locked(job, JobStatus.FAILED, message)
            elif paused_or_pending:
                job.current_file = ""
                self._finalize_locked(job, JobStatus.PAUSED)
            elif job.items and all(item.status == ITEM_CANCELED for item in job.items):
                job.current_file = ""
                self._finalize_locked(job, JobStatus.CANCELED)
            else:
                self._finalize_locked(job, JobStatus.COMPLETED)

    def _resolve_job(self, job_id: str, client: Any) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            item_id = job.item_id
            destination = Path(job.destination)
            policy = job.collision_policy
            options = TraversalOptions(
                drive_folder_shortcut_mode=job.drive_folder_shortcut_mode,
                drive_file_shortcut_mode=job.drive_file_shortcut_mode,
                url_shortcut_formats=list(job.url_shortcut_formats),
                file_dedup_mode=job.file_dedup_mode,
                file_dedup_shortcut_kind=job.file_dedup_shortcut_kind,
                folder_dedup_mode=job.folder_dedup_mode,
                folder_dedup_shortcut_kind=job.folder_dedup_shortcut_kind,
                gdocs_export_format=job.gdocs_export_format,
                gsheets_export_format=job.gsheets_export_format,
                gslides_export_format=job.gslides_export_format,
                selected_paths=job.selected_paths,
            )

        abort_cb = lambda: self._abort_requested(job_id) is not None  # noqa: E731
        root = client.get_metadata(item_id, abort=abort_cb)
        root = resolve_root_shortcut(client, root, options, abort=abort_cb)

        if root.is_folder:
            result = resolve_folder(client, root, options, abort=abort_cb)
            items = result.items
            folders = result.directories
            notes = list(result.notes)
            root_name = sanitize_filename(root.name, "Drive Folder")

            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return False
                if self._abort_kind_locked(job) is not None:
                    raise DownloadAborted("aborted before resolution committed")
                self._apply_persisted_fallback_items_locked(job, items)
                target_dir, skip = resolve_collision(
                    destination / root_name,
                    policy,
                    is_dir=True,
                    reserved=self._reserved if policy == "rename" else None,
                )
                if skip:
                    for item in items:
                        item.status = ITEM_SKIPPED
                        item.downloaded = 0
                    folders = []
                else:
                    # Reserve the chosen folder name so a concurrent folder job
                    # with the same name under "rename" gets a distinct folder.
                    self._reserve_item_locked(job_id, target_dir)
                job.kind = "folder"
                job.title = root.name or root_name
                job.items = items
                job.directories = folders
                job.notes = notes
                job.destination_path = str(target_dir)
                job.resolved = True
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
            return True

        # Single file (or a set of URL shortcut files for a direct shortcut target).
        plan = build_file_plan(root, options)
        items = plan.items
        safe_name = items[0].name if items else sanitize_filename(root.name, "download")
        if not items:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return False
                if self._abort_kind_locked(job) is not None:
                    raise DownloadAborted("aborted before resolution committed")
                job.kind = "file"
                job.title = root.name or safe_name
                job.items = []
                job.directories = []
                job.notes = list(plan.notes)
                job.destination_path = ""
                job.resolved = True
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
            return True
        if not items:
            items = [
                DownloadItem(
                    item_id=root.id,
                    name=safe_name,
                    relative_path=safe_name,
                    size=int(root.size or 0),
                    size_known=root.size is not None,
                    mime_type=root.mime_type,
                    is_google_native=root.is_google_native,
                    native_label=root.native_label,
                )
            ]
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            if self._abort_kind_locked(job) is not None:
                raise DownloadAborted("aborted before resolution committed")
            self._apply_persisted_fallback_items_locked(job, items)
            job.kind = "file"
            job.title = root.name or safe_name
            job.items = items
            job.directories = []
            job.notes = list(plan.notes)
            job.destination_path = str(destination / items[0].relative_path)
            job.resolved = True
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
        return True

    # =============================================================== fallback helpers
    @staticmethod
    def _apply_persisted_fallback_items_locked(
        job: DownloadJob, items: list[DownloadItem]
    ) -> None:
        if not job.gdocs_fallback_item_ids:
            return
        wanted = set(job.gdocs_fallback_item_ids)
        for entry in items:
            if entry.item_id in wanted and entry.is_google_native:
                entry.gdocs_fallback = True

    # =============================================================== dedup helpers
    def _dedup_source_path(self, job: DownloadJob, item: DownloadItem) -> Path | None:
        """Resolve the first local copy targeted by a Hardlink or local shortcut."""
        target = str(item.dedup_target or "").replace("\\", "/").strip("/")
        if not target:
            return None
        key = target.casefold()
        for entry in job.items:
            if entry is item:
                continue
            if (
                entry.relative_path.replace("\\", "/").strip("/").casefold() == key
                and entry.local_path
            ):
                return Path(entry.local_path)
        if job.kind == "folder" and job.destination_path:
            return safe_join(Path(job.destination_path), target)
        return None

    def _write_local_shortcut_for_item(
        self,
        item: DownloadItem,
        source: Path,
        link_path: Path,
    ) -> int:
        """Create a relative symlink or Windows ``.lnk`` for one dedup item."""
        shortcut_format = item.shortcut_format or "symlink"
        if shortcut_format == "windows_lnk":
            target_name = Path(source.name or item.name or "Shortcut").name
            name = Path(target_name).stem or target_name
            return write_relative_lnk_shortcut(
                link_path,
                source,
                name,
                is_dir=item.dedup_is_directory,
            )
        create_relative_symlink(source, link_path, is_dir=item.dedup_is_directory)
        try:
            return len(os.readlink(link_path).encode("utf-8"))
        except OSError:
            return 0

    def _handle_dedup_item_locked(
        self,
        job_id: str,
        job: DownloadJob,
        item: DownloadItem,
        target: Path,
    ) -> tuple[bool, str]:
        """Apply Hardlink/local shortcut handling while the manager lock is held."""
        if item.dedup_action == "hardlink":
            source = self._dedup_source_path(job, item)
            error = ""
            if source is None or not source.exists() or not source.is_file():
                error = "the first copy is not available"
            else:
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists() or target.is_symlink():
                        target.unlink(missing_ok=True)
                    create_hardlink(source, target)
                except OSError as exc:
                    error = exc.strerror or str(exc)
            if not error and source is not None:
                item.local_path = str(target)
                try:
                    size = target.stat().st_size
                except OSError:
                    size = item.size
                item.size = size
                item.size_known = True
                item.downloaded = size
                item.status = ITEM_DONE
                item.error = ""
                if job.kind == "file":
                    job.destination_path = str(target)
                self._unreserve_item_locked(job_id, target)
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return True, "done"

            job.notes.append(
                f"Hardlink failed for {item.relative_path} ({error}); falling back to copy."
            )
            # Fall back to downloading a normal copy at this path.
            item.dedup_action = ""
            item.dedup_is_directory = False
            item.is_link = False
            item.shortcut_kind = ""
            item.status = ITEM_PENDING
            item.downloaded = 0
            return False, ""

        if item.is_link and item.shortcut_kind == "system":
            source = self._dedup_source_path(job, item)
            source_ok = (
                source is not None
                and source.exists()
                and (source.is_dir() if item.dedup_is_directory else source.is_file())
            )
            if not source_ok:
                item.status = ITEM_FAILED
                item.error = f"Couldn't create shortcut {target.name}: the first copy is not available."
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return True, "failed"
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                length = self._write_local_shortcut_for_item(item, source, target)
            except (OSError, ValueError) as exc:
                detail = (
                    exc.strerror
                    if isinstance(exc, OSError) and exc.strerror
                    else str(exc)
                )
                item.status = ITEM_FAILED
                item.error = f"Couldn't create shortcut {target.name}: {detail}"
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return True, "failed"
            item.local_path = str(target)
            item.size = length
            item.size_known = True
            item.downloaded = length
            item.status = ITEM_DONE
            item.error = ""
            if job.kind == "file":
                job.destination_path = str(target)
            self._unreserve_item_locked(job_id, target)
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return True, "done"

        return False, ""

    # =============================================================== item download
    def _download_item(self, job_id: str, client: Any, item: DownloadItem) -> str:
        opts = self._options
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            abort = self._abort_kind_locked(job)
            if abort == "cancel":
                return "canceled"
            if abort == "pause":
                return "paused"
            if item.status in (ITEM_DONE, ITEM_SKIPPED, ITEM_UNSUPPORTED):
                return "done"
            if item.status == ITEM_CANCELED or item.cancel_requested:
                item.status = ITEM_CANCELED
                item.cancel_requested = False
                item.downloaded = 0
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return "item_canceled"
            if item.status == ITEM_PAUSED or item.pause_requested:
                item.status = ITEM_PAUSED
                item.pause_requested = False
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return "item_paused"

            self._restore_fallback_export_fields_locked(job_id, item)

            policy = job.collision_policy
            if not item.local_path:
                if job.kind == "folder":
                    candidate = safe_join(
                        Path(job.destination_path), item.relative_path, item.name
                    )
                else:
                    candidate = Path(job.destination) / sanitize_filename(
                        item.name, "download"
                    )
                target, skip = resolve_collision(
                    candidate, policy, is_dir=False, reserved=self._reserved
                )
                if skip:
                    item.status = ITEM_SKIPPED
                    item.downloaded = 0
                    item.local_path = str(candidate)
                    if job.kind == "file":
                        job.destination_path = str(candidate)
                    self._recalc_locked(job)
                    self._emit_job_locked("job_updated", job)
                    return "done"
                item.local_path = str(target)
                if job.kind == "file":
                    job.destination_path = str(target)
                self._reserve_item_locked(job_id, target)
            target = Path(item.local_path)

            if item.is_google_native and not item.export_mime_type:
                label = item.native_label or "Google Docs/Sheets/Slides/Colab"
                item.status = ITEM_FAILED
                item.error = f"{label} has no original binary file to download."
                self._emit_job_locked("job_updated", job)
                return "failed"

            is_export = bool(item.export_mime_type)
            screenshot_fallback_enabled = (
                bool(job.gdocs_screenshot_fallback) or item.gdocs_fallback
            )
            screenshot_dpi = int(job.gdocs_screenshot_dpi)
            screenshot_compression = int(job.gdocs_screenshot_compression_quality)

            handled, dedup_result = self._handle_dedup_item_locked(
                job_id, job, item, target
            )
            if handled:
                return dedup_result

            if item.is_link:
                try:
                    shortcut_format = item.shortcut_format or (
                        item.shortcut_formats[0]
                        if item.shortcut_formats
                        else "windows_url"
                    )
                    name = Path(item.name).stem or item.name or "Shortcut"
                    body = build_formatted_url_shortcut(
                        shortcut_format,
                        item.link_url,
                        name,
                        is_dir=item.dedup_is_directory,
                    )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(body)
                except (OSError, ValueError) as exc:
                    detail = (
                        exc.strerror
                        if isinstance(exc, OSError) and exc.strerror
                        else str(exc)
                    )
                    item.status = ITEM_FAILED
                    item.error = f"Couldn't create shortcut {target.name}: {detail}"
                    self._emit_job_locked("job_updated", job)
                    return "failed"
                item.local_path = str(target)
                item.size = len(body)
                item.size_known = True
                item.downloaded = len(body)
                item.status = ITEM_DONE
                item.error = ""
                if job.kind == "file":
                    job.destination_path = str(target)
                self._unreserve_item_locked(job_id, target)
                self._recalc_locked(job)
                self._emit_job_locked("job_updated", job)
                return "done"

            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                item.status = ITEM_FAILED
                item.error = (
                    f"Couldn't create destination folder: {exc.strerror or exc}"
                )
                self._emit_job_locked("job_updated", job)
                return "failed"

            if not item.file_hash:
                from ..drive.models import content_hash

                item.file_hash = content_hash(
                    item_id=item.item_id,
                    name=item.name,
                    size=item.size if item.size_known else None,
                )
            part_path = part_file_path(target, item.file_hash)
            offset = 0
            if not is_export:
                try:
                    if part_path.exists():
                        offset = part_path.stat().st_size
                except OSError:
                    offset = 0
            else:
                self._remove_file_quietly(part_path)
            if item.size_known and offset > item.size:
                offset = 0
                self._remove_file_quietly(part_path)
            elif item.size_known and item.size == 0 and offset > 0:
                offset = 0
                self._remove_file_quietly(part_path)

            item.status = ITEM_DOWNLOADING
            item.error = ""
            item.downloaded = offset
            job.current_file = item.name
            self._recalc_locked(job)
            self._samples[job_id] = deque([(self._clock(), job.downloaded_bytes)])
            self._last_emit.pop(job_id, None)
            self._emit_job_locked("job_updated", job)

        attempt = 0
        completed = False
        actual_size = offset
        abort_cb = lambda: (  # noqa: E731
            self._abort_requested(job_id) is not None
            or item.cancel_requested
            or item.pause_requested
            or item.status in (ITEM_CANCELED, ITEM_PAUSED)
        )

        while not completed:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return "canceled"
                job_abort = self._abort_kind_locked(job)
                if job_abort is not None:
                    abort = job_abort
                elif item.cancel_requested or item.status == ITEM_CANCELED:
                    abort = "item_cancel"
                elif item.pause_requested or item.status == ITEM_PAUSED:
                    abort = "item_pause"
                else:
                    abort = None
            if abort in ("cancel", "item_cancel"):
                self._remove_file_quietly(part_path)
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        item.status = ITEM_CANCELED
                        item.cancel_requested = False
                        item.downloaded = 0
                        self._recalc_locked(job)
                        self._emit_job_locked("job_updated", job)
                return "canceled" if abort == "cancel" else "item_canceled"
            if abort in ("pause", "item_pause"):
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        item.status = ITEM_PAUSED
                        item.pause_requested = False
                        self._recalc_locked(job)
                        self._emit_job_locked("job_updated", job)
                return "paused" if abort == "pause" else "item_paused"

            try:
                if is_export:
                    response = client.open_export(
                        item.item_id, item.export_mime_type, abort=abort_cb
                    )
                else:
                    response = client.open_download(
                        item.item_id, offset=offset, abort=abort_cb
                    )
            except DownloadAborted:
                continue
            except ReauthRequiredError as exc:
                message = str(exc) or "Re-authentication required."
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        item.status = ITEM_FAILED
                        item.error = message
                        job.error = message
                        self._emit_job_locked("job_updated", job)
                return "auth_failed"
            except PermanentDriveError as exc:
                if (
                    is_export
                    and (item.mime_type == GDOCS_MIME or item.gdocs_fallback)
                    and exc.status_code in (403, 404)
                    and screenshot_fallback_enabled
                ):
                    return self._run_screenshot_fallback(
                        job_id,
                        item,
                        target,
                        part_path,
                        dpi=screenshot_dpi,
                        compression=screenshot_compression,
                        abort_cb=abort_cb,
                        export_error=exc,
                    )
                if (
                    exc.status_code == 416
                    and item.size_known
                    and offset > 0
                    and offset >= item.size
                ):
                    actual_size = offset
                    completed = True
                    break
                if exc.status_code == 416 and offset > 0 and attempt < opts.max_retries:
                    offset = 0
                    attempt += 1
                    self._remove_file_quietly(part_path)
                    with self._lock:
                        job = self._jobs.get(job_id)
                        if job is not None:
                            item.downloaded = 0
                            self._recalc_locked(job)
                            self._emit_job_locked("job_updated", job)
                    continue
                return self._mark_item_failed(
                    job_id, item, str(exc) or "Google Drive rejected the download."
                )
            except (RateLimitError, TransientDriveError, TokenRefreshError) as exc:
                if attempt >= opts.max_retries:
                    return self._mark_item_failed(
                        job_id, item, str(exc) or "Google Drive request failed."
                    )
                retry_after = getattr(exc, "retry_after", None)
                delay = self._retry_delay(attempt, retry_after)
                attempt += 1
                if not self._sleep_abortable(job_id, delay):
                    continue
                continue
            except (AuthError, DriveApiError) as exc:
                return self._mark_item_failed(
                    job_id, item, str(exc) or "Google Drive request failed."
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "Unexpected error opening download for %s: %s",
                    item.item_id,
                    type(exc).__name__,
                )
                return self._mark_item_failed(job_id, item, self._friendly_error(exc))

            status_code = int(getattr(response, "status_code", 200))
            if offset > 0 and status_code == 206:
                file_mode = "ab"
            elif offset > 0 and status_code == 200:
                # Server ignored Range (or resource changed): restart cleanly.
                offset = 0
                item.downloaded = 0
                file_mode = "wb"
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        self._samples[job_id] = deque(
                            [(self._clock(), job.downloaded_bytes)]
                        )
                        self._recalc_locked(job)
            else:
                file_mode = "ab" if offset > 0 else "wb"

            written = 0
            stream_error: BaseException | None = None
            abort_kind: str | None = None
            try:
                with open(part_path, file_mode) as handle:
                    for chunk in response.iter_content(chunk_size=opts.chunk_size):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        written += len(chunk)
                        new_size = offset + written
                        abort_kind = self._report_progress(job_id, item, new_size)
                        if abort_kind is not None:
                            handle.flush()
                            break
                    else:
                        handle.flush()
                        abort_kind = None
            except requests.RequestException as exc:
                stream_error = exc
            except OSError as exc:
                self._close_response(response)
                return self._mark_item_failed(
                    job_id,
                    item,
                    f"Couldn't write to {target.name}: {exc.strerror or exc}",
                )
            finally:
                self._close_response(response)

            actual_size = offset + written
            if abort_kind == "cancel":
                self._remove_file_quietly(part_path)
                is_job_abort = False
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        is_job_abort = self._abort_kind_locked(job) is not None
                        item.status = ITEM_CANCELED
                        item.cancel_requested = False
                        item.downloaded = 0
                        self._recalc_locked(job)
                        self._emit_job_locked("job_updated", job)
                return "canceled" if is_job_abort else "item_canceled"
            if abort_kind == "pause":
                is_job_abort = False
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        is_job_abort = self._abort_kind_locked(job) is not None
                        item.status = ITEM_PAUSED
                        item.pause_requested = False
                        self._recalc_locked(job)
                        self._emit_job_locked("job_updated", job)
                return "paused" if is_job_abort else "item_paused"

            if stream_error is not None:
                # Keep the bytes already written and resume with a Range request.
                try:
                    actual_size = part_path.stat().st_size
                except OSError:
                    actual_size = offset + written
                offset = actual_size
                attempt += 1
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        item.downloaded = offset
                        self._recalc_locked(job)
                        self._emit_job_locked("job_updated", job)
                if attempt > opts.max_retries:
                    return self._mark_item_failed(
                        job_id,
                        item,
                        "Network connection was interrupted. Retry to resume the download.",
                    )
                if not self._sleep_abortable(
                    job_id, self._retry_delay(attempt - 1, None)
                ):
                    continue
                continue

            if item.size_known and actual_size < item.size and written > 0:
                # Premature EOF: resume from the bytes we already have.
                offset = actual_size
                attempt += 1
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        item.downloaded = offset
                        self._recalc_locked(job)
                        self._emit_job_locked("job_updated", job)
                if attempt > opts.max_retries:
                    return self._mark_item_failed(
                        job_id,
                        item,
                        "The download ended before the whole file was received.",
                    )
                if not self._sleep_abortable(
                    job_id, self._retry_delay(attempt - 1, None)
                ):
                    continue
                continue
            completed = True

        # Finalize the file on disk (rename .part -> final name, honoring races).
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            if job.collision_policy == "rename" and target.exists():
                # An external process created the name while we were downloading.
                candidate = target
                base, suffix = candidate.stem, candidate.suffix
                counter = 1
                while candidate.exists():
                    candidate = candidate.parent / f"{base} ({counter}){suffix}"
                    counter += 1
                self._unreserve_item_locked(job_id, target)
                target = candidate
                item.local_path = str(target)
                self._reserve_item_locked(job_id, target)
            try:
                os.replace(part_path, target)
            except OSError as exc:
                item.status = ITEM_FAILED
                item.error = (
                    f"Couldn't finalize {target.name}: {exc.strerror or exc}. "
                    "It may be open in another program; retry when it is closed."
                )
                self._emit_job_locked("job_updated", job)
                return "failed"
            item.local_path = str(target)
            if job.kind == "file":
                job.destination_path = str(target)
            item.downloaded = actual_size
            if not item.size_known:
                item.size = actual_size
                item.size_known = True
            item.status = ITEM_DONE
            item.error = ""
            self._unreserve_item_locked(job_id, target)
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
        return "done"

    def _report_progress(
        self, job_id: str, item: DownloadItem, new_downloaded: int
    ) -> str | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "cancel"
            item.downloaded = new_downloaded
            self._recalc_locked(job)
            now = self._clock()
            samples = self._samples.setdefault(job_id, deque())
            samples.append((now, job.downloaded_bytes))
            window = self._options.speed_window
            while len(samples) > 2 and now - samples[0][0] > window:
                samples.popleft()
            if len(samples) >= 2:
                dt = samples[-1][0] - samples[0][0]
                if dt > 1e-6:
                    speed = max(0.0, (samples[-1][1] - samples[0][1]) / dt)
                    job.speed_bps = speed
            last = self._last_emit.get(job_id, -1e9)
            abort = self._abort_kind_locked(job)
            if abort is None:
                if item.cancel_requested or item.status == ITEM_CANCELED:
                    abort = "cancel"
                elif item.pause_requested or item.status == ITEM_PAUSED:
                    abort = "pause"
            if abort is not None or now - last >= self._options.progress_interval:
                self._last_emit[job_id] = now
                self._emit_job_locked("job_updated", job)
            return abort

    def _restore_fallback_export_fields_locked(
        self, job_id: str, item: DownloadItem
    ) -> None:
        """Restore the primary export target before retrying a fallback item."""
        if not item.fallback_original_active:
            return
        if item.local_path:
            self._unreserve_item_locked(job_id, Path(item.local_path))
            item.local_path = ""
        item.name = item.fallback_original_name
        item.mime_type = item.fallback_original_mime_type
        item.export_mime_type = item.fallback_original_export_mime_type
        item.export_extension = item.fallback_original_export_extension
        item.fallback_original_active = False
        item.fallback_original_name = ""
        item.fallback_original_mime_type = ""
        item.fallback_original_export_mime_type = ""
        item.fallback_original_export_extension = ""
        job = self._jobs.get(job_id)
        if job is not None:
            if job.kind == "file" and job.fallback_original_title:
                job.title = job.fallback_original_title
            job.fallback_original_title = ""

    def _fallback_abort_result(
        self, job_id: str, item: DownloadItem, part_path: Path
    ) -> str | None:
        """Resolve a paused/canceled fallback capture without failing the item."""
        self._remove_file_quietly(part_path)
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            job_abort = self._abort_kind_locked(job)
            if job_abort == "cancel" or (
                job_abort is None
                and (item.cancel_requested or item.status == ITEM_CANCELED)
            ):
                abort_kind = "cancel"
            elif job_abort == "pause" or (
                job_abort is None
                and (item.pause_requested or item.status == ITEM_PAUSED)
            ):
                abort_kind = "pause"
            else:
                return None
            job.pages_done = 0
            job.pages_total = 0
            if abort_kind == "cancel":
                item.status = ITEM_CANCELED
                item.cancel_requested = False
                item.pause_requested = False
                item.downloaded = 0
                result = "canceled" if job_abort == "cancel" else "item_canceled"
            elif job_abort == "pause":
                item.status = ITEM_PENDING
                item.pause_requested = False
                item.cancel_requested = False
                result = "paused"
            else:
                item.status = ITEM_PAUSED
                item.pause_requested = False
                item.cancel_requested = False
                result = "item_paused"
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return result

    def _run_screenshot_fallback(
        self,
        job_id: str,
        item: DownloadItem,
        target: Path,
        part_path: Path,
        *,
        dpi: int,
        compression: int,
        abort_cb: Callable[[], bool],
        export_error: PermanentDriveError | None,
    ) -> str:
        """Attempt read-only Google Doc screenshot-to-PDF fallback."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            item.gdocs_fallback = True
            if item.item_id and item.item_id not in job.gdocs_fallback_item_ids:
                job.gdocs_fallback_item_ids.append(item.item_id)
        runner = self._screenshot_fallback
        if runner is None:
            if export_error is not None:
                message = f"{export_error} Screenshot fallback is enabled, but no browser capture runner is available."
            else:
                message = "Screenshot fallback is enabled, but no browser capture runner is available."
            return self._mark_item_failed(job_id, item, message)
        # Screenshot fallback always outputs a PDF even when the primary export
        # format was .docx/.odt/etc.
        if target.suffix.lower() != ".pdf":
            pdf_target = target.with_suffix(".pdf")
            with self._lock:
                self._unreserve_item_locked(job_id, target)
                pdf_target, _skip = resolve_collision(
                    pdf_target, "rename", is_dir=False, reserved=self._reserved
                )
                self._reserve_item_locked(job_id, pdf_target)
            target = pdf_target
        url = preview_url(item.item_id)
        script = build_capture_script(dpi=dpi, compression=compression)

        # Publish the fallback's actual output metadata before capture starts,
        # so the queue immediately shows the PDF name, MIME type, path, and icon.
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            if not item.fallback_original_active:
                item.fallback_original_active = True
                item.fallback_original_name = item.name
                item.fallback_original_mime_type = item.mime_type
                item.fallback_original_export_mime_type = item.export_mime_type
                item.fallback_original_export_extension = item.export_extension
                if job.kind == "file":
                    job.fallback_original_title = job.title
            item.name = target.name
            item.mime_type = "application/pdf"
            item.export_mime_type = "application/pdf"
            item.export_extension = ".pdf"
            item.local_path = str(target)
            item.size = 0
            item.size_known = False
            item.downloaded = 0
            job.current_file = target.name
            if job.kind == "file":
                job.title = target.name
                job.destination_path = str(target)
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)

        aborted = self._fallback_abort_result(job_id, item, part_path)
        if aborted is not None:
            return aborted

        def on_page_progress(current: int, total: int) -> None:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return
                job.pages_done = max(0, int(current))
                job.pages_total = max(0, int(total))
                if total > 0:
                    job.current_file = f"{item.name} (page {current}/{total})"
                self._emit_job_locked("job_updated", job)

        with self._lock:
            job = self._jobs.get(job_id)
            account_id = job.account_id if job is not None else ""
            if job is not None:
                job.pages_done = 0
                job.pages_total = 0

        accepts_progress = False
        accepts_account = False
        try:
            sig = inspect.signature(runner)
            has_var_kw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
            accepts_progress = "progress_cb" in sig.parameters or has_var_kw
            accepts_account = "account_id" in sig.parameters or has_var_kw
        except (TypeError, ValueError):
            accepts_progress = False
            accepts_account = False

        extra_kwargs: dict[str, Any] = {}
        if accepts_progress:
            extra_kwargs["progress_cb"] = on_page_progress
        if accepts_account:
            extra_kwargs["account_id"] = account_id

        try:
            result_size = runner(
                item.item_id, url, script, target, abort_cb, **extra_kwargs
            )
        except DownloadAborted:
            aborted = self._fallback_abort_result(job_id, item, part_path)
            if aborted is not None:
                return aborted
            with self._lock:
                job = self._jobs.get(job_id)
                if job is not None:
                    item.status = ITEM_PENDING
                    item.pause_requested = False
                    job.pages_done = 0
                    job.pages_total = 0
                    self._recalc_locked(job)
                    self._emit_job_locked("job_updated", job)
                    return "paused"
            return "canceled"
        except Exception as exc:  # noqa: BLE001
            aborted = self._fallback_abort_result(job_id, item, part_path)
            if aborted is not None:
                return aborted
            self._remove_file_quietly(part_path)
            with self._lock:
                job = self._jobs.get(job_id)
                if job is not None:
                    job.pages_done = 0
                    job.pages_total = 0
            if export_error is not None:
                message = f"Export blocked ({export_error}); screenshot fallback failed: {exc}"
            else:
                message = f"Screenshot fallback failed: {exc}"
            return self._mark_item_failed(job_id, item, message)

        aborted = self._fallback_abort_result(job_id, item, part_path)
        if aborted is not None:
            return aborted
        self._remove_file_quietly(part_path)
        size = int(result_size) if result_size is not None else 0
        if size <= 0 and target.exists():
            try:
                size = target.stat().st_size
            except OSError:
                size = 0
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            item.local_path = str(target)
            item.size = size
            item.size_known = size > 0
            item.downloaded = size
            item.status = ITEM_DONE
            item.error = ""
            if job.pages_total > 0:
                job.pages_done = job.pages_total
            if job.kind == "file":
                job.destination_path = str(target)
            self._unreserve_item_locked(job_id, target)
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return "done"

    def _mark_item_failed(self, job_id: str, item: DownloadItem, message: str) -> str:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "canceled"
            item.status = ITEM_FAILED
            item.error = message
            self._recalc_locked(job)
            self._emit_job_locked("job_updated", job)
            return "failed"

    # ================================================================== finalize
    def _finalize_locked(
        self, job: DownloadJob, status: JobStatus, error: str = ""
    ) -> None:
        job.status = status
        job.error = error
        job.speed_bps = 0.0
        job.eta_seconds = -1
        job.pause_requested = False
        if status == JobStatus.COMPLETED:
            job.cancel_requested = False
            job.current_file = ""
            job.finished_at = self._wall_clock()
            if job.size_known and job.total_bytes > 0:
                job.downloaded_bytes = job.total_bytes
            self._release_job_reservations_locked(job.id)
        elif status == JobStatus.FAILED:
            job.cancel_requested = False
            job.current_file = ""
            job.finished_at = self._wall_clock()
        elif status == JobStatus.CANCELED:
            job.cancel_requested = False
            job.finished_at = self._wall_clock()
            for entry in job.items:
                if entry.status in (ITEM_PENDING, ITEM_PAUSED, ITEM_DOWNLOADING):
                    entry.status = ITEM_CANCELED
                    entry.pause_requested = False
                    entry.cancel_requested = False
                    entry.downloaded = 0
            self._priority_items.pop(job.id, None)
            self._cleanup_partials_locked(job, reset_to_pending=False)
            self._recalc_locked(job)
            self._release_job_reservations_locked(job.id)
            self._drop_pending_queue_entry_locked(job.id)
            job.current_file = ""
        elif status == JobStatus.PAUSED:
            for entry in job.items:
                if entry.status in (ITEM_PENDING, ITEM_DOWNLOADING):
                    entry.status = ITEM_PAUSED
                    entry.pause_requested = False
            # Parked: keep .part files and path reservations for resume.
            pass
        self._reset_speed_locked(job.id)
        self._emit_job_locked("job_updated", job)

    def _fail_job(self, job_id: str, message: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in FINISHED_STATUSES:
                return
            self._finalize_locked(job, JobStatus.FAILED, message)

    def _handle_abort(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in FINISHED_STATUSES:
                return
            kind = self._abort_kind_locked(job)
            job.cancel_requested = False
            job.pause_requested = False
            if kind == "pause":
                self._finalize_locked(job, JobStatus.PAUSED)
            else:
                self._finalize_locked(job, JobStatus.CANCELED)

    def _abort_kind_locked(self, job: DownloadJob) -> str | None:
        if job.cancel_requested:
            return "cancel"
        if job.pause_requested:
            return "pause"
        return None

    def _abort_requested(self, job_id: str) -> str | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return "cancel"
            if job.cancel_requested:
                return "cancel"
            if job.pause_requested:
                return "pause"
            return None

    # ==================================================================== helpers
    def _sleep_abortable(self, job_id: str, delay: float) -> bool:
        """Sleep for ``delay`` unless paused/cancelled; returns False when aborted."""
        if delay <= 0:
            return self._abort_requested(job_id) is None
        deadline = self._clock() + delay
        while True:
            if self._abort_requested(job_id) is not None:
                return False
            remaining = deadline - self._clock()
            if remaining <= 0:
                return True
            self._sleep(min(0.1, remaining))

    def _retry_delay(self, attempt: int, retry_after: float | None) -> float:
        opts = self._options
        if retry_after is not None:
            return max(0.0, min(opts.retry_max_delay, retry_after))
        base = min(opts.retry_max_delay, opts.retry_base_delay * (2**attempt))
        return base * random.uniform(0.75, 1.0)

    def _recalc_locked(self, job: DownloadJob) -> None:
        total = 0
        downloaded = 0
        size_known = True
        for item in job.items:
            if item.status in (ITEM_SKIPPED, ITEM_UNSUPPORTED, ITEM_CANCELED):
                continue
            total += item.size
            downloaded += item.downloaded
            if not item.size_known:
                size_known = False
        job.total_bytes = total
        job.downloaded_bytes = downloaded
        job.size_known = size_known
        if (
            job.status == JobStatus.DOWNLOADING
            and job.speed_bps > 0
            and size_known
            and total > 0
        ):
            remaining = max(0, total - downloaded)
            job.eta_seconds = int(remaining / job.speed_bps) if remaining > 0 else -1
        else:
            job.eta_seconds = -1

    def _reset_speed_locked(self, job_id: str) -> None:
        self._samples.pop(job_id, None)
        self._last_emit.pop(job_id, None)

    def _reserve_item_locked(self, job_id: str, path: Path) -> None:
        key = normalize_key(path)
        self._reserved.add(key)
        self._job_reservations.setdefault(job_id, set()).add(key)

    def _unreserve_item_locked(self, job_id: str, path: Path) -> None:
        key = normalize_key(path)
        reservations = self._job_reservations.get(job_id)
        if reservations is not None:
            reservations.discard(key)
            if not reservations:
                self._job_reservations.pop(job_id, None)
        # Only drop the global reservation if no other job still holds it.
        still_used = any(key in keys for keys in self._job_reservations.values())
        if not still_used:
            self._reserved.discard(key)

    def _release_job_reservations_locked(self, job_id: str) -> None:
        keys = self._job_reservations.pop(job_id, set())
        for key in keys:
            still_used = any(key in other for other in self._job_reservations.values())
            if not still_used:
                self._reserved.discard(key)

    def _cleanup_partials_locked(
        self, job: DownloadJob, *, reset_to_pending: bool = True
    ) -> None:
        for item in job.items:
            if item.status in (ITEM_DONE, ITEM_SKIPPED, ITEM_UNSUPPORTED):
                continue
            if item.local_path:
                if item.file_hash:
                    part_path = part_file_path(Path(item.local_path), item.file_hash)
                else:
                    part_path = Path(item.local_path).with_name(
                        Path(item.local_path).name + ".part"
                    )
                self._remove_file_quietly(part_path)
            item.local_path = ""
            item.downloaded = 0
            if reset_to_pending and item.status in (
                ITEM_FAILED,
                ITEM_CANCELED,
                ITEM_DOWNLOADING,
                ITEM_PENDING,
            ):
                item.status = ITEM_PENDING
                item.error = ""

    def _friendly_error(self, exc: BaseException) -> str:
        if isinstance(exc, InvalidDriveInput):
            return str(exc)
        if isinstance(exc, (AuthError, DriveApiError)):
            return str(exc) or "Google Drive request failed."
        if isinstance(exc, requests.RequestException):
            return "Network error while contacting Google Drive. Check your connection."
        if isinstance(exc, OSError) and exc.strerror:
            return exc.strerror
        text = str(exc).strip()
        return text or f"{type(exc).__name__}"

    @staticmethod
    def _close_response(response: Any) -> None:
        try:
            response.close()
        except Exception:
            pass

    @staticmethod
    def _remove_file_quietly(path: Path) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
