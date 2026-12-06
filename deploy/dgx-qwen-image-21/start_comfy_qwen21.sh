#!/usr/bin/env bash
set -euo pipefail

base=/home/sjcta/software/ComfyUI-Project
core="$base/ComfyUI-qwen21-core"
runtime="$base/ComfyUI-qwen21-runtime"
venv="$base/venv-qwen21"

export LD_LIBRARY_PATH="$venv/lib/python3.12/site-packages/torch/lib:$base/venv/lib/python3.12/site-packages/torch/lib"
export PYTHONWARNINGS=ignore
export CM_SKIP_UPDATE=True
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export CUDA_MODULE_LOADING=LAZY
export NCCL_P2P_DISABLE=1

unset USE_CUDNN
unset TORCH_CUDNN_V8_API_ENABLED
unset TORCH_CUDNN_V9_API_ENABLED
unset CUDA_LAUNCH_BLOCKING

mkdir -p "$runtime/input" "$runtime/output" "$runtime/temp" "$runtime/user"

exec "$venv/bin/python3" "$core/main.py" \
    --listen 0.0.0.0 \
    --port 8199 \
    --preview-method none \
    --use-pytorch-cross-attention \
    --highvram \
    --reserve-vram "${COMFYUI_RESERVE_VRAM:-16}" \
    --extra-model-paths-config "$runtime/extra_model_paths.yaml" \
    --input-directory "$base/ComfyUI/input" \
    --output-directory "$runtime/output" \
    --temp-directory "$runtime/temp" \
    --user-directory "$runtime/user" \
    --database-url "sqlite:///$runtime/user/comfyui_qwen21.db"
