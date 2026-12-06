#!/usr/bin/env bash
set -euo pipefail

PORT="${QWEN38_UNCENSORED_PORT:-8009}"
CONTAINER="${QWEN38_UNCENSORED_CONTAINER:-qwen38-uncensored-llm}"
MODEL_DIR="${QWEN38_UNCENSORED_MODEL_DIR:-/home/sjcta/models/qwen38-q4km-uncensored-test}"
KEY_FILE="${QWEN38_UNCENSORED_KEY_FILE:-/home/sjcta/.config/qwen-ab/qwen38-llamacpp.key}"
IMAGE="${QWEN38_UNCENSORED_IMAGE:-ghcr.io/ggml-org/llama.cpp@sha256:0814ef4500c03650b84f25bfe3c928f9050e28f2cae26a3167938756a228eebe}"
QUEUE_WAIT_TIMEOUT="${QWEN38_UNCENSORED_QUEUE_WAIT_TIMEOUT:-3600}"

MODEL_FILE="$MODEL_DIR/Qwen3.8-27B-Uncensored-Q4_K_M.gguf"
MMPROJ_FILE="$MODEL_DIR/Qwen3.8-27B-Uncensored-vision-f16.gguf"

die() {
  printf 'qwen38-uncensored-8009: %s\n' "$*" >&2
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

waited=0
while :; do
  busy=0
  for comfy_port in 8189 8190 8191 8192 8193 8194; do
    queue_json="$(curl -fsS --max-time 2 "http://127.0.0.1:${comfy_port}/queue" 2>/dev/null || true)"
    if [ -z "$queue_json" ]; then
      if [ "$comfy_port" = "8193" ]; then
        if systemctl --user is-active --quiet comfyui-h3.service; then
          busy=1
          printf 'qwen38-uncensored-8009: waiting for active H3 port 8193 queue probe\n' >&2
        fi
      fi
      continue
    fi
    active="$(printf '%s' "$queue_json" | jq -r '(.queue_running | length) + (.queue_pending | length)' 2>/dev/null || echo invalid)"
    [ "$active" = "invalid" ] && die "invalid queue response from ComfyUI port $comfy_port"
    if [ "$active" != "0" ]; then
      busy=1
      printf 'qwen38-uncensored-8009: waiting for ComfyUI port %s (%s active or pending)\n' "$comfy_port" "$active" >&2
    fi
  done
  [ "$busy" = "0" ] && break
  [ "$waited" -ge "$QUEUE_WAIT_TIMEOUT" ] && die "ComfyUI queues did not become idle within ${QUEUE_WAIT_TIMEOUT}s"
  sleep 15
  waited=$((waited + 15))
done

# H3 is a separate ComfyUI lane. Once its queue is confirmed idle, release
# only its model cache so the secondary LLM can coexist with qwen36 without
# competing with a resident video model. The H3 service itself stays up.
if curl -fsS --max-time 5 -X POST \
    -H 'Content-Type: application/json' \
    -d '{"unload_models":true,"free_memory":true}' \
    http://127.0.0.1:8193/free >/dev/null 2>&1; then
  sleep 5
fi

ui_config='{"systemMessage":"Never guess the current date or time. For relative time expressions such as today, now, this week, latest, or recent, call get_datetime first and wait for it to complete. Interpret the result in Asia/Shanghai (UTC+8), convert the request to an explicit absolute date/time range, and only then call search tools such as Exa. In the final answer, include absolute dates and the timezone."}'

exec docker run --rm --name "$CONTAINER" --gpus all \
  --memory 48g --memory-swap 48g \
  -p "${PORT}:${PORT}" \
  -v "$MODEL_DIR":/models:ro \
  -v /usr/share/zoneinfo/Asia/Shanghai:/etc/localtime:ro \
  --health-cmd "curl -f http://127.0.0.1:${PORT}/health || exit 1" \
  --health-interval 30s --health-timeout 10s --health-start-period 90s --health-retries 3 \
  --label ez.qwen.role=secondary \
  --label ez.qwen.model=qwen38-uncensored \
  "$IMAGE" \
    -m "/models/$(basename "$MODEL_FILE")" \
    --mmproj "/models/$(basename "$MMPROJ_FILE")" \
    --host 0.0.0.0 --port "$PORT" --alias qwen38 \
    --ctx-size 65536 --n-gpu-layers 99 --parallel 1 \
    --jinja --flash-attn auto --mmproj-offload \
    --api-key "$(cat "$KEY_FILE")" \
    --tools get_datetime --ui-config "$ui_config"
