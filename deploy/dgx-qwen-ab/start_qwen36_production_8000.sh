#!/usr/bin/env bash
set -euo pipefail

PORT="${QWEN36_PRODUCTION_PORT:-8000}"
CONTAINER="${QWEN36_PRODUCTION_CONTAINER:-qwen36-gguf-llm}"
MODEL_DIR="${QWEN36_PRODUCTION_MODEL_DIR:-/home/sjcta/models/qwen36-gguf/model}"
KEY_FILE="${QWEN36_PRODUCTION_KEY_FILE:-/home/sjcta/.config/qwen-ab/qwen38-llamacpp.key}"
IMAGE="${QWEN36_PRODUCTION_IMAGE:-ghcr.io/ggml-org/llama.cpp@sha256:0814ef4500c03650b84f25bfe3c928f9050e28f2cae26a3167938756a228eebe}"

MODEL_FILE="$MODEL_DIR/Qwen3.6-35B-A3B-uncensored-heretic-Native-MTP-Preserved-Q4_K_M.gguf"
MMPROJ_FILE="$MODEL_DIR/Qwen3.6-35B-A3B-mmproj-BF16.gguf"

die() {
  printf 'qwen36-production-8000: %s\n' "$*" >&2
  exit 1
}

[ -s "$MODEL_FILE" ] || die "missing model: $MODEL_FILE"
[ -s "$MMPROJ_FILE" ] || die "missing vision projector: $MMPROJ_FILE"
[ -s "$KEY_FILE" ] || die "missing API key file: $KEY_FILE"

if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
  die "container already exists: $CONTAINER"
fi
if ss -tlnH | awk '{print $4}' | grep -q ":${PORT}$"; then
  die "port $PORT is already in use"
fi

for comfy_port in 8189 8190 8191 8192 8193 8194; do
  queue_json="$(curl -fsS --max-time 2 "http://127.0.0.1:${comfy_port}/queue" 2>/dev/null || true)"
  [ -z "$queue_json" ] && continue
  active="$(printf '%s' "$queue_json" | jq -r '(.queue_running | length) + (.queue_pending | length)' 2>/dev/null || echo invalid)"
  [ "$active" = "invalid" ] && die "invalid queue response from ComfyUI port $comfy_port"
  [ "$active" = "0" ] || die "ComfyUI port $comfy_port has $active active or pending task(s)"
done

ui_config='{"systemMessage":"Never guess the current date or time. For relative time expressions such as today, now, this week, latest, or recent, call get_datetime first and wait for it to complete. Interpret the result in Asia/Shanghai (UTC+8), convert the request to an explicit absolute date/time range, and only then call search tools such as Exa. In the final answer, include absolute dates and the timezone."}'

exec docker run -d --name "$CONTAINER" --gpus all \
  --restart unless-stopped \
  --memory 80g --memory-swap 80g \
  -p "${PORT}:${PORT}" \
  -v "$MODEL_DIR":/models:ro \
  -v /usr/share/zoneinfo/Asia/Shanghai:/etc/localtime:ro \
  --health-cmd "curl -f http://127.0.0.1:${PORT}/health || exit 1" \
  --health-interval 30s --health-timeout 10s --health-start-period 90s --health-retries 3 \
  --label ez.qwen.role=production \
  --label ez.qwen.model=qwen36 \
  "$IMAGE" \
    -m "/models/$(basename "$MODEL_FILE")" \
    --mmproj "/models/$(basename "$MMPROJ_FILE")" \
    --host 0.0.0.0 --port "$PORT" --alias qwen36 \
    --ctx-size 65536 --n-gpu-layers 99 --parallel 1 \
    --jinja --flash-attn auto --mmproj-offload \
    --api-key "$(cat "$KEY_FILE")" \
    --tools get_datetime --ui-config "$ui_config"
