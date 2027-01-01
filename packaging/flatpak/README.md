# RQrive Flatpak Build Notes

This folder contains the Flatpak boilerplate for building RQrive as a single-file
`.flatpak` bundle (no Flatpak repository hosting required).

## Files

- `io.github.y_samy.RQrive.yml` - Flatpak builder manifest
- `io.github.y_samy.RQrive.desktop` - Desktop entry matching the Flatpak App ID
- `io.github.y_samy.RQrive.metainfo.xml` - AppStream metadata

## App ID and runtime

- **App ID**: `io.github.y_samy.RQrive` (matches `git@github.com:y-samy/rqrive.git`
  with `_` replacing `-`, as required by Flatpak reverse-DNS naming).
- `src/RQrive/app.py` and `src/RQrive/taskbar/linux.py` already read `FLATPAK_ID`
  automatically, so the window desktop ID and Unity LauncherEntry D-Bus updates
  match the installed `.desktop` file inside the sandbox.
- **BaseApp**: `io.qt.qtwebengine.BaseApp` on `org.kde.Platform//6.9` is the
  standard way to bundle QtWebEngine without compiling Chromium from scratch.

## Precursor steps before running `flatpak-builder`

1. **Install runtime, SDK, and BaseApp** (on Linux):
   ```bash
   flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
   flatpak install -y flathub \
     org.kde.Platform//6.9 \
     org.kde.Sdk//6.9 \
     io.qt.qtwebengine.BaseApp//6.9
   ```
2. **Generate offline Python dependencies (`python3-deps.json`)**:
   Flatpak builds run without network access, so dependencies from
   `pyproject.toml` (`gpsoauth`, `hurry-filesize`, `keyring`, `requests`,
   `PySide6`, plus keyring backends) must be pre-fetched into a module file
   using `flatpak-pip-generator` (from `flathub/flatpak-builder-tools`).
   Once generated, uncomment `- python3-deps.json` in
   `io.github.y_samy.RQrive.yml`.
3. **Python version note**:
   `pyproject.toml` currently requires `>=3.14`. The `org.kde.Platform` runtime
   may ship an older Python (for example 3.12 or 3.13). Before the first build,
   either verify the runtime Python version (`flatpak run --command=python3 org.kde.Sdk//6.9 --version`)
   or add a Python 3.14 module / adjust `requires-python` if targeting the
   runtime Python directly.

## Building a single-file `.flatpak` bundle

```bash
flatpak-builder --force-clean --repo=build-repo build-dir \
  packaging/flatpak/io.github.y_samy.RQrive.yml

flatpak build-bundle build-repo dist/RQrive-1.2.0-linux-x86_64.flatpak \
  io.github.y_samy.RQrive
```

Users install the bundle with:

```bash
flatpak install --user RQrive-1.2.0-linux-x86_64.flatpak
```

## GPG signing

- **Required for single-file bundles? No.** You can build and distribute an
  unsigned `.flatpak` bundle directly. `flatpak install --user file.flatpak`
  works without a GPG key.
- **When you would want GPG**: Only if you want cryptographic verification on
  the OSTree repo or bundle. If you ever decide to sign:
  1. Generate a dedicated signing key (`gpg --quick-gen-key ...`).
  2. Export the public key (`gpg --export ... > rqrive.gpg`).
  3. Pass `--gpg-sign=<KEY_ID>` to `flatpak-builder` and `flatpak build-bundle`,
     and optionally `--gpg-keys=rqrive.gpg` to `flatpak build-bundle`.
