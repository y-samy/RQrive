# Packaging

See [../docs/BUILDING.md](../docs/BUILDING.md) for full PyInstaller and Nuitka
instructions, Linux container builds, QtWebEngine/QML bundling pitfalls, and
troubleshooting.

Users who do not need a standalone executable can run the CLI directly from
Git with `uvx --from "git+https://github.com/y-samy/RQrive" rqrive-cli` or
install it with `pip install "rqrive @ git+https://github.com/y-samy/RQrive"`.

Quick reference:

```powershell
# PyInstaller: portable folder by default, with optional zip; use -OneFile for a single exe
.\packaging\build_pyinstaller.ps1 -Zip
.\packaging\build_pyinstaller.ps1 -OneFile
# CLI-only console executable (GUI/QML excluded)
.\packaging\build_pyinstaller.ps1 -CliOnly
# CLI-only portable folder packaged as a zip
.\packaging\build_pyinstaller.ps1 -CliOnly -Zip
# CLI-only build with its own Qt-free dependency environment (recommended)
.\packaging\build_cli.ps1 -Zip

# Nuitka: portable standalone folder (+ optional zip) or single exe
.\packaging\build_nuitka.ps1 -Zip
.\packaging\build_nuitka.ps1 -OneFile
.\packaging\build_nuitka.ps1 -CliOnly -Zip
.\packaging\build_cli.ps1 -Backend Nuitka -Zip
```

Files:

- `build_windows.ps1` - builds portable ZIP and one-file formats with both PyInstaller and Nuitka, plus CLI builds and the per-user MSI. Use `-Format all|pyinstaller|msi|nuitka|cli|pyinstaller-cli|nuitka-cli` to run selected stages and continue after a failure. Release assets go to the root of `dist/`; build intermediates stay under `dist/.build/`.

- `RQrive.spec` - PyInstaller recipe (QML/themes data, hidden imports, version resource).
- `RQrive-cli.spec` - console-only PyInstaller recipe without PySide6/QML.
- `entrypoint.py` - shared frozen entry point that keeps package context.
- `cli_entrypoint.py` - frozen console entry point for the CLI-only build.
- `version_info.txt` - Windows version resource for PyInstaller.
- `build_pyinstaller.ps1` - PyInstaller build script.
- `build_msi.ps1` - builds the per-user WiX MSI from the PyInstaller payload and copies the versioned `.msi` to `dist/`.
- `build_cli.ps1` - prepares `.venv-cli` from CLI runtime and packaging extras, then builds without Qt.
- `build_nuitka.ps1` - Nuitka build script.
- `build_linux.sh` and `linux/` - Docker/Podman Linux x86_64 AppImage, PyInstaller, and Nuitka builders; release executables and archives go to the root of `dist/` and intermediates to `dist/.build/`.
- `rqrive.ico` - Windows executable icon generated from the app SVG.
- `generate_ico.py` - renders the app SVG into the multi-resolution Windows ICO.
