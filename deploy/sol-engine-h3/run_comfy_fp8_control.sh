#!/usr/bin/env bash
# Start an isolated ComfyUI control lane using the same FP8 class as Sol Engine.
set -euo pipefail

if systemctl --user is-active --quiet comfyui-h3.service; then
  echo "Stop comfyui-h3.service before starting the FP8 control lane" >&2
  exit 2
fi
if systemctl --user is-active --quiet comfyui-ltx25.service; then
  echo "Stop comfyui-ltx25.service before starting the FP8 control lane" >&2
  exit 2
fi
if ss -ltn | grep -qE ':(8193|8195)[[:space:]]'; then
  echo "Port 8193 or 8195 is already listening" >&2
  exit 2
fi

BASE=/home/sjcta/software/ComfyUI-Project
CORE="$BASE/ComfyUI-v0.30.0-staging"
RUNTIME="${SOL_H3_ROOT:-/home/sjcta/software/Sol-Engine-H3}/comfy-runtime"
HARNESS="${SOL_H3_ROOT:-/home/sjcta/software/Sol-Engine-H3}/harness"
mkdir -p "$RUNTIME"/{input,output,temp,user}

export LD_LIBRARY_PATH="$BASE/venv/lib/python3.12/site-packages/torch/lib"
export PYTHONPATH="$BASE/ComfyUI-v030-runtime/python-overlay${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONWARNINGS=ignore
export CM_SKIP_UPDATE=True
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export CUDA_MODULE_LOADING=LAZY
export NCCL_P2P_DISABLE=1

exec "$BASE/venv/bin/python3" "$CORE/main.py" \
  --listen 0.0.0.0 --port 8195 --preview-method none \
  --use-sage-attention --reserve-vram 16 \
  --extra-model-paths-config "$HARNESS/extra_model_paths.yaml" \
  --input-directory "$RUNTIME/input" \
  --output-directory "$RUNTIME/output" \
  --temp-directory "$RUNTIME/temp" \
  --user-directory "$RUNTIME/user" \
  --database-url "sqlite:///$RUNTIME/user/comfy_fp8_control.db"
