#!/usr/bin/env bash
set -euo pipefail

prod="${1:-/home/sjcta/software/ComfyUI-Project/ComfyUI}"
stage="${2:-/home/sjcta/software/ComfyUI-Project/ComfyUI-v0.27.0-staging}"

for path in "$prod" "$stage"; do
    if [[ ! -d "$path/.git" ]]; then
        echo "missing git checkout: $path" >&2
        exit 1
    fi
done

echo "production=$(git -C "$prod" describe --tags --always --dirty)"
echo "staging=$(git -C "$stage" describe --tags --always --dirty)"

if [[ "$(git -C "$stage" describe --tags --exact-match 2>/dev/null || true)" != "v0.27.0" ]]; then
    echo "staging is not pinned to v0.27.0" >&2
    exit 1
fi

if [[ -n "$(git -C "$stage" status --porcelain)" ]]; then
    echo "staging checkout is dirty" >&2
    git -C "$stage" status --short
    exit 1
fi

required_symbols=(
    "class SCAIL2WanModel"
    "class WAN21_SCAIL2"
    "node_id=\"WanSCAILToVideo\""
    "node_id=\"SCAIL2ColoredMask\""
    "node_id=\"TextEncodeBooguEdit\""
    "class Krea2"
)

for symbol in "${required_symbols[@]}"; do
    if ! grep -R -q --exclude-dir=.git --exclude-dir=__pycache__ "$symbol" \
        "$stage/comfy" "$stage/comfy_extras"; then
        echo "missing upstream symbol: $symbol" >&2
        exit 1
    fi
done

echo "native SCAIL2/Boogu/Krea2 symbols: ok"
echo "production tracked core changes:"
git -C "$prod" diff --numstat -- comfy comfy_extras nodes.py
echo "staging gate: ok"
