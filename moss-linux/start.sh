#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
  if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
    PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
  else
    PYTHON_BIN="python3"
  fi
fi

mkdir -p "$ROOT_DIR/data"

export PYTHONUNBUFFERED=1
export PYTHONIOENCODING=utf-8
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"
export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
export MOSS_MODELS="${MOSS_MODELS:-$ROOT_DIR/models}"
export MOSS_LIBRARY="${MOSS_LIBRARY:-$ROOT_DIR/library}"
export MOSS_DATA="${MOSS_DATA:-$ROOT_DIR/data}"
export MOSS_CONFIG="${MOSS_CONFIG:-$ROOT_DIR/data/config.json}"

echo "[MOSS Linux] Starting server on http://127.0.0.1:8804 ..."
exec "$PYTHON_BIN" "$ROOT_DIR/server.py"
