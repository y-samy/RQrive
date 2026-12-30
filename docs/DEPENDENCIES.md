# Credential storage and library decisions

This note records why RQrive keeps its own credential-store adapter instead of
using `qtkeychain`, and which other parts of the app could reasonably adopt a
ready-made Python library later.

## Credential storage: custom adapter vs. QtKeychain

**Decision: keep the custom `auth/credentials.py` implementation.**

`CredentialBackend` is a small interface (`available` / `get` / `set` /
`delete` / `name`) with three implementations chained by
`FallbackCredentialBackend` and exposed through `CredentialVault` keyed by
`account:<id>`:

1. `WindowsCredentialManagerBackend` - ctypes calls to `advapi32`
   (`CredWriteW` / `CredReadW` / `CredDeleteW` / `CredFree`) with generic
   credentials under `RQrive:<key>`; it rejects blobs above the 2560-byte
   Credential Manager limit.
2. `DpapiFileBackend` - `CryptProtectData` / `CryptUnprotectData` for the
   current Windows user, written atomically to `credentials.dpapi`.
3. `MemoryCredentialBackend` - session-only fallback when neither OS store is
   usable.

Why not QtKeychain:

- **Wrong language/runtime for this app.** QtKeychain is a C++ Qt library.
  There is no official, actively maintained PySide6 wheel/binding, so using it
  would mean compiling or shipping a native Qt extension and keeping its ABI in
  sync with the bundled Qt version for both PyInstaller and Nuitka builds.
- **It only solves part of the problem.** QtKeychain wraps the platform
  keychain (Windows Credential Locker, macOS Keychain, libsecret/KWallet). It
  would not give us the DPAPI-encrypted file fallback, the session fallback,
  the fallback chain, or the existing pure-Python fake backend used by tests.
- **Current implementation is tiny and testable.** The Windows backends are
  ~200 lines of ctypes with no extra runtime dependency, and every higher layer
  (`CredentialVault`, `AuthService`) is tested against an in-memory backend.
  `FallbackCredentialBackend` already degrades gracefully if Windows APIs are
  unavailable (for example under a restricted token or on a non-Windows host).
- **Secret hygiene is enforced above the backend.** `accounts.json` can only
  receive `METADATA_FIELDS`; tokens are never passed to logs. Swapping the
  storage backend does not affect that boundary.

Trade-offs to keep in mind:

- The ctypes Windows code is not exercised on Linux/macOS. If cross-platform
  OS-keychain support becomes a requirement, implement another
  `CredentialBackend` instead of rewriting `AuthService`.
- Windows Credential Manager targets are per-user generic credentials; the
  Android device id and account metadata remain in `accounts.json`, which is
  non-secret but should still be protected by normal Windows user profile ACLs.
- If a future build needs macOS Keychain/libsecret support with minimal code,
  the Python [`keyring`](https://pypi.org/project/keyring/) package is the
  natural candidate for an extra backend (it ships native backends for Windows
  Credential Locker, macOS Keychain, SecretService/libsecret, and KWallet). It
  can be tried after, not instead of, our DPAPI fallback, preserving the current
  fallback behavior.

QtKeychain would be the right choice for a C++/Qt Widgets codebase that wants
one wrapper across platforms; for this Python/QML app, the custom adapter is
simpler, has fewer packaging risks, and leaves the OS-specific code isolated
behind an interface.

## Other areas that could benefit from ready-made libraries

| Area | Current implementation | Candidate library | Recommendation |
| --- | --- | --- | --- |
| OS keychain / secret store | ctypes Windows Credential Manager + DPAPI + memory fallback | `keyring` (and optionally `pywin32` `win32cred`) | Keep current on Windows. Add a `keyring` backend only if non-Windows support is needed. `pywin32` would remove ctypes boilerplate but adds a compiled dependency with no functional gain. |
| App data / downloads folders | `paths.py` (`%APPDATA%`, `Path.home() / "Downloads"`, `RQRIVE_HOME` override) | `platformdirs` | Small, well-maintained; worth adopting if the app expands to Linux/macOS or needs XDG/macOS convention handling. Not required for the Windows-focused build. |
| HTTP retries / backoff | Custom retry loop in `DriveClient` and `DownloadManager` honoring `Retry-After`, rate-limit reasons, and job abort callbacks | `tenacity`, `urllib3.util.Retry` | Keep custom: the retry loop must remain interruptible by pause/cancel and must distinguish Google 403 rate-limit reasons. A generic library would still need custom predicates and would not remove the abort wiring. |
| HTTP client | `requests` with streaming `iter_content` and explicit `Range` headers | `httpx`, `aiohttp` | Keep `requests`. The app is thread-pool based, not asyncio, and `requests` streaming plus explicit timeouts covers the download path. `httpx` is attractive only if HTTP/2 or a shared sync/async client becomes necessary. |
| Drive / Google API | `gpsoauth` token minting plus internal v2 download/metadata endpoints with Drive v3 fallback | `google-api-python-client` + `google-auth` | Keep current for the gpsoauth cookie sign-in model. The official client would be more future-proof for Drive schema changes but requires an OAuth client configuration and does not replace `gpsoauth`'s master-token refresh flow; it can be used selectively for metadata if internal endpoints break. |
| Filename sanitizing / validation | `downloads/paths.py` (Windows reserved names, invalid chars, trailing dots, length cap) | `pathvalidate` | Current rules cover the observed cases and are unit tested. Adopt `pathvalidate` if broader cross-platform or Unicode normalization rules become necessary. |
| Logging | stdlib `logging` with rotating file handler and redaction discipline | `structlog`, `loguru` | Keep stdlib logging: no dependency, easy rotation, and the codebase must never log token/header values regardless of formatter. |
| Local credential encryption | Windows DPAPI via ctypes | `cryptography` | Not applicable for DPAPI (it is a Windows API, not a cipher wrapper). Keep DPAPI; use `cryptography` only if a cross-platform encrypted fallback is ever added. |
| Job persistence | In-memory job list only | SQLite (`sqlite3`) or `diskcache` | Future enhancement if jobs should survive app restarts; the snapshot dicts (`DownloadJob.to_snapshot`) are already serializable-friendly. Not needed for the current scope. |
| File hashing | Drive-supplied MD5 with deterministic metadata digest fallback | `hashlib` is already stdlib | No library needed; hashing local files to verify downloads could use stdlib `hashlib` if verification is added. |

## Packaging impact

Fewer compiled dependencies keeps the PyInstaller and Nuitka Windows recipes
small and reduces hidden-import/data-collection surprises. `PySide6`,
`PySide6-Addons` (QtWebEngine/QtQuick), `gpsoauth`, `hurry-filesize`, and
`requests` remain the only runtime requirements.
