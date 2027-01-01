# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for RQrive (Windows).

Build from the repository root:

    python -m PyInstaller --noconfirm --clean packaging/RQrive.spec

Set ``RQRIVE_ONEDIR=1`` to produce a ``RQrive/RQrive.exe`` folder instead of a
single-file executable.  One-dir starts faster and is the more robust choice
for QtWebEngine on locked-down machines.

Qt resources are collected by PyInstaller's own PySide6 hooks:

* ``hook-PySide6.QtQml`` / ``QtQuick`` collect the QML runtime and QML modules
  (``QtQuick``, ``QtQuick.Controls``, ``QtQuick.Dialogs``, ``QtQuick.Layouts``,
  ``QtQuick.Effects`` ...).
* ``hook-PySide6.QtWebEngineCore`` collects ``QtWebEngineProcess.exe``,
  ``qtwebengine_resources*.pak``, ``icudtl.dat``, locales and translations.

This spec only adds RQrive's own QML, SVG icons and theme packs plus the
Python packages that are imported lazily or loaded from data.
"""

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"
UI_DIR = SRC / "RQrive" / "ui"

# ---------------------------------------------------------------------------
# Data files: QML views/components, SVG icons and JSON theme packs.
# They are placed under RQrive/ui inside the bundle so AppPaths.package_dir()
# finds them next to the frozen package.
# ---------------------------------------------------------------------------
datas = [
    (str(UI_DIR / "qml"), "RQrive/ui/qml"),
    (str(UI_DIR / "themes"), "RQrive/ui/themes"),
    (str(SRC / "RQrive" / "downloads" / "assets"), "RQrive/downloads/assets"),
]

# ---------------------------------------------------------------------------
# Third-party hookups.
# gpsoauth uses optional/transitive imports that static analysis can miss.
# ---------------------------------------------------------------------------
gpsoauth_datas, gpsoauth_binaries, gpsoauth_hidden = collect_all("gpsoauth")
datas += gpsoauth_datas
binaries = gpsoauth_binaries
hiddenimports = list(gpsoauth_hidden)
hiddenimports += collect_submodules("hurry.filesize")
hiddenimports += collect_submodules("keyring.backends")

# Qt modules that are imported inside functions or only referenced from QML.
hiddenimports += [
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickControls2",
    "PySide6.QtSvg",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
]

# PyInstaller's Qt hook follows the build host's platform plugin. A headless
# Linux container may only discover the XCB plugin, so explicitly collect the
# Qt Wayland plugins as well when they are provided by the PySide wheel.
if sys.platform == "linux":
    hiddenimports.append("PySide6.QtDBus")
    from PySide6.QtCore import QLibraryInfo

    qt_plugin_dir = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    qt_platform_dir = qt_plugin_dir / "platforms"
    wayland_plugin_count = 0
    for plugin_name in ("libqwayland.so", "libqwayland-egl.so", "libqwayland-generic.so"):
        plugin_path = qt_platform_dir / plugin_name
        if plugin_path.is_file():
            binaries.append((str(plugin_path), "PySide6/Qt/plugins/platforms"))
            wayland_plugin_count += 1
    if wayland_plugin_count == 0:
        raise RuntimeError(f"PySide6 Wayland platform plugins were not found under {qt_platform_dir}")
    for plugin_path in qt_plugin_dir.glob("wayland-*/*.so"):
        binaries.append((str(plugin_path), f"PySide6/Qt/plugins/{plugin_path.parent.name}"))

# Legacy Qt Widgets front-end modules are gone; exclude Widgets-only paths we
# never load (QtPrintSupport is pulled by QtWebEngineCore's hook and is fine).
excludes = [
    "tkinter",
    "PySide6.QtWebEngineWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtCharts",
    "PySide6.QtMultimedia",
    "PySide6.QtQmlModels",
]

a = Analysis(
    [str(ROOT / "packaging" / "entrypoint.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe_kwargs = dict(
    name="RQrive",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

if sys.platform == "win32":
    icon_path = ROOT / "packaging" / "rqrive.ico"
    if icon_path.exists():
        exe_kwargs["icon"] = str(icon_path)
    exe_kwargs["version"] = str(ROOT / "packaging" / "version_info.txt")

onedir = os.environ.get("RQRIVE_ONEDIR") == "1"

if onedir:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        **exe_kwargs,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="RQrive",
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        **exe_kwargs,
    )
