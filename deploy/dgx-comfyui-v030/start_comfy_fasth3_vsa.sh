#!/usr/bin/env bash
set -euo pipefail

base=/home/sjcta/software/ComfyUI-Project
runtime="$base/ComfyUI-fasth3-kijai-vsa"

export PYTHONUNBUFFERED=1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export CUDA_MODULE_LOADING=LAZY
export NCCL_P2P_DISABLE=1

exec "$base/venv-fasth3-v1/bin/python3" "$runtime/main.py" --listen 0.0.0.0 --port 8198 --input-directory "$runtime/input" --output-directory "$runtime/output" --temp-directory "$runtime/temp" --user-directory "$runtime/user"
