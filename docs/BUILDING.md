# Building executables

## Windows builds

Two recipes are provided:

| Tool | Script | Output options |
| --- | --- | --- |
| PyInstaller 6.17+ | `packaging/build_pyinstaller.ps1` | Standalone folder under `dist\.build\pyinstaller\dist\` (default); `-Zip` adds `dist\RQrive-<version>-windows-x64-portable.zip`; `-OneFile` builds `dist\RQrive-<version>-onefile.exe` |
| Nuitka 2.8+ | `packaging/build_nuitka.ps1` | Standalone folder under `dist\.build\nuitka\` (default); add `-Zip` for `dist\RQrive-<version>-windows-x64-portable.zip`; `-OneFile` -> `dist\RQrive-<version>-onefile.exe` |
| CLI-only | `packaging/build_cli.ps1` | Prepares `.venv-cli` without PySide6 and builds `RQrive-cli` with PyInstaller (default) or Nuitka; release assets use the same versioned names with the `RQrive-cli` prefix |

Use `packaging/build_windows.ps1` to build the full Windows release set. With no
arguments it uses Nuitka (the default) to build the GUI standalone ZIP, the
per-user MSI, and the CLI standalone ZIP. Use `-Builder pyinstaller` to switch
builders, or `-Builder both` to build both Nuitka and PyInstaller variants. When
both builders are selected, artifact names include `-nuitka` or `-pyinstaller`;
when only one builder is selected, that marker is omitted. Use `-SkipInstaller`
to omit the MSI. Release assets are written directly to the root of `dist/`;
build intermediates stay under `dist/.build/`.

Use `-Format` to run only selected stages, for example to continue after a
failure without repeating completed stages:

```powershell
.\packaging\build_windows.ps1                         # GUI standalone + MSI + CLI standalone
.\packaging\build_windows.ps1 -Builder pyinstaller    # PyInstaller variants with unmarked names
.\packaging\build_windows.ps1 -Builder both           # Both builders with marked names
.\packaging\build_windows.ps1 -Format cli             # Selected builder's CLI standalone
.\packaging\build_windows.ps1 -Format msi,cli         # MSI plus CLI standalone
.\packaging\build_windows.ps1 -Format gui             # Selected builder's GUI standalone
```

`-Format` accepts `all`, `gui`, `msi`, and `cli`. The default is `all`. Stages
run in monolithic order (`gui`, `msi`, `cli`), and `msi` reuses the selected
builder's existing standalone payload when present. Legacy `-Format` values
`nuitka`, `pyinstaller`, `nuitka-cli`, and `pyinstaller-cli` select the
corresponding builder and stage when `-Builder` is not given.

Both distribution options are also recorded under `[tool.rqrive.packaging]` in
`pyproject.toml`:

- **Standalone exe (one-file)**: best when you want a single `RQrive.exe` file to
  copy around without a companion folder.
- **Portable folder / zip (one-dir / standalone)**: recommended for QtWebEngine
  because startup is faster and antivirus false positives are rarer. Pass `-Zip`
  to either build script to generate a clean, ready-to-share `.zip` archive of
  the output folder.

Both scripts run from the repository root, default to
`.venv\Scripts\python.exe` if present, and can take `-Python <path>`.
For the full desktop app and GUI packaging tools, install the desktop and
packaging extras:

```powershell
uv sync --group desktop --group dev --extra packaging
```

### Windows system prerequisites

- **MSI installer:** install the .NET SDK so `dotnet build` can restore the
  WiX Toolset SDK from NuGet and build `packaging/windows-installer/RQrive.wixproj`.
  The project pins WiX SDK 5.0.2. WiX is only needed on the build machine; the
  resulting installer is per-user and installs under the user's LocalAppData
  Programs directory. WiX and the .NET SDK are build-time dependencies only;
  NuGet restores WiX SDK through `dotnet build`. Install the .NET 8 SDK using winget:
  `winget install --id Microsoft.DotNet.SDK.8 --exact`. The WiX SDK restores
  from NuGet during `dotnet build`; installing the separate WiX CLI with winget
  does not install the .NET SDK required by this project.
  `packaging/build_msi.ps1 -NoBuild` packages an existing standalone payload.
  It uses the Nuitka payload at `dist/.build/nuitka/entrypoint.dist` by default
  and the PyInstaller payload at `dist/.build/pyinstaller/dist/RQrive` with
  `-Backend PyInstaller`. Without `-NoBuild`, it builds the selected backend's
  standalone payload first. The named MSI is copied to the root of `dist/`;
  when both builders are selected by the monolith, the filename includes
  `-nuitka` or `-pyinstaller`.
- **Nuitka compiler:** Nuitka needs a C compiler. On Windows, use Visual Studio
  Build Tools with the **Desktop development with C++** workload and build from
  an x64 Native Tools command prompt to use MSVC. Alternatively, Nuitka can
  download and use MinGW-w64 through the script's
  `--assume-yes-for-downloads` option; MSVC is not mandatory in that mode.
- **PyInstaller:** no C compiler is required for the normal frozen build.

## Linux x86_64 builds

Linux builds run inside an Ubuntu 22.04 container and target glibc 2.35 or
newer. This stays compatible with the current PySide6 6.12 wheels, which need
glibc 2.34+, while avoiding the x86-64-v2 CPU baseline of the AlmaLinux 9
manylinux 2.34 image. The container build supports Docker or Podman and writes
artifacts to `dist/` as the invoking user. CLI artifacts are included in the
monolithic `all` build. Intermediate files live under `dist/.build/`.

`packaging/build_linux.sh` uses Nuitka by default. The default `all` build
creates, for each selected builder:

- GUI: standalone archive and AppImage
- CLI: standalone archive and onefile executable

```sh
bash packaging/build_linux.sh                         # Nuitka GUI standalone + AppImage and CLI standalone + onefile
bash packaging/build_linux.sh --builder pyinstaller   # Same outputs with PyInstaller
bash packaging/build_linux.sh --builder both          # Both builders with marked names
bash packaging/build_linux.sh --format gui            # GUI standalone + AppImage only
bash packaging/build_linux.sh --format appimage       # Same as --format gui
bash packaging/build_linux.sh --format cli            # CLI standalone + onefile only
bash packaging/build_linux.sh --nuitka-mode onefile   # Nuitka GUI onefile instead of standalone + AppImage
```

When only one builder is selected, artifact names omit the builder marker. With
`--builder both`, names include `-nuitka` or `-pyinstaller`, for example
`RQrive-<version>-linux-x86_64-nuitka-standalone.tar.gz`,
`RQrive-<version>-linux-x86_64-nuitka.AppImage`, and
`RQrive-cli-<version>-linux-x86_64-nuitka-onefile`. Single-builder names are
`RQrive-<version>-linux-x86_64-standalone.tar.gz` for Nuitka (PyInstaller uses
`-portable.tar.gz`), `RQrive-<version>-linux-x86_64.AppImage`,
`RQrive-cli-<version>-linux-x86_64-standalone.tar.gz` for Nuitka (PyInstaller
uses `-portable.tar.gz`), and
`RQrive-cli-<version>-linux-x86_64-onefile`. Legacy `--format nuitka` and
`--format pyinstaller` select that builder and the GUI format when `--builder`
is not given.

The AppImage wraps the selected builder's GUI standalone output. The PyInstaller
bundle includes Qt's XCB and Wayland platform plugins, so Qt can use native
Wayland or X11/XWayland in the same artifact. The Nuitka binary still uses the
host glibc dynamically and is not statically linked. AppImage also relies on
the target system's glibc and graphics-driver interfaces. Test the output on
the oldest intended glibc target and on both Wayland and X11 sessions before
publishing it.

The CLI is the base install and does not require PySide6, PyInstaller, or
Nuitka. For users who only need the command, `uvx --from
"git+https://github.com/y-samy/RQrive" rqrive-cli` runs it directly from a Git
URL, and `pip install "rqrive @ git+https://github.com/y-samy/RQrive"` installs
the `rqrive-cli` entry point without a standalone build. Add `[desktop]` to
the pip requirement for the GUI extra. The dedicated CLI packaging script
prepares `.venv-cli` with CLI runtime and only the selected packager
(`pyinstaller-build` or `nuitka-build`) for standalone executables:

```powershell
.\packaging\build_cli.ps1
.\packaging\build_cli.ps1 -Zip
.\packaging\build_cli.ps1 -Backend Nuitka -Zip
.\packaging\build_cli.ps1 -Backend PyInstaller -OneFile
```

`.venv-cli` is ignored by Git. `-NoSync` uses an already prepared environment,
or pass a different interpreter with `-Python`.

## PyInstaller

The GUI-free CLI uses `packaging/RQrive-cli.spec`; it excludes PySide6 and QML.
The dedicated `build_cli.ps1` environment installs the CLI runtime and
packaging tools only.

`packaging/RQrive.spec`:

- Starts from `packaging/entrypoint.py` (running `src/RQrive/__main__.py`
  directly loses package context for relative imports).
- Adds RQrive data files to `RQrive/ui/qml` and `RQrive/ui/themes` inside the
  bundle so `AppPaths.package_dir()` finds them in frozen mode.
- Collects `gpsoauth` via `collect_all` and `hurry.filesize` submodules.
- Declares hidden imports for the Qt modules imported lazily or referenced from
  QML: `QtQml`, `QtQuick`, `QtQuickControls2`, `QtQuickDialogs2`,
  `QtQuickEffects`, `QtSvg`, `QtWebChannel`, `QtWebEngineCore`,
  `QtWebEngineQuick`.
- Relies on PyInstaller's built-in `hook-PySide6.QtQml` / `QtQuick` /
  `QtWebEngineCore` / `QtWebEngineQuick` hooks, which collect QML modules, Qt
  plugins, `QtWebEngineProcess.exe`, `qtwebengine_resources*.pak`, `icudtl.dat`,
  locales, and Qt translations.
- Sets the Windows version resource from `packaging/version_info.txt` and uses
  the multi-size `packaging/rqrive.ico` generated from the app's source SVG.

```powershell
.\packaging\build_pyinstaller.ps1 -Zip
```

### PyInstaller + QtWebEngine pitfalls

1. **Don't exclude QtWebEngineCore helpers.** If you trim the bundle, keep
   `QtWebEngineProcess.exe`, `qtwebengine_resources.pak`,
   `qtwebengine_resources_100p.pak`, `qtwebengine_resources_200p.pak`,
   `icudtl.dat`, `qtwebengine_locales\`, and the `platforms\` / `imageformats\` /
   `tls\` Qt plugin folders. Missing them causes a blank WebEngine view or the
   process silently exiting during sign-in. The PyInstaller PySide6 hook copies
   these automatically; do not exclude `PySide6.QtPrintSupport` (added by the
   WebEngine hook) or `PySide6.QtWebChannel`.
2. **One-file vs one-dir.** One-file bundles unpack `QtWebEngineProcess.exe` and
   Qt resources into a temp directory on every launch, making startup noticeably
   slower and increasing antivirus false positives. Prefer `-OneDir` for
   distribution; `RQRIVE_ONEDIR=1` is set by the script.
3. **Keep PySide6 and PyInstaller in sync.** Rebuild with `--clean` after
   upgrading PySide6. Mismatched hooks/plugins can omit QML module imports
   (`QtQuick.Dialogs`, `QtQuick.Controls`, `QtQuick.Effects`) or WebEngine
   resources.
4. **Don't use UPX.** UPX-compressed Qt DLLs/plugins often fail to load or
   trigger false positives; the spec sets `upx=False`.
5. **QML files are data, not Python modules.** If you add new top-level QML
   directories, add them to `datas` in `packaging/RQrive.spec`; otherwise
   `Main.qml` loads but nested views fail with "Type ... unavailable".
6. **Runtime resource resolution.** `AppPaths.package_dir()` checks
   `sys._MEIPASS/RQrive` (one-file / onedir extraction root) and the executable
   directory. Data must preserve the `RQrive/ui/...` relative layout.
7. **`QtWebEngineQuick.initialize()` must run before `QGuiApplication` exists.**
   This is already done at the top of `RQrive.app.main`; keep frozen entry
   points calling `RQrive.app.main` rather than importing QtWebEngine early.

## Nuitka

`packaging/build_nuitka.ps1` runs Nuitka in standalone mode by default:

```powershell
.\packaging\build_nuitka.ps1
.\packaging\build_nuitka.ps1 -OneFile
```

Key flags:

- `--enable-plugins=pyside6` - collects PySide6 libraries, Qt plugins, QML
  modules, and QtWebEngine support files. Nuitka's PySide6 plugin detects the
  `QtWebEngine` / `QtWebEngineCore` imports and deploys `QtWebEngineProcess.exe`,
  `qtwebengine_resources*.pak`, `icudtl.dat`, `qtwebengine_locales\`, and sets
  the runtime environment variables (`QTWEBENGINEPROCESS_PATH`,
  `QTWEBENGINE_RESOURCES_PATH`, `QTWEBENGINE_LOCALES_PATH`) for the frozen app.
- `--include-package=RQrive` - compiles all Python modules in the package,
  including lazily imported controllers/views glue and theme/auth modules.
- `--include-data-dir=src\RQrive\ui=RQrive\ui` - copies QML, SVG icons, and
  theme JSON to `<dist>\RQrive\ui`, which `AppPaths.package_dir()` finds next to
  `RQrive.exe`.
- `--windows-console-mode=disable` - GUI subsystem (no console window);
  use `--windows-console-mode=attach` or `force` while debugging startup
  failures to see tracebacks.
- `--file-version`, `--product-version`, `--company-name`, `--product-name`,
  and optional `--windows-icon-from-ico` fill the Windows executable resources.
- `--onefile-tempdir-spec={CACHE_DIR}\RQrive\{VERSION}` keeps one-file
  extractions in a reusable cache instead of a fresh temp dir per run. The
  default standalone build is faster to start and easier to debug.

### Nuitka prerequisites and pitfalls

- A C compiler is required. Install Visual Studio Build Tools (MSVC, "Desktop
  development with C++") and run from an x64 Native Tools prompt, or let
  Nuitka download MinGW-w64 by keeping `--assume-yes-for-downloads`.
- Compilation takes several minutes and produces a large folder because Qt6
  WebEngine is heavy.
- If the built app shows a blank sign-in page or cannot start the WebEngine
  helper, verify `QtWebEngineProcess.exe`, `resources\`, `qtwebengine_locales\`
  and `translations\qtwebengine_locales` are present under the dist folder and
  that `RQrive\ui\qml\Main.qml` is next to the exe.
- If you change QML without changing Python, rebuild the data copy (run the
  script again) - QML is bundled as data files, not compiled into the binary.
- For one-file mode, antivirus scanners may inspect the self-extracting archive;
  code-signing the executable is recommended for distribution.

## Icons and version resources

- Source icon for the app and executable: `src/RQrive/ui/qml/assets/icons/app.svg`.
- Regenerate the multi-resolution Windows icon with
  `uv run --group desktop python packaging/generate_ico.py`. The PyInstaller
  spec and Nuitka script use `packaging/rqrive.ico`.
- Update the version everywhere at once with `packaging/set_version.py`:
  ```sh
  uv run python packaging/set_version.py 1.2.3
  uv run python packaging/set_version.py 1.2.3 --dry-run
  ```
  It updates `pyproject.toml`, `src/RQrive/__init__.py`,
  `packaging/version_info.txt` (both numeric tuples and string fields),
  `packaging/windows-installer/RQrive.wixproj`,
  `packaging/flatpak/io.github.y_samy.RQrive.metainfo.xml`, and the bundle
  examples in `packaging/flatpak/README.md`.
