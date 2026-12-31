#!/usr/bin/env bash
set -euo pipefail

FORMAT="${1:-all}"
NUITKA_MODE="${2:-onefile}"
ROOT="/workspace"
OUT="$ROOT/dist"
PYINSTALLER_OUT="$OUT/.build/pyinstaller"
PYINSTALLER_WORK="$OUT/.build/pyinstaller-work"
PYI_APP="$PYINSTALLER_OUT/RQrive"
NUITKA_OUT="$OUT/.build/nuitka"
APPDIR="$OUT/.build/AppDir"
TOOLS="/tmp/rqrive-appimage-tools"

case "$FORMAT" in
  appimage|pyinstaller|nuitka|cli|all) ;;
  *) echo "Unknown build format: $FORMAT (choose appimage, pyinstaller, nuitka, cli, or all)" >&2; exit 2 ;;
esac
case "$NUITKA_MODE" in
  onefile|standalone) ;;
  *) echo "Unknown Nuitka mode: $NUITKA_MODE (choose onefile or standalone)" >&2; exit 2 ;;
esac

mkdir -p "$OUT" "$HOME"
export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux"
export UV_CACHE_DIR="/tmp/rqrive-uv-cache"
# Python is installed in the Containerfile at a stable path and reused by the mounted venv.

version() {
  uv run --no-sync python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])'
}

sync_packager() {
  local extra="$1"
  uv sync --locked --python 3.14 --no-default-groups --group desktop --extra "$extra"
}

build_pyinstaller() {
  sync_packager pyinstaller-build
  rm -rf "$PYINSTALLER_OUT" "$PYINSTALLER_WORK"
  RQRIVE_ONEDIR=1 uv run --no-sync --group desktop --extra pyinstaller-build \
    pyinstaller --noconfirm --clean --distpath "$PYINSTALLER_OUT" \
    --workpath "$PYINSTALLER_WORK" packaging/RQrive.spec
  local app="$(version)"
  tar -C "$PYINSTALLER_OUT" -czf "$OUT/RQrive-${app}-linux-x86_64-pyinstaller-portable.tar.gz" RQrive
}

build_appimage() {
  if [[ "${1:-}" != reuse ]]; then
    build_pyinstaller
  fi
  rm -rf "$APPDIR"
  mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$TOOLS"
  cp -a "$PYI_APP/." "$APPDIR/usr/bin/"
  cp "$ROOT/src/RQrive/ui/qml/assets/icons/app.svg" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps/rqrive.svg"
  cat > "$APPDIR/usr/share/applications/rqrive.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=RQrive
Comment=Google Drive download manager
Exec=RQrive
Icon=rqrive
Categories=Network;FileTransfer;
Terminal=false
DESKTOP

  local linuxdeploy="$TOOLS/linuxdeploy-x86_64.AppImage"
  local appimage_plugin="$TOOLS/linuxdeploy-plugin-appimage-x86_64.AppImage"
  if [[ ! -x "$linuxdeploy" ]]; then
    curl --fail --location --retry 3 \
      https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage \
      --output "$linuxdeploy"
    chmod 755 "$linuxdeploy"
  fi
  if [[ ! -x "$appimage_plugin" ]]; then
    curl --fail --location --retry 3 \
      https://github.com/linuxdeploy/linuxdeploy-plugin-appimage/releases/download/continuous/linuxdeploy-plugin-appimage-x86_64.AppImage \
      --output "$appimage_plugin"
    chmod 755 "$appimage_plugin"
  fi

  local app="$(version)"
  local artifact="$OUT/RQrive-${app}-linux-x86_64.AppImage"
  (
    cd "$OUT"
    APPIMAGE_EXTRACT_AND_RUN=1 LDAI_OUTPUT="$artifact" LDAI_VERSION="$app" \
      "$linuxdeploy" --appdir "$APPDIR" \
      --executable "$APPDIR/usr/bin/RQrive" \
      --desktop-file "$APPDIR/usr/share/applications/rqrive.desktop" \
      --icon-file "$APPDIR/usr/share/icons/hicolor/256x256/apps/rqrive.svg" \
      --output appimage
  )
  if [[ ! -f "$artifact" ]]; then
    echo "linuxdeploy did not create the expected AppImage: $artifact" >&2
    exit 1
  fi
  chmod 755 "$artifact"
}

build_nuitka() {
  sync_packager nuitka-build
  rm -rf "$NUITKA_OUT"
  uv run --no-sync --group desktop --extra nuitka-build python -m nuitka \
    --mode="$NUITKA_MODE" \
    --enable-plugins=pyside6 \
    --include-qt-plugins=qml \
    --include-package=RQrive \
    --include-data-dir=src/RQrive/ui=RQrive/ui \
    --include-data-dir=src/RQrive/downloads/assets=RQrive/downloads/assets \
    --output-dir="$NUITKA_OUT" \
    --output-filename=RQrive \
    packaging/entrypoint.py

  local app="$(version)"
  if [[ "$NUITKA_MODE" == standalone ]]; then
    tar -C "$NUITKA_OUT" -czf \
      "$OUT/RQrive-${app}-linux-x86_64-nuitka-standalone.tar.gz" entrypoint.dist
  else
    local artifact="$OUT/RQrive-${app}-linux-x86_64-nuitka-onefile"
    cp "$NUITKA_OUT/RQrive" "$artifact"
    chmod 755 "$artifact"
  fi
}

build_cli() {
  local app="$(version)"
  local cli_pyi="$OUT/.build/cli-pyinstaller"
  local cli_pyi_work="$OUT/.build/cli-pyinstaller-work"
  local cli_nuitka="$OUT/.build/cli-nuitka"
  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux-cli"
  uv sync --locked --python 3.14 --no-default-groups --extra pyinstaller-build
  # The spec controls one-file/onedir mode and output name; PyInstaller rejects
  # those makespec options when a spec file is supplied.
  rm -rf "$cli_pyi" "$cli_pyi_work"
  env -u RQRIVE_ONEDIR uv run --no-sync pyinstaller --noconfirm --clean \
    --distpath "$cli_pyi" --workpath "$cli_pyi_work" \
    packaging/RQrive-cli.spec
  local pyi_artifact="$OUT/RQrive-cli-${app}-linux-x86_64-pyinstaller-onefile"
  cp "$cli_pyi/RQrive-cli" "$pyi_artifact"
  chmod 755 "$pyi_artifact"

  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux-cli-nuitka"
  uv sync --locked --python 3.14 --no-default-groups --extra nuitka-build
  rm -rf "$cli_nuitka"
  uv run --no-sync python -m nuitka --mode=onefile \
    --output-dir="$cli_nuitka" --output-filename=RQrive-cli \
    packaging/cli_entrypoint.py
  local nuitka_artifact="$OUT/RQrive-cli-${app}-linux-x86_64-nuitka-onefile"
  cp "$cli_nuitka/RQrive-cli" "$nuitka_artifact"
  chmod 755 "$nuitka_artifact"
}

case "$FORMAT" in
  pyinstaller) build_pyinstaller ;;
  appimage) build_appimage ;;
  nuitka) build_nuitka ;;
  cli) build_cli ;;
  all) build_pyinstaller; build_appimage reuse; build_nuitka; build_cli ;;
esac

printf '\nLinux build outputs:\n'
  find "$OUT" -maxdepth 1 -type f -printf '  %f\n' | sort
