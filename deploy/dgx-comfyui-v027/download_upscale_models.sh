#!/usr/bin/env bash
# download_upscale_models.sh
# 一次性拉取 ez-comfyui 放大工作流所需的全部 5 个模型。
# 目标实例: DGX Spark 上的 v027 ComfyUI (A:8190 / B:8189)
# 路径基准: /home/sjcta/software/ComfyUI-Project/ComfyUI/models
# 用法: 在 DGX Spark 上直接执行本脚本。
#   bash download_upscale_models.sh            # 下载 + 校验全部
#   bash download_upscale_models.sh 4x-ultrasharp  # 只下载某个 tag
set -euo pipefail

model_root=/home/sjcta/software/ComfyUI-Project/ComfyUI/models
declare -A sha_map=(
    ["ultrasharp"]="2b5db674aa8f3864a696dccd1d07d7cc0500fbf220f35044cd30eee9a7f971a7"
    ["real_esrgan"]="4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1"
    ["nomos_hat"]="ff7413cf954fe2812391da47c8365dcff0a9437d0581fbd1a3f21d37f4c43773"
    ["foolhardy"]="ac3e6cc5b5740c308e7f1f484da7030ae5bd0c1d33433cffcefc42e03704a036"
    # LFS OID of numz/SeedVR2_comfyUI seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors (8.24 GB)
    ["seedvr2_7b_fp8"]="4261d18fd9c331f4c8f14b475c9148bd8c3f1512240ace55fe31a179e0a960b0"
)

# 体积门槛 + 提示信息 (单位: bytes, 实际文件大小 = 8.24 GB 但 GPU 推荐模型精度)
declare -A min_size=(
    ["ultrasharp"]=100000000        # ~140MB
    ["real_esrgan"]=60000000        # ~64MB
    ["nomos_hat"]=100000000         # ~166MB
    ["foolhardy"]=50000000          # ~67MB
    ["seedvr2_7b_fp8"]=8000000000   # ~8GB
)

download_verified() {
    local url=$1
    local target=$2
    local expected=$3
    local tag=$4
    local part="${target}.part"
    mkdir -p "$(dirname "$target")"

    if [ -f "$target" ]; then
        local actual
        actual=$(sha256sum "$target" | awk '{print $1}')
        if [ "$actual" = "$expected" ]; then
            echo "[skip] $tag  (sha256 matched: $target)"
            return 0
        fi
        local mismatch="${target}.mismatch-${actual:0:12}"
        echo "[retry] $tag  sha256 不匹配，旧文件保留为: $mismatch"
        mv "$target" "$mismatch"
    fi

    echo "[get  ] $tag  $url"
    curl -L --fail --retry 12 --retry-delay 3 --continue-at - --output "$part" "$url"

    printf '%s  %s\n' "$expected" "$part" | sha256sum -c -
    mv "$part" "$target"
    echo "[done ] $tag  $target"
}

post_check_size() {
    local target=$1
    local tag=$2
    local min=${min_size[$tag]:-0}
    if [ "$min" -gt 0 ] && [ -f "$target" ]; then
        local size
        size=$(stat -c %s "$target" 2>/dev/null || stat -f %z "$target")
        if [ "$size" -lt "$min" ]; then
            echo "[warn ] $tag 体积异常: $size bytes (期望 >= $min)" >&2
            return 1
        fi
        echo "[size ] $tag  $size bytes"
    fi
    return 0
}

fetch_ultrasharp() {
    download_verified \
        "https://huggingface.co/Kim2091/UltraSharpV2/resolve/main/4x-UltraSharpV2.safetensors" \
        "$model_root/upscale_models/4x-UltraSharpV2.safetensors" \
        "${sha_map[ultrasharp]}" \
        "ultrasharp"
}

fetch_real_esrgan() {
    download_verified \
        "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth" \
        "$model_root/upscale_models/RealESRGAN_x4plus.pth" \
        "${sha_map[real_esrgan]}" \
        "real_esrgan"
}

fetch_nomos_hat() {
    download_verified \
        "https://huggingface.co/notkenski/upscalers/resolve/main/4xNomos8kHAT-L_otf.pth" \
        "$model_root/upscale_models/4xNomos8kHAT-L_otf.pth" \
        "${sha_map[nomos_hat]}" \
        "nomos_hat"
}

fetch_foolhardy() {
    download_verified \
        "https://huggingface.co/AshtakaOOf/safetensored-upscalers/resolve/main/esrgan/4x_foolhardy_Remacri.safetensors" \
        "$model_root/upscale_models/4x_foolhardy_Remacri.safetensors" \
        "${sha_map[foolhardy]}" \
        "foolhardy"
}

# numz/SeedVR2_comfyUI 仓库实际提供 7B FP8 sharp 版本（8.24 GB），
# 与现有 7B GGUF Q4 sharp 命名一致，社区反映"sharp" 版本细节更锐。
fetch_seedvr2_7b_fp8() {
    download_verified \
        "https://huggingface.co/numz/SeedVR2_comfyUI/resolve/main/seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors" \
        "$model_root/SEEDVR2/seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors" \
        "${sha_map[seedvr2_7b_fp8]}" \
        "seedvr2_7b_fp8"
}

# 主流程
only="${1:-all}"
echo "==> 模型根目录: $model_root"
echo "==> 选择: $only"

case "$only" in
    all)              fetch_ultrasharp; post_check_size "$model_root/upscale_models/4x-UltraSharpV2.safetensors" ultrasharp
                      fetch_real_esrgan; post_check_size "$model_root/upscale_models/RealESRGAN_x4plus.pth" real_esrgan
                      fetch_nomos_hat;  post_check_size "$model_root/upscale_models/4xNomos8kHAT-L_otf.pth" nomos_hat
                      fetch_foolhardy;  post_check_size "$model_root/upscale_models/4x_foolhardy_Remacri.safetensors" foolhardy
                      fetch_seedvr2_7b_fp8; post_check_size "$model_root/SEEDVR2/seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors" seedvr2_7b_fp8 ;;
    4x-ultrasharp)    fetch_ultrasharp; post_check_size "$model_root/upscale_models/4x-UltraSharpV2.safetensors" ultrasharp ;;
    real-esrgan)      fetch_real_esrgan; post_check_size "$model_root/upscale_models/RealESRGAN_x4plus.pth" real_esrgan ;;
    nomos-hat)        fetch_nomos_hat;  post_check_size "$model_root/upscale_models/4xNomos8kHAT-L_otf.pth" nomos_hat ;;
    foolhardy)        fetch_foolhardy;  post_check_size "$model_root/upscale_models/4x_foolhardy_Remacri.safetensors" foolhardy ;;
    seedvr2-7b-fp8)   fetch_seedvr2_7b_fp8; post_check_size "$model_root/SEEDVR2/seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors" seedvr2_7b_fp8 ;;
    *) echo "Unknown target: $only" >&2; exit 2 ;;
esac

echo "==> 完成"
