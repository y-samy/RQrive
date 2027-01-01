from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from RQrive.downloads.manager import DownloadManager, ManagerOptions
from RQrive.drive.errors import PermanentDriveError
from RQrive.drive.models import GDOCS_MIME, GSHEETS_MIME, GSLIDES_MIME, DriveItem


class _FakeExportResponse:
    def __init__(self, payload: bytes, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {"Content-Length": str(len(payload))}
        self.closed = False

    def iter_content(self, chunk_size: int = 65536):
        for start in range(0, len(self._payload), max(1, chunk_size)):
            yield self._payload[start : start + chunk_size]

    def close(self) -> None:
        self.closed = True


class _FakeExportClient:
    def __init__(
        self,
        items: dict[str, DriveItem],
        payloads: dict[str, bytes] | None = None,
        export_error: Exception | None = None,
    ) -> None:
        self.items = items
        self.payloads = payloads or {}
        self.export_error = export_error
        self.export_calls: list[tuple[str, str]] = []
        self.download_calls: list[tuple[str, int]] = []

    def get_metadata(self, item_id: str, abort=None) -> DriveItem:
        return self.items[item_id]

    def list_folder(self, folder_id: str, abort=None) -> list[DriveItem]:
        return []

    def open_download(self, item_id: str, offset: int = 0, abort=None) -> Any:
        self.download_calls.append((item_id, offset))
        raise AssertionError(
            "open_download should not be called for exportable Google files"
        )

    def open_export(self, item_id: str, mime_type: str, abort=None) -> Any:
        self.export_calls.append((item_id, mime_type))
        if self.export_error is not None:
            raise self.export_error
        return _FakeExportResponse(self.payloads.get(item_id, b"exported"))

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    "link, item_id, name, mime, opt_key, fmt, expected_export_mime, expected_filename",
    [
        (
            "https://docs.google.com/document/d/doc_export_01/edit",
            "doc_export_01",
            "Quarterly Report",
            GDOCS_MIME,
            "gdocs_export_format",
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "Quarterly Report.docx",
        ),
        (
            "https://docs.google.com/spreadsheets/d/sheet_export_01/edit#gid=0",
            "sheet_export_01",
            "Budget",
            GSHEETS_MIME,
            "gsheets_export_format",
            "csv",
            "text/csv",
            "Budget.csv",
        ),
        (
            "https://docs.google.com/presentation/d/slide_export_01/edit",
            "slide_export_01",
            "Pitch Deck",
            GSLIDES_MIME,
            "gslides_export_format",
            "pdf",
            "application/pdf",
            "Pitch Deck.pdf",
        ),
    ],
)
def test_google_file_link_routes_to_open_export(
    tmp_path: Path,
    link: str,
    item_id: str,
    name: str,
    mime: str,
    opt_key: str,
    fmt: str,
    expected_export_mime: str,
    expected_filename: str,
):
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name=name, mime_type=mime, size=None)},
        payloads={item_id: b"hello-export"},
    )
    manager = DownloadManager(lambda _account_id: client)
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            link,
            account_id="acct_1",
            destination=str(dest),
            **{opt_key: fmt},
        )
        assert manager.wait_for_idle(5.0)
        snap = manager.get_snapshot(job["id"])
        assert snap is not None
        assert snap["status"] == "completed"
        assert client.export_calls == [(item_id, expected_export_mime)]
        assert client.download_calls == []
        assert (dest / expected_filename).read_bytes() == b"hello-export"
    finally:
        manager.shutdown(wait=True)


def test_google_doc_skip_format_skips_download(tmp_path: Path):
    item_id = "doc_skip_0001"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Ignored", mime_type=GDOCS_MIME)},
    )
    manager = DownloadManager(lambda _account_id: client)
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
            gdocs_export_format="skip",
        )
        assert manager.wait_for_idle(5.0)
        snap = manager.get_snapshot(job["id"])
        assert snap is not None
        assert snap["status"] == "completed"
        assert snap["skippedItems"] == 1
        assert client.export_calls == []
        assert not (dest / "Ignored").exists()
        assert not (dest / "Ignored.pdf").exists()
    finally:
        manager.shutdown(wait=True)


def test_readonly_google_doc_routes_403_to_screenshot_fallback(tmp_path: Path):
    item_id = "doc_readonly1"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    captured: list[tuple[str, str, str, Path]] = []

    def fake_runner(doc_id: str, url: str, script: str, target: Path, abort_cb) -> int:
        captured.append((doc_id, url, script, target))
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"%PDF-1.4 screenshot"
        target.write_bytes(payload)
        return len(payload)

    manager = DownloadManager(
        lambda _account_id: client,
        options=ManagerOptions(
            gdocs_screenshot_fallback=True,
            gdocs_screenshot_dpi=200,
            gdocs_screenshot_compression_quality=90,
        ),
        screenshot_fallback=fake_runner,
    )
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
        )
        assert manager.wait_for_idle(5.0)
        snap = manager.get_snapshot(job["id"])
        assert snap is not None
        assert snap["status"] == "completed"
        assert len(captured) == 1
        doc_id, url, script, target = captured[0]
        assert doc_id == item_id
        assert f"/document/d/{item_id}/preview" in url
        assert "window.__RQRIVE_SOURCE_QUALITY = 200;" in script
        assert "window.__RQRIVE_QUALITY = 90;" in script
        assert target == dest / "Locked Doc.pdf"
        assert target.read_bytes() == b"%PDF-1.4 screenshot"
    finally:
        manager.shutdown(wait=True)


def test_readonly_google_doc_without_fallback_runner_reports_clear_error(
    tmp_path: Path,
):
    item_id = "doc_readonly2"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    manager = DownloadManager(lambda _account_id: client)
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
            gdocs_screenshot_fallback=True,
        )
        assert manager.wait_for_idle(5.0)
        snap = manager.get_snapshot(job["id"])
        assert snap is not None
        assert snap["status"] == "failed"
        assert "no browser capture runner is available" in snap["error"].lower()
    finally:
        manager.shutdown(wait=True)


def test_write_images_to_pdf_creates_valid_pdf(tmp_path: Path):
    from PySide6.QtGui import QColor, QGuiApplication, QImage

    from RQrive.downloads.qt_gdocs_capture import write_images_to_pdf

    app = QGuiApplication.instance() or QGuiApplication([])
    assert app is not None

    pages: list[Path] = []
    for idx, color in enumerate(("white", "lightgray")):
        img = QImage(300, 400, QImage.Format.Format_RGB32)
        img.fill(QColor(color))
        path = tmp_path / f"page_{idx + 1}.png"
        assert img.save(str(path))
        pages.append(path)

    out_pdf = tmp_path / "stitched.pdf"
    size = write_images_to_pdf(pages, out_pdf, dpi=150)
    assert size > 0
    assert out_pdf.read_bytes().startswith(b"%PDF-")


def test_parse_capture_progress():
    from RQrive.downloads.qt_gdocs_capture import parse_capture_progress

    assert parse_capture_progress("RQRIVE_TOTAL_PAGES:12") == (0, 12)
    assert parse_capture_progress("Exported page 3 of 12 (150 DPI, quality=85%)") == (
        3,
        12,
    )
    assert parse_capture_progress("Export complete!") is None
    assert parse_capture_progress("RQRIVE_TOTAL_PAGES:0") is None


def test_screenshot_fallback_reports_page_progress_in_snapshot(tmp_path: Path):
    item_id = "doc_progress1"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Slides Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    events: list[dict[str, Any]] = []

    def progress_runner(
        doc_id: str, url: str, script: str, target: Path, abort_cb, progress_cb=None
    ) -> int:
        assert progress_cb is not None
        progress_cb(0, 4)
        progress_cb(2, 4)
        progress_cb(4, 4)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"%PDF-1.4 done"
        target.write_bytes(payload)
        return len(payload)

    manager = DownloadManager(
        lambda _account_id: client,
        listener=events.append,
        options=ManagerOptions(gdocs_screenshot_fallback=True),
        screenshot_fallback=progress_runner,
    )
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
        )
        assert manager.wait_for_idle(5.0)
        mid_updates = [
            ev["job"]
            for ev in events
            if ev.get("type") == "job_updated"
            and ev["job"]["id"] == job["id"]
            and ev["job"]["pagesTotal"] == 4
            and ev["job"]["pagesDone"] == 2
        ]
        assert mid_updates
        assert mid_updates[0]["progress"] == pytest.approx(0.5)
        assert "Capturing page 2 of 4" in mid_updates[0]["detailText"]
    finally:
        manager.shutdown(wait=True)


def test_failed_screenshot_fallback_retry_tries_export_then_fallback(
    tmp_path: Path,
):
    item_id = "doc_retry_fb1"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    calls: list[Path] = []

    def runner(doc_id: str, url: str, script: str, target: Path, abort_cb) -> int:
        calls.append(target)
        if len(calls) == 1:
            raise RuntimeError("capture failed")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"%PDF-1.4 retried"
        target.write_bytes(payload)
        return len(payload)

    manager = DownloadManager(
        lambda _account_id: client,
        options=ManagerOptions(gdocs_screenshot_fallback=True),
        screenshot_fallback=runner,
    )
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
        )
        assert manager.wait_for_idle(5.0)
        failed = manager.get_snapshot(job["id"])
        assert failed is not None
        assert failed["status"] == "failed"
        assert failed["gdocsScreenshotFallback"] is True
        assert failed["gdocsFallbackItemIds"] == [item_id]
        assert failed["items"][0]["gdocsFallback"] is True
        initial_exports = len(client.export_calls)

        assert manager.retry(job["id"]) is True
        assert manager.wait_for_idle(5.0)
        done = manager.get_snapshot(job["id"])
        assert done is not None
        assert done["status"] == "completed"
        assert len(calls) == 2
        assert len(client.export_calls) == initial_exports + 1
        assert (dest / "Locked Doc.pdf").read_bytes() == b"%PDF-1.4 retried"
    finally:
        manager.shutdown(wait=True)


def test_failed_screenshot_fallback_retry_succeeds_with_export_first(
    tmp_path: Path,
):
    item_id = "doc_retry_fb2"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    calls: list[Path] = []

    def runner(doc_id: str, url: str, script: str, target: Path, abort_cb) -> int:
        calls.append(target)
        raise RuntimeError("capture failed")

    manager = DownloadManager(
        lambda _account_id: client,
        options=ManagerOptions(gdocs_screenshot_fallback=True),
        screenshot_fallback=runner,
    )
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
        )
        assert manager.wait_for_idle(5.0)
        failed = manager.get_snapshot(job["id"])
        assert failed is not None
        assert failed["status"] == "failed"
        assert failed["items"][0]["name"] == "Locked Doc.pdf"
        initial_exports = len(client.export_calls)
        client.export_error = None

        assert manager.retry(job["id"]) is True
        assert manager.wait_for_idle(5.0)
        done = manager.get_snapshot(job["id"])
        assert done is not None
        assert done["status"] == "completed"
        assert done["title"] == "Locked Doc"
        assert done["items"][0]["name"] == "Locked Doc.docx"
        assert len(calls) == 1
        assert len(client.export_calls) == initial_exports + 1
        assert (dest / "Locked Doc.docx").read_bytes() == b"exported"
        assert not (dest / "Locked Doc.pdf").exists()
    finally:
        manager.shutdown(wait=True)


def test_pause_during_screenshot_capture_cancels_and_resume_uses_fallback(
    tmp_path: Path,
):
    import threading
    import time

    from RQrive.drive.errors import DownloadAborted

    item_id = "doc_pause_fb1"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    started = threading.Event()
    canceled = threading.Event()
    calls: list[Path] = []

    def runner(doc_id: str, url: str, script: str, target: Path, abort_cb) -> int:
        calls.append(target)
        if len(calls) == 1:
            started.set()
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if abort_cb():
                    canceled.set()
                    raise DownloadAborted("capture canceled")
                time.sleep(0.01)
            raise AssertionError("capture was not canceled")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"%PDF-1.4 resumed"
        target.write_bytes(payload)
        return len(payload)

    manager = DownloadManager(
        lambda _account_id: client,
        options=ManagerOptions(
            gdocs_screenshot_fallback=True,
            gdocs_screenshot_dpi=180,
            gdocs_screenshot_compression_quality=88,
        ),
        screenshot_fallback=runner,
    )
    try:
        dest = tmp_path / "out"
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(dest),
        )
        assert started.wait(5.0)
        assert manager.pause(job["id"]) is True
        assert canceled.wait(5.0)
        assert manager.wait_for_idle(5.0)
        paused = manager.get_snapshot(job["id"])
        assert paused is not None
        assert paused["status"] == "paused"
        assert paused["items"][0]["status"] == "paused"
        assert paused["gdocsScreenshotFallback"] is True
        assert paused["gdocsScreenshotDpi"] == 180
        assert paused["gdocsScreenshotCompressionQuality"] == 88
        assert paused["gdocsFallbackItemIds"] == [item_id]
        recoverable = manager.export_recoverable()
        assert len(recoverable) == 1
        assert recoverable[0]["gdocsScreenshotFallback"] is True
        assert recoverable[0]["gdocsFallbackItemIds"] == [item_id]

        initial_exports = len(client.export_calls)
        assert manager.resume(job["id"]) is True
        assert manager.wait_for_idle(5.0)
        done = manager.get_snapshot(job["id"])
        assert done is not None
        assert done["status"] == "completed"
        assert len(calls) == 2
        assert len(client.export_calls) == initial_exports + 1
        assert (dest / "Locked Doc.pdf").read_bytes() == b"%PDF-1.4 resumed"
    finally:
        manager.shutdown(wait=True)


def test_restored_fallback_job_remembers_options_and_route(tmp_path: Path):
    import json
    import threading
    import time

    from RQrive.drive.errors import DownloadAborted

    item_id = "doc_restore_fb1"
    client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    started = threading.Event()
    canceled = threading.Event()

    def pause_runner(doc_id: str, url: str, script: str, target: Path, abort_cb) -> int:
        started.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if abort_cb():
                canceled.set()
                raise DownloadAborted("capture canceled")
            time.sleep(0.01)
        raise AssertionError("capture was not canceled")

    manager = DownloadManager(
        lambda _account_id: client,
        options=ManagerOptions(
            gdocs_screenshot_fallback=True,
            gdocs_screenshot_dpi=175,
            gdocs_screenshot_compression_quality=81,
        ),
        screenshot_fallback=pause_runner,
    )
    try:
        job = manager.add_job(
            f"https://docs.google.com/document/d/{item_id}/edit",
            account_id="acct_1",
            destination=str(tmp_path / "out"),
        )
        assert started.wait(5.0)
        assert manager.pause(job["id"]) is True
        assert canceled.wait(5.0)
        assert manager.wait_for_idle(5.0)
        recovery_path = tmp_path / "downloads-recovery.json"
        recovery_path.write_text(
            json.dumps(manager.export_recoverable()), encoding="utf-8"
        )
    finally:
        manager.shutdown(wait=True)

    restored_client = _FakeExportClient(
        items={item_id: DriveItem(id=item_id, name="Locked Doc", mime_type=GDOCS_MIME)},
        export_error=PermanentDriveError("Export forbidden.", status_code=403),
    )
    captured: list[Path] = []

    def resume_runner(doc_id: str, url: str, script: str, target: Path, abort_cb) -> int:
        captured.append(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"%PDF-1.4 restored"
        target.write_bytes(payload)
        return len(payload)

    restored_manager = DownloadManager(
        lambda _account_id: restored_client,
        options=ManagerOptions(gdocs_screenshot_fallback=False),
        screenshot_fallback=resume_runner,
    )
    try:
        restored = restored_manager.restore_jobs(recovery_path)
        assert len(restored) == 1
        snapshot = restored[0]
        assert snapshot["status"] == "paused"
        assert snapshot["gdocsScreenshotFallback"] is True
        assert snapshot["gdocsScreenshotDpi"] == 175
        assert snapshot["gdocsScreenshotCompressionQuality"] == 81
        assert snapshot["gdocsFallbackItemIds"] == [item_id]
        assert restored_manager.resume(snapshot["id"]) is True
        assert restored_manager.wait_for_idle(5.0)
        done = restored_manager.get_snapshot(snapshot["id"])
        assert done is not None
        assert done["status"] == "completed"
        assert len(restored_client.export_calls) == 1
        assert len(captured) == 1
        assert captured[0] == tmp_path / "out" / "Locked Doc.pdf"
        assert captured[0].read_bytes() == b"%PDF-1.4 restored"
    finally:
        restored_manager.shutdown(wait=True)


def test_maybe_finalize_waits_for_final_download_requested(tmp_path: Path):
    from PySide6.QtGui import QColor, QGuiApplication, QImage

    from RQrive.downloads.qt_gdocs_capture import QtGDocsCaptureRunner, _CaptureSession

    app = QGuiApplication.instance() or QGuiApplication([])
    assert app is not None

    runner = QtGDocsCaptureRunner(app)
    pages: list[Path] = []
    for idx in range(1, 3):
        img = QImage(200, 260, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        p = tmp_path / f"page_{idx:04d}.png"
        assert img.save(str(p))
        pages.append(p)

    out_pdf = tmp_path / "two_pages.pdf"
    session = _CaptureSession(
        req_id="race_test",
        doc_id="doc_race",
        url="about:blank",
        script="window.__RQRIVE_DPI = 150;\n",
        target_path=out_pdf,
        downloaded_files=[pages[0]],
        expected_downloads=2,
        script_finished=True,
        downloads_active=0,
    )
    runner._sessions["race_test"] = session

    # Only 1 of 2 downloads has arrived: must NOT finalize yet.
    runner._maybe_finalize("race_test")
    assert session.finished is False
    assert not out_pdf.exists()

    # Once the 2nd download arrives and finishes, it finalizes immediately.
    session.downloaded_files.append(pages[1])
    runner._maybe_finalize("race_test")
    assert session.finished is True
    assert session.result_bytes > 0
    assert out_pdf.read_bytes().startswith(b"%PDF-")
