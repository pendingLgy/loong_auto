#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv not found. Install it from https://docs.astral.sh/uv/" >&2
  exit 1
fi

echo "Using uv: $(command -v uv)"
echo "Working directory: $ROOT"

uv sync --package loong-local --frozen

DIST="$ROOT/local/dist"
WORK="$ROOT/local/build"
EXE="$DIST/loong-local"

rm -f "$EXE"

uv run --package loong-local --with pyinstaller pyinstaller \
  --clean \
  --noconfirm \
  --distpath "$DIST" \
  --workpath "$WORK" \
  "$ROOT/local/loong_local.spec"

if [ ! -f "$EXE" ]; then
  echo "Build output not found: $EXE" >&2
  exit 1
fi

chmod +x "$EXE"

echo
echo "Build complete: $EXE"
echo
echo "Bundled config: local/config.example.yaml"
echo "User config: $HOME/loong_local/config.yaml"
echo "Runtime data: $HOME/loong_local"
echo "Run:"
echo "  \"$EXE\" --host 127.0.0.1 --port 9528"
echo "Override config:"
echo "  export LOONG_LOCAL_CONFIG_PATH=/path/to/config.yaml"
echo "  \"$EXE\" --host 127.0.0.1 --port 9528"
