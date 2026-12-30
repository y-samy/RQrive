# Packaging

See [../docs/BUILDING.md](../docs/BUILDING.md) for full PyInstaller and Nuitka
instructions, QtWebEngine/QML bundling pitfalls, and troubleshooting.

Quick reference:

```powershell
# PyInstaller: portable folder by default, with optional zip; use -OneFile for a single exe
.\packaging\build_pyinstaller.ps1 -Zip
.\packaging\build_pyinstaller.ps1 -OneFile

# Nuitka: portable standalone folder (+ optional zip) or single exe
.\packaging\build_nuitka.ps1 -Zip
.\packaging\build_nuitka.ps1 -OneFile
```

Files:

- `RQrive.spec` - PyInstaller recipe (QML/themes data, hidden imports, version resource).
- `entrypoint.py` - shared frozen entry point that keeps package context.
- `version_info.txt` - Windows version resource for PyInstaller.
- `build_pyinstaller.ps1` - PyInstaller build script.
- `build_nuitka.ps1` - Nuitka build script.
- `rqrive.ico` - optional executable icon (auto-detected when present).
