#!/usr/bin/env bash
# Run one pinned Sol Engine arm. Stop the ComfyUI H3 service first.
set -euo pipefail

INSTALL_ROOT="${SOL_H3_ROOT:-/home/sjcta/software/Sol-Engine-H3}"
ARM="${1:-gb10_fullopt}"
shift || true
case "$ARM" in
  gb10_baseline|gb10_kernel|gb10_kernel_sol|gb10_cache|gb10_fullopt) ;;
  *) echo "Unknown arm: $ARM" >&2; exit 2 ;;
esac

REPO_DIR="$INSTALL_ROOT/Sana"
export HF_HOME="$INSTALL_ROOT/weights"
export H3_MODEL_ROOT="$HF_HOME/MiniMaxAI/MiniMax-H3"
export H3_QWEN_FP8="$HF_HOME/Qwen/Qwen3-VL-32B-Instruct-FP8"
export H3_DIT_CHECKPOINT="$HF_HOME/Comfy-Org/MiniMax-H3/diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors"
export H3_DIFFUSERS_SRC="$REPO_DIR/models/minimax_h3/GB10/diffusers_src/src"
export PYTHON_BIN="$INSTALL_ROOT/venv/bin/python"
export HF_HUB_OFFLINE=1

exec "$PYTHON_BIN" "$REPO_DIR/scripts/run.py" \
  "$REPO_DIR/config/minimax_h3/${ARM}.toml" \
  --set "PYTHON_BIN=$PYTHON_BIN" \
  --set "HF_HOME=$HF_HOME" \
  "$@"
