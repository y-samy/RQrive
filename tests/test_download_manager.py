from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from RQrive.auth.errors import ReauthRequiredError
import RQrive.downloads.manager as manager_module
import RQrive.downloads.traversal as traversal_module
from RQrive.downloads.manager import DownloadManager, ManagerOptions
from RQrive.downloads.models import JobStatus, format_size, initials_from_name
from RQrive.drive.errors import (
    DownloadAborted,
    DriveError,
    PermanentDriveError,
    RateLimitError,
)
from RQrive.downloads.paths import part_file_path
from RQrive.drive.models import FOLDER_MIME, SHORTCUT_MIME, DriveItem


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class FakeStreamResponse:
    def __init__(self, repo, data: bytes, offset: int):
        self._repo = repo
        self._data = data
        self._offset = offset
        self.status_code = 206 if offset > 0 else 200
        self.headers: dict[str, str] = {}
        self.closed = False

    def iter_content(self, chunk_size=4096):
        position = self._offset
        while position < len(self._data):
            chunk = self._data[position : position + chunk_size]
            position += len(chunk)
            if self._repo.stream_delay > 0:
                time.sleep(self._repo.stream_delay)
            yield chunk

    def close(self):
        if not self.closed:
            self.closed = True
            with self._repo.lock:
                self._repo.active -= 1


class FakeDriveRepo:
    def __init__(self):
        self.items: dict[str, DriveItem] = {}
        self.unknown_size: set[str] = set()
        self.children: dict[str, list[str]] = {}
        self.lock = threading.Lock()
        self.open_errors: dict[str, list[BaseException]] = {}
        self.open_always_error: dict[str, BaseException] = {}
        self.meta_errors: dict[str, BaseException] = {}
        self.open_calls: list[tuple[str, int]] = []
        self.list_calls: list[str] = []
        self.meta_calls: list[str] = []
        self.stream_delay = 0.0
        self.active = 0
        self.max_active = 0

    def _attach(self, item_id: str, parent: str | None):
        if parent is not None:
            self.children.setdefault(parent, []).append(item_id)

    def add_folder(self, item_id: str, name: str, parent: str | None = None) -> DriveItem:
        item = DriveItem(id=item_id, name=name, mime_type=FOLDER_MIME, size=None)
        self.items[item_id] = item
        self.children.setdefault(item_id, [])
        self._attach(item_id, parent)
        return item

    def add_file(
        self,
        item_id: str,
        name: str,
        data: bytes,
        parent: str | None = None,
        mime: str = "application/octet-stream",
        known_size: bool = True,
    ) -> DriveItem:
        item = DriveItem(id=item_id, name=name, mime_type=mime, size=len(data) if known_size else None)
        self.items[item_id] = item
        if not known_size:
            self.unknown_size.add(item_id)
        self._attach(item_id, parent)
        return item


class FakeDriveClient:
    def __init__(self, repo: FakeDriveRepo, account_id: str):
        self.repo = repo
        self.account_id = account_id

    @staticmethod
    def _check_abort(abort):
        if abort is not None and abort():
            raise DownloadAborted("aborted")

    def get_metadata(self, item_id: str, abort=None) -> DriveItem:
        self.repo.meta_calls.append(item_id)
        self._check_abort(abort)
        error = self.repo.meta_errors.get(item_id)
        if error is not None:
            raise error
        if item_id not in self.repo.items:
            raise PermanentDriveError("not found", status_code=404)
        return self.repo.items[item_id]

    def list_folder(self, folder_id: str, abort=None) -> list[DriveItem]:
        self.repo.list_calls.append(folder_id)
        self._check_abort(abort)
        return [self.repo.items[child] for child in self.repo.children.get(folder_id, [])]

    def open_download(self, item_id: str, offset: int = 0, abort=None):
        self.repo.open_calls.append((item_id, offset))
        self._check_abort(abort)
        always = self.repo.open_always_error.get(item_id)
        if always is not None:
            raise always
        pending = self.repo.open_errors.get(item_id)
        if pending:
            error = pending.pop(0)
            raise error
        item = self.repo.items[item_id]
        data = item._data  # type: ignore[attr-defined]
        if offset > len(data):
            raise PermanentDriveError("range not satisfiable", status_code=416)
        with self.repo.lock:
            self.repo.active += 1
            self.repo.max_active = max(self.repo.max_active, self.repo.active)
        return FakeStreamResponse(self.repo, data, offset)


# Attach raw bytes to DriveItem instances created by add_file.
def _add_file_with_data(self, item_id, name, data, parent=None, mime="application/octet-stream", known_size=True):
    item = DriveItem(id=item_id, name=name, mime_type=mime, size=len(data) if known_size else None)
    object.__setattr__(item, "_data", data)
    self.items[item_id] = item
    if not known_size:
        self.unknown_size.add(item_id)
    self._attach(item_id, parent)
    return item


# DriveItem is a frozen slotted dataclass; store payload bytes in a side table instead.
class _RepoWithData(FakeDriveRepo):
    def __init__(self):
        super().__init__()
        self.data: dict[str, bytes] = {}

    def add_file(self, item_id, name, data, parent=None, mime="application/octet-stream", known_size=True):
        self.data[item_id] = data
        return super().add_file(item_id, name, data, parent, mime, known_size)


class _ClientWithData(FakeDriveClient):
    def open_download(self, item_id: str, offset: int = 0, abort=None):
        self.repo.open_calls.append((item_id, offset))
        self._check_abort(abort)
        always = self.repo.open_always_error.get(item_id)
        if always is not None:
            raise always
        pending = self.repo.open_errors.get(item_id)
        if pending:
            error = pending.pop(0)
            raise error
        data = self.repo.data.get(item_id, b"")
        if offset > len(data):
            raise PermanentDriveError("range not satisfiable", status_code=416)
        with self.repo.lock:
            self.repo.active += 1
            self.repo.max_active = max(self.repo.max_active, self.repo.active)
        return FakeStreamResponse(self.repo, data, offset)


def _options(**overrides):
    options = ManagerOptions(
        max_workers=8,
        max_retries=2,
        retry_base_delay=0.01,
        retry_max_delay=0.05,
        chunk_size=4096,
        progress_interval=0.001,
        speed_window=0.5,
    )
    for key, value in overrides.items():
        setattr(options, key, value)
    return options


@pytest.fixture()
def manager_factory():
    created: list[DownloadManager] = []

    def make(repo: FakeDriveRepo, concurrency: int = 3, **option_overrides) -> DownloadManager:
        manager = DownloadManager(
            lambda account_id: _ClientWithData(repo, account_id),  # type: ignore[arg-type]
            concurrency=concurrency,
            options=_options(**option_overrides),
        )
        created.append(manager)
        return manager

    yield make
    for manager in created:
        manager.shutdown(wait=True)


def add_job(manager, item_id="file_alpha_01", destination=None, policy="rename", account="acct_1"):
    return manager.add_job(
        item_id,
        account_id=account,
        account_email="user@example.com",
        destination=str(destination),
        collision_policy=policy,
    )["id"]


def test_single_file_download_completes(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    payload = b"hello world" * 1000
    repo.add_file("file_alpha_01", "hello.txt", payload)
    manager = manager_factory(repo, concurrency=2)
    dest = tmp_path / "out"
    events: list[dict] = []
    manager.set_listener(lambda event: events.append(event))

    job_id = add_job(manager, destination=dest)
    assert manager.wait_for_idle(5.0)
    snapshot = manager.get_snapshot(job_id)
    assert snapshot is not None
    assert snapshot["status"] == JobStatus.COMPLETED.value
    assert snapshot["statusLabel"] == "Completed"
    assert snapshot["kind"] == "file"
    assert snapshot["title"] == "hello.txt"
    assert snapshot["accountEmail"] == "user@example.com"
    assert snapshot["sizeKnown"] is True
    assert snapshot["totalBytes"] == len(payload)
    assert snapshot["downloadedBytes"] == len(payload)
    assert snapshot["progress"] == 1.0
    assert snapshot["downloadedText"] == format_size(len(payload))
    assert snapshot["etaSeconds"] == -1
    assert snapshot["isFinished"] is True
    assert snapshot["canRetry"] is False
    assert snapshot["canRemove"] is True
    expected = dest / "hello.txt"
    assert expected.read_bytes() == payload
    assert not (dest / "hello.txt.part").exists()
    assert not list(dest.glob("hello.txt.*.part"))
    assert snapshot["destinationPath"] == str(expected.resolve())
    assert repo.open_calls == [("file_alpha_01", 0)]

    assert any(e["type"] == "job_added" for e in events)
    updated = [e for e in events if e["type"] == "job_updated"]
    assert any(e["job"]["status"] == "completed" for e in updated)
    assert any(e["job"]["status"] == "downloading" for e in updated)


def test_unknown_size_file_learns_size_after_download(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    payload = b"x" * 9000
    repo.add_file("file_unknown01", "blob.bin", payload, known_size=False)
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job_id = add_job(manager, "file_unknown01", dest)
    assert manager.wait_for_idle(5.0)
    snapshot = manager.get_snapshot(job_id)
    assert snapshot["status"] == "completed"
    assert snapshot["sizeKnown"] is True
    assert snapshot["totalBytes"] == len(payload)
    assert snapshot["downloadedBytes"] == len(payload)
    assert snapshot["totalText"] == format_size(len(payload))
    assert (dest / "blob.bin").read_bytes() == payload


def test_pause_keeps_part_file_and_resume_uses_range(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    payload = bytes((index % 251 for index in range(512 * 1024)))
    repo.add_file("file_pause_01", "big.bin", payload)
    repo.stream_delay = 0.004
    manager = manager_factory(repo, chunk_size=4096)
    dest = tmp_path / "out"

    job_id = add_job(manager, "file_pause_01", dest)
    assert wait_until(
        lambda: (manager.get_snapshot(job_id) or {}).get("downloadedBytes", 0) > 0
        and (manager.get_snapshot(job_id) or {}).get("status") == "downloading",
        timeout=3.0,
    )
    assert manager.pause(job_id) is True
    assert manager.wait_for_idle(5.0)
    paused = manager.get_snapshot(job_id)
    assert paused["status"] == "paused"
    assert paused["canResume"] is True
    assert paused["canPause"] is False
    expected_hash = repo.items["file_pause_01"].file_hash
    part = part_file_path(dest / "big.bin", expected_hash)
    assert part.name == f"big.bin.{expected_hash}.part"
    assert part.exists()
    part_size = part.stat().st_size
    assert 0 < part_size < len(payload)
    assert not (dest / "big.bin").exists()
    assert manager.pause(job_id) is False

    assert manager.resume(job_id) is True
    assert manager.wait_for_idle(8.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["progress"] == 1.0
    assert (dest / "big.bin").read_bytes() == payload
    assert not part.exists()
    offsets = [offset for item_id, offset in repo.open_calls if item_id == "file_pause_01"]
    assert offsets[0] == 0
    assert any(offset == part_size for offset in offsets[1:])


def test_cancel_during_download_removes_part_file(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    payload = bytes((index % 200 for index in range(512 * 1024)))
    repo.add_file("file_cancel01", "cancel.bin", payload)
    repo.stream_delay = 0.004
    manager = manager_factory(repo, chunk_size=4096)
    dest = tmp_path / "out"

    job_id = add_job(manager, "file_cancel01", dest)
    assert wait_until(
        lambda: (manager.get_snapshot(job_id) or {}).get("downloadedBytes", 0) > 0,
        timeout=3.0,
    )
    assert manager.cancel(job_id) is True
    assert manager.wait_for_idle(5.0)
    canceled = manager.get_snapshot(job_id)
    assert canceled["status"] == "canceled"
    assert canceled["canRetry"] is True
    assert not (dest / "cancel.bin").exists()
    assert not list(dest.glob("cancel.bin.*.part"))
    assert not (dest / "cancel.bin.part").exists()
    assert canceled["downloadedBytes"] == 0


def test_pause_queued_job_and_remove_paused_job(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file("file_first_01", "first.bin", b"1" * 128 * 1024)
    repo.add_file("file_second1", "second.bin", b"2" * 64 * 1024)
    repo.stream_delay = 0.004
    manager = manager_factory(repo, concurrency=1, chunk_size=4096)
    dest = tmp_path / "out"

    first = add_job(manager, "file_first_01", dest)
    second = add_job(manager, "file_second1", dest)
    second_snapshot = manager.get_snapshot(second)
    assert second_snapshot["status"] == "queued"
    assert manager.pause(second) is True
    assert manager.get_snapshot(second)["status"] == "paused"
    # Paused while still queued: it must not start after the first job ends.
    assert manager.wait_for_idle(8.0)
    assert manager.get_snapshot(first)["status"] == "completed"
    assert manager.get_snapshot(second)["status"] == "paused"
    assert not (dest / "second.bin").exists()

    assert manager.remove_job(first) is True
    assert manager.remove_job(second) is True
    assert manager.snapshots() == []
    assert manager.remove_job(second) is False


def test_failed_job_can_be_retried(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    payload = b"retry payload" * 500
    repo.add_file("file_retry_01", "retry.bin", payload)
    repo.open_always_error["file_retry_01"] = PermanentDriveError(
        "Drive says no", status_code=403, reason="forbidden"
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job_id = add_job(manager, "file_retry_01", dest)
    assert manager.wait_for_idle(5.0)
    failed = manager.get_snapshot(job_id)
    assert failed["status"] == "failed"
    assert failed["error"] == "Drive says no"
    assert failed["detailText"] == "Drive says no"
    assert failed["canRetry"] is True
    assert not (dest / "retry.bin").exists()

    assert manager.retry(job_id) is True
    assert manager.retry(job_id) is False  # already queued/running
    assert manager.wait_for_idle(5.0)
    # Still failing -> failed again with the same id, no duplicate job.
    assert manager.get_snapshot(job_id)["status"] == "failed"
    assert len(manager.snapshots()) == 1

    repo.open_always_error.pop("file_retry_01")
    assert manager.retry(job_id) is True
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["canRetry"] is False
    assert (dest / "retry.bin").read_bytes() == payload


def test_rate_limit_error_is_retried_internally(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    payload = b"rate limited payload"
    repo.add_file("file_rate_001", "rate.bin", payload)
    repo.open_errors["file_rate_001"] = [RateLimitError("Slow down", retry_after=0.0)]
    manager = manager_factory(repo, max_retries=2)
    dest = tmp_path / "out"
    job_id = add_job(manager, "file_rate_001", dest)
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert len([c for c in repo.open_calls if c[0] == "file_rate_001"]) == 2
    assert (dest / "rate.bin").read_bytes() == payload


def test_reauth_error_during_download_fails_job(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file("file_reauth01", "secret.bin", b"abc")
    repo.open_always_error["file_reauth01"] = ReauthRequiredError(
        "Re-authenticate this account."
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job_id = add_job(manager, "file_reauth01", dest)
    assert manager.wait_for_idle(5.0)
    failed = manager.get_snapshot(job_id)
    assert failed["status"] == "failed"
    assert failed["error"] == "Re-authenticate this account."
    assert len([c for c in repo.open_calls if c[0] == "file_reauth01"]) == 1


def test_folder_skips_non_traditional_google_files_and_completes(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_native01", "Docs")
    repo.add_file(
        "file_gdoc_0002",
        "Meeting notes",
        b"",
        parent="folder_native01",
        mime="application/vnd.google-apps.form",
        known_size=False,
    )
    repo.add_file(
        "file_colab_001",
        "Notebook",
        b"",
        parent="folder_native01",
        mime="application/vnd.google.colaboratory",
        known_size=False,
    )
    repo.add_file("file_real_0001", "real.txt", b"real data", parent="folder_native01")
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = add_job(manager, "folder_native01", dest)
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["unsupportedItems"] == 2
    assert done["downloadableItems"] == 1
    assert done["completedItems"] == 1
    items = {item["relativePath"]: item for item in done["items"]}
    assert items["Meeting notes"]["isGoogleNative"] is True
    assert items["Meeting notes"]["isUnsupported"] is True
    assert items["Meeting notes"]["status"] == "unsupported"
    assert items["Notebook"]["isUnsupported"] is True
    assert (dest / "Docs" / "real.txt").read_bytes() == b"real data"
    assert not (dest / "Docs" / "Meeting notes").exists()
    assert not (dest / "Docs" / "Notebook").exists()


def test_folder_with_only_native_files_still_completes(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_onlydoc1", "OnlyDocs")
    repo.add_file(
        "file_gdoc_0003",
        "Notes",
        b"",
        parent="folder_onlydoc1",
        mime="application/vnd.google-apps.form",
        known_size=False,
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job_id = add_job(manager, "folder_onlydoc1", dest)
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["unsupportedItems"] == 1
    assert "non-traditional" in done["detailText"].lower()
    assert (dest / "OnlyDocs").is_dir()


def test_file_shortcut_become_url_files_when_configured_as_url(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_links01", "Links")
    repo.add_file("file_target01", "target.bin", b"target data")
    repo.items["shortcut_0001"] = DriveItem(
        id="shortcut_0001",
        name="Target Link",
        mime_type=SHORTCUT_MIME,
        shortcut_target_id="file_target01",
        shortcut_target_mime_type="application/octet-stream",
    )
    repo.children["folder_links01"].append("shortcut_0001")
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job = manager.add_job(
        "folder_links01",
        account_id="acct_1",
        account_email="user@example.com",
        destination=str(dest),
        drive_file_shortcut_mode="as_url",
        url_shortcut_formats=["windows_url"],
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job["id"])
    assert done["status"] == "completed"
    link_path = dest / "Links" / "Target Link.url"
    assert link_path.exists()
    body = link_path.read_text(encoding="utf-8")
    assert "[InternetShortcut]" in body
    assert "https://drive.google.com/open?id=file_target01" in body
    assert not (dest / "Links" / "target.bin").exists()
    assert repo.open_calls == []


def test_folder_selection_downloads_only_chosen_files(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_select1", "Selected")
    repo.add_file("file_keep_001", "keep.txt", b"keep", parent="folder_select1")
    repo.add_file("file_drop_001", "drop.txt", b"drop", parent="folder_select1")
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job = manager.add_job(
        "folder_select1",
        account_id="acct_1",
        account_email="user@example.com",
        destination=str(dest),
        selected_paths=["keep.txt"],
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job["id"])
    assert done["status"] == "completed"
    assert done["itemCount"] == 1
    assert done["hasSelection"] is True
    assert done["selectedPaths"] == ["keep.txt"]
    assert (dest / "Selected" / "keep.txt").read_bytes() == b"keep"
    assert not (dest / "Selected" / "drop.txt").exists()


def test_manager_preview_returns_entries_for_explorer(manager_factory):
    repo = _RepoWithData()
    repo.add_folder("folder_prev_001", "Preview")
    repo.add_file("file_prev_0001", "one.txt", b"one", parent="folder_prev_001")
    manager = manager_factory(repo)
    preview = manager.preview("folder_prev_001", "acct_1")
    assert preview["kind"] == "folder"
    assert preview["root"]["name"] == "Preview"
    entries = {entry["path"]: entry for entry in preview["entries"]}
    assert entries["one.txt"]["isFolder"] is False
    assert entries["one.txt"]["size"] == 3
    assert preview["selectablePaths"] == ["one.txt"]


def test_google_native_file_fails_with_clear_message(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file(
        "file_gdoc_0001",
        "Meeting notes",
        b"",
        mime="application/vnd.google-apps.form",
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    job_id = add_job(manager, "file_gdoc_0001", dest)
    assert manager.wait_for_idle(5.0)
    failed = manager.get_snapshot(job_id)
    assert failed["status"] == "failed"
    assert "no original binary" in failed["error"]
    assert repo.open_calls == []
    assert not (dest / "Meeting notes").exists()


@pytest.mark.parametrize(
    "policy, expected_existing, expected_new_path, expected_skipped",
    [
        ("rename", b"old", "report (1).txt", 0),
        ("overwrite", b"new", "report.txt", 0),
        ("skip", b"old", None, 1),
    ],
)
def test_collision_policies_for_single_file(
    manager_factory, tmp_path: Path, policy, expected_existing, expected_new_path, expected_skipped
):
    repo = _RepoWithData()
    repo.add_file("file_collide1", "report.txt", b"new")
    manager = manager_factory(repo)
    dest = tmp_path / f"out_{policy}"
    dest.mkdir()
    existing = dest / "report.txt"
    existing.write_bytes(b"old")

    job_id = add_job(manager, "file_collide1", dest, policy=policy)
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert existing.read_bytes() == expected_existing
    assert done["skippedItems"] == expected_skipped
    if expected_new_path is None:
        assert done["destinationPath"] == str(existing.resolve())
        assert "Skipped" in done["detailText"]
    else:
        target = dest / expected_new_path
        assert target.read_bytes() == b"new"
        assert done["destinationPath"] == str(target.resolve())


def test_recursive_folder_download_preserves_structure(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_root_01", "Photos")
    repo.add_folder("folder_2024_01", "2024", parent="folder_root_01")
    repo.add_folder("folder_empty01", "Empty", parent="folder_root_01")
    repo.add_file("file_a_0000001", "a.jpg", b"aaa", parent="folder_2024_01")
    repo.add_file("file_b_0000001", "b.jpg", b"bbbb", parent="folder_2024_01")
    repo.add_file("file_cover_001", "cover.txt", b"cover", parent="folder_root_01")
    manager = manager_factory(repo, concurrency=2)
    dest = tmp_path / "out"

    job = manager.add_job(
        "https://drive.google.com/drive/folders/folder_root_01?usp=sharing",
        account_id="acct_1",
        account_email="user@example.com",
        destination=str(dest),
        collision_policy="rename",
    )
    job_id = job["id"]
    assert manager.wait_for_idle(10.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["kind"] == "folder"
    assert done["title"] == "Photos"
    assert done["itemCount"] == 3
    assert done["completedItems"] == 3
    assert done["totalItems"] if "totalItems" in done else True
    assert done["totalBytes"] == 3 + 4 + 5
    assert done["downloadedBytes"] == 3 + 4 + 5
    assert done["progress"] == 1.0
    root = dest / "Photos"
    assert (root / "cover.txt").read_bytes() == b"cover"
    assert (root / "2024" / "a.jpg").read_bytes() == b"aaa"
    assert (root / "2024" / "b.jpg").read_bytes() == b"bbbb"
    assert (root / "Empty").is_dir()
    assert done["destinationPath"] == str(root.resolve())
    assert sorted(repo.list_calls) == ["folder_2024_01", "folder_empty01", "folder_root_01"]
    # Folder jobs run files with the configured concurrency and clean .part.
    assert not list(root.rglob("*.part"))

    # A second folder job with the same name and rename keeps both folders.
    second = manager.add_job(
        "folder_root_01",
        account_id="acct_1",
        account_email="user@example.com",
        destination=str(dest),
        collision_policy="rename",
    )["id"]
    assert manager.wait_for_idle(10.0)
    second_done = manager.get_snapshot(second)
    assert second_done["status"] == "completed"
    assert second_done["destinationPath"] == str((dest / "Photos (1)").resolve())
    assert (dest / "Photos (1)" / "cover.txt").read_bytes() == b"cover"
    assert (root / "cover.txt").read_bytes() == b"cover"


def test_folder_skip_policy_skips_when_root_exists(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_root_02", "Docs")
    repo.add_file("file_doc_00001", "doc.txt", b"data", parent="folder_root_02")
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    existing = dest / "Docs"
    existing.mkdir(parents=True)
    (existing / "sentinel.txt").write_bytes(b"keep")

    job_id = add_job(manager, "folder_root_02", dest, policy="skip")
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["skippedItems"] == 1
    assert done["completedItems"] == 0
    assert "Skipped" in done["detailText"]
    assert (existing / "sentinel.txt").read_bytes() == b"keep"
    assert not (existing / "doc.txt").exists()
    assert repo.open_calls == []


def test_concurrency_is_bounded_and_changeable(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    for index in range(4):
        repo.add_file(f"file_conc_0{index}", f"c{index}.bin", bytes([index]) * (64 * 1024))
    repo.stream_delay = 0.004
    manager = manager_factory(repo, concurrency=2, chunk_size=4096)
    dest = tmp_path / "out"
    assert manager.concurrency == 2
    manager.set_concurrency(1)
    assert manager.concurrency == 1
    manager.set_concurrency(2)

    ids = [add_job(manager, f"file_conc_0{index}", dest) for index in range(4)]
    assert manager.wait_for_idle(10.0)
    assert all(manager.get_snapshot(job_id)["status"] == "completed" for job_id in ids)
    assert repo.max_active <= 2
    assert repo.max_active >= 1
    for index in range(4):
        assert (dest / f"c{index}.bin").read_bytes() == bytes([index]) * (64 * 1024)

    manager.set_concurrency(99)
    assert manager.concurrency == 8
    manager.set_concurrency(0)
    assert manager.concurrency == 1


def test_clear_finished_keeps_active_jobs(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file("file_done_0001", "done.bin", b"done")
    repo.add_file("file_fail_0001", "fail.bin", b"fail")
    repo.open_always_error["file_fail_0001"] = PermanentDriveError("nope", status_code=403)
    repo.add_file("file_slow_0001", "slow.bin", b"s" * (256 * 1024))
    repo.stream_delay = 0.004
    manager = manager_factory(repo, concurrency=3, chunk_size=4096)
    dest = tmp_path / "out"

    done = add_job(manager, "file_done_0001", dest)
    failed = add_job(manager, "file_fail_0001", dest)
    assert wait_until(
        lambda: manager.get_snapshot(done)["status"] == "completed"
        and manager.get_snapshot(failed)["status"] == "failed",
        timeout=5.0,
    )
    slow = add_job(manager, "file_slow_0001", dest)
    assert wait_until(
        lambda: manager.get_snapshot(slow)["status"] == "downloading", timeout=3.0
    )
    removed = manager.clear_finished()
    assert removed == 2
    snapshots = manager.snapshots()
    assert [s["id"] for s in snapshots] == [slow]
    assert manager.get_snapshot(done) is None
    assert manager.get_snapshot(failed) is None
    assert manager.get_snapshot(slow)["status"] in ("downloading", "queued")
    assert manager.cancel(slow) is True
    assert manager.wait_for_idle(5.0)


def test_invalid_input_and_unknown_account_validation(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file("file_valid_01", "a.txt", b"a")
    manager = manager_factory(repo)
    dest = tmp_path / "out"
    from RQrive.drive.errors import InvalidDriveInput

    with pytest.raises(InvalidDriveInput):
        manager.add_job("   ", account_id="acct_1", destination=str(dest))
    with pytest.raises(InvalidDriveInput):
        manager.add_job("file_valid_01", account_id="", destination=str(dest))
    with pytest.raises(InvalidDriveInput):
        manager.add_job("file_valid_01", account_id="acct_1", destination="  ")
    assert manager.snapshots() == []


def test_formatting_helpers():
    assert format_size(0) == "0 bytes"
    assert "KB" in format_size(2048) or "kB" in format_size(2048)
    assert format_size(None) == "-"
    assert initials_from_name("Alice Example", "alice@example.com") == "AE"
    assert initials_from_name("", "bob.smith@example.com") == "BS"
    assert initials_from_name("", "") == "?"


# --------------------------------------------------------------- dedup execution
def _add_repo_file(repo, item_id, name, data, parent=None, md5=""):
    item = DriveItem(
        id=item_id,
        name=name,
        mime_type="application/octet-stream",
        size=len(data),
        md5=md5,
    )
    repo.data[item_id] = data
    repo.items[item_id] = item
    if parent is not None:
        repo.children.setdefault(parent, []).append(item_id)
    return item


def _add_repo_shortcut(repo, item_id, name, parent, target_id, target_mime):
    item = DriveItem(
        id=item_id,
        name=name,
        mime_type=SHORTCUT_MIME,
        shortcut_target_id=target_id,
        shortcut_target_mime_type=target_mime,
    )
    repo.items[item_id] = item
    repo.children.setdefault(parent, []).append(item_id)
    return item


def _configured_job(manager, item_id, destination, **kwargs):
    return manager.add_job(
        item_id,
        account_id="acct_1",
        account_email="user@example.com",
        destination=str(destination),
        **kwargs,
    )["id"]


def _build_duplicate_file_repo():
    repo = _RepoWithData()
    repo.add_folder("folder_dedup01", "Root")
    _add_repo_file(
        repo,
        "file_first001",
        "z_first.txt",
        b"shared bytes",
        parent="folder_dedup01",
        md5="a" * 32,
    )
    _add_repo_file(
        repo,
        "file_dup00001",
        "a_dup.txt",
        b"shared bytes",
        parent="folder_dedup01",
        md5="a" * 32,
    )
    return repo


def test_file_dedup_copy_default_downloads_both_copies(manager_factory, tmp_path: Path):
    repo = _build_duplicate_file_repo()
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(manager, "folder_dedup01", dest)
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 2
    assert sorted(item_id for item_id, _offset in repo.open_calls) == [
        "file_dup00001",
        "file_first001",
    ]
    root = dest / "Root"
    first = root / "z_first.txt"
    duplicate = root / "a_dup.txt"
    assert first.read_bytes() == b"shared bytes"
    assert duplicate.read_bytes() == b"shared bytes"
    assert not duplicate.samefile(first)
    assert not any("falling back" in note for note in done["notes"])


def test_file_dedup_hardlink_links_repeated_file_after_first_copy(manager_factory, tmp_path: Path):
    repo = _build_duplicate_file_repo()
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_dedup01",
        dest,
        file_dedup_mode="hardlink",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 2
    # The duplicate sorts before the original by path, but normal downloads
    # always run before hardlink placeholders.
    assert repo.open_calls == [("file_first001", 0)]
    root = dest / "Root"
    first = root / "z_first.txt"
    duplicate = root / "a_dup.txt"
    assert first.read_bytes() == b"shared bytes"
    assert duplicate.read_bytes() == b"shared bytes"
    assert duplicate.samefile(first)
    assert not any("falling back" in note for note in done["notes"])


def test_file_hardlink_failure_falls_back_to_copy(manager_factory, tmp_path: Path, monkeypatch):
    repo = _build_duplicate_file_repo()

    def _fail_link(source, target):
        raise OSError(18, "Invalid cross-device link")

    monkeypatch.setattr(manager_module, "create_hardlink", _fail_link)
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_dedup01",
        dest,
        file_dedup_mode="hardlink",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 2
    assert sorted(item_id for item_id, _offset in repo.open_calls) == [
        "file_dup00001",
        "file_first001",
    ]
    root = dest / "Root"
    assert (root / "z_first.txt").read_bytes() == b"shared bytes"
    assert (root / "a_dup.txt").read_bytes() == b"shared bytes"
    assert not (root / "a_dup.txt").samefile(root / "z_first.txt")
    assert any("falling back to copy" in note for note in done["notes"])


def test_file_shortcut_dedup_creates_relative_symlink(manager_factory, tmp_path: Path, monkeypatch):
    repo = _build_duplicate_file_repo()
    monkeypatch.setattr(
        traversal_module, "effective_local_shortcut_format", lambda *a, **k: "symlink"
    )
    calls: list[tuple[Path, Path, bool]] = []

    def _fake_symlink(source, link_path, *, is_dir=False):
        calls.append((Path(source), Path(link_path), is_dir))
        Path(link_path).parent.mkdir(parents=True, exist_ok=True)
        Path(link_path).write_text("symlink", encoding="utf-8")
        return "z_first.txt"

    monkeypatch.setattr(manager_module, "create_relative_symlink", _fake_symlink)
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_dedup01",
        dest,
        file_dedup_mode="shortcut",
        file_dedup_shortcut_kind="symlink_fallback",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 2
    assert repo.open_calls == [("file_first001", 0)]
    root = dest / "Root"
    assert (root / "z_first.txt").read_bytes() == b"shared bytes"
    assert calls == [(root / "z_first.txt", root / "a_dup.txt", False)]
    assert (root / "a_dup.txt").exists()
    items = {item["relativePath"]: item for item in done["items"]}
    assert items["a_dup.txt"]["isLink"] is True
    assert items["a_dup.txt"]["shortcutKind"] == "system"
    assert items["a_dup.txt"]["shortcutFormat"] == "symlink"


def test_file_shortcut_dedup_writes_lnk_with_relative_target(manager_factory, tmp_path: Path):
    repo = _build_duplicate_file_repo()
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_dedup01",
        dest,
        file_dedup_mode="shortcut",
        file_dedup_shortcut_kind="lnk",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 2
    assert repo.open_calls == [("file_first001", 0)]

    root = dest / "Root"
    assert (root / "z_first.txt").read_bytes() == b"shared bytes"
    assert not (root / "a_dup.txt").exists()
    lnk = root / "a_dup.txt.lnk"
    assert lnk.exists()
    lnk_bytes = lnk.read_bytes()
    assert lnk_bytes[:4] == b"\x4c\x00\x00\x00"
    assert "z_first.txt".encode("utf-16le") in lnk_bytes
    items = {item["relativePath"]: item for item in done["items"]}
    assert items["a_dup.txt.lnk"]["shortcutKind"] == "system"
    assert items["a_dup.txt.lnk"]["isLink"] is True
    assert items["a_dup.txt.lnk"]["size"] == len(lnk_bytes)


def test_nested_local_lnk_shortcut_uses_parent_relative_target(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_relative", "Root")
    repo.add_folder("folder_sub0001", "Sub", parent="folder_relative")
    repo.add_folder("folder_other01", "Other", parent="folder_relative")
    _add_repo_file(
        repo,
        "file_orig0001",
        "target.txt",
        b"nested",
        parent="folder_sub0001",
        md5="b" * 32,
    )
    _add_repo_file(
        repo,
        "file_dup00002",
        "duplicate.txt",
        b"nested",
        parent="folder_other01",
        md5="b" * 32,
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_relative",
        dest,
        file_dedup_mode="shortcut",
        file_dedup_shortcut_kind="lnk",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"

    root = dest / "Root"
    link = root / "Other" / "duplicate.txt.lnk"
    assert link.exists()
    assert not (root / "Other" / "duplicate.txt").exists()
    lnk_bytes = link.read_bytes()
    offset = 76
    import struct

    (name_count,) = struct.unpack_from("<H", lnk_bytes, offset)
    offset += 2 + name_count * 2
    (target_count,) = struct.unpack_from("<H", lnk_bytes, offset)
    offset += 2
    relative_target = lnk_bytes[offset : offset + target_count * 2].decode("utf-16le")
    assert Path(link.parent / relative_target).resolve() == (
        root / "Sub" / "target.txt"
    ).resolve()


def test_folder_dedup_no_recursion_skips_duplicate_folder(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_root_d01", "Root")
    repo.add_folder("folder_target01", "Real")
    _add_repo_file(
        repo,
        "file_nested001",
        "inside.txt",
        b"inside data",
        parent="folder_target01",
    )
    _add_repo_shortcut(
        repo, "shortcut_first", "First Link", "folder_root_d01", "folder_target01", FOLDER_MIME
    )
    _add_repo_shortcut(
        repo, "shortcut_second", "Second Link", "folder_root_d01", "folder_target01", FOLDER_MIME
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(manager, "folder_root_d01", dest)
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert repo.open_calls == [("file_nested001", 0)]
    root = dest / "Root"
    assert (root / "First Link" / "inside.txt").read_bytes() == b"inside data"
    assert not (root / "Second Link").exists()
    assert not (root / "Second Link.lnk").exists()
    assert any("skipped duplicate folder" in note.lower() for note in done["notes"])


def test_folder_dedup_shortcut_replaces_duplicate_folder(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_root_d01", "Root")
    repo.add_folder("folder_target01", "Real")
    _add_repo_file(
        repo,
        "file_nested001",
        "inside.txt",
        b"inside data",
        parent="folder_target01",
    )
    _add_repo_shortcut(
        repo, "shortcut_first", "First Link", "folder_root_d01", "folder_target01", FOLDER_MIME
    )
    _add_repo_shortcut(
        repo, "shortcut_second", "Second Link", "folder_root_d01", "folder_target01", FOLDER_MIME
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_root_d01",
        dest,
        folder_dedup_mode="shortcut",
        folder_dedup_shortcut_kind="lnk",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert repo.open_calls == [("file_nested001", 0)]
    root = dest / "Root"
    assert (root / "First Link" / "inside.txt").read_bytes() == b"inside data"
    assert not (root / "Second Link").exists()
    lnk = root / "Second Link.lnk"
    assert lnk.exists()
    assert "First Link".encode("utf-16le") in lnk.read_bytes()
    items = {item["relativePath"]: item for item in done["items"]}
    assert items["Second Link.lnk"]["dedupIsDirectory"] is True
    assert items["Second Link.lnk"]["shortcutKind"] == "system"
    assert any("replaced duplicate folder" in note.lower() for note in done["notes"])


def test_folder_dedup_shortcut_creates_directory_symlink(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_root_d02", "Root")
    repo.add_folder("folder_target02", "Real")
    _add_repo_file(
        repo,
        "file_nested002",
        "inside.txt",
        b"folder data",
        parent="folder_target02",
    )
    _add_repo_shortcut(
        repo, "shortcut_first", "First Link", "folder_root_d02", "folder_target02", FOLDER_MIME
    )
    _add_repo_shortcut(
        repo, "shortcut_second", "Second Link", "folder_root_d02", "folder_target02", FOLDER_MIME
    )
    monkeypatch.setattr(
        traversal_module, "effective_local_shortcut_format", lambda *a, **k: "symlink"
    )
    calls: list[tuple[Path, Path, bool]] = []

    def _fake_symlink(source, link_path, *, is_dir=False):
        calls.append((Path(source), Path(link_path), is_dir))
        return "First Link"

    monkeypatch.setattr(manager_module, "create_relative_symlink", _fake_symlink)
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_root_d02",
        dest,
        folder_dedup_mode="shortcut",
        folder_dedup_shortcut_kind="symlink_fallback",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert repo.open_calls == [("file_nested002", 0)]
    root = dest / "Root"
    assert calls == [(root / "First Link", root / "Second Link", True)]
    items = {item["relativePath"]: item for item in done["items"]}
    assert items["Second Link"]["dedupIsDirectory"] is True
    assert items["Second Link"]["shortcutFormat"] == "symlink"


def test_folder_shortcut_as_url_writes_selected_absolute_drive_url_formats(
    manager_factory, tmp_path: Path
):
    repo = _RepoWithData()
    repo.add_folder("folder_root_u01", "Root")
    repo.add_folder("folder_target_u1", "Real")
    _add_repo_file(
        repo,
        "file_nested_u01",
        "inside.txt",
        b"inside data",
        parent="folder_target_u1",
    )
    _add_repo_shortcut(
        repo, "shortcut_url01", "Folder Link", "folder_root_u01", "folder_target_u1", FOLDER_MIME
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_root_u01",
        dest,
        drive_folder_shortcut_mode="as_url",
        url_shortcut_formats=["windows_url", "linux_desktop", "macos_webloc"],
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 3
    assert repo.open_calls == []
    root = dest / "Root"
    url = "https://drive.google.com/drive/folders/folder_target_u1"
    assert f"URL={url}" in (root / "Folder Link.url").read_text(encoding="utf-8")
    desktop = (root / "Folder Link.desktop").read_text(encoding="utf-8")
    assert f"URL={url}" in desktop
    assert "X-RQrive-Target-Type=folder" in desktop
    assert f"<string>{url}</string>" in (root / "Folder Link.webloc").read_text(encoding="utf-8")
    assert not (root / "Folder Link").exists()
    assert not (root / "Real").exists()


def test_folder_and_file_shortcut_modes_are_independent(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_root_m01", "Root")
    repo.add_file("file_target_m01", "target.bin", b"target data")
    repo.add_folder("folder_target_m1", "Real")
    _add_repo_file(
        repo,
        "file_inner_m0001",
        "inside.txt",
        b"inside data",
        parent="folder_target_m1",
    )
    _add_repo_shortcut(
        repo, "shortcut_m00001", "Folder Link", "folder_root_m01", "folder_target_m1", FOLDER_MIME
    )
    repo.items["shortcut_m00002"] = DriveItem(
        id="shortcut_m00002",
        name="File Link",
        mime_type=SHORTCUT_MIME,
        shortcut_target_id="file_target_m01",
        shortcut_target_mime_type="application/octet-stream",
    )
    repo.children["folder_root_m01"].append("shortcut_m00002")
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "folder_root_m01",
        dest,
        drive_folder_shortcut_mode="follow",
        drive_file_shortcut_mode="as_url",
        url_shortcut_formats=["macos_webloc"],
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    root = dest / "Root"
    assert (root / "Folder Link" / "inside.txt").read_bytes() == b"inside data"
    assert "https://drive.google.com/open?id=file_target_m01" in (
        root / "File Link.webloc"
    ).read_text(encoding="utf-8")
    assert not (root / "File Link.bin").exists()
    assert ("file_inner_m0001", 0) in repo.open_calls
    assert ("file_target_m01", 0) not in repo.open_calls


def test_drive_shortcut_as_url_roots_use_absolute_drive_url(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file("file_target_link", "target.bin", b"target data")
    repo.items["shortcut_root01"] = DriveItem(
        id="shortcut_root01",
        name="Target Link",
        mime_type=SHORTCUT_MIME,
        shortcut_target_id="file_target_link",
        shortcut_target_mime_type="application/octet-stream",
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "shortcut_root01",
        dest,
        drive_file_shortcut_mode="as_url",
        url_shortcut_formats=["windows_url", "linux_desktop"],
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 2
    url = "https://drive.google.com/open?id=file_target_link"
    assert f"URL={url}" in (dest / "Target Link.url").read_text(encoding="utf-8")
    assert f"URL={url}" in (dest / "Target Link.desktop").read_text(encoding="utf-8")
    assert not (dest / "target.bin").exists()
    assert repo.open_calls == []


def test_direct_drive_shortcut_follow_downloads_target_under_shortcut_name(
    manager_factory, tmp_path: Path
):
    repo = _RepoWithData()
    repo.add_file("file_target_flw", "target.bin", b"target data")
    repo.items["shortcut_root03"] = DriveItem(
        id="shortcut_root03",
        name="Followed Link",
        mime_type=SHORTCUT_MIME,
        shortcut_target_id="file_target_flw",
        shortcut_target_mime_type="application/octet-stream",
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "shortcut_root03",
        dest,
        drive_file_shortcut_mode="follow",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert repo.open_calls == [("file_target_flw", 0)]
    assert (dest / "target.bin").read_bytes() == b"target data"
    assert not (dest / "Followed Link.url").exists()


def test_direct_drive_shortcut_ignore_completes_without_downloading(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_file("file_target_ign", "target.bin", b"target data")
    repo.items["shortcut_root02"] = DriveItem(
        id="shortcut_root02",
        name="Ignored Link",
        mime_type=SHORTCUT_MIME,
        shortcut_target_id="file_target_ign",
        shortcut_target_mime_type="application/octet-stream",
    )
    manager = manager_factory(repo)
    dest = tmp_path / "out"

    job_id = _configured_job(
        manager,
        "shortcut_root02",
        dest,
        drive_file_shortcut_mode="ignore",
    )
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["itemCount"] == 0
    assert done["destinationPath"] == ""
    assert any("ignored shortcut" in note.lower() for note in done["notes"])
    assert repo.open_calls == []
    assert not dest.exists() or not any(dest.iterdir())


def test_resume_non_first_subitem_while_running_picks_it_up_immediately(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_live_res", "LiveResume")
    _add_repo_file(repo, "file_lr_1", "a.bin", b"A" * 2048, parent="folder_live_res")
    _add_repo_file(repo, "file_lr_2", "b.bin", b"B" * 2048, parent="folder_live_res")
    _add_repo_file(repo, "file_lr_3", "c.bin", b"C" * 2048, parent="folder_live_res")

    file_a_started = threading.Event()
    release_file_a = threading.Event()
    file_b_downloaded = threading.Event()

    original_open = _ClientWithData.open_download

    def _controlled_open(self, item_id, offset=0, abort=None):
        if item_id == "file_lr_1":
            file_a_started.set()
            release_file_a.wait(timeout=5.0)
        elif item_id == "file_lr_2":
            file_b_downloaded.set()
        return original_open(self, item_id, offset=offset, abort=abort)

    monkeypatch.setattr(_ClientWithData, "open_download", _controlled_open)

    manager = manager_factory(repo, concurrency=2)
    job_id = _configured_job(manager, "folder_live_res", tmp_path / "out")

    assert file_a_started.wait(timeout=5.0)
    assert manager.set_item_included(job_id, "c.bin", False) or manager.pause_item(job_id, "c.bin")
    assert file_b_downloaded.wait(timeout=5.0)
    # Wait briefly for b.bin to complete so a worker slot is free while a.bin is still blocked.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        snap = manager.get_snapshot(job_id)
        by_rel = {item["relativePath"]: item["status"] for item in snap["items"]}
        if by_rel.get("b.bin") == "done":
            break
        time.sleep(0.01)

    # Now resume non-first item c.bin while job is still downloading a.bin.
    assert manager.resume_item(job_id, "c.bin")

    # c.bin must start and finish while a.bin is STILL blocked (proving dynamic dispatch).
    deadline = time.monotonic() + 3.0
    c_done_while_a_blocked = False
    while time.monotonic() < deadline:
        snap = manager.get_snapshot(job_id)
        by_rel = {item["relativePath"]: item["status"] for item in snap["items"]}
        if by_rel.get("c.bin") == "done":
            c_done_while_a_blocked = True
            break
        time.sleep(0.02)

    release_file_a.set()
    assert c_done_while_a_blocked, "Resumed non-first subitem stayed pending instead of starting"
    assert manager.wait_for_idle(5.0)
    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 3


def test_pause_then_resume_root_transitions_job_and_children(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_pr_root", "PauseResume")
    _add_repo_file(repo, "file_pr_1", "one.bin", b"1" * 4096, parent="folder_pr_root")
    _add_repo_file(repo, "file_pr_2", "two.bin", b"2" * 4096, parent="folder_pr_root")

    one_started = threading.Event()
    original_open = _ClientWithData.open_download

    def _slow_open(self, item_id, offset=0, abort=None):
        if item_id == "file_pr_1" and not one_started.is_set():
            one_started.set()
            # Keep streaming until paused/aborted on first attempt.
            for _ in range(100):
                if abort is not None and abort():
                    break
                time.sleep(0.01)
        return original_open(self, item_id, offset=offset, abort=abort)

    monkeypatch.setattr(_ClientWithData, "open_download", _slow_open)

    manager = manager_factory(repo, concurrency=1)
    job_id = _configured_job(manager, "folder_pr_root", tmp_path / "out")

    assert one_started.wait(timeout=5.0)
    assert manager.pause(job_id)
    assert manager.wait_for_idle(5.0)

    paused = manager.get_snapshot(job_id)
    assert paused["status"] == "paused"
    assert all(item["status"] == "paused" for item in paused["items"])

    # Track status transitions after resume to confirm root moves to downloading (not stuck queued).
    seen_statuses: list[str] = []
    prev_listener = manager._listener

    def _capture(event):
        if event.get("type") == "job_updated" and event["job"]["id"] == job_id:
            seen_statuses.append(event["job"]["status"])
        if prev_listener is not None:
            prev_listener(event)

    manager.set_listener(_capture)
    assert manager.resume(job_id)
    assert manager.wait_for_idle(5.0)

    done = manager.get_snapshot(job_id)
    assert "downloading" in seen_statuses
    assert done["status"] == "completed"
    assert all(item["status"] == "done" for item in done["items"])


def test_resume_items_now_respects_concurrency_and_prioritizes_selected(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_rnow", "ResumeNow")
    _add_repo_file(repo, "file_rn_1", "a.bin", b"A" * 2048, parent="folder_rnow")
    _add_repo_file(repo, "file_rn_2", "b.bin", b"B" * 2048, parent="folder_rnow")
    _add_repo_file(repo, "file_rn_3", "c.bin", b"C" * 2048, parent="folder_rnow")

    a_started = threading.Event()
    c_started = threading.Event()
    original_open = _ClientWithData.open_download

    def _controlled_open(self, item_id, offset=0, abort=None):
        if item_id == "file_rn_1" and not a_started.is_set():
            a_started.set()
            for _ in range(100):
                if abort is not None and abort():
                    break
                time.sleep(0.01)
        elif item_id == "file_rn_3":
            c_started.set()
        return original_open(self, item_id, offset=offset, abort=abort)

    monkeypatch.setattr(_ClientWithData, "open_download", _controlled_open)

    manager = manager_factory(repo, concurrency=1)
    job_id = _configured_job(manager, "folder_rnow", tmp_path / "out")

    assert a_started.wait(timeout=5.0)
    assert manager.pause_item(job_id, "b.bin")
    assert manager.pause_item(job_id, "c.bin")

    # Exceeding max parallel (2 > 1) must be rejected.
    assert not manager.resume_items_now(job_id, ["b.bin", "c.bin"])

    # Selecting 1 paused item (<= concurrency) pauses active a.bin and prioritizes c.bin.
    assert manager.resume_items_now(job_id, ["c.bin"])
    assert c_started.wait(timeout=5.0)
    assert manager.wait_for_idle(5.0)

    snap = manager.get_snapshot(job_id)
    by_rel = {item["relativePath"]: item["status"] for item in snap["items"]}
    assert by_rel["c.bin"] == "done"
    assert by_rel["a.bin"] == "paused"
    assert by_rel["b.bin"] == "paused"
    assert snap["status"] == "paused"


def test_cancel_all_subitems_and_root_two_way(manager_factory, tmp_path: Path):
    # Direction 1: canceling all subitems while paused cancels the root job.
    repo1 = _RepoWithData()
    repo1.add_folder("folder_c_sub", "CancelSub")
    _add_repo_file(repo1, "file_cs_1", "one.bin", b"1" * 1024, parent="folder_c_sub")
    _add_repo_file(repo1, "file_cs_2", "two.bin", b"2" * 1024, parent="folder_c_sub")

    manager = manager_factory(repo1, concurrency=1)
    job1 = _configured_job(manager, "folder_c_sub", tmp_path / "out1")
    assert manager.wait_for_idle(5.0)
    # Pause a fresh job by pausing immediately on a blocking stream.
    repo2 = _RepoWithData()
    repo2.add_folder("folder_c_sub2", "CancelSub2")
    _add_repo_file(repo2, "file_cs2_1", "one.bin", b"1" * 1024, parent="folder_c_sub2")
    _add_repo_file(repo2, "file_cs2_2", "two.bin", b"2" * 1024, parent="folder_c_sub2")
    manager2 = manager_factory(repo2, concurrency=1)
    started = threading.Event()
    original_open = _ClientWithData.open_download

    def _hold_open(self, item_id, offset=0, abort=None):
        if item_id == "file_cs2_1" and not started.is_set():
            started.set()
            for _ in range(100):
                if abort is not None and abort():
                    break
                time.sleep(0.01)
        return original_open(self, item_id, offset=offset, abort=abort)

    _ClientWithData.open_download = _hold_open
    try:
        job2 = _configured_job(manager2, "folder_c_sub2", tmp_path / "out2")
        assert started.wait(timeout=5.0)
        assert manager2.pause(job2)
        assert manager2.wait_for_idle(5.0)
        assert manager2.cancel_item(job2, "one.bin")
        assert manager2.get_snapshot(job2)["status"] == "paused"
        assert manager2.cancel_item(job2, "two.bin")
        snap2 = manager2.get_snapshot(job2)
        assert snap2["status"] == "canceled"
        assert all(item["status"] == "canceled" for item in snap2["items"])

        # Direction 2: canceling the paused root cancels all remaining subitems.
        started.clear()
        job3 = _configured_job(manager2, "folder_c_sub2", tmp_path / "out3")
        assert started.wait(timeout=5.0)
        assert manager2.pause(job3)
        assert manager2.wait_for_idle(5.0)
        assert manager2.cancel(job3)
        snap3 = manager2.get_snapshot(job3)
        assert snap3["status"] == "canceled"
        assert all(item["status"] == "canceled" for item in snap3["items"])
        assert snap3["totalBytes"] == 0
    finally:
        _ClientWithData.open_download = original_open


def test_total_bytes_and_eta_exclude_canceled_subitems(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_eta_c", "EtaCancel")
    _add_repo_file(repo, "file_ec_1", "a_keep.bin", b"K" * 1000, parent="folder_eta_c")
    _add_repo_file(repo, "file_ec_2", "b_drop.bin", b"D" * 4000, parent="folder_eta_c")

    started = threading.Event()
    original_open = _ClientWithData.open_download

    def _hold_open(self, item_id, offset=0, abort=None):
        if item_id == "file_ec_1" and not started.is_set():
            started.set()
            for _ in range(100):
                if abort is not None and abort():
                    break
                time.sleep(0.01)
        return original_open(self, item_id, offset=offset, abort=abort)

    monkeypatch.setattr(_ClientWithData, "open_download", _hold_open)

    manager = manager_factory(repo, concurrency=1)
    job_id = _configured_job(manager, "folder_eta_c", tmp_path / "out")

    assert started.wait(timeout=5.0)
    with manager._lock:
        job = manager._jobs[job_id]
        job.speed_bps = 1000.0
    before = manager.get_snapshot(job_id)
    assert before["totalBytes"] == 5000
    assert before["etaSeconds"] == 5

    # Canceling b_drop.bin (4000 B) must update root totalBytes and ETA immediately,
    # while keeping original totals and non-canceled activeItemCount accurate.
    assert manager.cancel_item(job_id, "b_drop.bin")
    after = manager.get_snapshot(job_id)
    assert after["totalBytes"] == 1000
    assert after["etaSeconds"] == 1
    assert after["itemCount"] == 2
    assert after["canceledItems"] == 1
    assert after["activeItemCount"] == 1
    assert after["originalTotalBytes"] == 5000

    # Resuming b_drop.bin restores totalBytes, activeItemCount, and ETA.
    assert manager.resume_item(job_id, "b_drop.bin")
    restored = manager.get_snapshot(job_id)
    assert restored["totalBytes"] == 5000
    assert restored["etaSeconds"] == 5
    assert restored["activeItemCount"] == 2
    assert restored["canceledItems"] == 0

    assert manager.cancel(job_id)
    assert manager.wait_for_idle(5.0)


def test_resume_single_item_from_canceled_root_updates_root(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_res_c", "ResumeFromCanceled")
    _add_repo_file(repo, "file_rc_1", "one.bin", b"1" * 1024, parent="folder_res_c")
    _add_repo_file(repo, "file_rc_2", "two.bin", b"2" * 2048, parent="folder_res_c")

    started = threading.Event()
    original_open = _ClientWithData.open_download

    def _hold_open(self, item_id, offset=0, abort=None):
        if item_id == "file_rc_1" and not started.is_set():
            started.set()
            for _ in range(100):
                if abort is not None and abort():
                    break
                time.sleep(0.01)
        return original_open(self, item_id, offset=offset, abort=abort)

    monkeypatch.setattr(_ClientWithData, "open_download", _hold_open)

    manager = manager_factory(repo, concurrency=1)
    job_id = _configured_job(manager, "folder_res_c", tmp_path / "out")

    assert started.wait(timeout=5.0)
    assert manager.cancel(job_id)
    assert manager.wait_for_idle(5.0)

    canceled = manager.get_snapshot(job_id)
    assert canceled["status"] == "canceled"
    assert all(item["status"] == "canceled" for item in canceled["items"])

    # Resume only two.bin from the canceled root; root must run and complete
    # with activeItemCount == 1 and one.bin still canceled.
    assert manager.resume_item(job_id, "two.bin")
    assert manager.wait_for_idle(5.0)

    done = manager.get_snapshot(job_id)
    by_rel = {item["relativePath"]: item["status"] for item in done["items"]}
    assert done["status"] == "completed"
    assert by_rel["two.bin"] == "done"
    assert by_rel["one.bin"] == "canceled"
    assert done["activeItemCount"] == 1
    assert done["completedItems"] == 1
    assert done["canceledItems"] == 1
    assert done["totalBytes"] == 2048
    assert done["originalTotalBytes"] == 3072


def test_download_item_respects_pre_canceled_status(manager_factory, tmp_path: Path):
    repo = _RepoWithData()
    repo.add_folder("folder_pre_c", "PreCanceled")
    _add_repo_file(repo, "file_pc_1", "only.bin", b"X" * 512, parent="folder_pre_c")

    manager = manager_factory(repo, concurrency=1)
    job_id = _configured_job(manager, "folder_pre_c", tmp_path / "out")
    assert manager.wait_for_idle(5.0)

    # Simulate an item marked ITEM_CANCELED between pool submit and _download_item.
    with manager._lock:
        job = manager._jobs[job_id]
        item = job.items[0]
        item.status = "canceled"
        item.downloaded = 0
        job.status = JobStatus.DOWNLOADING
    result = manager._download_item(job_id, _ClientWithData(repo, "acct_1"), item)
    assert result == "item_canceled"
    assert item.status == "canceled"


def test_resume_items_batch_from_canceled_root_restarts_all_selected(
    manager_factory, tmp_path: Path, monkeypatch
):
    repo = _RepoWithData()
    repo.add_folder("folder_batch_res", "BatchResume")
    _add_repo_file(repo, "file_br_1", "one.bin", b"1" * 1024, parent="folder_batch_res")
    _add_repo_file(repo, "file_br_2", "two.bin", b"2" * 1024, parent="folder_batch_res")
    _add_repo_file(repo, "file_br_3", "three.bin", b"3" * 1024, parent="folder_batch_res")

    started = threading.Event()
    original_open = _ClientWithData.open_download

    def _hold_open(self, item_id, offset=0, abort=None):
        if item_id == "file_br_1" and not started.is_set():
            started.set()
            for _ in range(100):
                if abort is not None and abort():
                    break
                time.sleep(0.01)
        return original_open(self, item_id, offset=offset, abort=abort)

    monkeypatch.setattr(_ClientWithData, "open_download", _hold_open)

    manager = manager_factory(repo, concurrency=1)
    job_id = _configured_job(manager, "folder_batch_res", tmp_path / "out")

    assert started.wait(timeout=5.0)
    assert manager.cancel(job_id)
    assert manager.wait_for_idle(5.0)

    canceled = manager.get_snapshot(job_id)
    assert canceled["status"] == "canceled"
    assert all(item["status"] == "canceled" for item in canceled["items"])

    # Batch-resuming all three must set all to pending before starting the job.
    assert manager.resume_items(job_id, ["one.bin", "two.bin", "three.bin"])
    assert manager.wait_for_idle(5.0)

    done = manager.get_snapshot(job_id)
    assert done["status"] == "completed"
    assert done["completedItems"] == 3
    assert done["canceledItems"] == 0
    assert all(item["status"] == "done" for item in done["items"])
