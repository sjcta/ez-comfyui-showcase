#!/usr/bin/env bash
set -euo pipefail

base=/home/sjcta/software/ComfyUI-Project
runtime="$base/ComfyUI-fasth3-v1"

export HF_HOME="$base/hf-cache-fasth3-v1"
export HF_HUB_CACHE="$HF_HOME"
export HUGGINGFACE_HUB_CACHE="$HF_HOME"
export TRANSFORMERS_CACHE="$HF_HOME"
export PYTHONUNBUFFERED=1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export CUDA_MODULE_LOADING=LAZY
export NCCL_P2P_DISABLE=1
export FASTVIDEO_ATTENTION_BACKEND=VIDEO_SPARSE_ATTN_H3

exec "$base/venv-fasth3-v1/bin/python3" "$runtime/main.py" --listen 0.0.0.0 --port 8197 --input-directory "$runtime/input" --output-directory "$runtime/output" --temp-directory "$runtime/temp" --user-directory "$runtime/user"
