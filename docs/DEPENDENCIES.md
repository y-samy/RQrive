# Backends and dependency decisions

This page describes the backends RQrive uses today and why the project keeps
its own boundaries around them.

## Credential storage

`auth/credentials.py` implements a small `CredentialBackend` interface and
`CredentialVault`. The production fallback order is:

1. **Python `keyring`** and its platform provider: Windows Credential Manager,
   macOS Keychain, or Linux SecretService/KWallet when available.
2. **DPAPI-encrypted file** on Windows if the keyring cannot store/read a
   secret. The file contains ciphertext for the current Windows user.
3. **Process memory** as a last resort. Secrets in this backend do not survive
   an app restart.

Account metadata is separately limited to a field whitelist in `accounts.json`.
Master/access tokens and OAuth cookies do not go into JSON settings or logs.
Tests use the same backend interface with in-memory implementations.

## Google sign-in and Drive access

- **Sign-in:** PySide6 QtWebEngine hosts the embedded Google sign-in flow in an
  isolated browser profile. RQrive captures the one-time `oauth_token` cookie
  and passes it to `gpsoauth`, which mints the Android app master token and
  short-lived Drive access tokens.
- **HTTP:** `requests` handles metadata, listing, export, and streaming media
  transfers. The Drive client uses its existing internal v2 metadata/download
  endpoints with Drive v3 fallbacks, Drive v3 for paginated folder listings,
  and Drive v3 `files.export` for Google Docs, Sheets, and Slides.
- **Read-only Docs fallback:** if a Google Docs API export is blocked and the
  user enabled the option, a separate QtWebEngine capture runner loads the
  document preview and the bundled `scrollgdoc.js` stitches rendered canvas
  tiles into per-page images and then a PDF. Source quality controls browser
  zoom/output pixel density; Compression Quality controls JPEG/PNG output
  independently. File inspection uses Drive metadata/permissions APIs and
  does not invoke this browser fallback.

The HTTP client and retry logic remain synchronous because downloads run in a
thread pool and pause/cancel must interrupt retries and range requests. An
async client or generic retry package would not remove the Google-specific
rate-limit and abort handling.

## UI, themes, and packaging

PySide6 supplies the QML application, Qt Quick controls/dialogs, and
QtWebEngine. Theme packs are JSON under `src/RQrive/ui/themes/`; system mode
listens for Qt color-scheme changes. Theme pack colors currently supply the
accent palette rather than the platform's accent color.

`gpsoauth`, `keyring`, `hurry-filesize`, and `requests` are the CLI runtime
dependencies. PySide6 is an optional `desktop` extra. PyInstaller and Nuitka
are optional `pyinstaller-build` and `nuitka-build` extras (the combined
`packaging` extra installs both). The standalone CLI build uses `.venv-cli`
and installs the base runtime plus only the selected packager, with no Qt
dependency. Desktop packaging also needs the `desktop` extra; QtWebEngine packaging needs
its helper process, resource packs, locales, and QML modules; see
[`BUILDING.md`](BUILDING.md).

## Other choices

| Area | Current backend | Why it stays |
| --- | --- | --- |
| File sizes | `hurry-filesize` | Handles human-readable binary sizes. |
| Settings and account metadata | Validated JSON with atomic writes | Small, non-secret records; credentials remain in the vault. |
| Download resume | `requests` streaming and HTTP Range | The manager owns pause/cancel, `.part` cleanup, and restart behavior. |
| Filename safety | `downloads/paths.py` | Handles Windows reserved names and cross-platform output paths. |
| Job persistence | In-memory manager | Jobs do not currently survive app restarts. |

The project license for RQrive's own code is BSD-3-Clause. Third-party packages
and Qt retain their own licenses; bundled Qt builds must follow the applicable
Qt distribution terms.
