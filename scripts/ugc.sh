#!/bin/bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUTF8=1

if ! command -v uv >/dev/null 2>&1; then
  for d in "$HOME/.local/bin" "$HOME/.cargo/bin" /opt/homebrew/bin /usr/local/bin; do
    if [ -x "$d/uv" ]; then export PATH="$d:$PATH"; break; fi
  done
fi

if command -v uv >/dev/null 2>&1; then
  exec uv run --project "$ROOT_DIR" python -m ugc_collector.cli "$@"
fi

exec python3 -m ugc_collector.cli "$@"
