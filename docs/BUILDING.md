# Building Windows executables

Two recipes are provided:

| Tool | Script | Output options |
| --- | --- | --- |
| PyInstaller 6.17+ | `packaging/build_pyinstaller.ps1` | Standalone `dist\RQrive.exe` (default); `-OneDir` -> `dist\RQrive\RQrive.exe`; add `-Zip` for `dist\RQrive-0.2.0-windows-x64.zip` |
| Nuitka 2.8+ | `packaging/build_nuitka.ps1` | Standalone folder under `dist-nuitka\` (default); add `-Zip` for `dist-nuitka\RQrive-0.2.0-windows-x64.zip`; `-OneFile` -> single exe |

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
Install build dependencies in the same Python environment as PySide6:

```powershell
uv pip install -e ".[dev]"    # includes pyside6, pyinstaller, nuitka, gpsoauth, ...
```

## PyInstaller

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
  `packaging/rqrive.ico` if you add one (optional; the app falls back to
  `app.svg` at runtime for the window icon).

```powershell
.\packaging\build_pyinstaller.ps1 -OneDir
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

- Window icon at runtime: `src/RQrive/ui/qml/assets/icons/app.svg`.
- Optional executable icon: place `packaging/rqrive.ico`. The PyInstaller spec
  and Nuitka script automatically pick it up when present.
- PyInstaller version info: `packaging/version_info.txt` (update versions there
  and in `pyproject.toml` / `src/RQrive/__init__.py` together).
