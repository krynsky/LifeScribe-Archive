#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
  echo "Installing Python dependencies with uv..."
  uv sync
fi

if [ ! -f "web/dist/index.html" ]; then
  echo "Building frontend..."
  (cd web && [ -d node_modules ] || npm install && npm run build)
fi

exec uv run python run.py "$@"
