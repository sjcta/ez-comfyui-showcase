#!/usr/bin/env bash
set -euo pipefail

model_root=/home/sjcta/software/ComfyUI-Project/ComfyUI/models
benny_revision=d709b8347b271b60164c45f8901d238c29d40abf
mirror_revision=70efb4803248da336ddbc1ff9c7d7a94e7e0b57f
iclora_revision=f246c0865f5214499a12b72d47464ac8f4f54bee

download_verified() {
    local url=$1
    local target=$2
    local expected=$3
    local part="${target}.part"
    mkdir -p "$(dirname "$target")"
    if [ -f "$target" ] && printf '%s  %s\n' "$expected" "$target" | sha256sum -c -; then
        return 0
    fi
    curl -L --fail --retry 12 --retry-delay 3 --continue-at - --output "$part" "$url"
    printf '%s  %s\n' "$expected" "$part" | sha256sum -c -
    mv "$part" "$target"
}

download_verified \
    "https://huggingface.co/BennyDaBall/LTX-2.5-22b-distilled-nvfp4-comfy/resolve/${benny_revision}/ltx-2.5-22b-distilled-transformer-nvfp4-comfy.safetensors" \
    "$model_root/diffusion_models/ltx-2.5-22b-distilled-transformer-nvfp4-comfy.safetensors" \
    2f3599d1adf22fc4c4a5bb9328cb42d64f449ed78dce5f47a16f098481bdee74

download_verified \
    "https://huggingface.co/dummy9996/LTX-2.5-22b-ungate/resolve/${mirror_revision}/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors" \
    "$model_root/text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors" \
    09a89e084de1a149c3de60cfe9dfd3e5161967eb09eea39e806fcdeffdd568de

download_verified \
    "https://huggingface.co/dummy9996/LTX-2.5-22b-ungate/resolve/${mirror_revision}/ltx-2.5-video-vae-conv-bf16.safetensors" \
    "$model_root/vae/ltx-2.5-video-vae-conv-bf16.safetensors" \
    685b06ee3d9b2039647698fc4ea33175112462fc374e2777312c907897dfce8d

download_verified \
    "https://huggingface.co/dummy9996/LTX-2.5-22b-ungate/resolve/${mirror_revision}/ltx-2.5-audio-vae-bf16.safetensors" \
    "$model_root/vae/ltx-2.5-audio-vae-bf16.safetensors" \
    c52733d37f6a7fb7949c3dc0fb468c6cb2169e4d836983a73babb9f0d54837a5

download_verified \
    "https://huggingface.co/dummy9996/LTX-2.5-22b-ungate/resolve/${mirror_revision}/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors" \
    "$model_root/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors" \
    eb5a71fe4068ee87ccdb1c3aa635e547ca76bd2d30ae20ae889f2c325c0677e8

download_verified \
    "https://huggingface.co/Comfy-Org/ltx-2.3/resolve/${iclora_revision}/split_files/loras/ltx-2.3-22b-ic-lora-ingredients-0.9.safetensors" \
    "$model_root/loras/ltx-2.3-22b-ic-lora-ingredients-0.9.safetensors" \
    515e4e139001ac6282357a5b35372e42e98b3affd5fcc886a52242abeed19559
