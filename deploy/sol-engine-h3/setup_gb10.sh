#!/usr/bin/env bash
# Install the pinned Sol Engine MiniMax-H3 GB10 test lane without changing ComfyUI.
set -euo pipefail

INSTALL_ROOT="${1:-/home/sjcta/software/Sol-Engine-H3}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOL_COMMIT="5dd502af9938d924be206c332ad1e911b4a925a1"
DIFFUSERS_COMMIT="abc5e9bf71fd38f53cd471bc3acaa84bc5ecbfdc"
H3_REVISION="939557dc319dd91227e30195a763f272ba7f8765"
COMFY_H3_REVISION="014cd40f7e177756c6b2473c0d93b1c89a790dd2"
QWEN_REVISION="4bf2c2f39c37c0fede78bede4056e1f18cdf8109"
COMFY_QWEN_REPO="rzgar/qwen3-vl-32b-minimax-h3-fp8-comfyui"
COMFY_QWEN_REVISION="a6891eba58d399ec4b6c6bacc37365dd7c068d95"

REPO_DIR="$INSTALL_ROOT/Sana"
VENV_DIR="$INSTALL_ROOT/venv"
WEIGHT_ROOT="$INSTALL_ROOT/weights"
DIFFUSERS_DIR="$REPO_DIR/models/minimax_h3/GB10/diffusers_src"

disk_probe="$INSTALL_ROOT"
while [[ ! -e "$disk_probe" ]]; do
  disk_probe="$(dirname "$disk_probe")"
done
available_bytes="$(df -B1 --output=avail "$disk_probe" 2>/dev/null | tail -1 || true)"
required_bytes=123480309760
if [[ -f "$WEIGHT_ROOT/Comfy-Org/MiniMax-H3/diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors" && \
      -f "$WEIGHT_ROOT/Qwen/Qwen3-VL-32B-Instruct-FP8/model.safetensors.index.json" ]]; then
  required_bytes=37580963840
fi
if [[ -f "$WEIGHT_ROOT/$COMFY_QWEN_REPO/qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors" ]]; then
  required_bytes=10737418240
fi
if [[ -n "$available_bytes" && "$available_bytes" -lt "$required_bytes" ]]; then
  echo "Need $required_bytes bytes free for the remaining install; found $available_bytes" >&2
  exit 2
fi

mkdir -p "$INSTALL_ROOT" "$WEIGHT_ROOT"
if [[ ! -d "$REPO_DIR/.git" ]]; then
  git clone --filter=blob:none --branch sol-engine --single-branch \
    https://github.com/NVlabs/Sana.git "$REPO_DIR"
fi
git -C "$REPO_DIR" fetch origin sol-engine
git -C "$REPO_DIR" checkout --detach "$SOL_COMMIT"

if [[ ! -d "$DIFFUSERS_DIR/.git" ]]; then
  git clone --filter=blob:none --no-checkout \
    https://github.com/huggingface/diffusers.git "$DIFFUSERS_DIR"
fi
git -C "$DIFFUSERS_DIR" fetch origin "$DIFFUSERS_COMMIT"
git -C "$DIFFUSERS_DIR" checkout --detach "$DIFFUSERS_COMMIT"

python3 -m venv "$VENV_DIR"
export PIP_NO_CACHE_DIR=1
export PIP_RETRIES=10
export PIP_DEFAULT_TIMEOUT=60
"$VENV_DIR/bin/python" -m pip install \
  torch==2.11.0 --index-url https://download.pytorch.org/whl/cu130
"$VENV_DIR/bin/python" -m pip install --no-deps \
  torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu130
export PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
"$VENV_DIR/bin/python" -m pip install --no-build-isolation --no-deps \
  -e "$DIFFUSERS_DIR"
"$VENV_DIR/bin/python" -m pip install \
  transformers==4.57.1 huggingface-hub==0.36.2 accelerate==1.12.0 \
  av==16.1.0 imageio-ffmpeg safetensors pillow httpx importlib-metadata
"$VENV_DIR/bin/python" -m pip install --no-build-isolation --no-deps \
  -e "$REPO_DIR/techniques/sparse_backends"

HF_BIN="$VENV_DIR/bin/hf"
export HF_HUB_DISABLE_XET=1
"$HF_BIN" download MiniMaxAI/MiniMax-H3 \
  --revision "$H3_REVISION" \
  --local-dir "$WEIGHT_ROOT/MiniMaxAI/MiniMax-H3" \
  --include model_index.json modular_model_index.json \
  'processor/*' 'tokenizer/*' 'scheduler/*' 'audio_scheduler/*' \
  'vae/*' 'audio_vae/*' transformer/config.json
"$HF_BIN" download Comfy-Org/MiniMax-H3 \
  diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors \
  --revision "$COMFY_H3_REVISION" \
  --local-dir "$WEIGHT_ROOT/Comfy-Org/MiniMax-H3"
"$HF_BIN" download Qwen/Qwen3-VL-32B-Instruct-FP8 \
  --revision "$QWEN_REVISION" \
  --local-dir "$WEIGHT_ROOT/Qwen/Qwen3-VL-32B-Instruct-FP8"
"$HF_BIN" download "$COMFY_QWEN_REPO" \
  qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors \
  --revision "$COMFY_QWEN_REVISION" \
  --local-dir "$WEIGHT_ROOT/$COMFY_QWEN_REPO"

mkdir -p "$INSTALL_ROOT/comfy_models/diffusion_models" \
  "$INSTALL_ROOT/comfy_models/text_encoders" "$INSTALL_ROOT/harness"
ln -sfn \
  "$WEIGHT_ROOT/Comfy-Org/MiniMax-H3/diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors" \
  "$INSTALL_ROOT/comfy_models/diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors"
ln -sfn \
  "$WEIGHT_ROOT/$COMFY_QWEN_REPO/qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors" \
  "$INSTALL_ROOT/comfy_models/text_encoders/qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors"
cp "$SCRIPT_DIR/extra_model_paths.yaml" "$SCRIPT_DIR/run_comfy_fp8_control.sh" \
  "$SCRIPT_DIR/run_gb10.sh" "$SCRIPT_DIR/compare_fp8_encoders.py" \
  "$INSTALL_ROOT/harness/"

"$VENV_DIR/bin/python" - <<'PY'
import av, diffusers, huggingface_hub, torch, torchvision, triton, transformers
print("av", av.__version__)
print("diffusers", diffusers.__version__, diffusers.__file__)
print("huggingface_hub", huggingface_hub.__version__)
print("torch", torch.__version__)
print("torchvision", torchvision.__version__)
print("triton", triton.__version__)
print("transformers", transformers.__version__)
assert torch.__version__.startswith("2.11.0")
assert torchvision.__version__.startswith("0.26.0")
assert triton.__version__.startswith("3.6")
assert transformers.__version__ == "4.57.1"
PY

sha256sum \
  "$WEIGHT_ROOT/Comfy-Org/MiniMax-H3/diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors" \
  "$WEIGHT_ROOT/$COMFY_QWEN_REPO/qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors" \
  > "$INSTALL_ROOT/harness/model-sha256.txt"
"$VENV_DIR/bin/python" "$INSTALL_ROOT/harness/compare_fp8_encoders.py" \
  --hf-dir "$WEIGHT_ROOT/Qwen/Qwen3-VL-32B-Instruct-FP8" \
  --comfy-file "$WEIGHT_ROOT/$COMFY_QWEN_REPO/qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors" \
  --output "$INSTALL_ROOT/harness/fp8-encoder-comparison.json" || true

echo "Sol Engine GB10 test lane ready at $INSTALL_ROOT"
