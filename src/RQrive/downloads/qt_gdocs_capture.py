"""QtWebEngine capture runner for read-only Google Docs fallback.

Runs ``scrollgdoc.js`` inside a minimized QML ``Window`` + ``WebEngineView``
on the Qt UI thread so Chromium has a real rendering surface for Google Docs'
virtualized canvas tiles. Captures the page images emitted via
``downloadRequested``, reports page-by-page progress, and stitches them into a
single PDF using ``QPdfWriter``.

No ``QtWebEngineWidgets`` or ``QApplication`` is required; everything uses
``PySide6.QtQml``, ``PySide6.QtWebEngineCore``, and ``PySide6.QtGui``.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import (
    Q_ARG,
    QMarginsF,
    QMetaObject,
    QObject,
    QRectF,
    QSizeF,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtQml import QQmlComponent, QQmlEngine

from ..drive.errors import DownloadAborted

log = logging.getLogger(__name__)

_CONTAINER_CHECK_JS = (
    "Boolean(document.querySelector('.kix-appview-editor') "
    "|| document.querySelector('.companion-collapsible-view-inner'))"
)
_WAIT_FOR_CONTAINER_INTERVAL_MS = 500
_MAX_CONTAINER_WAIT_MS = 20_000
_CAPTURE_TIMEOUT_MS = 180_000

_TOTAL_PAGES_RE = re.compile(r"^RQRIVE_TOTAL_PAGES:(\d+)$")
_EXPORTED_PAGE_RE = re.compile(r"^Exported page\s+(\d+)\s+of\s+(\d+)")

def _build_capture_window_qml(profile_storage_path: str) -> str:
    """Build QML for the minimized capture window with the profile fixed at creation time."""
    if profile_storage_path:
        storage_name = f"rqrive_web_{Path(profile_storage_path).name}"
        profile_block = f"""
    WebEngineProfilePrototype {{
        id: captureProfilePrototype
        storageName: {json.dumps(storage_name)}
        persistentStoragePath: {json.dumps(profile_storage_path)}
        persistentCookiesPolicy: WebEngineProfile.AllowPersistentCookies
        httpCacheType: WebEngineProfile.DiskHttpCache
    }}"""
    else:
        profile_block = """
    WebEngineProfilePrototype {
        id: captureProfilePrototype
        httpCacheType: WebEngineProfile.MemoryHttpCache
        persistentCookiesPolicy: WebEngineProfile.NoPersistentCookies
    }"""

    return f"""
import QtQuick
import QtQuick.Window
import QtWebEngine

Window {{
    id: captureWin
    width: 1100
    height: 820
    visible: true
    visibility: Window.Minimized
    flags: Qt.Window
    title: "RQrive Google Docs Capture"

    signal userClosed()
    signal pageLoaded(bool ok)
    signal consoleLogged(int level, string message)
    signal jsCheckResult(bool found)
    signal downloadStarted(string filename)
    signal downloadFinished()

    property string downloadDir: ""
    property int downloadCounter: 0
    property bool shuttingDown: false
    property var captureProfile: null

    function loadUrl(u, zoom) {{ view.zoomFactor = zoom; view.url = u }}
    function checkContainer(js) {{
        view.runJavaScript(js, function(res) {{
            captureWin.jsCheckResult(Boolean(res))
        }})
    }}
    function runScript(js) {{
        view.runJavaScript(js)
    }}
{profile_block}

    onVisibilityChanged: function(v) {{
        if (!captureWin.shuttingDown && v !== Window.Minimized && v !== Window.Hidden) {{
            captureWin.visibility = Window.Minimized
        }}
    }}

    onClosing: function() {{
        if (!captureWin.shuttingDown) {{
            captureWin.userClosed()
        }}
    }}

    Component.onCompleted: {{
        var p = captureProfilePrototype.instance()
        p.downloadRequested.connect(function(req) {{
            captureWin.downloadCounter += 1
            var idx = captureWin.downloadCounter
            var orig = req.downloadFileName || ""
            var dot = orig.lastIndexOf(".")
            var ext = dot >= 0 ? orig.substring(dot) : ".jpg"
            var padded = ("0000" + idx).slice(-4)
            var fname = "page_" + padded + ext
            req.downloadDirectory = captureWin.downloadDir
            req.downloadFileName = fname
            captureWin.downloadStarted(fname)
            req.stateChanged.connect(function(state) {{
                if (state === WebEngineDownloadRequest.DownloadCompleted
                    || state === WebEngineDownloadRequest.DownloadCancelled
                    || state === WebEngineDownloadRequest.DownloadInterrupted) {{
                    captureWin.downloadFinished()
                }}
            }})
            req.accept()
        }})
        captureWin.captureProfile = p
        captureWin.showMinimized()
    }}

    WebEngineView {{
        id: view
        anchors.fill: parent
        profile: captureWin.captureProfile
        onLoadingChanged: function(loadRequest) {{
            if (loadRequest.status === WebEngineView.LoadSucceededStatus) {{
                captureWin.pageLoaded(true)
            }} else if (loadRequest.status === WebEngineView.LoadFailedStatus) {{
                captureWin.pageLoaded(false)
            }}
        }}
        onJavaScriptConsoleMessage: function(level, message, lineNumber, sourceID) {{
            captureWin.consoleLogged(level, message)
        }}
    }}
}}
"""


def _console_level_to_int(level: Any) -> int:
    """Convert PySide6 ``JavaScriptConsoleMessageLevel`` enum or int to ``int``."""
    if isinstance(level, int):
        return level
    value = getattr(level, "value", None)
    if isinstance(value, int):
        return value
    return 0


def write_images_to_pdf(image_paths: list[Path], target_path: Path, *, dpi: int = 150) -> int:
    """Stitch ordered page images into a single PDF file using ``QPdfWriter``.

    Returns the written PDF size in bytes.
    """
    if not image_paths:
        raise RuntimeError("No page images were captured from the Google Doc preview.")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    effective_dpi = max(72, min(600, int(dpi)))

    writer = QPdfWriter(str(target_path))
    writer.setResolution(effective_dpi)
    writer.setPageMargins(QMarginsF(0.0, 0.0, 0.0, 0.0), QPageLayout.Unit.Point)

    painter: QPainter | None = None
    wrote_any = False
    try:
        for img_path in image_paths:
            image = QImage(str(img_path))
            if image.isNull():
                log.warning("Skipping unreadable captured image: %s", img_path)
                continue
            width_pt = (image.width() / effective_dpi) * 72.0
            height_pt = (image.height() / effective_dpi) * 72.0
            page_size = QPageSize(QSizeF(width_pt, height_pt), QPageSize.Unit.Point)
            writer.setPageSize(page_size)
            if painter is None:
                painter = QPainter()
                if not painter.begin(writer):
                    raise RuntimeError(f"Could not open PDF writer for {target_path}.")
            else:
                writer.newPage()
            rect = QRectF(0.0, 0.0, float(writer.width()), float(writer.height()))
            painter.drawImage(rect, image)
            wrote_any = True
    finally:
        if painter is not None and painter.isActive():
            painter.end()

    if not wrote_any:
        try:
            target_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("Captured page images could not be decoded into a PDF.")

    return int(target_path.stat().st_size)


def parse_capture_progress(message: str) -> tuple[int, int] | None:
    """Parse ``(current_page, total_pages)`` from ``scrollgdoc.js`` console logs."""
    text = (message or "").strip()
    total_match = _TOTAL_PAGES_RE.match(text)
    if total_match:
        total = int(total_match.group(1))
        return (0, total) if total > 0 else None
    exported_match = _EXPORTED_PAGE_RE.match(text)
    if exported_match:
        current = int(exported_match.group(1))
        total = int(exported_match.group(2))
        return (current, total) if total > 0 else None
    return None


@dataclass
class _CaptureSession:
    req_id: str
    doc_id: str
    url: str
    script: str
    target_path: Path
    progress_cb: Callable[[int, int], None] | None = None
    profile_storage_path: str = ""
    done_event: threading.Event = field(default_factory=threading.Event)
    result_bytes: int = 0
    error: BaseException | None = None
    temp_dir: Path | None = None
    qml_engine: Any = None
    qml_component: Any = None
    window: Any = None
    downloads_active: int = 0
    expected_downloads: int = 0
    downloaded_files: list[Path] = field(default_factory=list)
    script_started: bool = False
    script_finished: bool = False
    finished: bool = False
    pages_done: int = 0
    pages_total: int = 0
    container_wait_ms: int = 0
    poll_timer: QTimer | None = None
    timeout_timer: QTimer | None = None
    finalize_timer: QTimer | None = None


class QtGDocsCaptureRunner(QObject):
    """Thread-safe bridge that runs QtWebEngine captures in a minimized window."""

    _startRequested = Signal(str)
    _cancelRequested = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
        profile_path_resolver: Callable[[str], str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._sessions: dict[str, _CaptureSession] = {}
        self._profile_path_resolver = profile_path_resolver
        self._startRequested.connect(self._on_start, Qt.ConnectionType.QueuedConnection)
        self._cancelRequested.connect(self._on_cancel, Qt.ConnectionType.QueuedConnection)

    def capture(
        self,
        doc_id: str,
        url: str,
        script: str,
        target_path: Path,
        abort_cb: Callable[[], bool],
        progress_cb: Callable[[int, int], None] | None = None,
        account_id: str = "",
    ) -> int:
        """Blocking capture method safe to call from a DownloadManager worker thread."""
        profile_path = ""
        if account_id and self._profile_path_resolver is not None:
            try:
                candidate = str(self._profile_path_resolver(account_id) or "").strip()
                if candidate and Path(candidate).is_dir():
                    profile_path = candidate
            except Exception:
                profile_path = ""
        req_id = uuid.uuid4().hex
        session = _CaptureSession(
            req_id=req_id,
            doc_id=doc_id,
            url=url,
            script=script,
            target_path=Path(target_path),
            progress_cb=progress_cb,
            profile_storage_path=profile_path,
        )
        with self._lock:
            self._sessions[req_id] = session

        self._startRequested.emit(req_id)

        try:
            while not session.done_event.wait(timeout=0.1):
                if abort_cb():
                    self._cancelRequested.emit(req_id)
                    session.done_event.wait(timeout=5.0)
                    raise DownloadAborted("Screenshot capture canceled.")
        finally:
            with self._lock:
                self._sessions.pop(req_id, None)

        if session.error is not None:
            raise session.error
        return session.result_bytes

    def shutdown(self) -> None:
        """Cancel any active capture sessions during app exit."""
        with self._lock:
            ids = list(self._sessions.keys())
        for req_id in ids:
            self._cancelRequested.emit(req_id)

    def _get_session(self, req_id: str) -> _CaptureSession | None:
        with self._lock:
            return self._sessions.get(req_id)

    @Slot(str)
    def _on_start(self, req_id: str) -> None:
        session = self._get_session(req_id)
        if session is None or session.finished:
            return
        try:
            session.temp_dir = Path(tempfile.mkdtemp(prefix="rqrive-gdocs-"))
            timeout_timer = QTimer(self)
            timeout_timer.setSingleShot(True)
            timeout_timer.timeout.connect(
                lambda sid=req_id: self._finish_session(
                    sid, error=RuntimeError("Timed out waiting for Google Doc capture.")
                )
            )
            timeout_timer.start(_CAPTURE_TIMEOUT_MS)
            session.timeout_timer = timeout_timer

            self._start_capture_window(session)
        except Exception as exc:  # noqa: BLE001
            self._finish_session(req_id, error=exc)

    def _start_capture_window(self, session: _CaptureSession) -> None:
        req_id = session.req_id
        engine = QQmlEngine(self)
        component = QQmlComponent(engine)
        qml_source = _build_capture_window_qml(session.profile_storage_path)
        component.setData(qml_source.encode("utf-8"), QUrl("file:///gdocs_capture.qml"))
        if component.isError():
            errors = "; ".join(err.toString() for err in component.errors())
            raise RuntimeError(f"Could not create capture WebEngine window: {errors}")
        window = component.create()
        if window is None:
            errors = "; ".join(err.toString() for err in component.errors())
            raise RuntimeError(
                f"Could not instantiate capture WebEngine window (status={component.status()}): {errors}"
            )

        session.qml_engine = engine
        session.qml_component = component
        session.window = window

        window.setProperty("downloadDir", str(session.temp_dir))
        window.setProperty("title", f"RQrive Google Docs Capture ({session.doc_id})")

        window.userClosed.connect(
            lambda sid=req_id: self._finish_session(
                sid, error=DownloadAborted("Capture window closed by user.")
            )
        )
        window.pageLoaded.connect(lambda ok, sid=req_id: self._on_load_finished(sid, bool(ok)))
        window.consoleLogged.connect(
            lambda level, msg, sid=req_id: self._on_console_message(
                sid, _console_level_to_int(level), str(msg)
            )
        )
        window.jsCheckResult.connect(
            lambda found, sid=req_id: self._on_container_result(sid, bool(found))
        )

        def on_dl_started(filename: str, sid=req_id) -> None:
            cur = self._get_session(sid)
            if cur is None or cur.finished or cur.temp_dir is None:
                return
            cur.downloads_active += 1
            cur.downloaded_files.append(cur.temp_dir / str(filename))

        def on_dl_finished(sid=req_id) -> None:
            cur = self._get_session(sid)
            if cur is None or cur.finished:
                return
            cur.downloads_active = max(0, cur.downloads_active - 1)
            self._maybe_finalize(sid)

        window.downloadStarted.connect(on_dl_started)
        window.downloadFinished.connect(on_dl_finished)

        if session.profile_storage_path:
            log.info(
                "Starting minimized QtWebEngine capture for %s using web profile %s",
                session.doc_id,
                session.profile_storage_path,
            )
        else:
            log.info(
                "Starting minimized QtWebEngine capture for %s (off-the-record; no web session)",
                session.doc_id,
            )
        source_match = re.search(r"window\.__RQRIVE_SOURCE_QUALITY\s*=\s*(\d+)", session.script)
        source_quality = int(source_match.group(1)) if source_match else 100
        # QtWebEngine accepts zoom factors only from 0.25 through 5.0.
        # Values above 500% are rejected, so keep the native browser zoom at
        # its maximum and let the stitch canvas provide the extra output scale.
        zoom_factor = min(5.0, max(20, min(200, source_quality)) / 20.0)
        QMetaObject.invokeMethod(
            window,
            "loadUrl",
            Q_ARG("QVariant", session.url),
            Q_ARG("QVariant", zoom_factor),
        )

    @Slot(str)
    def _on_cancel(self, req_id: str) -> None:
        self._finish_session(req_id, error=DownloadAborted("Screenshot capture canceled."))

    def _on_load_finished(self, req_id: str, ok: bool) -> None:
        session = self._get_session(req_id)
        if session is None or session.finished or session.script_started:
            return
        if not ok:
            self._finish_session(
                req_id,
                error=RuntimeError("Could not load the Google Doc preview page."),
            )
            return
        poll_timer = QTimer(self)
        poll_timer.setInterval(_WAIT_FOR_CONTAINER_INTERVAL_MS)
        poll_timer.timeout.connect(lambda sid=req_id: self._check_container(sid))
        session.poll_timer = poll_timer
        poll_timer.start()
        self._check_container(req_id)

    def _check_container(self, req_id: str) -> None:
        session = self._get_session(req_id)
        if session is None or session.finished or session.script_started or session.window is None:
            return
        QMetaObject.invokeMethod(
            session.window, "checkContainer", Q_ARG("QVariant", _CONTAINER_CHECK_JS)
        )

    def _on_container_result(self, req_id: str, found: bool) -> None:
        cur = self._get_session(req_id)
        if cur is None or cur.finished or cur.script_started or cur.window is None:
            return
        if found:
            if cur.poll_timer is not None:
                cur.poll_timer.stop()
            cur.script_started = True
            log.info("Injecting scrollgdoc.js for %s", cur.doc_id)
            QMetaObject.invokeMethod(cur.window, "runScript", Q_ARG("QVariant", cur.script))
            return
        cur.container_wait_ms += _WAIT_FOR_CONTAINER_INTERVAL_MS
        if cur.container_wait_ms >= _MAX_CONTAINER_WAIT_MS:
            self._finish_session(
                req_id,
                error=RuntimeError(
                    "Google Docs preview did not finish rendering (scroll container not found)."
                ),
            )

    def _on_console_message(self, req_id: str, level: int, message: str) -> None:
        session = self._get_session(req_id)
        if session is None or session.finished:
            return
        if message.startswith("RQRIVE_PAGES_DEBUG:"):
            log.info("[gdocs-pages:%s] %s", session.doc_id, message)
            return
        progress = parse_capture_progress(message)
        if progress is not None:
            done, total = progress
            session.pages_done = done
            session.pages_total = total
            if done > 0:
                session.expected_downloads += 1
            if session.progress_cb is not None:
                try:
                    session.progress_cb(done, total)
                except Exception:  # pragma: no cover - defensive
                    log.exception("Progress callback raised during gdocs capture")
        if message.strip() == "RQRIVE_TOTAL_PAGES:0":
            self._finish_session(
                req_id,
                error=RuntimeError(
                    "Google Docs returned 0 pages. You may not have permission to view this "
                    "document. Add a Web login for this account in Accounts and try again."
                ),
            )
            return
        if message.strip() == "Export complete!":
            session.script_finished = True
            self._maybe_finalize(req_id)
        elif level >= 2 and "Google Docs scroll container not found" in message:
            self._finish_session(
                req_id,
                error=RuntimeError("Google Docs scroll container not found."),
            )

    def _maybe_finalize(self, req_id: str, *, force: bool = False) -> None:
        session = self._get_session(req_id)
        if session is None or session.finished:
            return
        if not session.script_finished or session.downloads_active > 0:
            return
        if not force and len(session.downloaded_files) < session.expected_downloads:
            # Chromium may emit "Export complete!" before IPC delivers the
            # last link.click()'s downloadRequested signal. Wait briefly so
            # the final page is never dropped.
            if session.finalize_timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(lambda sid=req_id: self._maybe_finalize(sid, force=True))
                timer.start(2_000)
                session.finalize_timer = timer
            return
        if session.finalize_timer is not None:
            session.finalize_timer.stop()
            session.finalize_timer.deleteLater()
            session.finalize_timer = None
        try:
            dpi = 150
            for line in session.script.splitlines()[:5]:
                if line.startswith("window.__RQRIVE_SOURCE_QUALITY"):
                    raw = line.split("=", 1)[1].strip().rstrip(";")
                    source_quality = max(20, min(200, int(raw)))
                    dpi = round(150 * source_quality / 100)
                    break
            existing = [path for path in session.downloaded_files if path.exists()]
            size = write_images_to_pdf(existing, session.target_path, dpi=dpi)
            self._finish_session(req_id, result_bytes=size)
        except Exception as exc:  # noqa: BLE001
            self._finish_session(req_id, error=exc)

    def _finish_session(
        self,
        req_id: str,
        *,
        result_bytes: int = 0,
        error: BaseException | None = None,
    ) -> None:
        session = self._get_session(req_id)
        if session is None or session.finished:
            return
        session.finished = True
        session.result_bytes = result_bytes
        session.error = error

        if session.poll_timer is not None:
            session.poll_timer.stop()
            session.poll_timer.deleteLater()
            session.poll_timer = None
        if session.timeout_timer is not None:
            session.timeout_timer.stop()
            session.timeout_timer.deleteLater()
            session.timeout_timer = None
        if session.finalize_timer is not None:
            session.finalize_timer.stop()
            session.finalize_timer.deleteLater()
            session.finalize_timer = None
        if session.window is not None:
            try:
                session.window.setProperty("shuttingDown", True)
                session.window.close()
                session.window.deleteLater()
            except Exception:
                pass
            session.window = None
        if session.qml_component is not None:
            try:
                session.qml_component.deleteLater()
            except Exception:
                pass
            session.qml_component = None
        if session.qml_engine is not None:
            try:
                session.qml_engine.deleteLater()
            except Exception:
                pass
            session.qml_engine = None
        if session.temp_dir is not None:
            shutil.rmtree(session.temp_dir, ignore_errors=True)
            session.temp_dir = None

        session.done_event.set()
