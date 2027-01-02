#!/usr/bin/env bash
set -euo pipefail

FORMAT="${1:-all}"
NUITKA_MODE="${2:-portable}"
BUILDER="${3:-nuitka}"
CLI_ONEFILE="${4:-0}"
ROOT="/workspace"
OUT="$ROOT/dist"
PYINSTALLER_OUT="$OUT/.build/pyinstaller"
PYINSTALLER_WORK="$OUT/.build/pyinstaller-work"
NUITKA_OUT="$OUT/.build/nuitka"
APPDIR="$OUT/.build/AppDir"
TOOLS="/tmp/rqrive-appimage-tools"

case "$FORMAT" in
  all|flatpak|gui|appimage|cli) ;;
  *) echo "Unknown build format: $FORMAT (choose all, flatpak, gui, appimage, or cli)" >&2; exit 2 ;;
esac
case "$NUITKA_MODE" in
  onefile|portable) ;;
  *) echo "Unknown Nuitka mode: $NUITKA_MODE (choose onefile or portable)" >&2; exit 2 ;;
esac
case "$BUILDER" in
  nuitka|pyinstaller|both) ;;
  *) echo "Unknown builder: $BUILDER (choose nuitka, pyinstaller, or both)" >&2; exit 2 ;;
esac

mkdir -p "$OUT" "$HOME"
export UV_CACHE_DIR="/tmp/rqrive-uv-cache"
# Python is installed in the Containerfile at a stable path and reused by the mounted venv.

selected_builders() {
  if [[ "$BUILDER" == both ]]; then
    printf '%s\n' nuitka pyinstaller
  else
    printf '%s\n' "$BUILDER"
  fi
}

builder_marker() {
  if [[ "$BUILDER" == both ]]; then
    printf '%s' "-$1"
  fi
}

version() {
  uv run --no-sync python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])'
}

sync_packager() {
  local extra="$1"
  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux"
  uv sync --locked --python 3.14 --no-default-groups --group desktop --extra "$extra"
}

build_gui_pyinstaller() {
  local suffix="$(builder_marker pyinstaller)"
  sync_packager pyinstaller-build
  rm -rf "$PYINSTALLER_OUT" "$PYINSTALLER_WORK"
  RQRIVE_ONEDIR=1 uv run --no-sync --group desktop --extra pyinstaller-build \
    pyinstaller --noconfirm --clean --distpath "$PYINSTALLER_OUT" \
    --workpath "$PYINSTALLER_WORK" packaging/RQrive.spec
  local app="$(version)"
  tar -C "$PYINSTALLER_OUT" -czf "$OUT/RQrive-${app}-linux-x86_64${suffix}-portable.tar.gz" RQrive
}

build_gui_nuitka() {
  local suffix="$(builder_marker nuitka)"
  sync_packager nuitka-build
  rm -rf "$NUITKA_OUT"
  local nuitka_cli_mode="$NUITKA_MODE"
  if [[ "$nuitka_cli_mode" == portable ]]; then
    nuitka_cli_mode="standalone"
  fi
  uv run --no-sync --group desktop --extra nuitka-build python -m nuitka \
    --mode="$nuitka_cli_mode" \
    --enable-plugins=pyside6 \
    --include-qt-plugins=qml \
    --include-package=RQrive \
    --include-data-dir=src/RQrive/ui=RQrive/ui \
    --include-data-dir=src/RQrive/downloads/assets=RQrive/downloads/assets \
    --output-dir="$NUITKA_OUT" \
    --output-filename=RQrive \
    packaging/entrypoint.py

  local app="$(version)"
  if [[ "$NUITKA_MODE" == portable ]]; then
    tar -C "$NUITKA_OUT" -czf \
      "$OUT/RQrive-${app}-linux-x86_64${suffix}-portable.tar.gz" entrypoint.dist
  else
    local artifact="$OUT/RQrive-${app}-linux-x86_64${suffix}-onefile"
    cp "$NUITKA_OUT/RQrive" "$artifact"
    chmod 755 "$artifact"
  fi
}

build_appimage() {
  local backend="$1"
  local suffix="$(builder_marker "$backend")"
  local source_dir
  case "$backend" in
    pyinstaller) source_dir="$PYINSTALLER_OUT/RQrive" ;;
    nuitka) source_dir="$NUITKA_OUT/entrypoint.dist" ;;
  esac
  if [[ ! -d "$source_dir" ]]; then
    echo "Missing $backend GUI standalone output at $source_dir" >&2
    exit 1
  fi

  rm -rf "$APPDIR"
  mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$TOOLS"
  cp -a "$source_dir/." "$APPDIR/usr/bin/"
  if [[ ! -x "$APPDIR/usr/bin/RQrive" ]]; then
    echo "Missing RQrive executable in $backend standalone output at $source_dir" >&2
    exit 1
  fi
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
  local artifact="$OUT/RQrive-${app}-linux-x86_64${suffix}.AppImage"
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

build_cli_pyinstaller() {
  local suffix="$(builder_marker pyinstaller)"
  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux-cli"
  uv sync --locked --python 3.14 --no-default-groups --extra pyinstaller-build
  local app="$(version)"
  local cli_standalone="$OUT/.build/cli-pyinstaller-standalone"
  local cli_standalone_work="$OUT/.build/cli-pyinstaller-standalone-work"
  rm -rf "$cli_standalone" "$cli_standalone_work"
  RQRIVE_ONEDIR=1 uv run --no-sync pyinstaller --noconfirm --clean \
    --distpath "$cli_standalone" --workpath "$cli_standalone_work" \
    packaging/RQrive-cli.spec
  tar -C "$cli_standalone" -czf \
    "$OUT/RQrive-cli-${app}-linux-x86_64${suffix}-portable.tar.gz" RQrive-cli

  if [[ "$CLI_ONEFILE" == 1 ]]; then
    local cli_onefile="$OUT/.build/cli-pyinstaller-onefile"
    local cli_onefile_work="$OUT/.build/cli-pyinstaller-onefile-work"
    rm -rf "$cli_onefile" "$cli_onefile_work"
    # The spec controls one-file/onedir mode and output name; PyInstaller rejects
    # those makespec options when a spec file is supplied.
    env -u RQRIVE_ONEDIR uv run --no-sync pyinstaller --noconfirm --clean \
      --distpath "$cli_onefile" --workpath "$cli_onefile_work" \
      packaging/RQrive-cli.spec
    local artifact="$OUT/RQrive-cli-${app}-linux-x86_64${suffix}-onefile"
    cp "$cli_onefile/RQrive-cli" "$artifact"
    chmod 755 "$artifact"
  fi
}

build_cli_nuitka() {
  local suffix="$(builder_marker nuitka)"
  export UV_PROJECT_ENVIRONMENT="$ROOT/.venv-linux-cli-nuitka"
  uv sync --locked --python 3.14 --no-default-groups --extra nuitka-build
  local app="$(version)"
  local cli_standalone="$OUT/.build/cli-nuitka-standalone"
  rm -rf "$cli_standalone"
  uv run --no-sync python -m nuitka --mode=standalone \
    --output-dir="$cli_standalone" --output-filename=RQrive-cli \
    packaging/cli_entrypoint.py
  tar -C "$cli_standalone" -czf \
    "$OUT/RQrive-cli-${app}-linux-x86_64${suffix}-portable.tar.gz" cli_entrypoint.dist

  if [[ "$CLI_ONEFILE" == 1 ]]; then
    local cli_onefile="$OUT/.build/cli-nuitka-onefile"
    rm -rf "$cli_onefile"
    uv run --no-sync python -m nuitka --mode=onefile \
      --output-dir="$cli_onefile" --output-filename=RQrive-cli \
      packaging/cli_entrypoint.py
    local artifact="$OUT/RQrive-cli-${app}-linux-x86_64${suffix}-onefile"
    cp "$cli_onefile/RQrive-cli" "$artifact"
    chmod 755 "$artifact"
  fi
}

build_gui() {
  local backend
  for backend in $(selected_builders); do
    case "$backend" in
      nuitka)
        build_gui_nuitka
        if [[ "$NUITKA_MODE" == portable ]]; then
          build_appimage nuitka
        fi
        ;;
      pyinstaller)
        build_gui_pyinstaller
        build_appimage pyinstaller
        ;;
    esac
  done
}

build_cli() {
  local backend
  for backend in $(selected_builders); do
    case "$backend" in
      nuitka) build_cli_nuitka ;;
      pyinstaller) build_cli_pyinstaller ;;
    esac
  done
}

build_flatpak() {
  local manifest="$ROOT/packaging/flatpak/io.github.y_samy.RQrive.yml"
  local deps_prefix="$ROOT/packaging/flatpak/python3-deps"
  local pip_gen="/tmp/flatpak-pip-generator.py"
  local build_dir="$OUT/.build/flatpak-build"
  local repo_dir="$OUT/.build/flatpak-repo"
  local app_id="io.github.y_samy.RQrive"
  local app
  app="$(version)"
  local bundle="$OUT/RQrive-${app}-linux-x86_64.flatpak"
  local runtime_version
  runtime_version="$(sed -nE 's/^runtime-version:[[:space:]]*"?([^"]+)"?.*/\1/p' "$manifest" | head -n 1)"
  runtime_version="${runtime_version:-6.11}"

  if ! command -v flatpak >/dev/null 2>&1 || ! command -v flatpak-builder >/dev/null 2>&1; then
    echo "Missing flatpak or flatpak-builder in this environment." >&2
    echo "Run packaging/build_linux.sh --format flatpak on the Linux host (see packaging/flatpak/README.md)." >&2
    exit 1
  fi
  if [[ ! -f "$manifest" ]]; then
    echo "Flatpak manifest not found: $manifest" >&2
    exit 1
  fi

  if [[ ! -f "$pip_gen" ]]; then
    curl --fail --location --retry 3 \
      "https://raw.githubusercontent.com/flatpak/flatpak-builder-tools/master/pip/flatpak-pip-generator.py" \
      --output "$pip_gen"
  fi
  local pip_gen_cmd=(python3)
  if command -v uv >/dev/null 2>&1; then
    pip_gen_cmd=(uv run --no-project --with requirements-parser python)
  fi
  "${pip_gen_cmd[@]}" "$pip_gen" \
    --runtime="org.kde.Sdk//${runtime_version}" \
    --prefer-wheels=cryptography,pycryptodomex,cffi \
    --wheel-arches=x86_64 \
    --output="$deps_prefix" \
    "hatchling" \
    "poetry-core" \
    "hurry-filesize>=0.9" \
    "keyring>=25.0" \
    "jeepney" \
    "pycryptodomex" \
    "requests>=2.32"

  mkdir -p "$OUT/.build"
  rm -rf "$build_dir" "$repo_dir"
  flatpak-builder --force-clean --user --repo="$repo_dir" "$build_dir" "$manifest"
  flatpak build-bundle "$repo_dir" "$bundle" "$app_id"
}

if [[ "$FORMAT" == appimage ]]; then
  FORMAT="gui"
  NUITKA_MODE="portable"
fi

case "$FORMAT" in
  gui) build_gui ;;
  cli) build_cli ;;
  flatpak) build_flatpak ;;
  all)
    build_cli
    echo "Note: build the default Flatpak GUI bundle on the host via: bash packaging/build_linux.sh --format flatpak"
    ;;
esac

printf '\nLinux build outputs:\n'
find "$OUT" -maxdepth 1 -type f -printf '  %f\n' | sort
