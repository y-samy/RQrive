# Packaging

See [../docs/BUILDING.md](../docs/BUILDING.md) for full PyInstaller and Nuitka
instructions, Linux container builds, QtWebEngine/QML bundling pitfalls, and
troubleshooting.

Users who do not need a standalone executable can run the CLI directly from
Git with `uvx --from "git+https://github.com/y-samy/RQrive" rqrive-cli` or
install it with `pip install "rqrive @ git+https://github.com/y-samy/RQrive"`.

On Linux, install the downloaded GUI Flatpak bundle for your user (add Flathub
first so the `org.kde.Platform//6.11` runtime can be resolved):

```sh
flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user RQrive-1.2.0-linux-x86_64.flatpak
flatpak run io.github.y_samy.RQrive
```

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

- `build_windows.ps1` - monolithic Windows builder defaulting to Nuitka: GUI standalone ZIP + per-user MSI + CLI standalone ZIP. Use `-Builder nuitka|pyinstaller|both` to choose builders; artifact names include the builder only when both are selected. Use `-Format all|gui|msi|cli` to run selected stages and continue after a failure. Release assets go to the root of `dist/`; build intermediates stay under `dist/.build/`.

- `RQrive.spec` - PyInstaller recipe (QML/themes data, hidden imports, version resource).
- `RQrive-cli.spec` - console-only PyInstaller recipe without PySide6/QML.
- `entrypoint.py` - shared frozen entry point that keeps package context.
- `cli_entrypoint.py` - frozen console entry point for the CLI-only build.
- `version_info.txt` - Windows version resource for PyInstaller.
- `build_pyinstaller.ps1` - PyInstaller build script.
- `build_msi.ps1` - builds the per-user WiX MSI from the selected backend payload (default Nuitka; `-Backend PyInstaller` uses PyInstaller) and copies the versioned `.msi` to `dist/`.
- `build_cli.ps1` - prepares `.venv-cli` from CLI runtime and packaging extras, then builds without Qt.
- `build_nuitka.ps1` - Nuitka build script.
- `build_linux.sh` and `linux/` - Docker/Podman Linux x86_64 monolith defaulting to Nuitka: GUI standalone + AppImage and CLI standalone + onefile executable. Use `--builder nuitka|pyinstaller|both` and `--format all|gui|appimage|cli`; release executables and archives go to the root of `dist/` and intermediates to `dist/.build/`.
- `rqrive.ico` - Windows executable icon generated from the app SVG.
- `generate_ico.py` - renders the app SVG into the multi-resolution Windows ICO.
