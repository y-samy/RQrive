"""Application bootstrap for the PySide6/QML RQrive desktop app.

``QtWebEngineQuick.initialize()`` must run *before* the ``QGuiApplication`` is
created.  Importing this module therefore does not touch QtWebEngine; the
import and initialization happen inside :func:`main`.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .auth.controller import AccountsController
from .auth.credentials import create_default_vault
from .auth.gpsoauth_client import GpsoauthClient
from .auth.service import AuthService
from .downloads.manager import DownloadManager, ManagerOptions
from .drive.client import DriveClient
from .logging_setup import configure_logging, install_qt_message_filter
from .paths import APP_ID, APP_NAME, AppPaths
from .storage.metadata import MetadataStore
from .storage.settings import SettingsStore
from .ui.app_controller import AppController
from .ui.controllers import (
    DownloadsController,
    LoginController,
    SettingsController,
)
from .ui.theme import ThemeManager

log = logging.getLogger(__name__)


@dataclass
class Runtime:
    paths: AppPaths
    settings: SettingsStore
    theme: ThemeManager
    auth_service: AuthService
    manager: DownloadManager
    accounts: AccountsController
    downloads: DownloadsController
    login: LoginController
    settings_controller: SettingsController
    app: AppController


def build_runtime(
    paths: AppPaths,
    *,
    oauth_client: Any | None = None,
    vault: Any | None = None,
    drive_factory: Any | None = None,
    manager_options: ManagerOptions | None = None,
    screenshot_fallback: Any | None = None,
    parent: Any | None = None,
    taskbar: Any | None = None,
) -> Runtime:
    """Create the service graph.  Every external dependency is injectable for tests."""
    paths.ensure()
    settings = SettingsStore(paths.settings_file)
    theme = ThemeManager(settings, paths.themes_dir(), parent=parent)

    if vault is None:
        vault = create_default_vault(paths.dpapi_fallback_file)
    if oauth_client is None:
        oauth_client = GpsoauthClient()
    metadata = MetadataStore(paths.accounts_file)
    auth_service = AuthService(
        metadata,
        vault,
        oauth_client,
        web_profiles_dir=paths.web_profiles_dir,
    )

    if drive_factory is None:

        def drive_factory(account_id: str) -> DriveClient:  # type: ignore[misc]
            return DriveClient(auth_service, account_id)

    if manager_options is None:
        manager_options = ManagerOptions(
            gdocs_export_format=str(settings.get("gdocs_export_format", "pdf")),
            gsheets_export_format=str(settings.get("gsheets_export_format", "xlsx")),
            gslides_export_format=str(settings.get("gslides_export_format", "pptx")),
            gdocs_screenshot_fallback=bool(
                settings.get("gdocs_screenshot_fallback", False)
            ),
            gdocs_screenshot_dpi=int(settings.get("gdocs_screenshot_dpi", 100)),
            gdocs_screenshot_compression_quality=int(
                settings.get("gdocs_screenshot_compression_quality", 85)
            ),
        )

    manager = DownloadManager(
        drive_factory,
        concurrency=int(settings.get("concurrency", 3)),
        options=manager_options,
        screenshot_fallback=screenshot_fallback,
    )

    accounts = AccountsController(auth_service, parent=parent)
    downloads = DownloadsController(manager, settings, auth_service, parent=parent)
    login = LoginController(parent=parent)
    settings_controller = SettingsController(settings, paths, parent=parent)
    app_controller = AppController(
        paths,
        accounts,
        downloads,
        login,
        settings_controller,
        theme,
        parent=parent,
        taskbar=taskbar,
    )
    return Runtime(
        paths=paths,
        settings=settings,
        theme=theme,
        auth_service=auth_service,
        manager=manager,
        accounts=accounts,
        downloads=downloads,
        login=login,
        settings_controller=settings_controller,
        app=app_controller,
    )


def _merge_chromium_flags(raw: str, *, disable_gpu: bool = False) -> str:
    """Merge WebGPU (and optional GPU) suppression into Chromium flags safely."""
    tokens = raw.split()

    def merge_flag(name: str, required: tuple[str, ...]) -> list[str]:
        prefix = f"--{name}="
        values: list[str] = []
        kept: list[str] = []
        for token in tokens:
            if token.startswith(prefix):
                values.extend(part for part in token[len(prefix) :].split(",") if part)
            else:
                kept.append(token)
        for item in required:
            if item not in values:
                values.append(item)
        if values:
            kept.append(prefix + ",".join(dict.fromkeys(values)))
        return kept

    tokens = merge_flag("disable-blink-features", ("WebGPU",))
    tokens = merge_flag("disable-features", ("WebGPU",))
    if disable_gpu:
        for flag in ("--disable-gpu", "--disable-gpu-compositing"):
            if flag not in tokens:
                tokens.append(flag)
    return " ".join(tokens)


def _has_accessible_gpu_device() -> bool:
    """Return True if a usable DRI render node is present on Linux."""
    if not sys.platform.startswith("linux"):
        return True
    dri_dir = Path("/dev/dri")
    if not dri_dir.is_dir():
        return False
    try:
        return any(
            entry.name.startswith("renderD") and os.access(entry, os.R_OK | os.W_OK)
            for entry in dri_dir.iterdir()
        )
    except OSError:
        return False


def _should_disable_gpu(settings: SettingsStore, paths: AppPaths) -> tuple[bool, str, Path]:
    """Decide whether to disable GPU acceleration before QtWebEngine initializes."""
    sentinel = paths.home / ".gpu_startup_pending"
    env_disable = os.environ.get("RQRIVE_DISABLE_GPU", "").strip().lower()
    if env_disable in ("1", "true", "yes", "on"):
        return True, "RQRIVE_DISABLE_GPU is set", sentinel
    if not bool(settings.get("hardware_acceleration", True)):
        return True, "disabled in settings", sentinel
    if not _has_accessible_gpu_device():
        return True, "no accessible /dev/dri/renderD* device", sentinel
    if sentinel.exists():
        return True, "previous launch did not finish startup with GPU enabled", sentinel
    return False, "", sentinel


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    paths = AppPaths.resolve().ensure()
    configure_logging(paths.log_file)
    log.info("Starting %s %s (home=%s)", APP_NAME, __version__, paths.home)

    pre_settings = SettingsStore(paths.settings_file)
    disable_gpu, disable_reason, gpu_sentinel = _should_disable_gpu(pre_settings, paths)
    if disable_gpu:
        log.info("Using CPU/software rendering (%s)", disable_reason)
        if sys.platform.startswith("linux"):
            os.environ.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
        try:
            gpu_sentinel.unlink(missing_ok=True)
        except OSError:
            pass
    else:
        try:
            gpu_sentinel.write_text("pending\n", encoding="utf-8")
        except OSError:
            pass

    # Disable WebGPU in embedded Chromium to avoid noisy context provider
    # failures on systems without a compatible WebGPU backend, and filter
    # known harmless Chromium/Google-page console noise.
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = _merge_chromium_flags(
        os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""),
        disable_gpu=disable_gpu,
    )
    if sys.platform.startswith("linux") and not os.environ.get("QTWEBENGINEPROCESS_PATH"):
        for candidate in (
            "/app/lib/libexec/QtWebEngineProcess",
            "/app/libexec/QtWebEngineProcess",
        ):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                os.environ["QTWEBENGINEPROCESS_PATH"] = candidate
                break
    install_qt_message_filter()

    # QtWebEngineQuick.initialize() MUST be called before QGuiApplication.
    from PySide6.QtWebEngineQuick import QtWebEngineQuick

    QtWebEngineQuick.initialize()

    # Keep Qt's package directory in the Windows DLL search set while QML
    # loads style plugins from nested qml/ directories. Those plugins depend
    # on Qt DLLs beside the PySide6 package, one directory above the plugin.
    qt_dll_directory = None
    if sys.platform == "win32":
        import PySide6

        qt_dll_directory = os.add_dll_directory(
            str(Path(PySide6.__file__).resolve().parent)
        )

    from PySide6.QtCore import QCoreApplication, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from .ui.mime_icon_provider import MimeIconLookup, MimeIconProvider

    QCoreApplication.setOrganizationName(APP_NAME)
    QCoreApplication.setApplicationName(APP_NAME)
    QCoreApplication.setApplicationVersion(__version__)
    QQuickStyle.setStyle("Basic")

    app = QGuiApplication(args)
    app.setApplicationDisplayName(APP_NAME)
    desktop_id = os.environ.get("FLATPAK_ID", "").strip() or APP_ID
    app.setDesktopFileName(desktop_id)

    icon_path = paths.qml_dir() / "assets" / "icons" / "app.svg"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    from .downloads.qt_gdocs_capture import QtGDocsCaptureRunner

    capture_runner = QtGDocsCaptureRunner(parent=app)
    app.aboutToQuit.connect(capture_runner.shutdown)
    runtime = build_runtime(
        paths,
        screenshot_fallback=capture_runner.capture,
        parent=app,
    )

    def _resolve_web_profile(account_id: str) -> str:
        record = runtime.auth_service.get_account(account_id)
        if record is None or not record.web_session_enabled:
            return ""
        profile_path = runtime.auth_service.web_profile_path(account_id)
        return str(profile_path) if profile_path is not None else ""

    capture_runner._profile_path_resolver = _resolve_web_profile

    from PySide6.QtGui import QFont

    try:
        font = QFont(runtime.theme.fontFamily)
        font.setPointSize(10)
        app.setFont(font)
    except Exception:
        pass

    engine = QQmlApplicationEngine()
    engine.addImageProvider("mime-icons", MimeIconProvider())
    context = engine.rootContext()
    context.setContextProperty("MimeIcons", MimeIconLookup(engine))
    context.setContextProperty("App", runtime.app)
    context.setContextProperty("Theme", runtime.theme)
    context.setContextProperty("Accounts", runtime.accounts)
    context.setContextProperty("AccountsModel", runtime.accounts.model)
    context.setContextProperty("Downloads", runtime.downloads)
    context.setContextProperty("DownloadsModel", runtime.downloads.model)
    context.setContextProperty("Settings", runtime.settings_controller)
    context.setContextProperty("Login", runtime.login)

    qml_file = paths.qml_dir() / "Main.qml"
    if not qml_file.exists():
        log.error("Main QML file not found at %s", qml_file)
        return 2

    engine.load(QUrl.fromLocalFile(str(qml_file)))
    if not engine.rootObjects():
        log.error("QML engine failed to load %s", qml_file)
        return 3

    runtime.app.start()

    def _clear_gpu_sentinel() -> None:
        try:
            gpu_sentinel.unlink(missing_ok=True)
        except OSError:
            pass

    if not disable_gpu:
        QTimer.singleShot(2500, _clear_gpu_sentinel)
    app.aboutToQuit.connect(_clear_gpu_sentinel)
    app.aboutToQuit.connect(runtime.app.shutdown)
    # Keep Python references alive for the lifetime of the event loop.
    app._rqrive_runtime = runtime  # type: ignore[attr-defined]
    app._rqrive_engine = engine  # type: ignore[attr-defined]
    app._rqrive_qt_dll_directory = qt_dll_directory  # type: ignore[attr-defined]
    return int(app.exec())


__all__ = ["Runtime", "build_runtime", "main"]
