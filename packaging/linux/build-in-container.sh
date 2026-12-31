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
  appimage|pyinstaller|nuitka|all) ;;
  *) echo "Unknown build format: $FORMAT (choose appimage, pyinstaller, nuitka, or all)" >&2; exit 2 ;;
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
  tar -C "$PYINSTALLER_OUT" -czf "$OUT/RQrive-pyinstaller-${app}-linux-x86_64.tar.gz" RQrive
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
      "$OUT/RQrive-nuitka-standalone-${app}-linux-x86_64.tar.gz" RQrive.dist
  else
    mkdir -p "$OUT/.build/nuitka-onefile"
    cp "$NUITKA_OUT/RQrive" "$OUT/.build/nuitka-onefile/RQrive"
    tar -C "$OUT/.build/nuitka-onefile" -czf \
      "$OUT/RQrive-nuitka-onefile-${app}-linux-x86_64.tar.gz" RQrive
  fi
}

build_cli() {
  local app="$(version)"
  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux-cli"
  uv sync --locked --python 3.14 --no-default-groups --extra pyinstaller-build
  uv run --no-sync pyinstaller --noconfirm --clean --onefile \
    --name RQrive-cli packaging/RQrive-cli.spec
  mkdir -p "$OUT/cli"
  cp dist/RQrive-cli "$OUT/cli/RQrive-cli"
  tar -C "$OUT/cli" -czf "$OUT/RQrive-cli-${app}-linux-x86_64-pyinstaller-onefile.tar.gz" RQrive-cli

  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux-cli-nuitka"
  uv sync --locked --python 3.14 --no-default-groups --extra nuitka-build
  uv run --no-sync python -m nuitka --mode=onefile --windows-console-mode=force \
    --output-dir="$OUT/cli-nuitka" --output-filename=RQrive-cli \
    packaging/cli_entrypoint.py
  mkdir -p "$OUT/cli-nuitka-bin"
  cp "$OUT/cli-nuitka/RQrive-cli" "$OUT/cli-nuitka-bin/RQrive-cli"
  tar -C "$OUT/cli-nuitka-bin" -czf "$OUT/RQrive-cli-${app}-linux-x86_64-nuitka-onefile.tar.gz" RQrive-cli
}

case "$FORMAT" in
  pyinstaller) build_pyinstaller ;;
  appimage) build_appimage ;;
  nuitka) build_nuitka ;;
  all) build_pyinstaller; build_appimage reuse; build_nuitka; build_cli ;;
esac

printf '\nLinux build outputs:\n'
  find "$OUT" -maxdepth 1 -type f -printf '  %f\n' | sort
