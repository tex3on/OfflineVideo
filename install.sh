#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

echo "=== OfflineVideo macOS Setup ==="

if ! command -v brew >/dev/null 2>&1; then
  echo "Error: Homebrew is required on macOS. Install it from https://brew.sh and re-run ./install.sh"
  exit 1
fi

echo "Ensuring mpv and python@3.12 are installed via Homebrew..."
brew list mpv >/dev/null 2>&1 || brew install mpv
brew list python@3.12 >/dev/null 2>&1 || brew install python@3.12

PY_BIN="$(brew --prefix python@3.12)/bin/python3.12"
if [ ! -x "$PY_BIN" ]; then
  PY_BIN="$(command -v python3.12 || command -v python3)"
fi

if [ ! -d "$ROOT_DIR/.venv" ]; then
  echo "Creating virtual environment in .venv..."
  "$PY_BIN" -m venv "$ROOT_DIR/.venv"
fi

"$ROOT_DIR/.venv/bin/python" -m pip install --upgrade pip
"$ROOT_DIR/.venv/bin/python" -m pip install -r "$ROOT_DIR/requirements.txt"
"$ROOT_DIR/.venv/bin/python" -m pip install -e "$ROOT_DIR" --no-deps

chmod +x "$ROOT_DIR/OfflineVideo.command"
echo "Setup complete. Double-click OfflineVideo.command or run ./OfflineVideo.command to launch."
