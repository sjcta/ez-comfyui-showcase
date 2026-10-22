#!/usr/bin/env bash
set -euo pipefail

base=/home/sjcta/software/ComfyUI-Project
core="$base/ComfyUI-v0.27.0-staging"
runtime="$base/ComfyUI-v027-runtime"

export LD_LIBRARY_PATH="$base/venv/lib/python3.12/site-packages/torch/lib"
export PYTHONPATH="$runtime/python-overlay${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONWARNINGS=ignore
export CM_SKIP_UPDATE=True
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export CUDA_MODULE_LOADING=LAZY
export NCCL_P2P_DISABLE=1

unset USE_CUDNN
unset TORCH_CUDNN_V8_API_ENABLED
unset TORCH_CUDNN_V9_API_ENABLED
unset CUDA_LAUNCH_BLOCKING

exec "$base/venv/bin/python3" "$core/main.py" \
    --listen 0.0.0.0 --port 8193 --preview-method none \
    --use-pytorch-cross-attention \
    --reserve-vram "${COMFYUI_RESERVE_VRAM:-16}" \
    --extra-model-paths-config "$runtime/extra_model_paths.yaml" \
    --input-directory "$runtime/input" \
    --output-directory "$runtime/output" \
    --temp-directory "$runtime/temp" \
    --user-directory "$runtime/user" \
    --database-url "sqlite:///$runtime/user/comfyui_v027_staging.db"
