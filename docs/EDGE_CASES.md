# Edge cases and operational notes

## Token expiry during large/folder downloads

- Access tokens are cached in memory only and refreshed proactively when they
  are within 5 minutes of expiry (`AuthService.get_access_token`).
- Every Drive HTTP request asks `AuthService` for a token, so a long recursive
  folder download naturally mints a new access token for later files without
  restarting the job.
- If Google rejects a token with HTTP 401 anyway, `DriveClient` closes the
  response, calls `invalidate_access_token`, forces one refresh, and retries the
  same request with the new token. A second 401 is not retried: the client
  calls `AuthService.require_reauth` (updating the Accounts model/sidebar/banner
  immediately) and raises `ReauthRequiredError`.
- If the master token itself was revoked/expired or the OS credential store
  lost it, the account is marked `needs_reauth` with an actionable message. This
  can happen from a background refresh, a metadata request, a folder listing,
  or a download. Any dependent event (revocation from Google Account, password
  change, removed device, or device-activity revoke) surfaces as a
  needs-reauth indicator in Accounts and a warning badge in the sidebar.
- The Accounts view offers **Re-authenticate**, **Remove account**, and a
  **Revoke access / Device activity** link to
  `https://myaccount.google.com/device-activity`. Re-authenticating the same
  Google account clears the call-to-action; the user can also remove the
  account. The current job fails with the auth message; other files already
  completed in the folder stay on disk. After one-click re-authentication, press
  **Retry**; the job resumes the hashed `.part` files via `Range` and skips
  completed items.
- Token mint/refresh and OAuth exchange run on worker threads (`TaskRunner`),
  so the UI remains responsive. Startup validates usable accounts in the
  background (default first).

## Account identity and re-authentication

- Account identity uses the durable Google `permissionId` (`google_id`) fetched
  from Drive `about.user` after every token mint/refresh, not the e-mail
  address. If the e-mail or display name changes, a later sign-in for the same
  Google user updates/merges the existing account instead of creating a
  duplicate.
- When re-authenticating an existing account (`replace_account_id`), RQrive
  compares the fetched Google identity (or e-mail only if identity lookup is
  unavailable) with the target account. A login for the **same** account
  replaces its credential and reuses its Android device id/account id; a login
  for a **different** Google account is matched/created as its own account, a
  warning is logged, and the original account remains `needs_reauth` until the
  user handles it.
- If the identity endpoint cannot be reached during sign-in or refresh, the
  sign-in still succeeds and matching falls back to e-mail; the identity is
  retried dynamically on the next refresh/launch.
- `accounts.json` still contains only metadata (now including `google_id`);
  the master token remains only in the OS credential chain. See
  `docs/DEPENDENCIES.md` for the keyring, Windows DPAPI, and memory fallback
  chain.

## Rate limits, transient failures, and retries

- `DriveClient` retries HTTP 408/429/5xx and network exceptions with capped
  exponential backoff + jitter (`base_delay=1s`, `max_delay=60s`, default 5
  retries). `Retry-After` headers (delta seconds or HTTP date, capped at 1 hour)
  are honored when present.
- HTTP 403 is retried only for Google rate-limit/backend reasons
  (`rateLimitExceeded`, `userRateLimitExceeded`, `sharingRateLimitExceeded`,
  `dailyLimitExceeded`, `backendError`); other 403s (permissions, forbidden)
  fail permanently with the Drive error message.
- Retry sleeps are interruptible via the job's `abort` callback: pause/cancel
  takes effect without waiting for the backoff to finish.
- `DownloadManager` additionally retries transient failures opening or reading
  a download stream, preserving already-written bytes and resuming with
  `Range`. A `416 Range Not Satisfiable` on a partial file resets cleanly if the
  range is past the end of a known-size file, or retries from zero otherwise.
- Streaming interruptions keep the `.part` file and fail with
  "Network connection was interrupted. Retry to resume the download." if
  retries are exhausted.
- If a server ignores `Range` and responds `200`, the partial file is truncated
  and the download restarts from byte 0 so the file is never corrupted.

## Native / non-traditional Google files

Files with Google-native MIME types (`application/vnd.google-apps.*`) and
Google Colab notebooks (`application/vnd.google.colaboratory` and similar)
have no original binary to download. Inside a folder they are detected as
`unsupported` items, shown grayed out in the explorer/contents dialog, and
skipped (the rest of the folder still completes; the job detail reports how many
non-traditional files were skipped). A directly requested native file fails as
a single-file job with a clear message ("Google Doc has no original binary file
to download.") instead of producing a broken file. Export formats are out of
scope.

## Partial file naming

Partial downloads are named `FILENAME.FILEHASH.part`. `FILEHASH` is the Drive
`md5Checksum` when supplied; otherwise it is a deterministic 32-hex digest of
immutable Drive metadata (item id, name, size, modified time, resource key).
The hash is normalized to lowercase alphanumerics for the filename, so a
`.part` left from a previous run can only resume the same logical file. Pause
keeps `.part`; cancel/remove/clear cleanup deletes it; completed files are
renamed into place and the `.part` disappears. Changing the remote file content
changes its hash and therefore starts a fresh partial instead of corrupting the
new file with old bytes.

## Shortcuts, recursion detection, and deduplication

- Drive shortcuts expose `shortcutDetails(targetId,targetMimeType)` via Drive v3
  metadata (v2internal falls back to v3 when the shortcut details are absent).
- **Drive Folder Shortcuts** and **Drive File Shortcuts** are configured
  independently with `drive_folder_shortcut_mode` and
  `drive_file_shortcut_mode`:
  - `Follow` - folder shortcuts are traversed and file shortcuts download the
    target file under the shortcut's name.
  - `As URL` - shortcuts are saved as Drive URL shortcut files pointing at the
    absolute Drive item or folder URL. Selected formats are `windows_url`
    (`.url`), `linux_desktop` (`.desktop`), and `macos_webloc` (`.webloc`);
    the current platform format is selected by default and at least one format
    must stay checked. Each selected format emits its own shortcut item.
  - `Ignore` - shortcuts are skipped completely (no download, no URL shortcut
    file), including a directly requested shortcut root (the job completes with
    an ignored note and no items).
- Recursive shortcut loops (a shortcut pointing back to an ancestor on the
  current path) are always detected using a visited-folder chain; traversal
  stops there and records a warning shown in the explorer/job notes instead of
  recursing forever.
- **File Deduplication** is always enabled and matched by content hash:
  - `Copy` (default) - repeated files are downloaded as separate copies.
  - `As Shortcut` - repeated files become local shortcuts to the first copy.
    They are symlinks on non-Windows systems. On Windows choose *Symlink with
    .lnk fallback* (symlink when available, otherwise `.lnk`) or *.lnk
    (Windows-only)*. The symlink choice is disabled and effective links use
    `.lnk` when Windows lacks Administrator rights and Developer Mode. The
    availability check runs again whenever a shortcut kind menu opens so
    changes Windows applies to running processes are reflected without an app
    restart.
  - `Hardlink` - repeated files become hardlinks to the first local copy. If
    linking fails, a note is recorded and the duplicate falls back to a normal
    copy download.
- **Folder Deduplication** is shown only when Drive Folder Shortcuts use
  `Follow` and applies to duplicate folder targets reached through followed
  shortcuts:
  - `File Deduplication + No Recursion` (default) - the first folder is kept
    and duplicate folder targets are skipped with a note instead of being
    traversed again.
  - `As Shortcut` - a duplicate folder becomes a relative local symlink or
    `.lnk` (same platform rules and shortcut kind setting as file shortcuts).
  When folder shortcuts are not followed, folder deduplication is normalized to
  `no_recursion`.
- **Local shortcuts vs Drive URL shortcuts**: local dedup shortcuts point at
  the first downloaded copy, with targets stored relative to the shortcut so
  moving or sharing the download tree keeps them working. If the first copy is
  on a different Windows drive, a relative path is impossible and the shortcut
  falls back to an absolute target path. Drive URL shortcuts are different:
  they point at the absolute Google Drive web URL.
- Normal downloads are processed before dedup placeholders so the first copy
  exists before any hardlink or local shortcut is created, regardless of path
  sort order.
- Inspect/selection: inspecting a file uses Drive metadata and permissions
  APIs. Folder inspection resolves the tree first (including nested shortcuts,
  with loop warnings) and lets the user select or deselect visible files before
  starting. The complete resolved file list is retained; files outside the
  selection start canceled and can be re-included in the in-queue inspector.
  Pending items can be excluded/re-included; done/downloading items and
  non-traditional files cannot be toggled.
- Regex search is applied to visible names and paths. Visible selection actions
  operate on the matching items, and folder selections include eligible
  descendants.
- Google Workspace files use Drive v3 export. The optional QtWebEngine
  screenshot fallback is used only for read-only Google Docs whose API export
  is blocked; it is not used for inspection.

## Collisions and concurrency

- `rename` picks the first free `name (n).ext`, `overwrite` replaces the final
  file only after a complete transfer (the old file stays until rename), and
  `skip` marks the item skipped without writing or downloading.
- Reserved paths are tracked in memory so concurrent jobs targeting the same
  folder don't both choose the same renamed filename.
- Pausing a queued job keeps it paused; pausing a running job cooperatively
  aborts and frees the concurrency slot. Canceling a paused job deletes its
  hashed `.part` files and releases reservations. `clear_finished` only removes
  completed/failed/canceled jobs, never active ones.
- A folder job whose root directory already exists is subject to the chosen
  policy as a whole for `skip` (skips the folder and its contents) and renamed
  for `rename`; `overwrite` merges into the existing folder and applies the
  policy per child file.
- Changing the concurrency setting updates the settings file and the manager's
  effective worker limit; queued work drains at the new limit.
- On shutdown, active workers observe the abort flag; partial `.part` files of
  in-flight downloads remain on disk for inspection/resume after restart (jobs
  themselves are not persisted across restarts).

## Embedded sign-in / WebEngine

- `QtWebEngineQuick.initialize()` must be called **before** `QGuiApplication`
  is constructed; `RQrive.app.main` does this first, and frozen entry points
  call that function.
- The sign-in profile is off-the-record so cookies and cache are not persisted
  to disk; only the `oauth_token` cookie is read in memory long enough to
  exchange it.
- `LoginView.qml` creates an off-the-record profile with
  `WebEngineProfilePrototype` and calls `Login.attachProfile(profile)`;
  `WebEngineView` binds `profile: root.webEngineProfile` and
  `url: Login.webUrl`. The cookie store's `cookieAdded` signal delivers the
  token; `reportLoading` updates the spinner.
- `RQrive.app.main` merges `--disable-blink-features=WebGPU` and
  `--disable-features=WebGPU` into `QTWEBENGINE_CHROMIUM_FLAGS` and filters the
  known harmless Chromium WebGPU context and Google-page duplicate-id console
  messages so startup logs stay clean.
- If QtWebEngine resources are missing from the bundle (common with manual
  PyInstaller excludes or partial Nuitka data collection), the sign-in card
  shows "Embedded sign-in is unavailable". Verify `QtWebEngineProcess.exe`,
  `qtwebengine_resources*.pak`, `icudtl.dat`, locales, and the Qt QML module
  data in the frozen distribution.
- Network changes or Google-side CSP changes can surface as a login error banner
  with a **Try again** button that reloads the embedded page. Cancelling is only
  offered when at least one account already exists, so a first-run user cannot
  strand the app without an account.

## Legacy config and secret hygiene

- `config.json` from the old Qt Widgets app is intentionally not read or
  migrated. It may contain a plaintext master token; delete it manually once
  accounts are re-added in the new UI.
- `accounts.json` only ever receives the whitelisted non-secret metadata fields.
  A "refreshing" transient token status is never persisted.
- Logging goes to `%APPDATA%\RQrive\logs\rqrive.log`; tokens, cookies, and
  header values are never logged. Diagnostics only include e-mail/account id
  names and error categories.
- If both Windows Credential Manager and DPAPI are unavailable, the app uses an
  in-memory session fallback: accounts work for the current run but will show
  as needing re-authentication on next launch.
