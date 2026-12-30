# Architecture

## Layers

```
+--------------------------------------------------------------+
| QML views (ui/qml/Main.qml, views/, components/)             |
|   bind to context objects: App, Theme, Accounts,             |
|   AccountsModel, Downloads, DownloadsModel, Settings, Login  |
+-----------------------------+--------------------------------+
                              | Qt properties / slots / list-model roles
+-----------------------------v--------------------------------+
| Qt controllers (ui/controllers.py, auth/controller.py,       |
| ui/app_controller.py, ui/theme.py)                           |
|   queued signals bridge worker threads -> UI thread          |
+-----------------------------+--------------------------------+
                              | plain Python calls
+-----------------------------v--------------------------------+
| Pure-Python core (no Qt imports)                             |
|   auth/  storage/  drive/  downloads/                        |
+--------------------------------------------------------------+
```

## Qt <-> Python object map

| Context property | Python type | Purpose |
| --- | --- | --- |
| `App` | `AppController` | Version, open URL, copy text, startup auth gate, shutdown |
| `Theme` | `ThemeManager` | Active design tokens, theme pack list, mode/density switching |
| `Accounts` | `AccountsController` | Account actions + status/labels for QML, needs-reauth summary, device-activity URL |
| `AccountsModel` | `AccountListModel` | Account list rows (e-mail, initials, token status, display name/Google identity details, default flag, busy) |
| `Downloads` | `DownloadsController` | Add with options, async folder preview, explore items during download, pause/resume/cancel/retry/remove/clear/open-folder, counts |
| `DownloadsModel` | `DownloadListModel` | Newest-first job snapshots (status, progress, speed, ETA, sizes, account badge, unsupported/shortcut counts, notes) |
| `Settings` | `SettingsController` | Download folder, concurrency, collision policy, Drive Folder/File Shortcut modes, URL shortcut formats, File/Folder Deduplication modes and local shortcut kinds, split pages layout, window geometry, app paths, save/open helpers |
| `Login` | `LoginController` | Embedded WebEngine profile, sign-in URL, busy/error state, cookie capture |

## Authentication and token lifecycle

1. `AppController.start()` schedules `AccountsController.bootstrap()`.
2. `AuthService._load()` reads `accounts.json` metadata and checks the
   credential vault for each account's master token. Missing or unreadable
   secrets mark the account `needs_reauth` with an actionable message.
3. If no accounts exist, `authRequired` opens `LoginController` in `add` mode.
   If accounts need re-authentication the mode is `reauth` with the target
   account id. Re-authentication reuses the stored Android device id and
   account id when the signed-in Google identity matches. `bootstrap()`
   refreshes every usable account in the background (default first), so tokens
   revoked since the last launch and changed Google profile details are
   detected on startup.
4. `LoginView.qml` creates an off-the-record `WebEngineProfilePrototype`
   instance and calls `Login.attachProfile(profile)`; `LoginController` watches
   the profile's `cookieAdded` signal and accepts an `oauth_token` cookie from
   Google host names. `Login.tokenCaptured(token, reauthId)` goes to
   `AccountsController.submitLoginToken`.
5. The blocking `gpsoauth.exchange_token("", oauth_token, android_id)` call runs
   in `TaskRunner` (a `QThreadPool` job) and reports back via queued signals.
   Success stores the master token in the vault first, then persists metadata,
   then mints/validates a Drive access token (`perform_oauth`) with the scope
   `oauth2:https://www.googleapis.com/auth/drive`, app
   `com.google.android.apps.docs`, and the Android client signature.
6. **Durable identity.** After minting an access token (on sign-in and on every
   refresh) `AuthService` calls `fetch_identity(access_token)` against Drive
   `about.user(permissionId,emailAddress,displayName,photoLink)`. The Google
   `permissionId` (`google_id`) is stored in `accounts.json` and used to match
   accounts: signing in again with the same Google user (even after an e-mail
   or display-name change) updates/merges the existing record instead of
   creating a duplicate. E-mail matching is only a fallback when the identity
   lookup is temporarily unavailable. If a re-authentication flow captures a
   different Google account, that account is added/updated separately with
   `reauthMismatch` feedback and the original account remains
   `needs_reauth`.
7. `AuthService.get_access_token()` caches the short-lived access token in
   memory only, refreshes it when it is within 5 minutes of expiry, and forces a
   refresh when `DriveClient` sees HTTP 401. `DriveClient` invalidates and
   retries the failed request once; a second 401 calls
   `AuthService.require_reauth(...)` (so any Drive request/download updates the
   indicator and CTA) and raises `ReauthRequiredError`. Missing secrets or
   rejected master tokens mark the account `needs_reauth` as well.
8. The Accounts view shows a needs-reauth badge in the sidebar, a warning
   banner, per-account status with **Re-authenticate** and remove actions, and
   a **Revoke access / Device activity** link to
   `https://myaccount.google.com/device-activity`. Re-authenticating the same
   account clears the indicator; signing into a different account logs a
   warning and leaves the original account flagged until handled.

## Credential storage

See [`DEPENDENCIES.md`](DEPENDENCIES.md) for the credential and service backend
details.

`auth/credentials.py` defines `CredentialBackend` (`available/get/set/delete`,
`name`). Implementations:

- `KeyringCredentialBackend` - uses Python `keyring` and the platform provider
  (Windows Credential Manager, macOS Keychain, or Linux SecretService/KWallet).
- `DpapiFileBackend` - encrypts each secret with `CryptProtectData` (current
  user, optional entropy) and writes base64 ciphertext into `credentials.dpapi`
  atomically on Windows when keyring is unavailable.
- `MemoryCredentialBackend` - dict in process memory, used as last resort.
- `FallbackCredentialBackend` - tries available backends in priority order,
  remembers the last working backend, falls through on backend errors, and
  raises only if no backend can store a secret.
- `CredentialVault` - account-keyed facade (`account:<id>`) with consistent
  `CredentialError` wrapping.

## Download engine

`DownloadManager` owns an in-memory job list guarded by a lock and a
`ThreadPoolExecutor(max_workers=concurrency)` (1-8, changeable at runtime).
Jobs carry `queued -> resolving -> downloading -> paused/completed/failed/canceled`
states with per-item state inside folder jobs.

- **Single file**: resolves metadata, respects collision policy, streams to a
  hash-named partial `<name>.<hash>.part`, atomically renames to the final name,
  and removes the partial. The hash is the Drive MD5 checksum when present,
  otherwise a deterministic 32-hex digest of the file's immutable metadata
  (id, name, size, modified time, resource key). Including the hash prevents a
  resumed partial from being reused for a different file that happens to share
  a filename.
- **Folder**: resolves metadata and walks children through
  `downloads/traversal.py` (pure Python): preserves relative structure and
  empty directories, applies optional pre-download selection, and runs file
  transfers through a shared concurrency semaphore.
- **Non-traditional Google files**: Google Docs, Sheets, Slides, Forms,
  Drawings, Sites, Jamboard, Colab notebooks, and other
  `application/vnd.google-apps.*` items have no raw binary. Inside folders they
  are detected as `unsupported` items, kept in the job item list for display,
  and skipped (not downloaded, not counted as failed). A directly requested
  native file fails the single-file job with a clear "no original binary"
  message.
- **Workspace exports**: Google Docs, Sheets, and Slides use Drive v3
  `files.export` with their selected format. If a read-only Google Doc export
  is rejected and its fallback is enabled, `QtGDocsCaptureRunner` opens the
  minimal preview in QtWebEngine, sets the browser zoom before navigation, and
  injects `scrollgdoc.js` to stitch canvas tiles into a PDF. File inspection
  calls Drive metadata and permissions APIs only.
- **Drive Shortcuts**: Google Drive shortcuts
  (`application/vnd.google-apps.shortcut`) expose
  `shortcutDetails(targetId,targetMimeType)` through Drive v3 metadata.
  Folder and file shortcuts have independent modes,
  `drive_folder_shortcut_mode` and `drive_file_shortcut_mode`. Each is
  `follow`, `as_url`, or `ignore`:
  - `follow` traverses folder shortcut targets and downloads file shortcut
    targets under the shortcut's name. Traversal tracks visited folder ids per
    path so shortcut cycles always stop with a note.
  - `as_url` emits one Drive URL shortcut item per selected format in
    `url_shortcut_formats` (`windows_url` -> `.url`, `linux_desktop` ->
    `.desktop`, `macos_webloc` -> `.webloc`) containing the absolute Drive
    item or folder URL. The default selection is the current platform format
    and normalization never allows an empty selection.
  - `ignore` skips matching shortcuts completely, including a directly
    requested shortcut root (the job completes with an ignored note and no
    items).
- **File Deduplication**: always active and configured by `file_dedup_mode`.
  Repeated files are matched by content hash; the first copy downloads
  normally and later occurrences follow the selected mode:
  - `copy` (default) downloads every repeated occurrence as a separate copy.
  - `hardlink` links later occurrences to the first local copy with `os.link`.
    A hardlink failure logs a note and falls back to a normal copy download.
  - `shortcut` creates relative local shortcuts to the first copy. On
    non-Windows systems these are symlinks. On Windows,
    `file_dedup_shortcut_kind` selects `symlink_fallback` (symlink when
    available, otherwise a `.lnk`) or `lnk` (a Windows Shell Link with a
    76-byte header). Symlink availability checks for Administrator rights or
    Developer Mode and is rechecked whenever a shortcut kind menu opens, so
    changes Windows exposes to running processes are picked up without an app
    restart. When unavailable the UI disables the symlink option and resolution
    falls back to `.lnk`.
- **Folder Deduplication**: available only when `drive_folder_shortcut_mode`
  is `follow` and configured by `folder_dedup_mode`. Duplicate folder targets
  reached through followed shortcuts are handled without recursing into them:
  - `no_recursion` (default, labeled "File Deduplication + No Recursion")
    keeps the first folder and skips duplicate folder targets with a note.
  - `shortcut` replaces a duplicate folder with a relative local symlink or
    `.lnk` using `folder_dedup_shortcut_kind` under the same platform rules.
  When folder shortcuts are not followed, folder deduplication is normalized
  to `no_recursion` and ancestor/cycle recurrence still stops traversal.
- **Relative local shortcuts vs Drive URL shortcuts**: local dedup shortcuts
  store targets relative to the shortcut's location so moving or sharing the
  download tree keeps them working; across different Windows drives a relative
  path is impossible and the target falls back to an absolute path. Drive URL
  shortcuts always contain absolute Drive web URLs. Normal downloads run before
  dedup placeholders so the first copy exists before any hardlink or local
  shortcut is created.
- **Settings migration**: legacy `shortcut_mode` and `follow_shortcuts` map
  onto both Drive shortcut modes (`keep_url` becomes `as_url`),
  `system_shortcut_formats` maps to `url_shortcut_formats`, and legacy file and
  folder `off`/`dedup_level` values map onto `copy` and `no_recursion`.
- **Inspection and exploration**: `DownloadsController.previewDownload(...)` resolves a link
  off the UI thread (`TaskRunner`) via `DownloadsController`/`DownloadManager
  .preview`, returning a flat tree with folder/file/native/shortcut flags,
  sizes and warnings. The pre-download **Inspect** action shows file metadata
  and permissions for a file, or a searchable tree for a folder. Regex search
  and select/deselect-visible actions are also available in the in-queue folder
  inspector. Unselected pre-download files remain in the queue as canceled
  entries so they can be re-included. Non-traditional files are grayed out.
- **Collisions**: `rename` (`name (1).ext`), `overwrite`, `skip`; reserved-path
  tracking prevents parallel jobs from choosing the same renamed target.
- **Pause/resume**: pause requests cooperative abort, frees the worker, and
  leaves the hashed `.part`; resume starts a new `Range: bytes=<size>-`
  request and appends. If a server ignores `Range` (HTTP 200) the file restarts
  cleanly.
- **Cancel/retry**: cancel removes the active `.part` (completed files in a
  folder job stay); retry requeues failed/canceled jobs and resumes partial
  files when present.
- **Retries**: `DriveClient` retries 429/5xx/network errors and rate-limit 403s
  with `Retry-After` or capped exponential backoff; `DownloadManager` also
  retries transient open/stream interruptions while preserving the partial file.
- **Events**: listener callbacks (`job_added`, `job_updated`, `job_removed`)
  are marshalled to the UI thread by `DownloadsController` and applied to
  `DownloadListModel`.

## Theme layer

Theme packs are JSON documents with schema: `id`, `name`, `fontFamily`,
`monoFontFamily`, `colors.light`, `colors.dark`, `radii`, `space`,
`typography`, `borders`, `densities.comfortable`, `densities.compact`, and
optional `tokens`. `ThemeManager` validates packs (falling back to a built-in
default if files are missing/corrupt), emits property notifications, reacts to
Qt system color-scheme changes when mode is `system`, and persists the selected
`theme_id`, `theme_mode`, and `density` through `SettingsStore`. QML should only
use semantic tokens (never hard-coded hex colours), so adding a pack requires no
QML changes. The selected pack supplies accent colors; native OS accent colors
are not currently used.

## Frozen builds

`AppPaths.package_dir()` resolves bundled resources in this order:
`sys._MEIPASS/RQrive` (PyInstaller), `<exe dir>/RQrive`, `<exe dir>` (Nuitka
standalone with `--include-data-dir`), then the source package directory.
`packaging/` contains the PyInstaller spec, Nuitka script, shared entry point,
and Windows version resource.
