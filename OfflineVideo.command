#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -x "$ROOT_DIR/.venv/bin/python" ]; then
  echo "Virtual environment not found. Running ./install.sh first..."
  bash "$ROOT_DIR/install.sh"
fi

exec "$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/OfflineVideo.pyw" "$@"
