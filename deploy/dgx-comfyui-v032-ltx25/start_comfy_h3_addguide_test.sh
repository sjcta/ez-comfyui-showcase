#!/usr/bin/env bash
set -euo pipefail

base=/home/sjcta/software/ComfyUI-Project
core="$base/ComfyUI-h3-addguide-e20d433"
runtime="$base/ComfyUI-h3-addguide-test-runtime"
source_custom_nodes="$base/ComfyUI-v0.30.0-staging/custom_nodes"

for plugin in \
    ComfyUI-KJNodes \
    ComfyUI-SolAttn_triton \
    ComfyUI-EZ-H3-PromptDirector \
    ComfyUI-MiniMaxH3DualClockSampler \
    minimax-h3-audio-T8
do
    source_path="$source_custom_nodes/$plugin"
    target_path="$core/custom_nodes/$plugin"
    if [[ ! -d "$source_path" ]]; then
        echo "Missing H3 AddGuide runtime plugin: $source_path" >&2
        exit 1
    fi
    if [[ -L "$target_path" ]]; then
        [[ "$(readlink "$target_path")" == "$source_path" ]] || {
            echo "Unexpected H3 AddGuide runtime symlink: $target_path" >&2
            exit 1
        }
    elif [[ -e "$target_path" ]]; then
        echo "Refusing to replace existing H3 AddGuide runtime path: $target_path" >&2
        exit 1
    else
        ln -s "$source_path" "$target_path"
    fi
done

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
    --listen 0.0.0.0 --port 8196 --preview-method none \
    --reserve-vram "${COMFYUI_RESERVE_VRAM:-16}" \
    --extra-model-paths-config "$runtime/extra_model_paths.yaml" \
    --input-directory "$runtime/input" \
    --output-directory "$runtime/output" \
    --temp-directory "$runtime/temp" \
    --user-directory "$runtime/user" \
    --database-url "sqlite:///$runtime/user/comfyui_h3_addguide_test.db"
