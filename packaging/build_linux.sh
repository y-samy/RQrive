#!/usr/bin/env bash
set -euo pipefail

FORMAT="all"
BUILDER="nuitka"
NUITKA_MODE="standalone"
ENGINE="auto"
BUILDER_SET=0
CLI_ONEFILE=0

usage() {
  cat <<'USAGE'
Build Linux x86_64 packages.

By default, this script builds:
  - CLI portable standalone archive (Nuitka, inside Ubuntu 22.04 / glibc 2.35 container)
  - GUI Flatpak bundle (on the host via flatpak-builder)

Usage: bash packaging/build_linux.sh [options]
  --builder nuitka|pyinstaller|both              Builder for container targets (default: nuitka)
  --format all|flatpak|cli|gui|appimage          Output to create (default: all)
  --nuitka-mode standalone|onefile               Nuitka GUI mode for opt-in --format gui (default: standalone)
  --cli-onefile                                  Also build the CLI onefile executable (opt-in)
  --container auto|docker|podman                 Container engine (default: auto)
  -h, --help                                     Show this help

Builders:
  nuitka       Compile with Nuitka (default)
  pyinstaller  Bundle with PyInstaller
  both         Build both and include the builder in artifact names

Formats:
  all          Default: CLI portable standalone (Nuitka) and GUI Flatpak bundle
  flatpak      GUI single-file .flatpak bundle only (built on host)
  cli          CLI portable standalone archive only (add --cli-onefile for onefile)
  gui          Opt-in: GUI standalone + AppImage (or Nuitka onefile with --nuitka-mode onefile)
  appimage     Opt-in: alias for gui (standalone mode)
USAGE
}

while (($#)); do
  case "$1" in
    --builder) BUILDER="${2:?missing builder}"; BUILDER_SET=1; shift 2 ;;
    --format) FORMAT="${2:?missing format}"; shift 2 ;;
    --nuitka-mode) NUITKA_MODE="${2:?missing Nuitka mode}"; shift 2 ;;
    --cli-onefile) CLI_ONEFILE=1; shift ;;
    --container) ENGINE="${2:?missing container engine}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

case "$BUILDER" in
  nuitka|pyinstaller|both) ;;
  *) echo "Unknown builder: $BUILDER" >&2; exit 2 ;;
esac
case "$FORMAT" in
  all|flatpak|gui|appimage|cli) ;;
  nuitka|pyinstaller)
    if [[ "$BUILDER_SET" == 1 ]]; then
      echo "Do not combine legacy --format $FORMAT with --builder." >&2
      exit 2
    fi
    BUILDER="$FORMAT"
    FORMAT="gui"
    ;;
  *) echo "Unknown format: $FORMAT" >&2; exit 2 ;;
esac
case "$NUITKA_MODE" in
  onefile|standalone) ;;
  *) echo "Unknown Nuitka mode: $NUITKA_MODE" >&2; exit 2 ;;
esac
case "$ENGINE" in
  auto|docker|podman) ;;
  *) echo "Unknown container engine: $ENGINE" >&2; exit 2 ;;
esac

if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
  echo "This build script currently targets a Linux x86_64/amd64 host." >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/dist"
IMAGE_ID_FILE=""
IMAGE_ID=""

cleanup() {
  if [[ -n "$IMAGE_ID" ]]; then
    "$ENGINE" rmi "$IMAGE_ID" >/dev/null 2>&1 || true
  fi
  if [[ -n "$IMAGE_ID_FILE" ]]; then
    rm -f "$IMAGE_ID_FILE"
  fi
}
trap cleanup EXIT

app_version() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import tomllib; print(tomllib.load(open("'"$ROOT"'/pyproject.toml", "rb"))["project"]["version"])'
  else
    sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$ROOT/pyproject.toml" | head -n 1
  fi
}

build_flatpak() {
  local manifest="$ROOT/packaging/flatpak/io.github.y_samy.RQrive.yml"
  local deps_prefix="$ROOT/packaging/flatpak/python3-deps"
  local pip_gen="/tmp/flatpak-pip-generator.py"
  local build_dir="$OUT/.build/flatpak-build"
  local repo_dir="$OUT/.build/flatpak-repo"
  local app_id="io.github.y_samy.RQrive"
  local app
  app="$(app_version)"
  local bundle="$OUT/RQrive-${app}-linux-x86_64.flatpak"
  local runtime_version
  runtime_version="$(sed -nE 's/^runtime-version:[[:space:]]*"?([^"]+)"?.*/\1/p' "$manifest" | head -n 1)"
  runtime_version="${runtime_version:-6.11}"

  if ! command -v flatpak >/dev/null 2>&1 || ! command -v flatpak-builder >/dev/null 2>&1; then
    echo "Missing flatpak or flatpak-builder on the host." >&2
    echo "Install flatpak and flatpak-builder, then see packaging/flatpak/README.md for runtime/SDK setup." >&2
    return 1
  fi
  if [[ ! -f "$manifest" ]]; then
    echo "Flatpak manifest not found: $manifest" >&2
    return 1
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
  echo "Flatpak bundle created: $bundle"
}

run_container_build() {
  local container_format="$1"
  if [[ "$ENGINE" == auto ]]; then
    if command -v podman >/dev/null 2>&1; then
      ENGINE=podman
    elif command -v docker >/dev/null 2>&1; then
      ENGINE=docker
    else
      echo "Install Docker or Podman, or pass --container with the engine you use." >&2
      return 2
    fi
  fi
  if ! command -v "$ENGINE" >/dev/null 2>&1; then
    echo "Container engine not found: $ENGINE" >&2
    return 2
  fi

  IMAGE_ID_FILE="$(mktemp)"
  "$ENGINE" build --pull --platform linux/amd64 \
    --file "$ROOT/packaging/linux/Containerfile" \
    --iidfile "$IMAGE_ID_FILE" "$ROOT/packaging/linux"
  IMAGE_ID="$(cat "$IMAGE_ID_FILE")"

  local run_args=(run --rm --platform linux/amd64)
  if [[ "$ENGINE" == podman ]]; then
    run_args+=(--userns=keep-id)
  fi
  run_args+=(--user "$(id -u):$(id -g)")

  "$ENGINE" "${run_args[@]}" \
    --env HOME=/tmp/rqrive-home \
    --env XDG_CACHE_HOME=/tmp/rqrive-home/.cache \
    --volume "$ROOT:/workspace" \
    --workdir /workspace \
    "$IMAGE_ID" "$container_format" "$NUITKA_MODE" "$BUILDER" "$CLI_ONEFILE"
}

case "$FORMAT" in
  flatpak)
    build_flatpak
    ;;
  all)
    status=0
    run_container_build cli || status=$?
    build_flatpak || status=$?
    exit "$status"
    ;;
  cli|gui|appimage)
    run_container_build "$FORMAT"
    ;;
esac
