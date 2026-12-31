from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from RQrive.auth.controller import AccountsController
from RQrive.auth.credentials import CredentialVault, MemoryCredentialBackend
from RQrive.auth.errors import ReauthRequiredError
from RQrive.auth.gpsoauth_client import AccessTokenResult, MasterTokenResult
from RQrive.auth.models import AccountStatus
from RQrive.auth.service import AuthService
from RQrive.ui.controllers import DownloadsController, SettingsController
from RQrive.storage.metadata import MetadataStore
from RQrive.storage.settings import SettingsStore


def _snapshot(
    job_id: str,
    status: str,
    *,
    finished: bool,
    can_pause: bool = False,
    created: float = 0.0,
) -> dict:
    return {
        "id": job_id,
        "title": job_id,
        "kind": "file",
        "status": status,
        "statusLabel": status.title(),
        "statusTone": "neutral",
        "sourceInput": job_id,
        "destination": ".",
        "destinationPath": ".",
        "progress": 0.0,
        "isFinished": finished,
        "isActive": not finished,
        "isRunning": status == "downloading",
        "canPause": can_pause,
        "canCancel": not finished,
        "canRemove": finished,
        "createdAt": created,
        "items": [],
    }


class _StubManager:
    def __init__(self) -> None:
        self.listener = None
        self.concurrency = 3
        self.jobs = {
            "active": _snapshot("active", "downloading", finished=False, created=5.0),
            "queued": _snapshot(
                "queued", "queued", finished=False, can_pause=True, created=4.0
            ),
            "done": _snapshot("done", "completed", finished=True, created=3.0),
            "failed": _snapshot("failed", "failed", finished=True, created=2.0),
        }
        self.calls: list[tuple[str, str]] = []

    def set_listener(self, listener) -> None:
        self.listener = listener

    def set_concurrency(self, value: int) -> None:
        self.concurrency = int(value)

    def snapshots(self) -> list[dict]:
        return [dict(job) for job in self.jobs.values()]

    def _emit(self, event: dict) -> None:
        if self.listener is not None:
            self.listener(event)

    def pause(self, job_id: str) -> bool:
        self.calls.append(("pause", job_id))
        job = self.jobs.get(job_id)
        if job is None or job["status"] not in ("queued", "downloading"):
            return False
        job["status"] = "paused"
        job["canPause"] = False
        self._emit({"type": "job_updated", "job": dict(job)})
        return True

    def cancel(self, job_id: str) -> bool:
        self.calls.append(("cancel", job_id))
        job = self.jobs.get(job_id)
        if job is None or job["isFinished"]:
            return False
        job["status"] = "canceled"
        job["isFinished"] = True
        job["isActive"] = False
        job["isRunning"] = False
        job["canPause"] = False
        job["canCancel"] = False
        job["canRemove"] = True
        self._emit({"type": "job_updated", "job": dict(job)})
        return True

    def get_snapshot(self, job_id: str) -> dict | None:
        job = self.jobs.get(job_id)
        return dict(job) if job is not None else None

    def remove_job(self, job_id: str) -> bool:
        self.calls.append(("remove", job_id))
        if job_id not in self.jobs:
            return False
        self.jobs.pop(job_id)
        self._emit({"type": "job_removed", "jobId": job_id})
        return True

    def clear_finished(self) -> int:
        finished = [job_id for job_id, job in self.jobs.items() if job["isFinished"]]
        for job_id in finished:
            self.remove_job(job_id)
        return len(finished)

    def shutdown(self, wait: bool = False) -> None:
        pass


def test_download_controller_validates_drive_input_locally(tmp_path: Path):
    manager = _StubManager()
    settings = SettingsStore(tmp_path / "settings.json")
    controller = DownloadsController(manager, settings, auth_service=None)  # type: ignore[arg-type]

    assert controller.validateDriveInput("") != ""
    assert controller.validateDriveInput("not a drive link") != ""
    assert (
        controller.validateDriveInput("https://example.com/file/d/abcdefghijklmnop")
        != ""
    )
    assert controller.validateDriveInput("folderid12345") == ""
    assert (
        controller.validateDriveInput(
            "https://drive.google.com/drive/folders/folderid12345"
        )
        == ""
    )
    assert (
        controller.validateDriveInput(
            "https://docs.google.com/document/d/abcdefghijklmnop/edit"
        )
        == ""
    )


def test_download_controller_batch_pause_cancel_and_clear_finished(tmp_path: Path):
    manager = _StubManager()
    settings = SettingsStore(tmp_path / "settings.json")
    controller = DownloadsController(manager, settings, auth_service=None)  # type: ignore[arg-type]
    removed: list[str] = []
    controller.jobRemoved.connect(removed.append)

    assert (
        controller.pauseSelected(["queued", "active", "done", "missing", "queued"]) == 2
    )
    assert manager.jobs["queued"]["status"] == "paused"
    assert manager.jobs["active"]["status"] == "paused"
    assert manager.jobs["done"]["status"] == "completed"
    assert controller.pauseSelected(["paused-or-unknown"]) == 0

    # "active" was paused above, so reset to downloading to verify that cancel
    # works on both running and queued jobs while ignoring finished entries.
    manager.jobs["active"].update({"status": "downloading", "canPause": True})
    assert controller.cancelSelected(["active", "queued", "done", "missing"]) == 2
    assert manager.jobs["active"]["status"] == "canceled"
    assert manager.jobs["queued"]["status"] == "canceled"
    assert manager.jobs["done"]["status"] == "completed"

    # Only finished entries leave the queue; the untouched failed entry and all
    # canceled entries are removed, while any still-running entry stays put.
    manager.jobs["running"] = _snapshot(
        "running", "downloading", finished=False, created=1.0
    )
    manager._emit({"type": "job_added", "job": dict(manager.jobs["running"])})
    assert (
        controller.clearFinishedSelected(
            ["active", "queued", "done", "failed", "running", "missing"]
        )
        == 4
    )
    assert sorted(manager.jobs) == ["running"]
    assert sorted(removed) == ["active", "done", "failed", "queued"]
    assert controller.hasJob("running") is True
    assert controller.hasJob("done") is False
    assert controller.clearFinishedSelected(["running"]) == 0


def test_settings_controller_window_geometry_roundtrip(tmp_path: Path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    controller = SettingsController(store, SimpleNamespace(home=tmp_path))

    assert controller.getWindowGeometry() == {}
    assert controller.saveWindowGeometry(120, 80, 1280, 800) is True
    assert controller.saveWindowGeometry(0, 0, 0, 500) is False

    reloaded = SettingsStore(path)
    assert reloaded.get("window_geometry") == {
        "x": 120,
        "y": 80,
        "width": 1280,
        "height": 800,
    }
    assert controller.getWindowGeometry() == {
        "x": 120,
        "y": 80,
        "width": 1280,
        "height": 800,
    }
    assert controller.saveWindowGeometryState(140, 90, 1200, 760, True) is True
    assert controller.getWindowGeometry() == {
        "x": 140,
        "y": 90,
        "width": 1200,
        "height": 760,
    }
    assert controller.getWindowMaximized() is True
    assert controller.saveWindowMaximized(False) is True
    assert controller.getWindowMaximized() is False


def test_settings_controller_exit_confirmation_settings(tmp_path: Path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    controller = SettingsController(store, SimpleNamespace(home=tmp_path))

    changes: list[str] = []
    controller.confirmExitRunningDownloadsChanged.connect(
        lambda: changes.append("confirm")
    )
    controller.exitRunningDownloadActionChanged.connect(
        lambda: changes.append("action")
    )

    assert controller.confirmExitRunningDownloads is True
    assert controller.exitRunningDownloadAction == "pause"
    controller.setConfirmExitRunningDownloads(False)
    controller.setExitRunningDownloadAction("cancel")
    assert controller.confirmExitRunningDownloads is False
    assert controller.exitRunningDownloadAction == "cancel"
    assert changes == ["confirm", "action"]

    reloaded = SettingsStore(path)
    assert reloaded.get("confirm_exit_running_downloads") is False
    assert reloaded.get("exit_running_download_action") == "cancel"


def test_settings_controller_reset_all_settings(tmp_path: Path):
    from RQrive.storage.settings import default_settings

    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    controller = SettingsController(store, SimpleNamespace(home=tmp_path))

    controller.setConcurrency(7)
    controller.setCollisionPolicy("overwrite")
    controller.setDriveFolderShortcutMode("ignore")
    controller.setDriveFileShortcutMode("as_url")
    controller.setFileDedupMode("hardlink")
    controller.setFolderDedupMode("shortcut")
    controller.setSplitDownloadsPage(True)
    controller.setConfirmExitRunningDownloads(False)
    controller.setExitRunningDownloadAction("cancel")

    changed: list[str] = []
    controller.concurrencyChanged.connect(lambda _v: changed.append("concurrency"))
    controller.collisionPolicyChanged.connect(lambda: changed.append("collision"))
    controller.driveFolderShortcutModeChanged.connect(
        lambda: changed.append("folder_sc")
    )
    controller.driveFileShortcutModeChanged.connect(lambda: changed.append("file_sc"))
    controller.fileDedupModeChanged.connect(lambda: changed.append("file_dedup"))
    controller.folderDedupModeChanged.connect(lambda: changed.append("folder_dedup"))
    controller.splitDownloadsPageChanged.connect(lambda: changed.append("split"))
    controller.confirmExitRunningDownloadsChanged.connect(
        lambda: changed.append("confirm_exit")
    )
    controller.exitRunningDownloadActionChanged.connect(
        lambda: changed.append("exit_action")
    )

    assert controller.resetAllSettings() is True
    defaults = default_settings()
    assert controller.concurrency == defaults["concurrency"]
    assert controller.collisionPolicy == defaults["collision_policy"]
    assert controller.driveFolderShortcutMode == defaults["drive_folder_shortcut_mode"]
    assert controller.driveFileShortcutMode == defaults["drive_file_shortcut_mode"]
    assert controller.fileDedupMode == defaults["file_dedup_mode"]
    assert controller.folderDedupMode == defaults["folder_dedup_mode"]
    assert controller.splitDownloadsPage == defaults["split_downloads_page"]
    assert controller.confirmExitRunningDownloads == defaults[
        "confirm_exit_running_downloads"
    ]
    assert controller.exitRunningDownloadAction == defaults[
        "exit_running_download_action"
    ]
    assert set(changed) == {
        "concurrency",
        "collision",
        "folder_sc",
        "file_sc",
        "file_dedup",
        "folder_dedup",
        "split",
        "confirm_exit",
        "exit_action",
    }


def test_settings_controller_google_files_and_fallback_script(tmp_path: Path):
    from RQrive.downloads.gdocs_fallback import build_capture_script, preview_url

    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    controller = SettingsController(store, SimpleNamespace(home=tmp_path))

    assert controller.gdocsExportFormat == "docx"
    assert controller.gsheetsExportFormat == "xlsx"
    assert controller.gslidesExportFormat == "pptx"
    assert controller.gdocsScreenshotFallback is False
    assert controller.gdocsScreenshotDpi == 300
    assert controller.gdocsScreenshotCompressionQuality == 75

    assert controller.setGdocsExportFormat("docx") is True
    assert controller.setGdocsExportFormat("bogus") is False
    assert controller.gdocsExportFormat == "docx"
    assert controller.setGsheetsExportFormat("csv") is True
    assert controller.setGslidesExportFormat("pdf") is True
    assert controller.setGdocsScreenshotFallback(True) is True
    controller.setGdocsScreenshotDpi(999)
    assert controller.gdocsScreenshotDpi == 600
    controller.setGdocsScreenshotCompression(0)
    assert controller.gdocsScreenshotCompressionQuality == 1

    assert (
        preview_url("abc123")
        == "https://docs.google.com/document/d/abc123/preview?rm=minimal&tab=t.0"
    )
    script = build_capture_script(dpi=300, compression=90)
    assert "window.__RQRIVE_DPI = 300;" in script
    assert "window.__RQRIVE_QUALITY = 90;" in script


def test_settings_controller_dedup_modes_and_shortcut_formats(tmp_path: Path):
    from RQrive.downloads.paths import default_url_shortcut_formats

    store = SettingsStore(tmp_path / "settings.json")
    controller = SettingsController(store, SimpleNamespace(home=tmp_path))
    mode_changes: list[str] = []
    format_changes: list[list[str]] = []
    controller.driveFolderShortcutModeChanged.connect(
        lambda: mode_changes.append("folder_shortcut")
    )
    controller.driveFileShortcutModeChanged.connect(
        lambda: mode_changes.append("file_shortcut")
    )
    controller.fileDedupModeChanged.connect(lambda: mode_changes.append("file_dedup"))
    controller.folderDedupModeChanged.connect(
        lambda: mode_changes.append("folder_dedup")
    )
    controller.fileDedupShortcutKindChanged.connect(
        lambda: mode_changes.append("file_kind")
    )
    controller.folderDedupShortcutKindChanged.connect(
        lambda: mode_changes.append("folder_kind")
    )
    controller.urlShortcutFormatsChanged.connect(
        lambda: format_changes.append(controller.urlShortcutFormats)
    )

    platform_format = default_url_shortcut_formats()
    assert controller.driveFolderShortcutMode == "follow"
    assert controller.driveFileShortcutMode == "follow"
    assert controller.fileDedupMode == "copy"
    assert controller.fileDedupShortcutKind == "symlink_fallback"
    assert controller.folderDedupMode == "no_recursion"
    assert controller.folderDedupShortcutKind == "symlink_fallback"
    assert controller.urlShortcutFormats == platform_format
    assert controller.currentPlatformUrlFormat == platform_format[0]
    assert controller.isWindows == (os.name == "nt")
    assert [option["value"] for option in controller.fileDedupModeOptions] == [
        "copy",
        "shortcut",
        "hardlink",
    ]
    assert [option["label"] for option in controller.fileDedupModeOptions] == [
        "Copy",
        "As Shortcut",
        "Hardlink",
    ]
    assert [option["value"] for option in controller.folderDedupModeOptions] == [
        "no_recursion",
        "shortcut",
    ]
    assert [option["label"] for option in controller.folderDedupModeOptions] == [
        "File Deduplication + No Recursion",
        "As Shortcut",
    ]
    shortcut_kinds = controller.shortcutKindOptions
    assert [option["value"] for option in shortcut_kinds] == ["symlink_fallback", "lnk"]
    assert [option["label"] for option in shortcut_kinds] == [
        "Symlink with .lnk fallback",
        ".lnk (Windows-only)",
    ]
    for option in shortcut_kinds:
        expected_disabled = (
            option["value"] == "symlink_fallback" and not controller.symlinkAvailable
        )
        assert option["disabled"] is expected_disabled
    assert [option["value"] for option in controller.urlShortcutFormatOptions] == [
        "windows_url",
        "linux_desktop",
        "macos_webloc",
    ]

    assert controller.setDriveFolderShortcutMode("as_url") is True
    assert controller.driveFolderShortcutMode == "as_url"
    assert controller.setDriveFolderShortcutMode("invalid") is False
    assert controller.setDriveFileShortcutMode("ignore") is True
    assert controller.driveFileShortcutMode == "ignore"
    assert controller.setDriveFileShortcutMode("invalid") is False
    assert controller.setFileDedupMode("hardlink") is True
    assert controller.fileDedupMode == "hardlink"
    assert controller.setFileDedupMode("invalid") is False
    assert controller.fileDedupMode == "hardlink"
    assert controller.setFileDedupShortcutKind("lnk") is True
    assert controller.fileDedupShortcutKind == "lnk"
    assert controller.setFileDedupShortcutKind("invalid") is False
    assert controller.setFolderDedupMode("shortcut") is True
    assert controller.folderDedupMode == "shortcut"
    assert controller.setFolderDedupMode("invalid") is False
    assert controller.setFolderDedupShortcutKind("lnk") is True
    assert controller.folderDedupShortcutKind == "lnk"
    assert controller.setFolderDedupShortcutKind("invalid") is False
    assert mode_changes == [
        "folder_shortcut",
        "file_shortcut",
        "file_dedup",
        "file_kind",
        "folder_dedup",
        "folder_kind",
    ]
    assert store.get("drive_folder_shortcut_mode") == "as_url"
    assert store.get("drive_file_shortcut_mode") == "ignore"
    assert store.get("file_dedup_mode") == "hardlink"
    assert store.get("file_dedup_shortcut_kind") == "lnk"
    assert store.get("folder_dedup_mode") == "shortcut"
    assert store.get("folder_dedup_shortcut_kind") == "lnk"

    # URL shortcut formats are validated, ordered and never left empty.
    assert controller.setUrlShortcutFormats(["macos_webloc"]) is True
    assert controller.urlShortcutFormats == ["macos_webloc"]
    format_changes.clear()
    assert controller.setUrlShortcutFormats(["windows_url"]) is True
    assert controller.urlShortcutFormats == ["windows_url"]
    assert controller.setUrlShortcutFormat("linux_desktop", True) is True
    assert controller.urlShortcutFormats == ["windows_url", "linux_desktop"]
    assert controller.hasUrlShortcutFormat("LINUX_DESKTOP") is True
    assert controller.setUrlShortcutFormat("windows_url", False) is True
    assert controller.urlShortcutFormats == ["linux_desktop"]
    assert controller.setUrlShortcutFormat("linux_desktop", False) is False
    assert controller.urlShortcutFormats == ["linux_desktop"]
    assert controller.setUrlShortcutFormat("bogus", True) is False
    assert (
        controller.setUrlShortcutFormats(["macos_webloc", "windows_url", "bogus"])
        is True
    )
    assert controller.urlShortcutFormats == ["windows_url", "macos_webloc"]
    assert controller.setUrlShortcutFormats([]) is False
    assert controller.setUrlShortcutFormats(["bogus"]) is False
    assert controller.urlShortcutFormats == ["windows_url", "macos_webloc"]
    assert format_changes == [
        ["windows_url"],
        ["windows_url", "linux_desktop"],
        ["linux_desktop"],
        ["windows_url", "macos_webloc"],
    ]


def test_settings_controller_refreshes_symlink_option_when_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import RQrive.ui.controllers as controllers_module

    store = SettingsStore(tmp_path / "settings.json")
    state = {"available": False}
    monkeypatch.setattr(
        controllers_module, "symlinks_available", lambda: state["available"]
    )
    controller = SettingsController(store, SimpleNamespace(home=tmp_path))
    availability_changes: list[bool] = []
    option_changes: list[list[bool]] = []
    controller.symlinkAvailabilityChanged.connect(
        lambda: availability_changes.append(controller.symlinkAvailable)
    )
    controller.symlinkAvailabilityChanged.connect(
        lambda: option_changes.append(
            [option["disabled"] for option in controller.shortcutKindOptions]
        )
    )

    assert controller.symlinkAvailable is False
    assert [
        (option["value"], option["disabled"])
        for option in controller.shortcutKindOptions
    ] == [("symlink_fallback", True), ("lnk", False)]
    # Re-checking without a change does not notify QML.
    assert controller.refreshSymlinkAvailability() is False
    assert availability_changes == []
    assert option_changes == []

    # Changing the Windows setting updates both the property and option model.
    state["available"] = True
    assert controller.refreshSymlinkAvailability() is True
    assert controller.symlinkAvailable is True
    assert controller.refreshSymlinkAvailability() is False
    assert [
        (option["value"], option["disabled"])
        for option in controller.shortcutKindOptions
    ] == [("symlink_fallback", False), ("lnk", False)]
    assert availability_changes == [True]
    assert option_changes == [[False, False]]

    state["available"] = False
    assert controller.refreshSymlinkAvailability() is True
    assert controller.symlinkAvailable is False
    assert [
        (option["value"], option["disabled"])
        for option in controller.shortcutKindOptions
    ] == [("symlink_fallback", True), ("lnk", False)]
    assert availability_changes == [True, False]
    assert option_changes == [[False, False], [True, False]]


class _CapturingDownloadManager:
    def __init__(self) -> None:
        self.listener = None
        self.concurrency = 3
        self.add_job_calls: list[dict] = []

    def set_listener(self, listener) -> None:
        self.listener = listener

    def set_concurrency(self, value: int) -> None:
        self.concurrency = int(value)

    def snapshots(self) -> list[dict]:
        return []

    def add_job(self, source_input: str, **kwargs) -> dict:
        self.add_job_calls.append({"source_input": source_input, **kwargs})
        return {"id": "job_new"}

    def shutdown(self, wait: bool = False) -> None:
        pass


def test_downloads_controller_normalizes_dedup_options(tmp_path: Path):
    manager = _CapturingDownloadManager()
    settings = SettingsStore(tmp_path / "settings.json")
    controller = DownloadsController(manager, settings, auth_service=None)  # type: ignore[arg-type]

    assert (
        controller.addDownloadConfigured(
            "https://drive.google.com/open?id=abc",
            "acct_1",
            str(tmp_path),
            "rename",
            "as_url",
            "ignore",
            ["linux_desktop", "windows_url"],
            "hardlink",
            "lnk",
            "shortcut",
            "lnk",
            True,
            ["a.txt", "Sub/b.txt"],
        )
        is True
    )
    first = manager.add_job_calls[-1]
    assert first["source_input"] == "https://drive.google.com/open?id=abc"
    assert first["drive_folder_shortcut_mode"] == "as_url"
    assert first["drive_file_shortcut_mode"] == "ignore"
    assert first["url_shortcut_formats"] == ["windows_url", "linux_desktop"]
    assert first["file_dedup_mode"] == "hardlink"
    assert first["file_dedup_shortcut_kind"] == "lnk"
    # Folder dedup is disabled whenever Drive Folder Shortcuts are not followed.
    assert first["folder_dedup_mode"] == "no_recursion"
    assert first["folder_dedup_shortcut_kind"] == "lnk"
    assert first["selected_paths"] == ["a.txt", "Sub/b.txt"]
    assert "shortcut_mode" not in first
    assert "follow_shortcuts" not in first
    assert "file_dedup_fallback" not in first
    assert "folder_dedup_fallback" not in first
    assert "system_shortcut_formats" not in first

    from RQrive.downloads.paths import default_url_shortcut_formats

    assert (
        controller.addDownloadConfigured(
            "file_abc",
            "acct_1",
            str(tmp_path),
            "skip",
            "bogus_mode",
            "bogus_mode",
            [],
            "bogus_file_mode",
            "bogus_kind",
            "shortcut",
            "bogus_folder_kind",
            False,
            [],
        )
        is True
    )
    second = manager.add_job_calls[-1]
    assert second["drive_folder_shortcut_mode"] == "follow"
    assert second["drive_file_shortcut_mode"] == "follow"
    assert second["url_shortcut_formats"] == default_url_shortcut_formats()
    assert second["file_dedup_mode"] == "copy"
    assert second["file_dedup_shortcut_kind"] == "symlink_fallback"
    assert second["folder_dedup_mode"] == "shortcut"
    assert second["folder_dedup_shortcut_kind"] == "symlink_fallback"
    assert second["selected_paths"] is None


class _FakeOAuth:
    def __init__(self, clock: list[float]) -> None:
        self.clock = clock
        self.exchange_map: dict[str, MasterTokenResult] = {}
        self.valid_masters: set[str] = set()
        self.mint_count = 0

    def exchange_token(self, oauth_token: str, android_id: str) -> MasterTokenResult:
        return self.exchange_map[oauth_token]

    def perform_oauth(
        self, email: str, master_token: str, android_id: str
    ) -> AccessTokenResult:
        if master_token not in self.valid_masters:
            raise ReauthRequiredError(
                "Google no longer accepts the stored credentials."
            )
        self.mint_count += 1
        return AccessTokenResult(
            token=f"access-{self.mint_count}",
            expires_at=self.clock[0] + 3300,
        )

    def fetch_identity(self, access_token: str):
        return None


def _accounts_env(tmp_path: Path):
    clock = [1_000_000.0]
    vault = CredentialVault(MemoryCredentialBackend())
    oauth = _FakeOAuth(clock)
    metadata = MetadataStore(tmp_path / "accounts.json")
    service = AuthService(metadata, vault, oauth, clock=lambda: clock[0])
    return service, vault, oauth


def _add_account(service, oauth, token, email, master, name):
    oauth.exchange_map[token] = MasterTokenResult(
        email=email,
        master_token=master,
        display_name=name,
        avatar_url=f"https://example.com/{name}.png",
    )
    oauth.valid_masters.add(master)
    return service.exchange_oauth_token(token)


def test_accounts_controller_lists_accounts_and_selects_default(tmp_path: Path):
    service, _vault, oauth = _accounts_env(tmp_path)
    alice = _add_account(
        service, oauth, "oauth-alice", "alice@example.com", "master-alice", "Alice"
    )
    bob = _add_account(
        service, oauth, "oauth-bob", "bob@example.com", "master-bob", "Bob"
    )
    controller = AccountsController(service)

    assert controller.accountCount == 2
    assert controller.hasAccounts is True
    assert controller.hasUsableAccounts is True
    assert controller.defaultAccountId == alice.id
    assert controller.model.rowCount() == 2
    assert controller.model.property("accountCount") == 2

    options = controller.accountOptions
    assert [option["accountId"] for option in options] == [alice.id, bob.id]
    assert options[0]["isDefault"] is True
    assert options[0]["label"] == "alice@example.com  -  default"
    assert options[1]["isDefault"] is False
    assert options[1]["label"] == "bob@example.com"
    assert options[0]["needsReauth"] is False

    count_changes: list[int] = []
    controller.model.countChanged.connect(lambda: count_changes.append(1))

    assert controller.setDefault(bob.id) is True
    assert controller.defaultAccountId == bob.id
    assert controller.defaultAccountEmail == "bob@example.com"
    assert controller.accountOptions[0]["isDefault"] is False
    assert controller.accountOptions[1]["isDefault"] is True
    assert count_changes == []

    assert controller.setDefault("acct_missing") is False
    assert controller.defaultAccountId == bob.id

    assert controller.removeAccount(alice.id) is True
    assert controller.accountCount == 1
    assert controller.model.rowCount() == 1
    assert controller.model.property("accountCount") == 1
    assert count_changes == [1]
    controller.shutdown()


def test_accounts_controller_removal_reopens_login_gate(tmp_path: Path):
    service, vault, oauth = _accounts_env(tmp_path)
    alice = _add_account(
        service, oauth, "oauth-alice", "alice@example.com", "master-alice", "Alice"
    )
    bob = _add_account(
        service, oauth, "oauth-bob", "bob@example.com", "master-bob", "Bob"
    )
    vault.delete_master_token(alice.id)
    with pytest.raises(ReauthRequiredError):
        service.refresh_account(alice.id)
    assert (
        service.get_account(alice.id).token_status == AccountStatus.NEEDS_REAUTH.value
    )

    controller = AccountsController(service)
    events: list[tuple[str, str, str]] = []
    controller.authRequired.connect(
        lambda mode, account_id, email: events.append((mode, account_id, email))
    )
    assert controller.hasAccounts is True
    assert controller.hasUsableAccounts is True
    assert controller.needsReauthCount == 1
    assert controller.accountOptions[0]["needsReauth"] is True

    # Removing the last usable account leaves only a sign-in-needed account.
    assert controller.removeAccount(bob.id) is True
    assert events == [("reauth", alice.id, alice.email)]
    assert controller.hasAccounts is True
    assert controller.hasUsableAccounts is False
    assert controller.accountCount == 1

    # Removing the final account requires the add-account login gate.
    assert controller.removeAccount(alice.id) is True
    assert events[-1] == ("add", "", "")
    assert controller.hasAccounts is False
    assert controller.hasUsableAccounts is False
    assert controller.accountCount == 0
    assert controller.removeAccount(alice.id) is False
    assert len(events) == 2
    controller.shutdown()


def test_downloads_controller_stats_update_on_job_updated(tmp_path: Path):
    from RQrive.downloads.manager import DownloadManager

    settings = SettingsStore(tmp_path / "settings.json")
    manager = DownloadManager(lambda _acct: None)
    controller = DownloadsController(manager, settings, auth_service=None)
    stats_emissions = 0

    def _on_stats() -> None:
        nonlocal stats_emissions
        stats_emissions += 1

    controller.statsChanged.connect(_on_stats)
    job_added = {
        "type": "job_added",
        "job": {
            "id": "job_1",
            "status": "downloading",
            "isActive": True,
            "isRunning": True,
            "isFinished": False,
            "completedItems": 0,
            "pausedItems": 0,
            "failedItems": 0,
            "canceledItems": 0,
        },
    }
    controller._on_manager_event(job_added)
    assert controller.activeCount == 1
    assert controller.runningCount == 1
    assert controller.pausedCount == 0
    assert controller.canceledCount == 0

    controller._on_manager_event(
        {
            "type": "job_updated",
            "job": {
                "id": "job_1",
                "status": "paused",
                "isActive": False,
                "isRunning": False,
                "isFinished": False,
                "completedItems": 0,
                "pausedItems": 2,
                "failedItems": 0,
                "canceledItems": 1,
            },
        }
    )
    assert controller.activeCount == 0
    assert controller.pausedCount == 1
    assert controller.pausedItemsCount == 2
    assert controller.canceledItemsCount == 1

    controller._on_manager_event(
        {
            "type": "job_updated",
            "job": {
                "id": "job_1",
                "status": "canceled",
                "isActive": False,
                "isRunning": False,
                "isFinished": True,
                "completedItems": 0,
                "pausedItems": 0,
                "failedItems": 0,
                "canceledItems": 3,
            },
        }
    )
    assert controller.pausedCount == 0
    assert controller.canceledCount == 1
    assert controller.canceledItemsCount == 3
    assert stats_emissions >= 3
    manager.shutdown()
