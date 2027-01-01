#!/usr/bin/env bash
set -euo pipefail

FORMAT="all"
BUILDER="nuitka"
NUITKA_MODE="standalone"
ENGINE="auto"
BUILDER_SET=0

usage() {
  cat <<'USAGE'
Build Linux x86_64 packages inside an Ubuntu 22.04 container (glibc 2.35).

Usage: bash packaging/build_linux.sh [options]
  --builder nuitka|pyinstaller|both              Builder to use (default: nuitka)
  --format all|gui|appimage|cli                  Output to create (default: all)
  --nuitka-mode standalone|onefile               Nuitka GUI mode (default: standalone)
  --container auto|docker|podman                 Container engine (default: auto)
  -h, --help                                     Show this help

Builders:
  nuitka       Compile with Nuitka (default)
  pyinstaller  Bundle with PyInstaller
  both         Build both and include the builder in artifact names

Formats:
  all          GUI standalone + AppImage and CLI standalone + onefile executable
  gui          GUI standalone + AppImage (or Nuitka onefile with --nuitka-mode onefile)
  appimage     Alias for gui
  cli          CLI standalone archive + onefile executable
USAGE
}

while (($#)); do
  case "$1" in
    --builder) BUILDER="${2:?missing builder}"; BUILDER_SET=1; shift 2 ;;
    --format) FORMAT="${2:?missing format}"; shift 2 ;;
    --nuitka-mode) NUITKA_MODE="${2:?missing Nuitka mode}"; shift 2 ;;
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
  all|gui|appimage|cli) ;;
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

if [[ "$ENGINE" == auto ]]; then
  if command -v podman >/dev/null 2>&1; then
    ENGINE=podman
  elif command -v docker >/dev/null 2>&1; then
    ENGINE=docker
  else
    echo "Install Docker or Podman, or pass --container with the engine you use." >&2
    exit 2
  fi
fi
if ! command -v "$ENGINE" >/dev/null 2>&1; then
  echo "Container engine not found: $ENGINE" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_ID_FILE="$(mktemp)"
IMAGE_ID=""

cleanup() {
  if [[ -n "$IMAGE_ID" ]]; then
    "$ENGINE" rmi "$IMAGE_ID" >/dev/null 2>&1 || true
  fi
  rm -f "$IMAGE_ID_FILE"
}
trap cleanup EXIT

"$ENGINE" build --pull --platform linux/amd64 \
  --file "$ROOT/packaging/linux/Containerfile" \
  --iidfile "$IMAGE_ID_FILE" "$ROOT/packaging/linux"
IMAGE_ID="$(cat "$IMAGE_ID_FILE")"

RUN_ARGS=(run --rm --platform linux/amd64)
if [[ "$ENGINE" == podman ]]; then
  RUN_ARGS+=(--userns=keep-id)
fi
RUN_ARGS+=(--user "$(id -u):$(id -g)")

"$ENGINE" "${RUN_ARGS[@]}" \
  --env HOME=/tmp/rqrive-home \
  --env XDG_CACHE_HOME=/tmp/rqrive-home/.cache \
  --volume "$ROOT:/workspace" \
  --workdir /workspace \
  "$IMAGE_ID" "$FORMAT" "$NUITKA_MODE" "$BUILDER"
