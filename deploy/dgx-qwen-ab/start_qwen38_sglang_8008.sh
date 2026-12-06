#!/usr/bin/env bash
set -euo pipefail

PORT="${QWEN38_SGLANG_PORT:-8008}"
RUNTIME_DIR="${QWEN38_SGLANG_RUNTIME_DIR:-/home/sjcta/software/dgx-spark-qwen38-8008}"
HF_CACHE="${QWEN38_SGLANG_HF_CACHE:-/home/sjcta/.cache/huggingface}"

die() {
  printf 'qwen38-sglang-8008: %s\n' "$*" >&2
  exit 1
}

[ -x "$RUNTIME_DIR/run.sh" ] || die "missing runtime: $RUNTIME_DIR/run.sh"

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

exec env PORT="$PORT" HF_CACHE="$HF_CACHE" "$RUNTIME_DIR/run.sh"
