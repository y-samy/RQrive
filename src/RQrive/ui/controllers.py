"""Qt controllers and list models exposed to QML.

Threading contract
------------------
* Pure-Python services (``AuthService``, ``DownloadManager``) may emit
  events from worker threads.
* Controllers translate those events into Qt signals emitted on the object;
  Qt delivers them to the UI thread via queued connections.
* Blocking calls (OAuth exchange, token refresh) run through
  :class:`RQrive.workers.TaskRunner`.
"""

from __future__ import annotations

import logging
import json
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QModelIndex,
    QObject,
    QTimer,
    QUrl,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices

from ..auth.errors import AuthError, ReauthRequiredError
from ..auth.models import AccountStatus
from ..downloads.manager import DownloadManager
from ..downloads.models import (
    ACTIVE_STATUSES,
    FINISHED_STATUSES,
    SNAPSHOT_ROLES,
    FILE_DEDUP_MODE_LABELS,
    FOLDER_DEDUP_MODE_LABELS,
    JobStatus,
    SHORTCUT_KIND_LABELS,
)
from ..downloads.paths import (
    URL_SHORTCUT_FORMAT_LABELS,
    URL_SHORTCUT_FORMATS,
    default_url_shortcut_formats,
    is_windows,
    normalize_url_shortcut_formats,
    symlinks_available,
)
from ..drive.models import (
    GDOCS_EXPORT_FORMATS,
    GSHEETS_EXPORT_FORMATS,
    GSLIDES_EXPORT_FORMATS,
)
from ..drive.urls import parse_drive_input
from ..storage.settings import (
    COLLISION_POLICIES,
    FILE_DEDUP_MODES,
    FOLDER_DEDUP_MODES,
    MAX_CONCURRENCY,
    MAX_SCREENSHOT_COMPRESSION_QUALITY,
    MAX_SCREENSHOT_DPI,
    MIN_CONCURRENCY,
    MIN_SCREENSHOT_COMPRESSION_QUALITY,
    MIN_SCREENSHOT_DPI,
    SHORTCUT_KINDS,
    SHORTCUT_MODES,
    SettingsStore,
)
from ..workers import TaskRunner

log = logging.getLogger(__name__)

LOGIN_START_URL = "https://accounts.google.com/EmbeddedSetup"
DEVICE_ACTIVITY_URL = "https://myaccount.google.com/device-activity"


def _job_id_list(values: Any) -> list[str]:
    """Normalize a QML list/array of job ids into unique non-empty strings."""
    if values is None:
        return []
    if isinstance(values, str):
        raw = [values]
    else:
        try:
            raw = list(values)
        except TypeError:
            return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if hasattr(item, "toVariant"):
            try:
                item = item.toVariant()
            except Exception:
                pass
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


# ===========================================================================
# Downloads model
# ===========================================================================


class DownloadListModel(QAbstractListModel):
    """List model of download job snapshots; newest jobs appear first."""

    countChanged = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._row_ids: dict[str, int] = {}
        self._role_names = {
            Qt.ItemDataRole.UserRole + index: name
            for index, name in enumerate(SNAPSHOT_ROLES)
        }
        self._all_roles = list(self._role_names.keys())

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict[int, bytes]:  # noqa: N802
        return {role: name.encode("utf-8") for role, name in self._role_names.items()}

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        name = self._role_names.get(role)
        if name is None:
            return None
        return self._rows[index.row()].get(name)

    # ------------------------------------------------------------- mutations
    def set_jobs(self, snapshots: list[dict[str, Any]]) -> None:
        """Replace contents with snapshots ordered newest first."""
        ordered = sorted(snapshots, key=lambda s: s.get("createdAt", 0), reverse=True)
        self.beginResetModel()
        self._rows = ordered
        self._reindex()
        self.endResetModel()
        self.countChanged.emit()

    def upsert(self, snapshot: dict[str, Any], prepend_if_new: bool = False) -> None:
        job_id = str(snapshot.get("id", ""))
        if not job_id:
            return
        existing = self._row_ids.get(job_id)
        if existing is not None:
            self._rows[existing] = snapshot
            idx = self.index(existing, 0)
            self.dataChanged.emit(idx, idx, self._all_roles)
            return
        row = 0 if prepend_if_new else len(self._rows)
        self.beginInsertRows(QModelIndex(), row, row)
        self._rows.insert(row, snapshot)
        self._reindex()
        self.endInsertRows()
        self.countChanged.emit()

    def remove(self, job_id: str) -> None:
        row = self._row_ids.get(job_id)
        if row is None:
            return
        self.beginRemoveRows(QModelIndex(), row, row)
        self._rows.pop(row)
        self._reindex()
        self.endRemoveRows()
        self.countChanged.emit()

    def snapshot(self, job_id: str) -> dict[str, Any] | None:
        row = self._row_ids.get(job_id)
        return self._rows[row] if row is not None else None

    def snapshots(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def _reindex(self) -> None:
        self._row_ids = {
            str(row.get("id", "")): index for index, row in enumerate(self._rows)
        }

    def counts(self) -> dict[str, int]:
        result = {
            "total": len(self._rows),
            "active": 0,
            "running": 0,
            "queued": 0,
            "paused": 0,
            "finished": 0,
            "completed": 0,
            "failed": 0,
            "canceled": 0,
            "completed_items": 0,
            "paused_items": 0,
            "failed_items": 0,
            "canceled_items": 0,
        }
        for row in self._rows:
            status = row.get("status", "")
            if row.get("isActive"):
                result["active"] += 1
            if row.get("isRunning"):
                result["running"] += 1
            if row.get("isFinished"):
                result["finished"] += 1
            if status in result:
                result[status] += 1
            result["completed_items"] += int(row.get("completedItems") or 0)
            result["paused_items"] += int(row.get("pausedItems") or 0)
            result["failed_items"] += int(row.get("failedItems") or 0)
            result["canceled_items"] += int(row.get("canceledItems") or 0)
        return result


class DownloadsController(QObject):
    """QML-facing facade for the download queue."""

    jobsChanged = Signal()
    jobRemoved = Signal(str)
    statsChanged = Signal()
    lastErrorChanged = Signal()
    errorOccurred = Signal(str)
    jobCompleted = Signal(str, str)
    jobFailed = Signal(str, str, str)
    concurrencyChanged = Signal()
    previewBusyChanged = Signal()
    previewReady = Signal(dict)
    previewFailed = Signal(str)
    _managerEvent = Signal(object)

    def __init__(
        self,
        manager: DownloadManager,
        settings: SettingsStore,
        auth_service: Any,
        parent: QObject | None = None,
        accounts_present: bool = True,
    ):
        super().__init__(parent)
        self._manager = manager
        self._settings = settings
        self._auth = auth_service
        self._accounts_required = accounts_present
        self._model = DownloadListModel(self)
        self._last_error = ""
        self._last_status: dict[str, str] = {}
        self._counts = self._model.counts()
        self._preview_busy = False
        self._runner = TaskRunner(self)

        self._managerEvent.connect(self._on_manager_event)
        self._manager.set_listener(self._dispatch_manager_event)
        self._manager.set_concurrency(int(settings.get("concurrency", 3)))
        self._model.countChanged.connect(self._on_count_changed)
        self._model.set_jobs(self._manager.snapshots())
        self._recovery_file = settings.path.parent / "downloads-recovery.json"
        recovered = self._manager.restore_jobs(self._recovery_file)
        for snapshot in recovered:
            self._model.upsert(snapshot, prepend_if_new=True)
        self._save_recovery()

    # ------------------------------------------------------------- properties
    @property
    def model(self) -> DownloadListModel:
        return self._model

    @property
    def manager(self) -> DownloadManager:
        return self._manager

    @Property(int, notify=statsChanged)
    def activeCount(self) -> int:
        return self._counts["active"]

    @Property(int, notify=statsChanged)
    def runningCount(self) -> int:
        return self._counts["running"]

    @Property(int, notify=statsChanged)
    def queuedCount(self) -> int:
        return self._counts["queued"]

    @Property(int, notify=statsChanged)
    def totalCount(self) -> int:
        return self._counts["total"]

    @Property(int, notify=statsChanged)
    def finishedCount(self) -> int:
        return self._counts["finished"]

    @Property(int, notify=statsChanged)
    def failedCount(self) -> int:
        return self._counts["failed"]

    @Property(int, notify=statsChanged)
    def completedCount(self) -> int:
        return self._counts["completed"]

    @Property(int, notify=statsChanged)
    def pausedCount(self) -> int:
        return self._counts["paused"]

    @Property(int, notify=statsChanged)
    def canceledCount(self) -> int:
        return self._counts["canceled"]

    @Property(int, notify=statsChanged)
    def completedItemsCount(self) -> int:
        return self._counts["completed_items"]

    @Property(int, notify=statsChanged)
    def pausedItemsCount(self) -> int:
        return self._counts["paused_items"]

    @Property(int, notify=statsChanged)
    def failedItemsCount(self) -> int:
        return self._counts["failed_items"]

    @Property(int, notify=statsChanged)
    def canceledItemsCount(self) -> int:
        return self._counts["canceled_items"]

    @Property(bool, notify=statsChanged)
    def hasActive(self) -> bool:
        return self._counts["active"] > 0

    @Property(bool, notify=statsChanged)
    def hasFinished(self) -> bool:
        return self._counts["finished"] > 0

    @Property(str, notify=lastErrorChanged)
    def lastError(self) -> str:
        return self._last_error

    @Property(int, notify=concurrencyChanged)
    def concurrency(self) -> int:
        return self._manager.concurrency

    @Property(bool, notify=previewBusyChanged)
    def previewBusy(self) -> bool:
        return self._preview_busy

    # --------------------------------------------------------- event plumbing
    def _dispatch_manager_event(self, event: dict[str, Any]) -> None:
        try:
            self._managerEvent.emit(event)
        except RuntimeError:  # controller already destroyed
            pass

    @Slot(object)
    def _on_manager_event(self, event: object) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind in ("job_added", "job_updated", "job_removed"):
            self._save_recovery()
        if kind == "job_added":
            snapshot = event.get("job")
            if isinstance(snapshot, dict):
                job_id = str(snapshot.get("id", ""))
                self._last_status[job_id] = str(snapshot.get("status", ""))
                self._model.upsert(snapshot, prepend_if_new=True)
                self.jobsChanged.emit()
        elif kind == "job_updated":
            snapshot = event.get("job")
            if isinstance(snapshot, dict):
                job_id = str(snapshot.get("id", ""))
                prev = self._last_status.get(job_id)
                new_status = str(snapshot.get("status", ""))
                self._last_status[job_id] = new_status
                self._model.upsert(snapshot, prepend_if_new=True)
                self._on_count_changed()
                self.jobsChanged.emit()
                if new_status == JobStatus.COMPLETED.value and prev != new_status:
                    self.jobCompleted.emit(job_id, str(snapshot.get("title", "")))
                elif new_status == JobStatus.FAILED.value and prev != new_status:
                    self.jobFailed.emit(
                        job_id,
                        str(snapshot.get("title", "")),
                        str(snapshot.get("error", "")),
                    )
        elif kind == "job_removed":
            job_id = str(event.get("jobId", ""))
            self._last_status.pop(job_id, None)
            self._model.remove(job_id)
            self.jobsChanged.emit()
            if job_id:
                self.jobRemoved.emit(job_id)

    def _save_recovery(self) -> None:
        try:
            self._recovery_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._recovery_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._manager.export_recoverable()), encoding="utf-8")
            temporary.replace(self._recovery_file)
        except (OSError, TypeError, ValueError):
            if self._manager.export_recoverable():
                logging.getLogger(__name__).exception("Could not save download recovery state")

    def _on_count_changed(self) -> None:
        new_counts = self._model.counts()
        if new_counts != self._counts:
            self._counts = new_counts
            self.statsChanged.emit()

    def _set_last_error(self, message: str) -> None:
        if message != self._last_error:
            self._last_error = message
            self.lastErrorChanged.emit()
        if message:
            self.errorOccurred.emit(message)

    # ---------------------------------------------------------------- actions
    def _validate_account(self, account_id: str) -> Any:
        if not account_id:
            raise ValueError("Choose a Google account before adding a download.")
        account = self._auth.get_account(account_id) if self._auth is not None else None
        if self._auth is not None and account is None:
            raise ValueError("The selected account no longer exists.")
        if (
            account is not None
            and account.token_status == AccountStatus.NEEDS_REAUTH.value
        ):
            raise ValueError(
                f"Sign in again for {account.email} before downloading with this account."
            )
        return account

    @staticmethod
    def _format_list(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            raw = [value]
        else:
            try:
                raw = list(value)
            except TypeError:
                return []
        return [str(item).strip().lower() for item in raw if str(item).strip()]

    def _settings_dedup_options(self) -> dict[str, Any]:
        return {
            "drive_folder_shortcut_mode": str(
                self._settings.get("drive_folder_shortcut_mode", "follow")
            ),
            "drive_file_shortcut_mode": str(
                self._settings.get("drive_file_shortcut_mode", "follow")
            ),
            "url_shortcut_formats": list(
                self._settings.get(
                    "url_shortcut_formats", default_url_shortcut_formats()
                )
            ),
            "file_dedup_mode": str(self._settings.get("file_dedup_mode", "copy")),
            "file_dedup_shortcut_kind": str(
                self._settings.get("file_dedup_shortcut_kind", "symlink_fallback")
            ),
            "folder_dedup_mode": str(
                self._settings.get("folder_dedup_mode", "no_recursion")
            ),
            "folder_dedup_shortcut_kind": str(
                self._settings.get("folder_dedup_shortcut_kind", "symlink_fallback")
            ),
        }

    def _settings_google_options(self) -> dict[str, Any]:
        return {
            "gdocs_export_format": str(
                self._settings.get("gdocs_export_format", "docx")
            ),
            "gsheets_export_format": str(
                self._settings.get("gsheets_export_format", "xlsx")
            ),
            "gslides_export_format": str(
                self._settings.get("gslides_export_format", "pptx")
            ),
            "gdocs_screenshot_fallback": bool(
                self._settings.get("gdocs_screenshot_fallback", False)
            ),
            "gdocs_screenshot_dpi": int(
                self._settings.get("gdocs_screenshot_dpi", 100)
            ),
            "gdocs_screenshot_compression_quality": int(
                self._settings.get("gdocs_screenshot_compression_quality", 75)
            ),
        }

    @staticmethod
    def _merge_google_options(
        defaults: dict[str, Any], overrides: Any
    ) -> dict[str, Any]:
        merged = dict(defaults)
        if isinstance(overrides, dict):
            for key in (
                "gdocs_export_format",
                "gsheets_export_format",
                "gslides_export_format",
                "gdocs_screenshot_fallback",
                "gdocs_screenshot_dpi",
                "gdocs_screenshot_compression_quality",
            ):
                if key in overrides and overrides[key] is not None:
                    merged[key] = overrides[key]
        return merged

    @staticmethod
    def _normalized_dedup_options(
        *,
        drive_folder_shortcut_mode: str,
        drive_file_shortcut_mode: str,
        url_shortcut_formats: Any,
        file_dedup_mode: str,
        file_dedup_shortcut_kind: str,
        folder_dedup_mode: str,
        folder_dedup_shortcut_kind: str,
    ) -> dict[str, Any]:
        folder_shortcut_mode = (
            drive_folder_shortcut_mode
            if drive_folder_shortcut_mode in SHORTCUT_MODES
            else "follow"
        )
        file_shortcut_mode = (
            drive_file_shortcut_mode
            if drive_file_shortcut_mode in SHORTCUT_MODES
            else "follow"
        )
        file_mode = file_dedup_mode if file_dedup_mode in FILE_DEDUP_MODES else "copy"
        file_kind = (
            file_dedup_shortcut_kind
            if file_dedup_shortcut_kind in SHORTCUT_KINDS
            else "symlink_fallback"
        )
        folder_mode = (
            folder_dedup_mode
            if folder_dedup_mode in FOLDER_DEDUP_MODES
            else "no_recursion"
        )
        if folder_shortcut_mode != "follow":
            folder_mode = "no_recursion"
        folder_kind = (
            folder_dedup_shortcut_kind
            if folder_dedup_shortcut_kind in SHORTCUT_KINDS
            else "symlink_fallback"
        )
        return {
            "drive_folder_shortcut_mode": folder_shortcut_mode,
            "drive_file_shortcut_mode": file_shortcut_mode,
            "url_shortcut_formats": normalize_url_shortcut_formats(
                url_shortcut_formats
            ),
            "file_dedup_mode": file_mode,
            "file_dedup_shortcut_kind": file_kind,
            "folder_dedup_mode": folder_mode,
            "folder_dedup_shortcut_kind": folder_kind,
        }

    @Slot(str, str, str, str, result=bool)
    def addDownload(
        self,
        source: str,
        account_id: str,
        destination: str,
        collision_policy: str,
    ) -> bool:
        options = self._settings_dedup_options()
        return self.addDownloadConfigured(
            source,
            account_id,
            destination,
            collision_policy,
            options["drive_folder_shortcut_mode"],
            options["drive_file_shortcut_mode"],
            options["url_shortcut_formats"],
            options["file_dedup_mode"],
            options["file_dedup_shortcut_kind"],
            options["folder_dedup_mode"],
            options["folder_dedup_shortcut_kind"],
            False,
            [],
        )

    @Slot(
        str,
        str,
        str,
        str,
        str,
        str,
        "QVariantList",
        str,
        str,
        str,
        str,
        bool,
        "QVariantList",
        result=bool,
    )
    def addDownloadConfigured(
        self,
        source: str,
        account_id: str,
        destination: str,
        collision_policy: str,
        drive_folder_shortcut_mode: str,
        drive_file_shortcut_mode: str,
        url_shortcut_formats: Any,
        file_dedup_mode: str,
        file_dedup_shortcut_kind: str,
        folder_dedup_mode: str,
        folder_dedup_shortcut_kind: str,
        use_selection: bool,
        selected_paths: Any,
    ) -> bool:
        try:
            account = self._validate_account(account_id)
            if not destination or not str(destination).strip():
                raise ValueError("Choose a destination folder for the download.")
            selection: list[str] | None = None
            if use_selection:
                if isinstance(selected_paths, str):
                    selection = [selected_paths]
                else:
                    selection = [
                        str(path)
                        for path in (selected_paths or [])
                        if str(path).strip()
                    ]
                if not selection:
                    raise ValueError("Select at least one file to download.")
            options = self._normalized_dedup_options(
                drive_folder_shortcut_mode=drive_folder_shortcut_mode,
                drive_file_shortcut_mode=drive_file_shortcut_mode,
                url_shortcut_formats=url_shortcut_formats,
                file_dedup_mode=file_dedup_mode,
                file_dedup_shortcut_kind=file_dedup_shortcut_kind,
                folder_dedup_mode=folder_dedup_mode,
                folder_dedup_shortcut_kind=folder_dedup_shortcut_kind,
            )
            google_opts = self._settings_google_options()
            self._manager.add_job(
                source,
                account_id=account_id,
                account_email=account.email if account is not None else "",
                destination=destination,
                collision_policy=collision_policy,
                selected_paths=selection,
                **options,
                **google_opts,
            )
        except Exception as exc:
            message = str(exc) or "Could not add the download."
            self._set_last_error(message)
            return False
        self._set_last_error("")
        return True

    @Slot(
        str,
        str,
        str,
        str,
        str,
        str,
        "QVariantList",
        str,
        str,
        str,
        str,
        bool,
        "QVariantList",
        "QVariantMap",
        result=bool,
    )
    def addDownloadWithGoogleOptions(
        self,
        source: str,
        account_id: str,
        destination: str,
        collision_policy: str,
        drive_folder_shortcut_mode: str,
        drive_file_shortcut_mode: str,
        url_shortcut_formats: Any,
        file_dedup_mode: str,
        file_dedup_shortcut_kind: str,
        folder_dedup_mode: str,
        folder_dedup_shortcut_kind: str,
        use_selection: bool,
        selected_paths: Any,
        google_options: Any,
    ) -> bool:
        try:
            account = self._validate_account(account_id)
            if not destination or not str(destination).strip():
                raise ValueError("Choose a destination folder for the download.")
            selection: list[str] | None = None
            if use_selection:
                if isinstance(selected_paths, str):
                    selection = [selected_paths]
                else:
                    selection = [
                        str(path)
                        for path in (selected_paths or [])
                        if str(path).strip()
                    ]
                if not selection:
                    raise ValueError("Select at least one file to download.")
            options = self._normalized_dedup_options(
                drive_folder_shortcut_mode=drive_folder_shortcut_mode,
                drive_file_shortcut_mode=drive_file_shortcut_mode,
                url_shortcut_formats=url_shortcut_formats,
                file_dedup_mode=file_dedup_mode,
                file_dedup_shortcut_kind=file_dedup_shortcut_kind,
                folder_dedup_mode=folder_dedup_mode,
                folder_dedup_shortcut_kind=folder_dedup_shortcut_kind,
            )
            google_opts = self._merge_google_options(
                self._settings_google_options(), google_options
            )
            self._manager.add_job(
                source,
                account_id=account_id,
                account_email=account.email if account is not None else "",
                destination=destination,
                collision_policy=collision_policy,
                selected_paths=selection,
                **options,
                **google_opts,
            )
        except Exception as exc:
            message = str(exc) or "Could not add the download."
            self._set_last_error(message)
            return False
        self._set_last_error("")
        return True

    @Slot(
        str,
        str,
        str,
        str,
        str,
        str,
        "QVariantList",
        str,
        str,
        str,
        str,
        bool,
        "QVariantList",
        result=bool,
    )
    def addDownloadWithOptions(
        self,
        source: str,
        account_id: str,
        destination: str,
        collision_policy: str,
        drive_folder_shortcut_mode: str,
        drive_file_shortcut_mode: str,
        url_shortcut_formats: Any,
        file_dedup_mode: str,
        file_dedup_shortcut_kind: str,
        folder_dedup_mode: str,
        folder_dedup_shortcut_kind: str,
        use_selection: bool,
        selected_paths: Any,
    ) -> bool:
        return self.addDownloadConfigured(
            source,
            account_id,
            destination,
            collision_policy,
            drive_folder_shortcut_mode,
            drive_file_shortcut_mode,
            url_shortcut_formats,
            file_dedup_mode,
            file_dedup_shortcut_kind,
            folder_dedup_mode,
            folder_dedup_shortcut_kind,
            use_selection,
            selected_paths,
        )

    @Slot(str, result=str)
    def validateDriveInput(self, source: str) -> str:
        """Validate a Drive link or file ID locally without network access.

        Returns an empty string when valid, otherwise a user-facing error.
        """
        try:
            parse_drive_input(source)
        except Exception as exc:
            return str(exc) or "Paste a Google Drive link or file ID."
        return ""

    @Slot(str, str, result=bool)
    def previewDownload(self, source: str, account_id: str) -> bool:
        options = self._settings_dedup_options()
        return self.previewDownloadConfigured(
            source,
            account_id,
            options["drive_folder_shortcut_mode"],
            options["drive_file_shortcut_mode"],
            options["url_shortcut_formats"],
            options["file_dedup_mode"],
            options["file_dedup_shortcut_kind"],
            options["folder_dedup_mode"],
            options["folder_dedup_shortcut_kind"],
        )

    @Slot(
        str,
        str,
        str,
        str,
        "QVariantList",
        str,
        str,
        str,
        str,
        result=bool,
    )
    def previewDownloadConfigured(
        self,
        source: str,
        account_id: str,
        drive_folder_shortcut_mode: str,
        drive_file_shortcut_mode: str,
        url_shortcut_formats: Any,
        file_dedup_mode: str,
        file_dedup_shortcut_kind: str,
        folder_dedup_mode: str,
        folder_dedup_shortcut_kind: str,
    ) -> bool:
        if self._preview_busy:
            return False
        try:
            self._validate_account(account_id)
            target = parse_drive_input(source)
        except Exception as exc:
            message = str(exc) or "Could not explore this link."
            self._set_last_error(message)
            self.previewFailed.emit(message)
            return False
        self._set_last_error("")
        self._preview_busy = True
        self.previewBusyChanged.emit()
        options = self._normalized_dedup_options(
            drive_folder_shortcut_mode=drive_folder_shortcut_mode,
            drive_file_shortcut_mode=drive_file_shortcut_mode,
            url_shortcut_formats=url_shortcut_formats,
            file_dedup_mode=file_dedup_mode,
            file_dedup_shortcut_kind=file_dedup_shortcut_kind,
            folder_dedup_mode=folder_dedup_mode,
            folder_dedup_shortcut_kind=folder_dedup_shortcut_kind,
        )
        item_id = target.id
        google_opts = self._settings_google_options()

        def work() -> Any:
            return self._manager.preview(
                item_id,
                account_id,
                **options,
                gdocs_export_format=google_opts["gdocs_export_format"],
                gsheets_export_format=google_opts["gsheets_export_format"],
                gslides_export_format=google_opts["gslides_export_format"],
            )

        def success(result: Any) -> None:
            self._preview_busy = False
            self.previewBusyChanged.emit()
            if isinstance(result, dict):
                self.previewReady.emit(result)
            else:
                message = "Could not resolve this link."
                self._set_last_error(message)
                self.previewFailed.emit(message)

        def failure(exc: BaseException) -> None:
            self._preview_busy = False
            self.previewBusyChanged.emit()
            message = str(exc) or "Could not explore this link."
            self._set_last_error(message)
            self.previewFailed.emit(message)

        self._runner.submit(work, on_success=success, on_error=failure)
        return True

    @Slot(str, result="QVariantList")
    def jobItems(self, job_id: str) -> list[dict[str, Any]]:
        snapshot = self._model.snapshot(job_id)
        if snapshot is None:
            return []
        items = snapshot.get("items") or []
        return list(items) if isinstance(items, list) else []

    @Slot(str, str, bool, result=bool)
    def setJobItemIncluded(
        self, job_id: str, relative_path: str, included: bool
    ) -> bool:
        return self._manager.set_item_included(job_id, relative_path, included)

    @Slot(str, str, result=bool)
    def pauseJobItem(self, job_id: str, relative_path: str) -> bool:
        return self._manager.pause_item(job_id, relative_path)

    @Slot(str, str, result=bool)
    def resumeJobItem(self, job_id: str, relative_path: str) -> bool:
        return self._manager.resume_item(job_id, relative_path)

    @Slot(str, list, result=bool)
    def resumeJobItems(self, job_id: str, relative_paths: list[Any]) -> bool:
        return self._manager.resume_items(job_id, [str(p) for p in relative_paths])

    @Slot(str, list, result=bool)
    def resumeJobItemsNow(self, job_id: str, relative_paths: list[Any]) -> bool:
        return self._manager.resume_items_now(job_id, [str(p) for p in relative_paths])

    @Slot(str, str, result=bool)
    def cancelJobItem(self, job_id: str, relative_path: str) -> bool:
        return self._manager.cancel_item(job_id, relative_path)

    @Slot(str, result=bool)
    def pause(self, job_id: str) -> bool:
        return self._manager.pause(job_id)

    @Slot(str, result=bool)
    def resume(self, job_id: str) -> bool:
        return self._manager.resume(job_id)

    @Slot(str, result=bool)
    def cancel(self, job_id: str) -> bool:
        return self._manager.cancel(job_id)

    @Slot(str, result=bool)
    def retry(self, job_id: str) -> bool:
        return self._manager.retry(job_id)

    @Slot(str, result=bool)
    def removeJob(self, job_id: str) -> bool:
        return self._manager.remove_job(job_id)

    @Slot(result=int)
    def clearFinished(self) -> int:
        self._set_last_error("")
        return self._manager.clear_finished()

    @Slot("QVariantList", result=int)
    def pauseSelected(self, job_ids: Any) -> int:
        return sum(1 for job_id in _job_id_list(job_ids) if self._manager.pause(job_id))

    @Slot("QVariantList", result=int)
    def cancelSelected(self, job_ids: Any) -> int:
        return sum(
            1 for job_id in _job_id_list(job_ids) if self._manager.cancel(job_id)
        )

    @Slot(result=int)
    def pauseAll(self) -> int:
        count = sum(1 for job in self._manager.snapshots() if self._manager.pause(str(job.get("id", ""))))
        self._save_recovery()
        return count

    @Slot(result=int)
    def resumeAll(self) -> int:
        count = sum(1 for job in self._manager.snapshots() if self._manager.resume(str(job.get("id", ""))))
        self._save_recovery()
        return count

    @Slot(result=int)
    def cancelAll(self) -> int:
        count = sum(1 for job in self._manager.snapshots() if self._manager.cancel(str(job.get("id", ""))))
        self._save_recovery()
        return count

    @Slot("QVariantList", result=int)
    def clearFinishedSelected(self, job_ids: Any) -> int:
        """Remove finished (completed, failed, canceled) jobs from a selection."""
        removed = 0
        for job_id in _job_id_list(job_ids):
            snapshot = self._manager.get_snapshot(job_id)
            if (
                snapshot
                and snapshot.get("isFinished")
                and self._manager.remove_job(job_id)
            ):
                removed += 1
        return removed

    @Slot(str, result=bool)
    def hasJob(self, job_id: str) -> bool:
        return self._model.snapshot(job_id) is not None

    @Slot(str, result=bool)
    def openFolder(self, job_id: str) -> bool:
        snapshot = self._model.snapshot(job_id)
        if snapshot is None:
            return False
        target = Path(
            str(snapshot.get("destinationPath") or snapshot.get("destination") or "")
        )
        if snapshot.get("kind") == "file":
            target = target.parent
        try:
            if not target.exists():
                fallback = Path(str(snapshot.get("destination") or ""))
                if fallback.exists():
                    target = (
                        fallback if snapshot.get("kind") != "file" else fallback.parent
                    )
            if not target.exists():
                return False
            return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))))
        except Exception:
            log.exception("Could not open folder for job %s", job_id)
            return False

    @Slot(int)
    def setConcurrency(self, value: int) -> None:
        self.applyConcurrency(value, persist=True)

    def applyConcurrency(self, value: int, persist: bool = False) -> None:
        try:
            clamped = max(MIN_CONCURRENCY, min(MAX_CONCURRENCY, int(value)))
        except (TypeError, ValueError):
            return
        old = self._manager.concurrency
        self._manager.set_concurrency(clamped)
        if persist and clamped != int(self._settings.get("concurrency", 3)):
            self._settings.set("concurrency", clamped)
        if self._manager.concurrency != old or clamped != old:
            self.concurrencyChanged.emit()

    def sync_concurrency_from_settings(self, value: int) -> None:
        self.applyConcurrency(value, persist=False)

    def shutdown(self) -> None:
        try:
            self._runner.shutdown(wait=False)
        except Exception:
            log.exception("Error while stopping the preview runner")
        try:
            self._manager.shutdown(wait=False)
        except Exception:
            log.exception("Error while shutting down the download manager")


# ===========================================================================
# Settings controller
# ===========================================================================


class SettingsController(QObject):
    downloadDirChanged = Signal()
    concurrencyChanged = Signal(int)
    collisionPolicyChanged = Signal()
    driveFolderShortcutModeChanged = Signal()
    driveFileShortcutModeChanged = Signal()
    symlinkAvailabilityChanged = Signal()
    urlShortcutFormatsChanged = Signal()
    fileDedupModeChanged = Signal()
    fileDedupShortcutKindChanged = Signal()
    folderDedupModeChanged = Signal()
    folderDedupShortcutKindChanged = Signal()
    gdocsExportFormatChanged = Signal()
    gsheetsExportFormatChanged = Signal()
    gslidesExportFormatChanged = Signal()
    gdocsScreenshotFallbackChanged = Signal()
    gdocsScreenshotDpiChanged = Signal()
    gdocsScreenshotCompressionChanged = Signal()
    splitDownloadsPageChanged = Signal()
    hardwareAccelerationChanged = Signal()
    settingsImported = Signal()
    confirmExitRunningDownloadsChanged = Signal()
    exitRunningDownloadActionChanged = Signal()

    def __init__(
        self, settings: SettingsStore, paths: Any, parent: QObject | None = None
    ):
        super().__init__(parent)
        self._settings = settings
        self._paths = paths
        self._symlink_available = bool(symlinks_available())

    @Property(str, constant=True)
    def webProfilesDir(self) -> str:
        """Root of the persistent per-account Qt WebEngine profile storage."""
        return str(self._paths.web_profiles_dir)

    @Property(bool, notify=confirmExitRunningDownloadsChanged)
    def confirmExitRunningDownloads(self) -> bool:
        return bool(self._settings.get("confirm_exit_running_downloads", True))

    @Slot(bool)
    def setConfirmExitRunningDownloads(self, value: bool) -> None:
        old = self.confirmExitRunningDownloads
        self._settings.set("confirm_exit_running_downloads", bool(value))
        if old != bool(value):
            self.confirmExitRunningDownloadsChanged.emit()

    @Property(str, notify=exitRunningDownloadActionChanged)
    def exitRunningDownloadAction(self) -> str:
        value = str(self._settings.get("exit_running_download_action", "pause"))
        return value if value in ("pause", "cancel") else "pause"

    @Slot(str)
    def setExitRunningDownloadAction(self, value: str) -> None:
        if value in ("pause", "cancel"):
            if value != self.exitRunningDownloadAction:
                self._settings.set("exit_running_download_action", value)
                self.exitRunningDownloadActionChanged.emit()

    @staticmethod
    def _format_list(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            raw = [value]
        else:
            try:
                raw = list(value)
            except TypeError:
                return []
        return [str(item).strip().lower() for item in raw if str(item).strip()]

    @Property(str, notify=downloadDirChanged)
    def downloadDir(self) -> str:
        return str(self._settings.get("download_dir", ""))

    @Slot(str, result=bool)
    def setDownloadDir(self, value: str) -> bool:
        text = (value or "").strip().strip('"')
        if not text:
            return False
        try:
            # Validate / normalize without requiring the folder to exist yet.
            normalized = str(Path(text).expanduser().resolve(strict=False))
        except (OSError, RuntimeError, ValueError):
            return False
        stored = str(self._settings.set("download_dir", normalized))
        self.downloadDirChanged.emit()
        return bool(stored)

    @Property(int, notify=concurrencyChanged)
    def concurrency(self) -> int:
        return int(self._settings.get("concurrency", 3))

    @Slot(int)
    def setConcurrency(self, value: int) -> None:
        try:
            clamped = max(MIN_CONCURRENCY, min(MAX_CONCURRENCY, int(value)))
        except (TypeError, ValueError):
            return
        old = self.concurrency
        self._settings.set("concurrency", clamped)
        if clamped != old:
            self.concurrencyChanged.emit(clamped)

    @Property(str, notify=collisionPolicyChanged)
    def collisionPolicy(self) -> str:
        return str(self._settings.get("collision_policy", "rename"))

    @Slot(str, result=bool)
    def setCollisionPolicy(self, policy: str) -> bool:
        if policy not in COLLISION_POLICIES:
            return False
        old = self.collisionPolicy
        self._settings.set("collision_policy", policy)
        if policy != old:
            self.collisionPolicyChanged.emit()
        return True

    @Property(str, notify=driveFolderShortcutModeChanged)
    def driveFolderShortcutMode(self) -> str:
        return str(self._settings.get("drive_folder_shortcut_mode", "follow"))

    @Slot(str, result=bool)
    def setDriveFolderShortcutMode(self, mode: str) -> bool:
        if mode not in SHORTCUT_MODES:
            return False
        old = self.driveFolderShortcutMode
        stored = str(self._settings.set("drive_folder_shortcut_mode", mode))
        if old != stored:
            self.driveFolderShortcutModeChanged.emit()
        return True

    @Property(str, notify=driveFileShortcutModeChanged)
    def driveFileShortcutMode(self) -> str:
        return str(self._settings.get("drive_file_shortcut_mode", "follow"))

    @Slot(str, result=bool)
    def setDriveFileShortcutMode(self, mode: str) -> bool:
        if mode not in SHORTCUT_MODES:
            return False
        old = self.driveFileShortcutMode
        stored = str(self._settings.set("drive_file_shortcut_mode", mode))
        if old != stored:
            self.driveFileShortcutModeChanged.emit()
        return True

    @Property(bool, notify=splitDownloadsPageChanged)
    def splitDownloadsPage(self) -> bool:
        return bool(self._settings.get("split_downloads_page", False))

    @Slot(bool, result=bool)
    def setSplitDownloadsPage(self, value: bool) -> bool:
        old = self.splitDownloadsPage
        stored = bool(self._settings.set("split_downloads_page", bool(value)))
        if old != stored:
            self.splitDownloadsPageChanged.emit()
        return stored

    @Property(bool, notify=hardwareAccelerationChanged)
    def hardwareAcceleration(self) -> bool:
        return bool(self._settings.get("hardware_acceleration", True))

    @Slot(bool, result=bool)
    def setHardwareAcceleration(self, value: bool) -> bool:
        old = self.hardwareAcceleration
        stored = bool(self._settings.set("hardware_acceleration", bool(value)))
        if old != stored:
            self.hardwareAccelerationChanged.emit()
        return stored

    @Property(str, notify=fileDedupModeChanged)
    def fileDedupMode(self) -> str:
        return str(self._settings.get("file_dedup_mode", "copy"))

    @Slot(str, result=bool)
    def setFileDedupMode(self, mode: str) -> bool:
        if mode not in FILE_DEDUP_MODES:
            return False
        old = self.fileDedupMode
        stored = str(self._settings.set("file_dedup_mode", mode))
        if old != stored:
            self.fileDedupModeChanged.emit()
        return True

    @Property(str, notify=fileDedupShortcutKindChanged)
    def fileDedupShortcutKind(self) -> str:
        return str(self._settings.get("file_dedup_shortcut_kind", "symlink_fallback"))

    @Slot(str, result=bool)
    def setFileDedupShortcutKind(self, kind: str) -> bool:
        if kind not in SHORTCUT_KINDS:
            return False
        old = self.fileDedupShortcutKind
        stored = str(self._settings.set("file_dedup_shortcut_kind", kind))
        if old != stored:
            self.fileDedupShortcutKindChanged.emit()
        return True

    @Property(str, notify=folderDedupModeChanged)
    def folderDedupMode(self) -> str:
        return str(self._settings.get("folder_dedup_mode", "no_recursion"))

    @Slot(str, result=bool)
    def setFolderDedupMode(self, mode: str) -> bool:
        if mode not in FOLDER_DEDUP_MODES:
            return False
        old = self.folderDedupMode
        stored = str(self._settings.set("folder_dedup_mode", mode))
        if old != stored:
            self.folderDedupModeChanged.emit()
        return True

    @Property(str, notify=folderDedupShortcutKindChanged)
    def folderDedupShortcutKind(self) -> str:
        return str(self._settings.get("folder_dedup_shortcut_kind", "symlink_fallback"))

    @Slot(str, result=bool)
    def setFolderDedupShortcutKind(self, kind: str) -> bool:
        if kind not in SHORTCUT_KINDS:
            return False
        old = self.folderDedupShortcutKind
        stored = str(self._settings.set("folder_dedup_shortcut_kind", kind))
        if old != stored:
            self.folderDedupShortcutKindChanged.emit()
        return True

    @Property("QVariantList", notify=urlShortcutFormatsChanged)
    def urlShortcutFormats(self) -> list[str]:
        formats = self._settings.get(
            "url_shortcut_formats", default_url_shortcut_formats()
        )
        return normalize_url_shortcut_formats(formats)

    @Slot(str, result=bool)
    def hasUrlShortcutFormat(self, shortcut_format: str) -> bool:
        fmt = str(shortcut_format or "").strip().lower()
        return fmt in self.urlShortcutFormats

    @Slot(str, bool, result=bool)
    def setUrlShortcutFormat(self, shortcut_format: str, enabled: bool) -> bool:
        fmt = str(shortcut_format or "").strip().lower()
        if fmt not in URL_SHORTCUT_FORMATS:
            return False
        old = self.urlShortcutFormats
        current = list(old)
        if enabled:
            if fmt not in current:
                current.append(fmt)
        else:
            if fmt not in current:
                return True
            if len(current) <= 1:
                return False
            current.remove(fmt)
        stored = self._settings.set("url_shortcut_formats", current)
        new = normalize_url_shortcut_formats(stored)
        if new != old:
            self.urlShortcutFormatsChanged.emit()
        return True

    @Slot("QVariantList", result=bool)
    def setUrlShortcutFormats(self, formats: Any) -> bool:
        values = self._format_list(formats)
        valid = [fmt for fmt in URL_SHORTCUT_FORMATS if fmt in values]
        if not valid:
            return False
        old = self.urlShortcutFormats
        stored = self._settings.set("url_shortcut_formats", valid)
        new = normalize_url_shortcut_formats(stored)
        if new != old:
            self.urlShortcutFormatsChanged.emit()
        return True

    @Property(bool, constant=True)
    def isWindows(self) -> bool:
        return is_windows()

    @Property(bool, notify=symlinkAvailabilityChanged)
    def symlinkAvailable(self) -> bool:
        return self._symlink_available

    @Slot(result=bool)
    def refreshSymlinkAvailability(self) -> bool:
        available = bool(symlinks_available())
        if available == self._symlink_available:
            return False
        self._symlink_available = available
        self.symlinkAvailabilityChanged.emit()
        return True

    @Property(str, constant=True)
    def currentPlatformUrlFormat(self) -> str:
        return default_url_shortcut_formats()[0]

    @Property("QVariantList", constant=True)
    def fileDedupModeOptions(self) -> list[dict[str, str]]:
        return [
            {"value": mode, "label": FILE_DEDUP_MODE_LABELS.get(mode, mode)}
            for mode in FILE_DEDUP_MODES
        ]

    @Property("QVariantList", constant=True)
    def folderDedupModeOptions(self) -> list[dict[str, str]]:
        return [
            {"value": mode, "label": FOLDER_DEDUP_MODE_LABELS.get(mode, mode)}
            for mode in FOLDER_DEDUP_MODES
        ]

    @Property("QVariantList", notify=symlinkAvailabilityChanged)
    def shortcutKindOptions(self) -> list[dict[str, Any]]:
        symlink_ok = self._symlink_available
        return [
            {
                "value": kind,
                "label": SHORTCUT_KIND_LABELS.get(kind, kind),
                "disabled": kind == "symlink_fallback" and not symlink_ok,
            }
            for kind in SHORTCUT_KINDS
        ]

    @Property("QVariantList", constant=True)
    def urlShortcutFormatOptions(self) -> list[dict[str, str]]:
        return [
            {"value": fmt, "label": URL_SHORTCUT_FORMAT_LABELS.get(fmt, fmt)}
            for fmt in URL_SHORTCUT_FORMATS
        ]

    @Property(str, notify=gdocsExportFormatChanged)
    def gdocsExportFormat(self) -> str:
        return str(self._settings.get("gdocs_export_format", "docx"))

    @Slot(str, result=bool)
    def setGdocsExportFormat(self, fmt: str) -> bool:
        if fmt not in GDOCS_EXPORT_FORMATS:
            return False
        old = self.gdocsExportFormat
        stored = str(self._settings.set("gdocs_export_format", fmt))
        if old != stored:
            self.gdocsExportFormatChanged.emit()
        return True

    @Property(str, notify=gsheetsExportFormatChanged)
    def gsheetsExportFormat(self) -> str:
        return str(self._settings.get("gsheets_export_format", "xlsx"))

    @Slot(str, result=bool)
    def setGsheetsExportFormat(self, fmt: str) -> bool:
        if fmt not in GSHEETS_EXPORT_FORMATS:
            return False
        old = self.gsheetsExportFormat
        stored = str(self._settings.set("gsheets_export_format", fmt))
        if old != stored:
            self.gsheetsExportFormatChanged.emit()
        return True

    @Property(str, notify=gslidesExportFormatChanged)
    def gslidesExportFormat(self) -> str:
        return str(self._settings.get("gslides_export_format", "pptx"))

    @Slot(str, result=bool)
    def setGslidesExportFormat(self, fmt: str) -> bool:
        if fmt not in GSLIDES_EXPORT_FORMATS:
            return False
        old = self.gslidesExportFormat
        stored = str(self._settings.set("gslides_export_format", fmt))
        if old != stored:
            self.gslidesExportFormatChanged.emit()
        return True

    @Property(bool, notify=gdocsScreenshotFallbackChanged)
    def gdocsScreenshotFallback(self) -> bool:
        return bool(self._settings.get("gdocs_screenshot_fallback", False))

    @Slot(bool, result=bool)
    def setGdocsScreenshotFallback(self, enabled: bool) -> bool:
        old = self.gdocsScreenshotFallback
        stored = bool(self._settings.set("gdocs_screenshot_fallback", bool(enabled)))
        if old != stored:
            self.gdocsScreenshotFallbackChanged.emit()
        return stored

    @Property(int, notify=gdocsScreenshotDpiChanged)
    def gdocsScreenshotDpi(self) -> int:
        return int(self._settings.get("gdocs_screenshot_dpi", 100))

    @Slot(int)
    def setGdocsScreenshotDpi(self, dpi: int) -> None:
        try:
            clamped = max(MIN_SCREENSHOT_DPI, min(MAX_SCREENSHOT_DPI, int(dpi)))
        except (TypeError, ValueError):
            return
        old = self.gdocsScreenshotDpi
        self._settings.set("gdocs_screenshot_dpi", clamped)
        if clamped != old:
            self.gdocsScreenshotDpiChanged.emit()

    @Property(int, notify=gdocsScreenshotCompressionChanged)
    def gdocsScreenshotCompressionQuality(self) -> int:
        return int(self._settings.get("gdocs_screenshot_compression_quality", 75))

    @Slot(int)
    def setGdocsScreenshotCompression(self, quality: int) -> None:
        try:
            clamped = max(
                MIN_SCREENSHOT_COMPRESSION_QUALITY,
                min(MAX_SCREENSHOT_COMPRESSION_QUALITY, int(quality)),
            )
        except (TypeError, ValueError):
            return
        old = self.gdocsScreenshotCompressionQuality
        self._settings.set("gdocs_screenshot_compression_quality", clamped)
        if clamped != old:
            self.gdocsScreenshotCompressionChanged.emit()

    @Property("QVariantList", constant=True)
    def gdocsExportOptions(self) -> list[dict[str, str]]:
        return [{"value": k, "label": v[2]} for k, v in GDOCS_EXPORT_FORMATS.items()]

    @Property("QVariantList", constant=True)
    def gsheetsExportOptions(self) -> list[dict[str, str]]:
        return [{"value": k, "label": v[2]} for k, v in GSHEETS_EXPORT_FORMATS.items()]

    @Property("QVariantList", constant=True)
    def gslidesExportOptions(self) -> list[dict[str, str]]:
        return [{"value": k, "label": v[2]} for k, v in GSLIDES_EXPORT_FORMATS.items()]

    @Property(str, constant=True)
    def deviceActivityUrl(self) -> str:
        return DEVICE_ACTIVITY_URL

    @Property(str, constant=True)
    def appHome(self) -> str:
        return str(getattr(self._paths, "home", ""))

    @Property(str, constant=True)
    def logFile(self) -> str:
        return str(getattr(self._paths, "log_file", ""))

    @Property(int, constant=True)
    def minConcurrency(self) -> int:  # pragma: no cover - trivial
        return MIN_CONCURRENCY

    @Property(int, constant=True)
    def maxConcurrency(self) -> int:  # pragma: no cover - trivial
        return MAX_CONCURRENCY

    @Slot(result="QVariant")
    def getWindowGeometry(self) -> Any:
        geometry = self._settings.get("window_geometry", "")
        return geometry if isinstance(geometry, dict) else {}

    @Slot(result=bool)
    def getWindowMaximized(self) -> bool:
        return bool(self._settings.get("window_maximized", False))

    @Slot(bool, result=bool)
    def saveWindowMaximized(self, maximized: bool) -> bool:
        target = bool(maximized)
        stored = self._settings.set("window_maximized", target)
        return isinstance(stored, bool) and stored == target

    @Slot(int, int, int, int, result=bool)
    def saveWindowGeometry(self, x: int, y: int, width: int, height: int) -> bool:
        if int(width) <= 0 or int(height) <= 0:
            return False
        stored = self._settings.set(
            "window_geometry",
            {
                "x": int(x),
                "y": int(y),
                "width": int(width),
                "height": int(height),
            },
        )
        return isinstance(stored, dict)

    @Slot(int, int, int, int, bool, result=bool)
    def saveWindowGeometryState(
        self, x: int, y: int, width: int, height: int, maximized: bool
    ) -> bool:
        if int(width) <= 0 or int(height) <= 0:
            return False
        ok = self.saveWindowGeometry(x, y, width, height)
        self.saveWindowMaximized(maximized)
        return ok

    @Slot(result=bool)
    def resetAllSettings(self) -> bool:
        """Reset user-facing settings to application defaults."""
        from ..storage.settings import default_settings

        defaults = default_settings()
        old_dir = self.downloadDir
        old_conc = self.concurrency
        old_policy = self.collisionPolicy
        old_folder_sc = self.driveFolderShortcutMode
        old_file_sc = self.driveFileShortcutMode
        old_url_fmts = self.urlShortcutFormats
        old_file_dedup = self.fileDedupMode
        old_file_kind = self.fileDedupShortcutKind
        old_folder_dedup = self.folderDedupMode
        old_folder_kind = self.folderDedupShortcutKind
        old_gdocs_fmt = self.gdocsExportFormat
        old_gsheets_fmt = self.gsheetsExportFormat
        old_gslides_fmt = self.gslidesExportFormat
        old_sc_fb = self.gdocsScreenshotFallback
        old_sc_dpi = self.gdocsScreenshotDpi
        old_sc_comp = self.gdocsScreenshotCompressionQuality
        old_split = self.splitDownloadsPage
        old_hw_accel = self.hardwareAcceleration
        old_confirm_exit = self.confirmExitRunningDownloads
        old_exit_action = self.exitRunningDownloadAction

        updates = {
            "download_dir": defaults["download_dir"],
            "concurrency": defaults["concurrency"],
            "collision_policy": defaults["collision_policy"],
            "drive_folder_shortcut_mode": defaults["drive_folder_shortcut_mode"],
            "drive_file_shortcut_mode": defaults["drive_file_shortcut_mode"],
            "url_shortcut_formats": defaults["url_shortcut_formats"],
            "file_dedup_mode": defaults["file_dedup_mode"],
            "file_dedup_shortcut_kind": defaults["file_dedup_shortcut_kind"],
            "folder_dedup_mode": defaults["folder_dedup_mode"],
            "folder_dedup_shortcut_kind": defaults["folder_dedup_shortcut_kind"],
            "gdocs_export_format": defaults["gdocs_export_format"],
            "gsheets_export_format": defaults["gsheets_export_format"],
            "gslides_export_format": defaults["gslides_export_format"],
            "gdocs_screenshot_fallback": defaults["gdocs_screenshot_fallback"],
            "gdocs_screenshot_dpi": defaults["gdocs_screenshot_dpi"],
            "gdocs_screenshot_compression_quality": defaults[
                "gdocs_screenshot_compression_quality"
            ],
            "split_downloads_page": defaults["split_downloads_page"],
            "hardware_acceleration": defaults["hardware_acceleration"],
            "theme_id": defaults["theme_id"],
            "theme_mode": defaults["theme_mode"],
            "density": defaults["density"],
            "confirm_exit_running_downloads": defaults[
                "confirm_exit_running_downloads"
            ],
            "exit_running_download_action": defaults["exit_running_download_action"],
        }
        self._settings.update(updates)

        if self.downloadDir != old_dir:
            self.downloadDirChanged.emit()
        if self.concurrency != old_conc:
            self.concurrencyChanged.emit(self.concurrency)
        if self.collisionPolicy != old_policy:
            self.collisionPolicyChanged.emit()
        if self.driveFolderShortcutMode != old_folder_sc:
            self.driveFolderShortcutModeChanged.emit()
        if self.driveFileShortcutMode != old_file_sc:
            self.driveFileShortcutModeChanged.emit()
        if self.urlShortcutFormats != old_url_fmts:
            self.urlShortcutFormatsChanged.emit()
        if self.fileDedupMode != old_file_dedup:
            self.fileDedupModeChanged.emit()
        if self.fileDedupShortcutKind != old_file_kind:
            self.fileDedupShortcutKindChanged.emit()
        if self.folderDedupMode != old_folder_dedup:
            self.folderDedupModeChanged.emit()
        if self.folderDedupShortcutKind != old_folder_kind:
            self.folderDedupShortcutKindChanged.emit()
        if self.gdocsExportFormat != old_gdocs_fmt:
            self.gdocsExportFormatChanged.emit()
        if self.gsheetsExportFormat != old_gsheets_fmt:
            self.gsheetsExportFormatChanged.emit()
        if self.gslidesExportFormat != old_gslides_fmt:
            self.gslidesExportFormatChanged.emit()
        if self.gdocsScreenshotFallback != old_sc_fb:
            self.gdocsScreenshotFallbackChanged.emit()
        if self.gdocsScreenshotDpi != old_sc_dpi:
            self.gdocsScreenshotDpiChanged.emit()
        if self.gdocsScreenshotCompressionQuality != old_sc_comp:
            self.gdocsScreenshotCompressionChanged.emit()
        if self.splitDownloadsPage != old_split:
            self.splitDownloadsPageChanged.emit()
        if self.hardwareAcceleration != old_hw_accel:
            self.hardwareAccelerationChanged.emit()
        if self.confirmExitRunningDownloads != old_confirm_exit:
            self.confirmExitRunningDownloadsChanged.emit()
        if self.exitRunningDownloadAction != old_exit_action:
            self.exitRunningDownloadActionChanged.emit()
        return True

    @Slot(str, result=bool)
    def exportSettings(self, file_name: str) -> bool:
        """Export non-secret app settings as portable JSON."""
        try:
            path = self._local_file_path(file_name)
            if not path:
                return False
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(self._settings.snapshot(), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return True
        except (OSError, TypeError, ValueError):
            log.exception("Could not export RQrive settings")
            return False

    @Slot(str, result=bool)
    def importSettings(self, file_name: str) -> bool:
        """Import validated non-secret app settings from a JSON file."""
        try:
            path = self._local_file_path(file_name)
            if not path:
                return False
            values = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(values, dict):
                return False
            # SettingsStore validation keeps supported platform-specific values
            # in storage; runtime download code chooses only formats supported
            # by the current operating system.
            self._settings.update(values)
        except (OSError, TypeError, ValueError):
            log.exception("Could not import RQrive settings")
            return False
        self.downloadDirChanged.emit()
        self.concurrencyChanged.emit(self.concurrency)
        self.collisionPolicyChanged.emit()
        self.driveFolderShortcutModeChanged.emit()
        self.driveFileShortcutModeChanged.emit()
        self.urlShortcutFormatsChanged.emit()
        self.fileDedupModeChanged.emit()
        self.fileDedupShortcutKindChanged.emit()
        self.folderDedupModeChanged.emit()
        self.folderDedupShortcutKindChanged.emit()
        self.gdocsExportFormatChanged.emit()
        self.gsheetsExportFormatChanged.emit()
        self.gslidesExportFormatChanged.emit()
        self.gdocsScreenshotFallbackChanged.emit()
        self.gdocsScreenshotDpiChanged.emit()
        self.gdocsScreenshotCompressionChanged.emit()
        self.splitDownloadsPageChanged.emit()
        self.hardwareAccelerationChanged.emit()
        self.settingsImported.emit()
        return True

    @staticmethod
    def _local_file_path(file_name: str) -> Path | None:
        raw = str(file_name or "").strip()
        if raw.startswith("file:"):
            raw = QUrl(raw).toLocalFile()
        return Path(raw) if raw else None

    @Slot(result=bool)
    def openAppHome(self) -> bool:
        home = getattr(self._paths, "home", None)
        if not home:
            return False
        try:
            Path(home).mkdir(parents=True, exist_ok=True)
            return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(home))))
        except Exception:
            return False

    @Slot(result=bool)
    def openLogsFolder(self) -> bool:
        logs = getattr(self._paths, "logs_dir", None)
        if not logs:
            return False
        try:
            Path(logs).mkdir(parents=True, exist_ok=True)
            return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs))))
        except Exception:
            return False


# ===========================================================================
# Login controller (embedded QtWebEngine flow)
# ===========================================================================


def _qstring(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    try:
        raw = bytes(value)
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return str(value)


class LoginController(QObject):
    """Drives the embedded Google sign-in page and captures ``oauth_token``.

    The QML ``WebEngineView`` binds to :attr:`profile` and :attr:`webUrl`.
    The controller listens to the profile's cookie store and emits
    ``tokenCaptured`` exactly once per sign-in attempt.
    """

    activeChanged = Signal()
    modeChanged = Signal()
    reauthTargetChanged = Signal()
    busyChanged = Signal()
    statusMessageChanged = Signal()
    profileChanged = Signal()
    webUrlChanged = Signal()
    loadingChanged = Signal()
    tokenCaptured = Signal(str, str)
    reloadRequested = Signal()
    closed = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
        start_url: str = LOGIN_START_URL,
        web_login_url: str = "https://accounts.google.com/ServiceLogin?continue=https://myaccount.google.com/",
    ):
        super().__init__(parent)
        self._start_url = start_url
        self._web_login_url = web_login_url
        self._active = False
        self._mode = "add"
        self._reauth_account_id = ""
        self._reauth_email = ""
        self._busy = False
        self._status_message = ""
        self._web_url = ""
        self._loading = False
        self._captured = False
        self._profile: Any | None = None
        self._cookie_store: Any | None = None

    @Slot(QObject)
    def attachProfile(self, profile: Any) -> None:
        """Attach the QML WebEngineProfilePrototype instance created in LoginView."""
        if profile is self._profile:
            return
        if self._cookie_store is not None:
            try:
                self._cookie_store.cookieAdded.disconnect(self._on_cookie_added)
            except Exception:
                pass
            self._cookie_store = None
        self._profile = profile
        if self._profile is not None:
            try:
                self._cookie_store = self._profile.cookieStore()
                self._cookie_store.cookieAdded.connect(self._on_cookie_added)
            except (
                Exception
            ) as exc:  # pragma: no cover - depends on QtWebEngine install
                log.error("Could not attach WebEngine cookie store: %s", exc)
                self._cookie_store = None
        self.profileChanged.emit()

    # ------------------------------------------------------------- properties
    @Property(bool, notify=activeChanged)
    def active(self) -> bool:
        return self._active

    @Property(str, notify=modeChanged)
    def mode(self) -> str:
        return self._mode

    @Property(str, notify=reauthTargetChanged)
    def reauthAccountId(self) -> str:
        return self._reauth_account_id

    @Property(str, notify=reauthTargetChanged)
    def reauthEmail(self) -> str:
        return self._reauth_email

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=statusMessageChanged)
    def statusMessage(self) -> str:
        return self._status_message

    @Property(QObject, notify=profileChanged)
    def profile(self) -> Any:
        return self._profile

    @Property(str, notify=webUrlChanged)
    def webUrl(self) -> str:
        return self._web_url

    @Property(bool, notify=loadingChanged)
    def loading(self) -> bool:
        return self._loading

    @Property(str, notify=loadingChanged)
    def startUrl(self) -> str:
        return self._start_url

    # ---------------------------------------------------------------- internal
    def _set_active(self, value: bool) -> None:
        if value != self._active:
            self._active = value
            self.activeChanged.emit()

    def _set_busy(self, value: bool) -> None:
        if value != self._busy:
            self._busy = value
            self.busyChanged.emit()

    def _set_status(self, value: str) -> None:
        if value != self._status_message:
            self._status_message = value
            self.statusMessageChanged.emit()

    def _set_web_url(self, value: str) -> None:
        if value != self._web_url:
            self._web_url = value
            self.webUrlChanged.emit()

    def _set_loading(self, value: bool) -> None:
        if value != self._loading:
            self._loading = value
            self.loadingChanged.emit()

    def _clear_cookies(self) -> None:
        store = self._cookie_store
        if store is None:
            return
        try:
            store.deleteAllCookies()
            if hasattr(store, "flushStore"):
                pass  # off-the-record profile: nothing to flush
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("Could not clear login cookies: %s", exc)

    # --------------------------------------------------------------- public API
    @Slot()
    def openAdd(self) -> None:
        self.open("add", "", "")

    @Slot(str, str)
    def openReauth(self, account_id: str, email: str) -> None:
        self.open("reauth", account_id, email)

    @Slot(str, str)
    def openWebLogin(self, account_id: str, email: str) -> None:
        self.open("web", account_id, email)

    @Slot(str, str, str)
    def open(self, mode: str, account_id: str = "", email: str = "") -> None:
        if mode == "web" and account_id:
            self._mode = "web"
            self._reauth_account_id = account_id
            self._reauth_email = email
        elif mode == "reauth" and account_id:
            self._mode = "reauth"
            self._reauth_account_id = account_id
            self._reauth_email = email
        else:
            self._mode = "add"
            self._reauth_account_id = ""
            self._reauth_email = ""
        if self._mode != "web":
            self._clear_cookies()
        self._captured = False
        self._busy = False
        self._loading = False
        self.modeChanged.emit()
        self.reauthTargetChanged.emit()
        self.busyChanged.emit()
        self._set_status("")
        self.loadingChanged.emit()
        self._set_active(True)
        # Assigning the URL (and a fresh blank hop) makes QML load a fresh page
        # even when the Loader was previously active.
        self._set_web_url("")
        QTimer.singleShot(0, self._start_navigation)

    @Slot()
    def _start_navigation(self) -> None:
        if self._active:
            target = self._web_login_url if self._mode == "web" else self._start_url
            self._set_web_url(target)

    @Slot()
    def cancel(self) -> None:
        if not self._active:
            return
        if self._busy:
            return
        if self._mode != "web":
            self._clear_cookies()
        self._captured = False
        self._set_active(False)
        self._set_web_url("")
        self._set_status("")
        self._set_busy(False)
        self.closed.emit()

    @Slot()
    def retry(self) -> None:
        """Restart the embedded sign-in page after a failed exchange."""
        if not self._active:
            return
        self._clear_cookies()
        self._captured = False
        self._set_busy(False)
        self._set_status("")
        self._set_web_url("")
        QTimer.singleShot(150, self._start_navigation)

    @Slot(str)
    def reportWebError(self, message: str) -> None:
        """Show a validation error inside the Web login view."""
        self._set_busy(False)
        self._set_status(message or "Could not verify web session.")

    @Slot()
    def completeWebLogin(self) -> None:
        """Close the Web login overlay after saving the verified session."""
        self._captured = False
        self._set_busy(False)
        self._set_status("")
        self._set_web_url("")
        self._set_active(False)
        self.closed.emit()

    @Slot(str)
    def reportLoading(self, loading: bool) -> None:
        self._set_loading(bool(loading))

    def login_succeeded(self) -> None:
        self._captured = False
        self._busy = False
        self.busyChanged.emit()
        self._clear_cookies()
        self._set_status("")
        self._set_web_url("")
        self._set_active(False)

    def login_failed(self, message: str) -> None:
        self._busy = False
        self.busyChanged.emit()
        self._set_status(message or "Sign-in failed. Try again.")
        # Make the captured cookie unusable and reload a clean page.
        self._clear_cookies()
        self._captured = False
        self._set_web_url("")
        QTimer.singleShot(150, self._start_navigation)

    # ----------------------------------------------------------------- cookies
    @Slot(object)
    def _on_cookie_added(self, cookie: Any) -> None:
        if not self._active or self._busy or self._captured or self._mode == "web":
            return
        try:
            name = _qstring(cookie.name())
            if name != "oauth_token":
                return
            value = _qstring(cookie.value()).strip()
            if not value:
                return
            domain = _qstring(cookie.domain()).lower()
            if domain and "google.com" not in domain:
                return
        except Exception:
            return
        self._captured = True
        self._set_busy(True)
        self._set_status("Finishing sign-in...")
        self.tokenCaptured.emit(value, self._reauth_account_id)
