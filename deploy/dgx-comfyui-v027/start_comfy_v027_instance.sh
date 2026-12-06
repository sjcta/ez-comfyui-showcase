#!/usr/bin/env bash
set -euo pipefail

instance="${1:?instance name required}"
port="${2:?port required}"
base=/home/sjcta/software/ComfyUI-Project
core="$base/ComfyUI-v0.27.0-staging"
runtime="$base/ComfyUI-v027-runtime"
instance_key="$(printf '%s' "$instance" | tr '[:upper:]' '[:lower:]')"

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

args=(
    --listen 0.0.0.0
    --port "$port"
    --preview-method none
    --use-pytorch-cross-attention
    --reserve-vram "${COMFYUI_RESERVE_VRAM:-16}"
    --extra-model-paths-config "$runtime/extra_model_paths.yaml"
    --input-directory "$base/ComfyUI/input"
    --output-directory "$base/outputs"
    --temp-directory "$runtime/temp-$instance_key"
    --user-directory "$runtime/user-$instance_key"
    --database-url "sqlite:///$runtime/user-$instance_key/comfyui_ez_${instance_key}_v027.db"
)

if [[ "$instance" == "A" ]]; then
    args+=(--highvram)
fi

mkdir -p "$runtime/temp-$instance_key" "$runtime/user-$instance_key"
exec "$base/venv/bin/python3" "$core/main.py" "${args[@]}"
