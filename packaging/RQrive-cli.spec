# -*- mode: python ; coding: utf-8 -*-
"""Console-only PyInstaller spec; no QML or Qt GUI modules are collected."""

import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"
gpsoauth_datas, gpsoauth_binaries, gpsoauth_hidden = collect_all("gpsoauth")
a = Analysis(
    [str(ROOT / "packaging" / "cli_entrypoint.py")],
    pathex=[str(SRC)],
    binaries=gpsoauth_binaries,
    datas=gpsoauth_datas,
    hiddenimports=list(gpsoauth_hidden) + collect_submodules("keyring.backends"),
    excludes=["PySide6", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe_kwargs = dict(name="RQrive-cli", console=True, debug=False, strip=False, upx=False,
                  disable_windowed_traceback=False)
if sys.platform == "win32":
    icon_path = ROOT / "packaging" / "rqrive.ico"
    if icon_path.exists():
        exe_kwargs["icon"] = str(icon_path)
    version_path = ROOT / "packaging" / "version_info.txt"
    if version_path.exists():
        exe_kwargs["version"] = str(version_path)

if os.environ.get("RQRIVE_ONEDIR") == "1":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **exe_kwargs)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="RQrive-cli")
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **exe_kwargs)
