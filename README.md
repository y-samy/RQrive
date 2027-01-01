# RQrive

**RQrive** is a cross-platform desktop download manager for Google Drive files,
rewritten as a **Python 3.14+ / PySide6 QML** application. Windows has packaged
PyInstaller and Nuitka builds; Linux and macOS use the Python/Qt runtime. It
supports multiple Google accounts, OS-backed credential storage, recursive
folder downloads, Google Workspace exports, a resumable queue, file inspection,
and a swappable theme layer.

This project is neither affiliated with nor endorsed by Google or Google Drive.

RQrive also installs an argument-driven `rqrive-cli` command. The regular
`rqrive` command opens the GUI without arguments and runs the CLI when arguments
are supplied. See [docs/CLI.md](docs/CLI.md) for authentication, download,
credential backend, and deduplication options.

> **Legacy notice:** the old Qt Widgets front end (`MainWindow.py`,
> `FileDownloader.py`, `Webview.py`, `api.py`) has been removed and its
> plaintext `config.json` (which could contain a master token) is **not read,
> migrated, or logged** by the new app. Delete that file manually if you still
> have one, after migrating your accounts through the new sign-in screen.

## Features

- **Embedded Google sign-in** - QtWebEngine opens Google's embedded sign-in
  page inside an isolated, off-the-record browser profile; the one-time
  `oauth_token` cookie is captured and exchanged with `gpsoauth` in a worker
  thread. Tokens are minted and refreshed in the background, never blocking the
  UI.
- **Multi-account manager** - add, switch default, re-authenticate, refresh,
  and remove accounts. Each account shows display name, e-mail, generated
  initials/avatar colour, Android device ID, token status, and a *Default*
  badge. Accounts needing re-authentication are flagged with a sidebar badge,
  an account-manager warning, and one-click re-auth/remove actions; an in-app
  **Revoke access / Device activity** link opens
  `https://myaccount.google.com/device-activity`. Account identity uses the
  durable Google `permissionId` (fetched dynamically on every sign-in/refresh),
  so a re-login with a changed e-mail still matches the same account, while
  signing into a different Google account during re-auth keeps them separate and
  reports the mismatch.
- **Secure credential storage** - Python `keyring` first (Windows Credential
  Manager, macOS Keychain, or Linux SecretService/KWallet provider), then a
  Windows DPAPI-encrypted file fallback (`credentials.dpapi`), and an in-memory
  session fallback. `accounts.json` stores **only non-secret metadata**;
  tokens never appear in JSON files or logs. See
  [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) for backend details.
- **Download queue** - files and recursive folders (preserving directory
  structure, including empty folders), per-job account and destination, and
  collision policies (`rename`, `overwrite`, `skip`). Queue states:
  `Queued`, `Resolving`, `Downloading`, `Paused`, `Completed`, `Failed`,
  `Canceled`. Each row shows progress, speed, ETA, human-readable sizes via
  `hurry-filesize`, and an account badge.
- **Inspect and folder selection** - inspect file metadata and Drive
  permissions using the Drive API, or inspect a folder tree before downloading.
  Both pre-download and in-queue trees support regex search, visible-item
  selection, and MIME-specific icons. Non-selected files stay in the queue as
  canceled items, ready to be re-included from the in-queue inspector.
- **Google Workspace export** - Google Docs, Sheets, and Slides use the Drive
  API export endpoint with independently configured output formats. A bundled
  QtWebEngine screenshot-to-PDF fallback is available for read-only Google Docs
  when the API export is blocked; it renders document canvases at browser zoom
  and applies a separate image compression setting.
- **Shortcuts and deduplication** - Google Drive Shortcuts are handled
  separately for folders and files: *Follow* (traverse folder targets or
  download file targets; recursive shortcut loops are detected and stopped),
  *As URL* (write Drive URL shortcut files containing the absolute Drive URL),
  or *Ignore*. URL shortcut formats are chosen with checkboxes (`Windows
  (.url)`, `Linux (.desktop)`, `macOS (.webloc)`); the current platform is
  preselected and at least one format stays checked. File deduplication is
  always active and supports *Copy* (default), *As Shortcut*, and *Hardlink*;
  hardlink failures log a note and fall back to a normal copy download. When
  Drive Folder Shortcuts are followed, Folder Deduplication is shown with *File
  Deduplication + No Recursion* (default) or *As Shortcut*. Local shortcuts use
  relative targets so the download tree can be moved; across different Windows
  drives they fall back to an absolute target path. On non-Windows local
  shortcuts are symlinks; on Windows choose *Symlink with .lnk fallback* or
  *.lnk (Windows-only)*, and the symlink choice is grayed out when
  Administrator rights or Developer Mode are unavailable. Drive URL shortcuts
  always contain absolute Drive URLs.
- **Non-traditional Google files** - Google Docs/Sheets/Slides/Forms/Drawings/
  Colab notebooks etc. are detected, shown grayed out, and skipped in folders
  instead of failing the job (a directly requested native file reports a clear
  error).
- **Controls** - add/start/pause/resume/cancel/retry/open folder/clear
  finished, plus selectable queue rows with batch pause, cancel, and clear-done
  actions; configurable concurrency (1-8), Drive Folder and Drive File Shortcut
  modes, URL shortcut formats, File and Folder Deduplication modes with local
  shortcut kind, and combined vs. split Add Download/Downloads pages, all
  persisted across runs.
  The new-download panel sits at the top of the Downloads page with a path bar
  that has built-in up-one-folder and browse icon buttons, and the queue stats
  are shown in one compact widget. Window position and size are restored on
  the next launch.
- **Resumable streaming downloads** - data is written to
  `FILENAME.FILEHASH.part` (hash from Drive MD5 or a deterministic metadata
  digest) and resumed with HTTP `Range` requests. Pause keeps `.part`; cancel
  removes the current `.part` while keeping files already completed in a folder
  job.
- **Swappable design tokens** - every QML view reads semantic tokens from the
  active theme pack (`shadcn`, `nord`, `fluent11`, `libadwaita`, and `breeze` are
  included). Light, dark, and system modes plus comfortable / compact density.
  System mode follows Qt's system color-scheme change signal. Theme colors are
  currently supplied by the selected theme pack; the app does not apply the OS
  accent color.
- **Portable settings** - export and import non-secret settings as JSON. Known
  Windows-only shortcut preferences remain stored in imported settings, while
  the download engine selects a supported local shortcut format for the
  current platform.
- **QML-first UI** - no Qt Widgets on the main screens; Python only provides
  controllers, list models, and persistence.

## Requirements

- Python **3.14+**
- Windows 10/11, Linux, or macOS with a supported Qt 6 installation
- Dependencies: `PySide6 >= 6.9.2` (including QtWebEngine), `gpsoauth`,
  `keyring`, `hurry-filesize >= 0.9`, and `requests`. The CLI installation
  omits PySide6; install the `desktop` extra for the GUI and the `packaging`
  extra for PyInstaller/Nuitka.

## Quick start

```sh
# From the repository root (Windows, Linux, or macOS)
uv sync --group dev
uv run rqrive
```

The project requires Python 3.14 or newer. `uv` creates/selects the environment
and installs the app and development extras.

### Install the Linux Flatpak bundle

First, add the Flathub remote for your user (needed so Flatpak can fetch the
`org.kde.Platform//6.11` runtime if it is not already installed), then install
the downloaded `.flatpak` bundle:

```sh
flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user RQrive-1.2.0-linux-x86_64.flatpak
```

Run it with:

```sh
flatpak run io.github.y_samy.RQrive
```

### Run or install the CLI from Git

The base package installs the CLI without PySide6. You can run `rqrive-cli`
without cloning the repository:

```sh
# Run the CLI once with uvx
uvx --from "git+https://github.com/y-samy/RQrive" rqrive-cli --help

# Or install the rqrive-cli command with pip
pip install "rqrive @ git+https://github.com/y-samy/RQrive"

# Include the desktop GUI dependencies when installing with pip
pip install "rqrive[desktop] @ git+https://github.com/y-samy/RQrive"
```

`pip` needs Python 3.14 or newer already installed. `uvx` can fetch a matching
Python interpreter automatically. Pin a tag or commit with `@v1.2.0` after the
repository URL when you need a reproducible install.

## Usage

1. On first launch the **sign-in gate** opens. Complete Google sign-in in the
   embedded page. RQrive captures `oauth_token`, exchanges it for a master
   token with `gpsoauth`, and stores it securely.
2. In the **New Download** panel at the top of the Downloads page (or on the
   separate **Add Download** page if *Split* is chosen under Settings >
   Downloads page layout), paste a Drive file or folder link (or a bare file
   id), choose the account, destination folder (defaults to
   `%USERPROFILE%\Downloads`, configurable in Settings), collision policy,
   Drive Folder and Drive File Shortcut modes, URL shortcut formats when *As
   URL* is selected, File Deduplication, Folder Deduplication (when Drive Folder
   Shortcuts are followed), and the Windows local shortcut kind. The destination
   path bar includes icon buttons to go up one folder and browse for a folder.
   Use **Inspect** to view file metadata/permissions or preview a folder and
   choose which files to download before starting.
3. Watch the queue: explore resolved contents, pause/resume (resumable), cancel,
   retry failed jobs, open the destination folder, or clear finished jobs. Tick
   queue rows to pause, cancel, or clear done selected entries together.
4. Manage accounts in **Accounts** (re-authenticate, remove, or open Google
   device activity to revoke access) and preferences in **Settings**.

Keyboard shortcuts with the combined layout: `Ctrl+1` Downloads, `Ctrl+2`
Accounts, `Ctrl+3` Settings. With the split layout: `Ctrl+1` Add Download,
`Ctrl+2` Downloads, `Ctrl+3` Accounts, `Ctrl+4` Settings.

### Where data lives

| Location | Contents |
| --- | --- |
| Windows `%APPDATA%\RQrive` / Unix `~/.config/RQrive` | Settings, account metadata, logs, web profiles, and (on Windows only) DPAPI fallback |
| OS keyring | Google master tokens via Windows Credential Manager, macOS Keychain, or Linux SecretService/KWallet when available |
| `settings.json` | Non-secret settings; can be exported/imported from Settings |
| `accounts.json` | Non-secret account metadata only; tokens are excluded |

Set `RQRIVE_HOME` to override the app data folder (useful for tests or portable
setups). The default download folder is `~/Downloads` unless changed in
Settings; each new download can still override it.

## Project layout

```
src/RQrive/
  app.py                # Runtime wiring, QtWebEngine init, QML engine bootstrap
  paths.py              # %APPDATA%\RQrive paths + frozen resource lookup
  logging_setup.py      # File logging (never logs secrets)
  workers.py            # QThreadPool task runner for blocking auth calls
  auth/
    models.py           # AccountRecord + non-secret METADATA_FIELDS whitelist
  credentials.py      # keyring, Windows DPAPI fallback, memory fallback, vault
    gpsoauth_client.py  # gpsoauth exchange/refresh wrapper
    service.py          # AuthService: accounts, token cache, refresh, reauth state
    controller.py       # AccountsController + AccountListModel (QML)
  storage/
    atomic.py           # Atomic JSON writes
    settings.py         # Validated persisted settings
    metadata.py         # accounts.json store (no secrets)
  drive/
    urls.py             # Drive link / id parsing
    client.py           # Drive metadata, folder listing, shortcutDetails, streaming download, retries
    models.py, errors.py # Shortcut/Colab/native detection, content hashes
  downloads/
    manager.py          # ThreadPoolExecutor queue, traversal, resume, collisions, item toggles
    traversal.py        # Folder/shortcut traversal, cycle detection, dedup, preview tree
    models.py, paths.py # Job/item models, status/size formatting, hashed .part files, relative local shortcuts, Drive URL shortcut writers
  ui/
    theme.py            # ThemeManager design-token provider (QML `Theme`)
    controllers.py      # DownloadListModel, DownloadsController, SettingsController, LoginController
    app_controller.py   # AppController: auth gate, settings sync, focus handling
    themes/             # shadcn, nord, fluent11, libadwaita, breeze
    qml/
      Main.qml          # ApplicationWindow: Sidebar + StackLayout + Login overlay
      views/            # DownloadsView, AddDownloadPage, AccountsView,
                        # SettingsView, LoginView, ExplorerDialog
      components/       # AppButton, AppCard, AppComboBox, AddDownloadPanel,
                        # PathBar, StatsPanel, JobRow, Sidebar, ...
      assets/icons/     # Inline-stroke SVG icon set used by AppIcon
packaging/              # PyInstaller spec, Nuitka script, version info, entry point
tests/                  # Pure-Python unit tests + offscreen QML smoke test
docs/                   # Architecture, build, edge cases, dependency decisions
```

## Architecture

- **Pure Python core** (`auth/`, `storage/`, `drive/`, `downloads/`) has no Qt
  dependency and is unit-testable with fakes. `DownloadManager` runs on a
  `ThreadPoolExecutor` and emits immutable snapshot events to a listener.
- **Qt controllers** (`ui/controllers.py`, `auth/controller.py`,
  `ui/app_controller.py`) adapt the core to QML: `QAbstractListModel` for
  accounts/downloads, `QObject` properties/slots for actions, queued signals for
  cross-thread delivery, and `TaskRunner` for blocking OAuth exchange/refresh.
- **Context objects** are registered in `app.py`: `App`, `Theme`, `Accounts`,
  `AccountsModel`, `Downloads`, `DownloadsModel`, `Settings`, `Login`.
- **Authentication flow**: `Accounts.bootstrap()` validates stored credentials
  at startup and emits `authRequired` when an account must be added or
  re-authenticated. The embedded page starts at
  `https://accounts.google.com/EmbeddedSetup`; `LoginView.qml` creates an
  off-the-record profile with `WebEngineProfilePrototype` and attaches it to
  `LoginController`, which watches `cookieAdded`, captures the `oauth_token`
  cookie for Google hosts, and submits it to
  `AuthService.exchange_oauth_token`. The exchange uses `gpsoauth` with a
  per-account 16-hex Android device id; access tokens for Drive are minted with
  `perform_oauth(..., "oauth2:https://www.googleapis.com/auth/drive", app="com.google.android.apps.docs", client_sig=...)`.
- **Drive access** uses the internal v2 endpoints the original app relied on for
  metadata/downloads (with Drive v3 fallback), and Drive v3 for folder listing,
  file inspection, and Workspace exports. 401 responses invalidate and
  force-refresh the access token once; rate limits and transient errors are
  retried with backoff.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for more detail.

## Backends used

| Function | Backend |
| --- | --- |
| Google sign-in and token minting | QtWebEngine embedded sign-in + `gpsoauth` Android OAuth flow |
| Drive metadata, permissions, folder listing, and binary downloads | `requests` against Drive internal v2 and public v3 endpoints |
| Docs/Sheets/Slides file conversion | Drive v3 `files.export`; optional QtWebEngine screenshot-to-PDF fallback for blocked read-only Docs exports |
| Secrets | `keyring` platform provider, Windows DPAPI fallback, then process memory |
| Desktop UI | PySide6 Qt Quick/QML and QtWebEngine |
| Windows executables | PyInstaller or Nuitka |

## Credential storage and security

The credential chain tries the **OS keyring** first (`keyring`, backed by
Windows Credential Manager, macOS Keychain, or a Linux SecretService/KWallet
provider). Windows uses a DPAPI-encrypted file fallback when the keyring cannot
store a secret. Session memory is the final fallback. `accounts.json` is
restricted to whitelisted non-secret metadata; master/access tokens and OAuth
cookies are never stored there or logged. Legacy plaintext `config.json` files
are intentionally ignored. See [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)
for backend and dependency details.

## Theming

`ThemeManager` loads JSON packs from `ui/themes/` and exposes semantic tokens to
QML as `Theme` (`Theme.colors.*`, `Theme.radii.*`, `Theme.space.*`,
`Theme.typography.*`, `Theme.borders.*`, `Theme.metrics.*`, plus `fontFamily`,
`monoFontFamily`, `mode`, `resolvedMode`, `themeId`, `density`, `themes`).
Components in `ui/qml/components/` are the shadcn/ui-style primitives (crisp
borders, subtle elevation, focus rings, high-contrast neutrals). To add a theme
pack, copy `shadcn.json` to a new file, change `id`/`name`/token values, and
restart; it appears automatically in Settings -> Appearance. Light/dark/system
mode and comfortable/compact density can be switched at runtime. System mode
listens for Qt system color-scheme changes. OS accent colors are not currently
applied; the theme pack owns the palette on Windows, Linux, and macOS.

## Testing

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest
```

Coverage includes Drive URL parsing, settings validation/persistence,
metadata no-secret assertions, credential backends (memory, fallback chain,
keyring, DPAPI and Windows Credential Manager with skip guards), `AuthService` flows
with a fake OAuth client (durable Google identity/merge, re-auth same vs.
different account, revocation), `DriveClient` retry/auth handling and shortcut
metadata with a scripted session, traversal/shortcut/cycle/dedup/selection
previews, `DownloadManager` end-to-end with a fake Drive client (recursive
folders, non-traditional files, Drive URL shortcuts in `.url`/`.desktop`/
`.webloc` formats, local symlink/`.lnk`/hardlink deduplication and fallback,
hashed `.part` files, collisions, pause/resume Range, cancel cleanup, retry,
concurrency, rate-limit handling), and an offscreen QML smoke test that loads
`Main.qml`, all pages, the explorer, and the login overlay.

Additional documentation: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/BUILDING.md](docs/BUILDING.md),
[docs/EDGE_CASES.md](docs/EDGE_CASES.md), and
[docs/DEPENDENCIES.md](docs/DEPENDENCIES.md).

## Building packages

Both recipes are under `packaging/`:

```powershell
# Build the full Windows set with Nuitka by default:
# GUI standalone ZIP + MSI + CLI standalone ZIP.
# Release assets go to the root of dist/ and intermediates to dist/.build/
.\packaging\build_windows.ps1

# Select a builder or build both (both adds the builder to artifact names)
.\packaging\build_windows.ps1 -Builder pyinstaller
.\packaging\build_windows.ps1 -Builder both

# Continue only selected stages, e.g. CLI standalone or MSI plus CLI
.\packaging\build_windows.ps1 -Format cli
.\packaging\build_windows.ps1 -Format msi,cli

# PyInstaller - portable folder under dist\.build\ by default (or -OneFile for one exe)
.\packaging\build_pyinstaller.ps1
.\packaging\build_pyinstaller.ps1 -Zip

# Nuitka - compiled standalone under dist\.build\nuitka\ (or -OneFile)
.\packaging\build_nuitka.ps1
.\packaging\build_nuitka.ps1 -Zip
.\packaging\build_nuitka.ps1 -OneFile

# Standalone CLI, installed into a dedicated Qt-free build environment
.\packaging\build_cli.ps1 -Zip
```

Linux x86_64 container builds (Docker or Podman) are documented in
[docs/BUILDING.md](docs/BUILDING.md); run `bash packaging/build_linux.sh` for the
default Nuitka GUI standalone + AppImage and CLI standalone + onefile set. Pass
`--builder nuitka|pyinstaller|both` to choose builders and
`--format all|gui|appimage|cli` to select stages.

See [docs/BUILDING.md](docs/BUILDING.md) for bundling details, QML/QtWebEngine
pitfalls, icon/version resources, and troubleshooting. Edge-case behavior
(token expiry during long folder downloads, rate limits/retries, WebEngine
packaging pitfalls) is documented in [docs/EDGE_CASES.md](docs/EDGE_CASES.md).

## Legal / responsible use

RQrive uses `gpsoauth` for Google account access and Google Drive APIs for
metadata, listing, file transfers, and Workspace exports. Use it only for files
your account is authorized to access and in accordance with applicable law and
Google's terms. RQrive is not affiliated with or endorsed by Google.

## License

RQrive is licensed under the permissive **BSD 3-Clause** license. It is an
OSI-approved open-source license and suits this project's permissive reuse
goals. See [LICENSE](LICENSE). Dependencies retain their own licenses; bundled
Qt distributions must also follow Qt's applicable licensing terms.
