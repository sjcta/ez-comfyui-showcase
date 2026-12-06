#!/usr/bin/env bash
set -euo pipefail
base=/home/sjcta/software/ComfyUI-Project
runtime="$base/ComfyUI-fasth3-v2-runtime"
venv="$base/venv-qwen21"
export LD_LIBRARY_PATH="$venv/lib/python3.12/site-packages/torch/lib:$base/venv/lib/python3.12/site-packages/torch/lib"
export PYTHONUNBUFFERED=1 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True CUDA_MODULE_LOADING=LAZY
exec "$venv/bin/python3" "$base/ComfyUI-fasth3-v2-core/main.py" \
 --listen 0.0.0.0 --port 8201 --preview-method none \
 --reserve-vram 16 --disable-all-custom-nodes --whitelist-custom-nodes ComfyUI-EZ-H3-PromptDirector \
 --extra-model-paths-config "$runtime/extra_model_paths.yaml" \
 --input-directory "$base/ComfyUI/input" --output-directory "$runtime/output" \
 --temp-directory "$runtime/temp" --user-directory "$runtime/user" \
 --database-url "sqlite:///$runtime/user/comfyui_fasth3_v2.db"
