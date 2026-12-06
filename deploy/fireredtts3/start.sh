#!/usr/bin/env bash
set -euo pipefail
base=/home/sjcta/software/ez-fireredtts3
test -f "$base/models/drbaph_FireRedTTS3-int8/ez-verification.json" || {
  echo "FireRedTTS3 download verification is incomplete" >&2
  exit 1
}
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export CUDA_MODULE_LOADING=LAZY
export PYTHONUNBUFFERED=1
cd "$base/runtime"
exec "$base/venv/bin/python" main.py \
  --listen 10.10.10.75 --port 18215 --preview-method none \
  --reserve-vram 16 \
  --input-directory "$base/input" --output-directory "$base/output" \
  --temp-directory "$base/temp" --user-directory "$base/user" \
  --database-url "sqlite:///$base/user/fireredtts3.db"
