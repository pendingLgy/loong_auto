#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

uv run --package loong-local --with pyinstaller pyinstaller \
  --clean \
  --noconfirm \
  --distpath local/dist \
  --workpath local/build \
  local/loong_local.spec

echo
echo "Build complete: local/dist/loong-local"
