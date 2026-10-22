#!/usr/bin/env bash
set -euo pipefail

PORT="${QWEN36_AB_PORT:-8009}"
MODEL_DIR="${QWEN36_AB_MODEL_DIR:-/home/sjcta/models/qwen36-gguf/model}"
KEY_FILE="${QWEN36_AB_KEY_FILE:-/home/sjcta/.config/qwen-ab/qwen38-llamacpp.key}"
IMAGE="${QWEN36_AB_IMAGE:-ghcr.io/ggml-org/llama.cpp:server-cuda}"

MODEL_FILE="$MODEL_DIR/Qwen3.6-35B-A3B-uncensored-heretic-Native-MTP-Preserved-Q4_K_M.gguf"
MMPROJ_FILE="$MODEL_DIR/Qwen3.6-35B-A3B-mmproj-BF16.gguf"

die() {
  printf 'qwen36-llamacpp-8009: %s\n' "$*" >&2
  exit 1
}

[ -s "$MODEL_FILE" ] || die "missing model: $MODEL_FILE"
[ -s "$MMPROJ_FILE" ] || die "missing vision projector: $MMPROJ_FILE"
[ -s "$KEY_FILE" ] || die "missing API key file: $KEY_FILE"

if ss -tlnH | awk '{print $4}' | grep -q ":${PORT}$"; then
  die "port $PORT is already in use"
fi

if docker ps --format '{{.Names}}' | grep -qx 'qwen36-gguf-llm'; then
  die "production qwen36-gguf-llm is still running; rotate engines before starting this service"
fi

for comfy_port in 8189 8190 8191 8192 8193 8194; do
  queue_json="$(curl -fsS --max-time 2 "http://127.0.0.1:${comfy_port}/queue" 2>/dev/null || true)"
  [ -z "$queue_json" ] && continue
  active="$(printf '%s' "$queue_json" | jq -r '(.queue_running | length) + (.queue_pending | length)' 2>/dev/null || echo invalid)"
  [ "$active" = "invalid" ] && die "invalid queue response from ComfyUI port $comfy_port"
  [ "$active" = "0" ] || die "ComfyUI port $comfy_port has $active active or pending task(s)"
done

exec docker run --rm --name qwen36-llamacpp-ab --gpus all --network host \
  --memory 80g --memory-swap 80g \
  -v "$MODEL_DIR":/models:ro \
  "$IMAGE" \
    -m "/models/$(basename "$MODEL_FILE")" \
    --mmproj "/models/$(basename "$MMPROJ_FILE")" \
    --host 0.0.0.0 --port "$PORT" --alias qwen36-ab \
    --ctx-size 65536 --n-gpu-layers 99 --parallel 1 \
    --jinja --flash-attn auto --mmproj-offload \
    --api-key "$(cat "$KEY_FILE")"
