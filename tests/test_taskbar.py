from __future__ import annotations

import io
import sys

import pytest

from RQrive.taskbar import (
    CompositeTaskbarBackend,
    TaskbarController,
    TaskbarState,
    TaskbarStatus,
    TerminalTaskbarBackend,
    clamp_progress,
    osc_sequence_for_state,
    resolve_cli_state,
    resolve_gui_state,
)
from RQrive.taskbar.linux import (
    LinuxUnityBackend,
    launcher_uri,
    normalize_desktop_id,
    resolve_desktop_id,
    unity_properties_for_state,
)
from RQrive.taskbar.windows import (
    TBPF_ERROR,
    TBPF_INDETERMINATE,
    TBPF_NOPROGRESS,
    TBPF_NORMAL,
    TBPF_PAUSED,
    badge_text,
    progress_request_for_state,
)


def _job(
    status: str,
    *,
    progress: float = 0.0,
    total_bytes: int = 0,
    downloaded_bytes: int = 0,
) -> dict:
    return {
        "status": status,
        "progress": progress,
        "totalBytes": total_bytes,
        "downloadedBytes": downloaded_bytes,
    }


def test_clamp_progress_rejects_unknown_and_clamps():
    assert clamp_progress(0.5) == 0.5
    assert clamp_progress(2) == 1.0
    assert clamp_progress(-0.1) == 0.0
    assert clamp_progress(-1) == 0.0
    assert clamp_progress(float("nan")) is None
    assert clamp_progress("bad") is None


def test_gui_state_aggregates_active_download_progress_by_bytes():
    state = resolve_gui_state(
        [
            _job("downloading", progress=0.5, total_bytes=100, downloaded_bytes=50),
            _job("downloading", progress=0.25, total_bytes=300, downloaded_bytes=75),
        ]
    )
    assert state.status == TaskbarStatus.NORMAL
    assert state.progress == pytest.approx(0.3125)
    assert state.alert is False


def test_gui_state_indeterminate_when_active_progress_is_unknown():
    state = resolve_gui_state([_job("downloading", progress=-1.0)])
    assert state.status == TaskbarStatus.INDETERMINATE
    assert state.progress is None


def test_gui_state_priority_loading_then_downloading_then_paused_then_error():
    loading = resolve_gui_state(
        [
            _job("paused", progress=0.4),
            _job("downloading", progress=0.6),
            _job("resolving", progress=-1.0),
        ],
        failed_since_viewed=True,
    )
    assert loading.status == TaskbarStatus.INDETERMINATE
    assert loading.alert is False

    downloading = resolve_gui_state(
        [_job("downloading", progress=0.5), _job("paused", progress=0.4)],
        failed_since_viewed=True,
    )
    assert downloading.status == TaskbarStatus.NORMAL
    assert downloading.progress == pytest.approx(0.5)
    assert downloading.alert is False

    paused = resolve_gui_state(
        [_job("paused", progress=0.4), _job("failed", progress=1.0)],
        failed_since_viewed=True,
    )
    assert paused.status == TaskbarStatus.PAUSED
    assert paused.progress == pytest.approx(0.4)
    assert paused.alert is False

    error = resolve_gui_state(
        [_job("failed", progress=1.0)], failed_since_viewed=True
    )
    assert error.status == TaskbarStatus.ERROR
    assert error.alert is True

    idle = resolve_gui_state([_job("failed", progress=1.0)])
    assert idle.status == TaskbarStatus.IDLE
    assert idle.alert is False


def test_gui_state_queued_counts_as_intermediate_loading():
    state = resolve_gui_state([_job("queued", progress=-1.0)])
    assert state.status == TaskbarStatus.INDETERMINATE


def test_gui_state_badge_counts_successful_downloads():
    state = resolve_gui_state(
        [
            _job("completed", progress=1.0),
            _job("completed", progress=1.0),
            _job("failed", progress=1.0),
            _job("canceled", progress=1.0),
        ]
    )
    assert state.count == 2
    assert state.count_visible is True

    empty = resolve_gui_state([_job("failed", progress=1.0)])
    assert empty.count == 0
    assert empty.count_visible is False

    override = resolve_gui_state([], completed_count=7)
    assert override.count == 7
    assert override.count_visible is True


def test_cli_state_maps_download_statuses():
    assert resolve_cli_state(None).status == TaskbarStatus.IDLE
    assert resolve_cli_state(_job("queued", progress=-1.0)).status == (
        TaskbarStatus.INDETERMINATE
    )
    resolved = resolve_cli_state(_job("resolving", progress=-1.0))
    assert resolved.status == TaskbarStatus.INDETERMINATE
    active = resolve_cli_state(_job("downloading", progress=0.25))
    assert active.status == TaskbarStatus.NORMAL
    assert active.progress == pytest.approx(0.25)
    unknown = resolve_cli_state(_job("downloading", progress=-1.0))
    assert unknown.status == TaskbarStatus.INDETERMINATE
    paused = resolve_cli_state(_job("paused", progress=0.5))
    assert paused.status == TaskbarStatus.PAUSED
    failed = resolve_cli_state(_job("failed", progress=1.0))
    assert failed.status == TaskbarStatus.ERROR
    assert failed.alert is True
    assert resolve_cli_state(_job("completed", progress=1.0)).status == (
        TaskbarStatus.IDLE
    )


def test_terminal_backend_emits_osc_progress_and_attention():
    stream = io.StringIO()
    backend = TerminalTaskbarBackend(stream=stream, is_tty=True)

    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.5))
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.503))
    backend.apply(TaskbarState(TaskbarStatus.INDETERMINATE))
    backend.apply(TaskbarState(TaskbarStatus.PAUSED, 0.25))
    backend.apply(TaskbarState(TaskbarStatus.ERROR))
    backend.request_attention()
    backend.close()
    backend.close()

    assert stream.getvalue() == (
        "\x1b]9;4;1;50\x07"
        "\x1b]9;4;3\x07"
        "\x1b]9;4;4;25\x07"
        "\x1b]9;4;2;100\x07"
        "\x07"
        "\x1b]9;4;0\x07"
    )


def test_terminal_backend_is_silent_when_not_a_tty():
    stream = io.StringIO()
    backend = TerminalTaskbarBackend(stream=stream, is_tty=False)
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.5))
    backend.request_attention()
    backend.close()
    assert stream.getvalue() == ""


def test_osc_sequence_for_idle_clears_progress():
    assert osc_sequence_for_state(TaskbarState()) == "\x1b]9;4;0\x07"


def test_taskbar_controller_deduplicates_and_survives_backend_errors():
    calls = []

    class Backend:
        def apply(self, state):
            calls.append(("apply", state))

        def request_attention(self):
            calls.append(("attention",))

        def close(self):
            calls.append(("close",))

    controller = TaskbarController(Backend())
    state = TaskbarState(TaskbarStatus.NORMAL, 0.5, 1, True)
    controller.apply(state)
    controller.apply(state)
    controller.apply(TaskbarState(TaskbarStatus.NORMAL, 0.75, 1, True))
    controller.request_attention()
    controller.refresh()
    controller.close()
    controller.apply(TaskbarState())
    controller.request_attention()

    assert [call[0] for call in calls] == [
        "apply",
        "apply",
        "attention",
        "apply",
        "close",
    ]

    class BrokenBackend:
        def apply(self, state):
            raise RuntimeError("boom")

        def request_attention(self):
            raise RuntimeError("boom")

        def close(self):
            raise RuntimeError("boom")

    broken = TaskbarController(BrokenBackend())
    broken.apply(state)
    broken.request_attention()
    broken.close()


def test_composite_taskbar_backend_fans_out_to_children():
    calls = []

    class Child:
        def __init__(self, name):
            self.name = name

        def apply(self, state):
            calls.append((self.name, "apply", state.status))

        def request_attention(self):
            calls.append((self.name, "attention"))

        def close(self):
            calls.append((self.name, "close"))

    composite = CompositeTaskbarBackend([Child("a"), Child("b")])
    state = TaskbarState(TaskbarStatus.NORMAL, 0.5)
    composite.apply(state)
    composite.request_attention()
    composite.close()
    assert calls == [
        ("a", "apply", TaskbarStatus.NORMAL),
        ("b", "apply", TaskbarStatus.NORMAL),
        ("a", "attention"),
        ("b", "attention"),
        ("a", "close"),
        ("b", "close"),
    ]


def test_linux_unity_properties_cover_progress_badge_and_urgency():
    normal = unity_properties_for_state(
        TaskbarState(TaskbarStatus.NORMAL, 0.5, 3, True, False)
    )
    assert normal == {
        "progress": 0.5,
        "progress-visible": True,
        "count": 3,
        "count-visible": True,
        "urgent": False,
    }

    indeterminate = unity_properties_for_state(
        TaskbarState(TaskbarStatus.INDETERMINATE),
        indeterminate_progress=0.4,
    )
    assert indeterminate["progress"] == 0.4
    assert indeterminate["progress-visible"] is True

    error = unity_properties_for_state(
        TaskbarState(TaskbarStatus.ERROR, count=0, alert=True)
    )
    assert error["progress-visible"] is False
    assert error["urgent"] is True
    assert error["count-visible"] is False

    paused = unity_properties_for_state(TaskbarState(TaskbarStatus.PAUSED, 0.25))
    assert paused["progress"] == 0.25
    assert paused["progress-visible"] is True


def test_linux_backend_emits_updates_and_clears_on_close():
    emitted = []
    backend = LinuxUnityBackend(
        "io.github.example.RQrive",
        emitter=lambda uri, props: emitted.append((uri, dict(props))),
        animate=False,
    )
    assert backend.uri == "application://io.github.example.RQrive.desktop"
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.5, 2, True))
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.5, 2, True))
    backend.request_attention()
    assert emitted[-1][1]["urgent"] is True
    backend.close()

    assert len(emitted) == 3
    assert emitted[0][0] == "application://io.github.example.RQrive.desktop"
    assert emitted[1][1]["urgent"] is True
    assert emitted[1][1]["progress"] == 0.5
    assert emitted[2][1]["progress-visible"] is False
    assert emitted[2][1]["urgent"] is False
    assert emitted[2][1]["count-visible"] is False


def test_linux_backend_attention_before_update_sends_full_properties():
    emitted = []
    backend = LinuxUnityBackend(
        "rqrive",
        emitter=lambda uri, props: emitted.append((uri, dict(props))),
        animate=False,
    )
    backend.request_attention()
    assert len(emitted) == 1
    assert emitted[0][1] == {
        "progress": 0.0,
        "progress-visible": False,
        "count": 0,
        "count-visible": False,
        "urgent": True,
    }
    backend.close()
    assert emitted[-1][1]["urgent"] is False


def test_linux_backend_quantizes_progress_updates_to_percent():
    emitted = []
    backend = LinuxUnityBackend(
        "rqrive",
        emitter=lambda uri, props: emitted.append((uri, dict(props))),
        animate=False,
    )
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.501))
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.504))
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.506))
    assert len(emitted) == 2
    assert emitted[0][1]["progress"] == 0.5
    assert emitted[1][1]["progress"] == 0.51
    backend.close()


def test_linux_desktop_id_prefers_flatpak_and_appends_extension(monkeypatch):
    monkeypatch.setenv("FLATPAK_ID", "io.github.example.RQrive")
    assert resolve_desktop_id() == "io.github.example.RQrive.desktop"
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    assert normalize_desktop_id("rqrive.desktop") == "rqrive.desktop"
    assert launcher_uri("rqrive").endswith("rqrive.desktop")


def test_windows_progress_flag_mapping():
    assert progress_request_for_state(TaskbarState()) == (TBPF_NOPROGRESS, None, None)
    assert progress_request_for_state(
        TaskbarState(TaskbarStatus.NORMAL, 0.25)
    ) == (TBPF_NORMAL, 2500, 10000)
    assert progress_request_for_state(
        TaskbarState(TaskbarStatus.NORMAL, None)
    ) == (TBPF_INDETERMINATE, None, None)
    assert progress_request_for_state(
        TaskbarState(TaskbarStatus.INDETERMINATE)
    ) == (TBPF_INDETERMINATE, None, None)
    assert progress_request_for_state(
        TaskbarState(TaskbarStatus.PAUSED, 0.5)
    ) == (TBPF_PAUSED, 5000, 10000)
    assert progress_request_for_state(TaskbarState(TaskbarStatus.ERROR)) == (
        TBPF_ERROR,
        10000,
        10000,
    )


def test_windows_badge_text_caps_display_at_99_plus():
    assert badge_text(0) == "0"
    assert badge_text(1) == "1"
    assert badge_text(99) == "99"
    assert badge_text(100) == "99+"
    assert badge_text(1234) == "99+"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows taskbar backend")
def test_windows_gui_backend_manages_progress_overlay_and_cleanup(monkeypatch):
    from RQrive.taskbar import windows

    calls = []
    destroyed = []

    class FakeTaskbar:
        def set_progress_state(self, hwnd, flags):
            calls.append(("state", hwnd, flags))
            return 0

        def set_progress_value(self, hwnd, completed, total):
            calls.append(("value", hwnd, completed, total))
            return 0

        def set_overlay_icon(self, hwnd, hicon, description):
            calls.append(("overlay", hwnd, hicon, description))
            return 0

        def release(self):
            calls.append(("release",))

    monkeypatch.setattr(windows, "_destroy_icon", destroyed.append)
    backend = windows.WindowsGuiTaskbarBackend(
        window_provider=lambda: 1234,
        hicon_factory=lambda count: 500 + count,
    )
    backend._taskbar = FakeTaskbar()

    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.5, 2, True))
    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.5, 2, True))
    assert calls == [
        ("value", 1234, 5000, 10000),
        ("state", 1234, TBPF_NORMAL),
        ("overlay", 1234, 502, "2 successful downloads"),
        ("value", 1234, 5000, 10000),
        ("state", 1234, TBPF_NORMAL),
    ]
    assert destroyed == []

    backend.apply(TaskbarState(TaskbarStatus.PAUSED, 0.5, 2, True))
    assert calls[-2:] == [
        ("value", 1234, 5000, 10000),
        ("state", 1234, TBPF_PAUSED),
    ]

    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.75, 0, False))
    assert destroyed == [502]
    assert ("overlay", 1234, None, None) in calls
    assert calls[-3:] == [
        ("value", 1234, 7500, 10000),
        ("state", 1234, TBPF_NORMAL),
        ("overlay", 1234, None, None),
    ]

    backend.close()
    assert ("state", 1234, TBPF_NOPROGRESS) in calls
    assert ("release",) in calls


@pytest.mark.skipif(sys.platform != "win32", reason="Windows console backend")
def test_windows_console_backend_sets_progress_and_flashes(monkeypatch):
    from RQrive.taskbar import windows

    calls = []

    class FakeTaskbar:
        def set_progress_state(self, hwnd, flags):
            calls.append(("state", hwnd, flags))
            return 0

        def set_progress_value(self, hwnd, completed, total):
            calls.append(("value", hwnd, completed, total))
            return 0

        def release(self):
            calls.append(("release",))

    monkeypatch.setattr(windows, "_flash_window", lambda hwnd: calls.append(("flash", hwnd)))
    backend = windows.WindowsConsoleTaskbarBackend(hwnd=4321)
    backend._taskbar = FakeTaskbar()

    backend.apply(TaskbarState(TaskbarStatus.NORMAL, 0.25))
    backend.request_attention()
    backend.close()

    assert calls == [
        ("value", 4321, 2500, 10000),
        ("state", 4321, TBPF_NORMAL),
        ("flash", 4321),
        ("state", 4321, TBPF_NOPROGRESS),
        ("release",),
    ]


def test_app_controller_updates_gui_taskbar_priority_and_attention():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QObject, Signal

    from RQrive.ui.app_controller import AppController

    class StubDownloads(QObject):
        jobsChanged = Signal()
        statsChanged = Signal()
        jobCompleted = Signal(str, str)
        jobFailed = Signal(str, str, str)

        def __init__(self):
            super().__init__()
            self.jobs = []
            self.model = type("Model", (), {"snapshots": lambda _self: list(self.jobs)})()

        def sync_concurrency_from_settings(self, value):
            pass

        def shutdown(self):
            pass

    class StubAccounts(QObject):
        authRequired = Signal()
        loginSucceeded = Signal(str, str, bool)
        loginFailed = Signal(str)
        reauthMismatch = Signal(str, str)
        refreshFinished = Signal(str, bool, str)

        def submitLoginToken(self, token):
            pass

        def shutdown(self):
            pass

    class StubLogin(QObject):
        tokenCaptured = Signal(str)

        def open(self):
            pass

        def login_succeeded(self):
            pass

        def login_failed(self, message):
            pass

    class StubSettings(QObject):
        concurrencyChanged = Signal(int)

        def sync_concurrency_from_settings(self, value):
            pass

    class FakeBackend:
        def __init__(self):
            self.states = []
            self.attention = 0
            self.closed = False

        def apply(self, state):
            self.states.append(state)

        def request_attention(self):
            self.attention += 1

        def close(self):
            self.closed = True

    downloads = StubDownloads()
    backend = FakeBackend()
    controller = AppController(
        paths=None,
        accounts=StubAccounts(),
        downloads=downloads,
        login=StubLogin(),
        settings=StubSettings(),
        theme=None,
        taskbar_backend=backend,
    )

    assert backend.states[-1].status == TaskbarStatus.IDLE

    downloads.jobs = [
        _job("downloading", progress=0.5, total_bytes=100, downloaded_bytes=50),
        _job("completed", progress=1.0),
    ]
    downloads.jobsChanged.emit()
    last = backend.states[-1]
    assert last.status == TaskbarStatus.NORMAL
    assert last.progress == pytest.approx(0.5)
    assert last.count == 1
    assert last.count_visible is True

    downloads.jobs = [_job("failed", progress=1.0)]
    downloads.jobFailed.emit("job-1", "title", "error")
    last = backend.states[-1]
    assert last.status == TaskbarStatus.ERROR
    assert last.alert is True
    assert backend.attention == 1

    controller.setWindowActive(True)
    last = backend.states[-1]
    assert last.status == TaskbarStatus.IDLE
    assert last.alert is False

    # A failure while the window is active does not create an unseen alert.
    attention_before = backend.attention
    downloads.jobFailed.emit("job-2", "title", "error")
    assert backend.attention == attention_before
    assert backend.states[-1].alert is False

    # A failure during active work stays unseen but yields to progress until
    # no downloads are running, then becomes the red/alert state once.
    controller.setWindowActive(False)
    downloads.jobs = [
        _job("downloading", progress=0.25, total_bytes=100, downloaded_bytes=25),
        _job("failed", progress=1.0),
    ]
    downloads.jobsChanged.emit()
    assert backend.states[-1].status == TaskbarStatus.NORMAL
    assert backend.states[-1].alert is False
    attention_before = backend.attention
    downloads.jobFailed.emit("job-3", "title", "error")
    assert backend.attention == attention_before
    assert backend.states[-1].status == TaskbarStatus.NORMAL

    downloads.jobs = [_job("failed", progress=1.0)]
    downloads.jobsChanged.emit()
    assert backend.states[-1].status == TaskbarStatus.ERROR
    assert backend.states[-1].alert is True
    assert backend.attention == attention_before + 1

    controller.setWindowActive(True)
    assert backend.states[-1].status == TaskbarStatus.IDLE
    assert backend.states[-1].alert is False

    controller.shutdown()
    assert backend.closed is True
