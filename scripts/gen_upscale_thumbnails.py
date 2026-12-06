#!/usr/bin/env python3
"""
gen_upscale_thumbnails.py
为 5 个放大工作流生成 512x288 占位缩略图。
输出到: data/workflows/DGX Spark/<basename>.jpg
同时打印出 wf_meta.json 要更新的 thumbnail 字段值。
"""
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import os

# ── 配置 ────────────────────────────────────────────────────────────────
OUT_DIR = os.path.join(
    os.path.dirname(__file__), "..", "data", "workflows", "DG Spark"
)
# 兼容 DGX Spark (带空格) 真实目录
OUT_DIR = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "data", "workflows", "DGX Spark"
))
W, H = 512, 288
CN_FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
EN_FONT_BOLD = "/System/Library/Fonts/Helvetica.ttc"
EN_FONT_MONO = "/System/Library/Fonts/SFNSMono.ttf"

# ── 5 个工作流的视觉主题 ──────────────────────────────────────────────
THUMBS = [
    {
        "base": "upscale_4x_ultrasharp_v2",
        "label_zh": "4x-UltraSharp V2",
        "label_en": "DAT2 / 4x / Fast",
        "tag": "图片放大",
        "palette": [(94, 92, 230), (180, 120, 240), (255, 255, 255)],  # 紫蓝渐变
    },
    {
        "base": "upscale_real_esrgan_x4plus",
        "label_zh": "RealESRGAN x4plus",
        "label_en": "ESRGAN / 4x / Classic",
        "tag": "图片放大",
        "palette": [(20, 110, 90), (80, 200, 160), (240, 255, 245)],  # 绿色
    },
    {
        "base": "upscale_nomos8k_hat_l",
        "label_zh": "Nomos8k HAT-L",
        "label_en": "HAT / 4x / Realistic",
        "tag": "图片放大",
        "palette": [(0, 130, 180), (80, 200, 220), (240, 250, 255)],  # 青色
    },
    {
        "base": "upscale_foolhardy_remacri",
        "label_zh": "Foolhardy Remacri",
        "label_en": "ESRGAN / 4x / Texture",
        "tag": "图片放大",
        "palette": [(210, 80, 30), (250, 150, 80), (255, 240, 230)],  # 橙红
    },
    {
        "base": "upscale_seedvr2_7b_fp8",
        "label_zh": "SeedVR2 7B FP8",
        "label_en": "Diffusion / 8GB / Sharp",
        "tag": "图片放大",
        "palette": [(50, 35, 12), (200, 140, 40), (255, 230, 180)],  # 暗金
    },
]


def _load_font(path, size, index=0):
    return ImageFont.truetype(path, size, index=index)


def _vertical_gradient(size, top_rgb, mid_rgb, bot_rgb):
    w, h = size
    img = Image.new("RGB", (w, h), top_rgb)
    px = img.load()
    for y in range(h):
        t = y / max(1, h - 1)
        if t < 0.55:
            a = t / 0.55
            r = int(top_rgb[0] * (1 - a) + mid_rgb[0] * a)
            g = int(top_rgb[1] * (1 - a) + mid_rgb[1] * a)
            b = int(top_rgb[2] * (1 - a) + mid_rgb[2] * a)
        else:
            a = (t - 0.55) / 0.45
            r = int(mid_rgb[0] * (1 - a) + bot_rgb[0] * a)
            g = int(mid_rgb[1] * (1 - a) + bot_rgb[1] * a)
            b = int(mid_rgb[2] * (1 - a) + bot_rgb[2] * a)
        for x in range(w):
            px[x, y] = (r, g, b)
    return img


def _draw_grid_overlay(img, color=(255, 255, 255), alpha=40, step=16):
    """弱化网格暗示 4x 像素放大"""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    w, h = img.size
    for x in range(0, w, step):
        d.line([(x, 0), (x, h)], fill=(*color, alpha), width=1)
    for y in range(0, h, step):
        d.line([(0, y), (w, y)], fill=(*color, alpha), width=1)
    img.paste(overlay, (0, 0), overlay)


def _draw_arrow_from_small_to_big(img, color=(255, 255, 255), alpha=180):
    """左下小方块 → 右上大方块，暗示放大 4x"""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    small_box = (28, H - 70, 60, H - 38)         # 32x32
    big_box   = (W - 168, 40, W - 40, 168)       # 128x128
    d.rectangle(small_box, outline=(*color, alpha), width=2)
    d.rectangle(big_box, outline=(*color, alpha), width=2)
    # 连接箭头
    d.line([(60, H - 54), (W - 168, 104)], fill=(*color, alpha), width=2)
    d.polygon(
        [(W - 168, 104), (W - 184, 100), (W - 178, 116)],
        fill=(*color, alpha),
    )
    img.paste(overlay, (0, 0), overlay)


def _draw_corner_tag(img, text, color=(255, 255, 255)):
    """左上角小标签"""
    d = ImageDraw.Draw(img)
    f = _load_font(CN_FONT_PATH, 16, index=2)
    pad = 8
    bbox = d.textbbox((0, 0), text, font=f)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    d.rectangle(
        [(pad - 4, pad - 2), (pad + tw + 8, pad + th + 4)],
        fill=(0, 0, 0, 120),
    )
    d.text((pad, pad), text, fill=color, font=f)


def render(spec):
    top, mid, light = spec["palette"]
    img = _vertical_gradient((W, H), top, mid, light)
    _draw_grid_overlay(img, color=(255, 255, 255), alpha=28, step=24)
    _draw_arrow_from_small_to_big(img, color=(255, 255, 255), alpha=140)

    d = ImageDraw.Draw(img)

    # 中间主标题（中文）
    f_zh_big = _load_font(CN_FONT_PATH, 38, index=2)
    label = spec["label_zh"]
    bbox = d.textbbox((0, 0), label, font=f_zh_big)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (W - tw) // 2
    ty = int(H * 0.40) - th // 2
    # 阴影
    d.text((tx + 2, ty + 2), label, fill=(0, 0, 0, 110), font=f_zh_big)
    d.text((tx, ty), label, fill=(255, 255, 255), font=f_zh_big)

    # 副标题（英文 / 标签）
    f_en = _load_font(EN_FONT_BOLD, 18, index=1)
    sub = spec["label_en"]
    bbox2 = d.textbbox((0, 0), sub, font=f_en)
    sw = bbox2[2] - bbox2[0]
    sx = (W - sw) // 2
    sy = ty + th + 12
    d.text((sx, sy), sub, fill=(255, 255, 255, 220), font=f_en)

    # 角落小标签
    _draw_corner_tag(img, spec["tag"])

    # 底部细字 (water mark 风格)
    f_mono = _load_font(EN_FONT_MONO, 12, index=0)
    d.text((W - 130, H - 22), "ez-comfyui v4.13.0", fill=(255, 255, 255, 180), font=f_mono)

    return img


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print(f"==> 输出目录: {OUT_DIR}\n")
    updates = []
    for spec in THUMBS:
        img = render(spec)
        out_path = os.path.join(OUT_DIR, spec["base"] + ".jpg")
        img = img.convert("RGB")  # JPEG 不支持 alpha
        img.save(out_path, "JPEG", quality=88, optimize=True)
        rel = f"DGX Spark/{spec['base']}.jpg"
        updates.append((spec["base"], rel))
        size = os.path.getsize(out_path)
        print(f"[ok ] {out_path}  ({size} bytes)  thumbnail='{rel}'")
    print()
    print("=== wf_meta.json 中要更新的 thumbnail 字段 ===")
    for base, rel in updates:
        print(f'  "{base}.json": ..., "thumbnail": "{rel}", ...')


if __name__ == "__main__":
    main()
