# RQrive

**RQrive** is a Windows-ready desktop download manager for Google Drive read-only
files, rewritten as a **Python 3.14+ / PySide6 QML** application. It supports
multiple Google accounts, secure OS-backed credential storage, recursive folder
downloads, a resumable download queue, and a swappable shadcn/ui-inspired theme
layer.

This project is neither affiliated with nor endorsed by Google or Google Drive.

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
- **Secure credential storage** - Windows Credential Manager first, a
  DPAPI-encrypted file fallback (`credentials.dpapi`), and an in-memory session
  fallback. `%APPDATA%\RQrive\accounts.json` stores **only non-secret
  metadata**; tokens never appear in JSON files or logs. See
  [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) for why the custom credential
  adapter is kept instead of QtKeychain and library recommendations for other
  areas.
- **Download queue** - files and recursive folders (preserving directory
  structure, including empty folders), per-job account and destination, and
  collision policies (`rename`, `overwrite`, `skip`). Queue states:
  `Queued`, `Resolving`, `Downloading`, `Paused`, `Completed`, `Failed`,
  `Canceled`. Each row shows progress, speed, ETA, human-readable sizes via
  `hurry-filesize`, and an account badge.
- **Folder explorer and selection** - explore a Drive folder (or file) before
  downloading to preview the resolved tree, grayed-out non-traditional Google
  files, shortcut/cycle warnings, and pick which files to fetch. Resolved items
  of an active/finished job can also be explored; pending items can be
  excluded or re-included while downloading.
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
  active theme pack (`shadcn` default, `nord` included; add your own JSON under
  `src/RQrive/ui/themes/`). Light, dark, and system modes plus comfortable /
  compact density.
- **QML-first UI** - no Qt Widgets on the main screens; Python only provides
  controllers, list models, and persistence.

## Requirements

- Python **3.14+**
- Windows 10/11 x64 recommended (the secure credential chain targets Windows;
  the DPAPI/Credential Manager backends gracefully fall back to an in-memory
  session store on other platforms)
- Dependencies: `PySide6 >= 6.9.2`, `gpsoauth`, `hurry-filesize >= 0.9`,
  `requests`, plus `PyInstaller` and `Nuitka` for Windows builds

## Quick start

```powershell
# From the repository root
uv venv --python 3.14
uv pip install -e ".[dev]"
# or with an existing interpreter:
# .\.venv\Scripts\python.exe -m pip install -e ".[dev]"

.\.venv\Scripts\python.exe -m RQrive
# once installed as a package:
rqrive
```

You can also run the original `uv` workflow if you use `uv sync`.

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
   Use **Explore** to preview the folder and select which files to download
   before starting.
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
| `%APPDATA%\RQrive\settings.json` | Non-secret settings (download folder, concurrency, collision policy, Drive Folder/File Shortcut modes, URL shortcut formats, File/Folder Deduplication modes and local shortcut kinds, page layout, theme, density, window geometry) |
| `%APPDATA%\RQrive\accounts.json` | Non-secret account metadata (whitelisted fields only, including durable Google id) |
| `%APPDATA%\RQrive\logs\rqrive.log` | Diagnostic log (no token values) |
| `%APPDATA%\RQrive\credentials.dpapi` | DPAPI-encrypted fallback used only if Credential Manager is unavailable |
| Windows Credential Manager | Google master tokens, target prefix `RQrive:` |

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
    credentials.py      # CredentialBackend, Credential Manager, DPAPI, fallback chain, vault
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
    themes/             # shadcn.json (default), nord.json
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
  metadata/downloads (with Drive v3 fallback), and Drive v3 for folder listing
  with pagination. 401 responses invalidate and force-refresh the access token
  once; rate limits and transient errors are retried with backoff.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for more detail.

## Credential storage and security

The credential chain is tried in order:

1. **Windows Credential Manager** - generic credentials written via
   `advapi32!CredWriteW` / `CredReadW` / `CredDeleteW` under targets prefixed
   `RQrive:`.
2. **DPAPI-encrypted file** - `CryptProtectData` / `CryptUnprotectData` for the
   current Windows user, stored as base64 blobs in `credentials.dpapi`.
3. **Session memory** - non-persistent fallback if neither OS store is usable;
   accounts still need re-authentication next launch.

`CredentialVault` keys secrets as `account:<id>`. `accounts.json` serialization
is restricted to the `METADATA_FIELDS` whitelist (id, durable Google id,
e-mail, display name, avatar URL, Android device id, token status/expiry, last
error, timestamps) - master/access tokens and OAuth cookies are never written
there, and logging never prints them. Legacy `config.json` files are
intentionally ignored.

**Why custom storage instead of QtKeychain?** QtKeychain is a C++ Qt library
without an official PySide6 binding; adopting it would add a compiled Qt ABI
dependency to both packaging recipes and still would not provide the DPAPI file
fallback, session fallback, or test backends. The custom adapter is isolated
behind `CredentialBackend`, so a `keyring`-based backend can be added if
cross-platform keychains are needed. See
[docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) for that decision and for
ready-made library recommendations (tenacity, httpx, platformdirs,
google-api-python-client, pathvalidate, etc.).

## Theming

`ThemeManager` loads JSON packs from `ui/themes/` and exposes semantic tokens to
QML as `Theme` (`Theme.colors.*`, `Theme.radii.*`, `Theme.space.*`,
`Theme.typography.*`, `Theme.borders.*`, `Theme.metrics.*`, plus `fontFamily`,
`monoFontFamily`, `mode`, `resolvedMode`, `themeId`, `density`, `themes`).
Components in `ui/qml/components/` are the shadcn/ui-style primitives (crisp
borders, subtle elevation, focus rings, high-contrast neutrals). To add a theme
pack, copy `shadcn.json` to a new file, change `id`/`name`/token values, and
restart; it appears automatically in Settings -> Appearance. Light/dark/system
mode and comfortable/compact density can be switched at runtime.

## Testing

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest
```

Coverage includes Drive URL parsing, settings validation/persistence,
metadata no-secret assertions, credential backends (memory, fallback chain,
DPAPI and Credential Manager on Windows with skip guards), `AuthService` flows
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

## Building Windows executables

Both recipes are under `packaging/`:

```powershell
# PyInstaller - single-file dist\RQrive.exe (or -OneDir for a folder build)
.\packaging\build_pyinstaller.ps1
.\packaging\build_pyinstaller.ps1 -OneDir
.\packaging\build_pyinstaller.ps1 -OneDir -Zip

# Nuitka - compiled standalone dist-nuitka\...\RQrive.exe (or -OneFile)
.\packaging\build_nuitka.ps1
.\packaging\build_nuitka.ps1 -Zip
.\packaging\build_nuitka.ps1 -OneFile
```

See [docs/BUILDING.md](docs/BUILDING.md) for bundling details, QML/QtWebEngine
pitfalls, icon/version resources, and troubleshooting. Edge-case behavior
(token expiry during long folder downloads, rate limits/retries, WebEngine
packaging pitfalls) is documented in [docs/EDGE_CASES.md](docs/EDGE_CASES.md).

## Legal / responsible use

This project uses `gpsoauth` and the internal Drive endpoints used by the Google
Drive Android app to download **read-only** shared files as they were uploaded.
It cannot convert Google Docs/Sheets/Slides to other formats (those jobs fail
with a clear message), and it cannot download files your account is not
authorized to access. Using this project to download files or circumvent a
deliberate lock where you would not be allowed by law to do so is **STRICTLY
PROHIBITED**. This project spawned from archiving read-only PDF files for legal
purposes.
