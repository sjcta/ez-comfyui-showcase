"""Deterministic character-card layout and composition utilities."""

from __future__ import annotations

import json
import textwrap
import copy
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_LAYOUT_PATH = PACKAGE_DIR / "character_card_layout.json"


def load_layout(path: str | Path | None = None) -> dict[str, Any]:
    layout_path = Path(path) if path else DEFAULT_LAYOUT_PATH
    with layout_path.open("r", encoding="utf-8") as handle:
        spec = json.load(handle)
    validate_layout(spec)
    return spec


def validate_layout(spec: Mapping[str, Any]) -> None:
    canvas = spec.get("canvas")
    if not isinstance(canvas, Mapping):
        raise ValueError("layout.canvas must be an object")
    width = int(canvas.get("width", 0))
    height = int(canvas.get("height", 0))
    if width <= 0 or height <= 0:
        raise ValueError("layout canvas width and height must be positive")

    slots = spec.get("slots")
    if not isinstance(slots, list) or not slots:
        raise ValueError("layout.slots must be a non-empty list")
    names: set[str] = set()
    for slot in slots:
        if not isinstance(slot, Mapping):
            raise ValueError("each layout slot must be an object")
        name = str(slot.get("name", "")).strip()
        if not name or name in names:
            raise ValueError(f"layout slot name is empty or duplicated: {name!r}")
        names.add(name)
        x, y, w, h = (int(slot.get(key, 0)) for key in ("x", "y", "w", "h"))
        if min(x, y) < 0 or min(w, h) <= 0:
            raise ValueError(f"layout slot {name!r} has invalid geometry")
        if x + w > width or y + h > height:
            raise ValueError(f"layout slot {name!r} exceeds the canvas")


def resolve_layout_for_content(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Expand the palette row and canvas to the rendered content size."""
    resolved = copy.deepcopy(dict(spec))
    canvas = resolved.setdefault("canvas", {})
    if not bool(canvas.get("auto_height", False)):
        return resolved

    width = int(canvas.get("width", 0))
    scale = max(0.5, width / 2048.0)
    gap = round(40 * scale)
    slots = resolved.get("slots") or []
    palette_slots = [slot for slot in slots if str(slot.get("kind", "image")) == "palette"]
    if not palette_slots:
        return resolved

    content_bottom = max(
        (
            int(slot.get("y", 0)) + int(slot.get("h", 0))
            for slot in slots
            if str(slot.get("kind", "image")) not in {"palette", "notes"}
        ),
        default=0,
    )
    minimum_palette_height = round(300 * scale)
    for palette in palette_slots:
        palette["y"] = max(int(palette.get("y", 0)), content_bottom + gap)
        palette["h"] = max(int(palette.get("h", 0)), minimum_palette_height)
        canvas["height"] = max(
            int(canvas.get("height", 0)),
            int(palette["y"]) + int(palette["h"]) + gap,
        )
    return resolved


def _color(value: Any, fallback: str) -> str:
    text = str(value or fallback).strip()
    return text if text.startswith("#") and len(text) in {4, 7, 9} else fallback


def cover_crop(image: Image.Image, width: int, height: int, focal_y: float = 0.5) -> Image.Image:
    """Resize and crop an image like CSS object-fit: cover."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    src_w, src_h = image.size
    if src_w <= 0 or src_h <= 0:
        raise ValueError("source image has invalid dimensions")
    scale = max(width / src_w, height / src_h)
    resized_w = max(width, round(src_w * scale))
    resized_h = max(height, round(src_h * scale))
    image = image.resize((resized_w, resized_h), Image.Resampling.LANCZOS)
    left = (resized_w - width) // 2
    focal_y = min(1.0, max(0.0, float(focal_y)))
    top = round((resized_h - height) * focal_y)
    top = min(max(0, top), resized_h - height)
    return image.crop((left, top, left + width, top + height))


def contain_fit(
    image: Image.Image,
    width: int,
    height: int,
    background: str = "#FFFFFF",
) -> Image.Image:
    """Resize an image like CSS object-fit: contain without cropping the subject."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    src_w, src_h = image.size
    if src_w <= 0 or src_h <= 0:
        raise ValueError("source image has invalid dimensions")
    scale = min(width / src_w, height / src_h)
    resized_w = max(1, round(src_w * scale))
    resized_h = max(1, round(src_h * scale))
    image = image.resize((resized_w, resized_h), Image.Resampling.LANCZOS)
    frame = Image.new("RGB", (width, height), background)
    frame.paste(image, ((width - resized_w) // 2, (height - resized_h) // 2))
    return frame


def detect_subject_bbox(
    image: Image.Image,
    *,
    background_tolerance: float = 28.0,
    min_projection_fraction: float = 0.004,
) -> tuple[int, int, int, int] | None:
    """Estimate a foreground box from the median border color.

    Character-card prompts require a plain studio background. When that contract is
    met this removes only outer background; with a complex background the mask tends
    to cover the whole image and therefore safely falls back to a normal contain fit.
    """
    image = ImageOps.exif_transpose(image).convert("RGB")
    array = np.asarray(image, dtype=np.float32)
    height, width = array.shape[:2]
    if width < 4 or height < 4:
        return None
    border = np.concatenate((array[0], array[-1], array[:, 0], array[:, -1]), axis=0)
    background = np.median(border, axis=0)
    distance = np.linalg.norm(array - background, axis=2)
    foreground = distance >= max(1.0, float(background_tolerance))

    row_threshold = max(2, round(width * float(min_projection_fraction)))
    column_threshold = max(2, round(height * float(min_projection_fraction)))
    rows = np.flatnonzero(foreground.sum(axis=1) >= row_threshold)
    columns = np.flatnonzero(foreground.sum(axis=0) >= column_threshold)
    if rows.size == 0 or columns.size == 0:
        return None
    left, right = int(columns[0]), int(columns[-1]) + 1
    top, bottom = int(rows[0]), int(rows[-1]) + 1
    if (right - left) * (bottom - top) < width * height * 0.01:
        return None
    return left, top, right, bottom


def subject_contain_fit(
    image: Image.Image,
    width: int,
    height: int,
    *,
    background: str = "#FFFFFF",
    padding: float = 0.06,
    background_tolerance: float = 28.0,
) -> Image.Image:
    """Trim plain outer background, preserve the complete subject, then contain-fit."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    bbox = detect_subject_bbox(image, background_tolerance=background_tolerance)
    if bbox is None:
        return contain_fit(image, width, height, background=background)
    left, top, right, bottom = bbox
    pad_x = round((right - left) * max(0.0, float(padding)))
    pad_y = round((bottom - top) * max(0.0, float(padding)))
    left = max(0, left - pad_x)
    top = max(0, top - pad_y)
    right = min(image.width, right + pad_x)
    bottom = min(image.height, bottom + pad_y)
    return contain_fit(image.crop((left, top, right, bottom)), width, height, background=background)


def face_closeup_fit(
    image: Image.Image,
    width: int,
    height: int,
    *,
    background: str = "#FFFFFF",
    background_tolerance: float = 28.0,
) -> Image.Image:
    """Frame the upper facial region in a head-only portrait slot.

    The generation prompt is the primary constraint. This framing is a second
    guard for older outputs that still include a chest or torso: it keeps the
    top of the detected subject and crops before fitting to the portrait cell.
    """
    image = ImageOps.exif_transpose(image).convert("RGB")
    bbox = detect_subject_bbox(image, background_tolerance=background_tolerance)
    if bbox is None:
        left, top, right, bottom = 0, 0, image.width, image.height
    else:
        left, top, right, bottom = bbox
    subject_height = max(1, bottom - top)
    crop_top = max(0, top - round(subject_height * 0.04))
    crop_bottom = min(image.height, top + max(1, round(subject_height * 0.76)))
    crop_height = max(1, crop_bottom - crop_top)
    target_ratio = max(0.01, width / max(1, height))
    crop_width = min(image.width, max(1, round(crop_height * target_ratio)))
    center_x = (left + right) // 2
    crop_left = min(max(0, center_x - crop_width // 2), max(0, image.width - crop_width))
    crop = image.crop((crop_left, crop_top, crop_left + crop_width, crop_bottom))
    return contain_fit(crop, width, height, background=background)


def margin_subject_contain_fit(
    image: Image.Image,
    width: int,
    height: int,
    *,
    margin_px: int = 0,
    background: str = "#FFFFFF",
    padding: float = 0.06,
    background_tolerance: float = 28.0,
) -> Image.Image:
    """Contain-fit an image inside a deterministic white safety margin."""
    margin = max(0, int(margin_px))
    margin = min(margin, max(0, (width - 1) // 2), max(0, (height - 1) // 2))
    inner_width = max(1, width - margin * 2)
    inner_height = max(1, height - margin * 2)
    fitted = subject_contain_fit(
        image,
        inner_width,
        inner_height,
        background=background,
        padding=padding,
        background_tolerance=background_tolerance,
    )
    frame = Image.new("RGB", (width, height), background)
    frame.paste(fitted, (margin, margin))
    return frame


def build_layout_report(
    spec: Mapping[str, Any], images: Mapping[str, Image.Image | str | Path | None]
) -> dict[str, Any]:
    """Return deterministic crop/occupancy diagnostics for post-generation QA."""
    spec = resolve_layout_for_content(spec)
    validate_layout(spec)
    report: dict[str, Any] = {"canvas": dict(spec["canvas"]), "slots": {}, "warnings": []}
    for slot in spec["slots"]:
        if str(slot.get("kind", "image")) in {"notes", "palette"}:
            continue
        name = str(slot["name"])
        source = images.get(name)
        if isinstance(source, (str, Path)):
            source_path = Path(source)
            source = Image.open(source_path) if source_path.is_file() else None
        if source is None:
            report["warnings"].append(f"{name}: image missing")
            continue
        source = ImageOps.exif_transpose(source).convert("RGB")
        bbox = detect_subject_bbox(
            source, background_tolerance=float(slot.get("background_tolerance", 28.0))
        )
        if bbox is None:
            report["slots"][name] = {"source_size": list(source.size), "subject_bbox": None}
            continue
        left, top, right, bottom = bbox
        margins = {
            "left": round(left / source.width, 4),
            "top": round(top / source.height, 4),
            "right": round((source.width - right) / source.width, 4),
            "bottom": round((source.height - bottom) / source.height, 4),
        }
        report["slots"][name] = {
            "source_size": list(source.size),
            "subject_bbox": [left, top, right, bottom],
            "margins": margins,
        }
        if min(margins.values()) < 0.01:
            report["warnings"].append(f"{name}: detected subject touches a source edge")
    return report


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _fit_text(draw: ImageDraw.ImageDraw, text: str, width: int, font: ImageFont.ImageFont) -> list[str]:
    text = str(text or "").strip()
    if not text:
        return []
    lines: list[str] = []
    for paragraph in text.splitlines() or [text]:
        current = ""
        for char in paragraph:
            candidate = current + char
            if current and draw.textbbox((0, 0), candidate, font=font)[2] > width:
                lines.append(current)
                current = char
            else:
                current = candidate
        if current:
            lines.append(current)
    return lines


def _placeholder(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    label: str,
    colors: Mapping[str, Any],
    *,
    scale: float = 1.0,
) -> None:
    radius = max(1, round(12 * scale))
    outline_width = max(1, round(2 * scale))
    spacing = max(1, round(8 * scale))
    draw.rounded_rectangle(
        box,
        radius=radius,
        fill=_color(colors.get("placeholder"), "#F3F4F6"),
        outline=_color(colors.get("border"), "#D1D5DB"),
        width=outline_width,
    )
    x1, y1, x2, y2 = box
    text = f"{label}\nIMAGE PENDING"
    font = _font(max(12, round(22 * scale)), bold=True)
    text_box = draw.multiline_textbbox((0, 0), text, font=font, align="center", spacing=spacing)
    tw = text_box[2] - text_box[0]
    th = text_box[3] - text_box[1]
    draw.multiline_text(
        ((x1 + x2 - tw) / 2, (y1 + y2 - th) / 2),
        text,
        font=font,
        fill=_color(colors.get("muted"), "#9CA3AF"),
        align="center",
        spacing=spacing,
    )


def _palette_colors(images: Mapping[str, Image.Image | str | Path | None], limit: int = 6) -> list[str]:
    """Extract stable display colors from the supplied character images.

    This is a visual reference aid, not a material classifier.  Sampling the
    subject region keeps the white studio background from becoming the palette.
    """
    pixels: list[tuple[int, int, int]] = []
    for source in images.values():
        if isinstance(source, (str, Path)):
            path = Path(source)
            source = Image.open(path) if path.is_file() else None
        if source is None:
            continue
        image = ImageOps.exif_transpose(source).convert("RGB")
        bbox = detect_subject_bbox(image)
        if bbox is not None:
            image = image.crop(bbox)
        image.thumbnail((96, 96), Image.Resampling.BILINEAR)
        pixels.extend(tuple(pixel) for pixel in np.asarray(image).reshape(-1, 3)[:: max(1, image.width // 8)])
    if not pixels:
        return ["#D1D5DB", "#9CA3AF", "#6B7280", "#374151"]
    sample = Image.new("RGB", (len(pixels), 1))
    sample.putdata(pixels)
    quantized = sample.quantize(colors=max(2, int(limit)), method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette()
    counts = quantized.getcolors() or []
    colors: list[str] = []
    for _, index in sorted(counts, reverse=True):
        rgb = palette[index * 3:index * 3 + 3]
        value = "#%02X%02X%02X" % tuple(rgb)
        if value not in colors:
            colors.append(value)
        if len(colors) >= limit:
            break
    return colors or ["#D1D5DB"]


def _draw_palette_panel(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    colors: list[str],
    scale: float,
) -> None:
    """Render color swatches plus procedural material-reference cards."""
    x1, y1, x2, y2 = box
    radius = max(1, round(12 * scale))
    border = "#D1D5DB"
    draw.rounded_rectangle(box, radius=radius, fill="#FFFFFF", outline=border, width=max(1, round(2 * scale)))
    padding = round(18 * scale)
    label_font = _font(max(12, round(18 * scale)), bold=True)
    small_font = _font(max(10, round(13 * scale)))
    draw.text((x1 + padding, y1 + padding), "COLOR PALETTE + MATERIAL CARDS", font=label_font, fill="#111827")
    usable_x = x1 + round(330 * scale)
    swatch_size = max(1, round(52 * scale))
    swatch_gap = max(1, round(14 * scale))
    for index, color in enumerate(colors[:6]):
        sx = usable_x + index * (swatch_size + swatch_gap)
        if sx + swatch_size > x2 - padding:
            break
        draw.rounded_rectangle(
            (sx, y1 + round(20 * scale), sx + swatch_size, y1 + round(72 * scale)),
            radius=max(1, round(7 * scale)), fill=color, outline=border, width=max(1, round(1 * scale)),
        )
        draw.text((sx, y1 + round(80 * scale)), f"{index + 1:02d}", font=small_font, fill="#6B7280")
    card_y = y1 + round(128 * scale)
    card_w = max(1, round(220 * scale))
    card_h = max(1, round(118 * scale))
    for index in range(4):
        cx = x1 + padding + index * (card_w + round(18 * scale))
        if cx + card_w > x2 - padding:
            break
        color = colors[index % len(colors)]
        draw.rounded_rectangle((cx, card_y, cx + card_w, card_y + card_h), radius=radius, fill=color, outline=border, width=max(1, round(1 * scale)))
        if index == 0:
            for offset in range(-card_h, card_w, max(1, round(24 * scale))):
                draw.line((cx + offset, card_y + card_h, cx + offset + card_h, card_y), fill="#FFFFFF", width=max(1, round(2 * scale)))
        elif index == 1:
            for offset in range(round(12 * scale), card_w, max(1, round(32 * scale))):
                draw.line((cx + offset, card_y, cx + offset, card_y + card_h), fill="#FFFFFF", width=max(1, round(2 * scale)))
        elif index == 2:
            draw.ellipse((cx + card_w // 4, card_y + card_h // 5, cx + card_w * 3 // 4, card_y + card_h * 4 // 5), outline="#FFFFFF", width=max(1, round(3 * scale)))
        else:
            draw.rectangle((cx + card_w // 5, card_y + card_h // 5, cx + card_w * 4 // 5, card_y + card_h * 4 // 5), outline="#FFFFFF", width=max(1, round(3 * scale)))
        draw.text((cx + round(10 * scale), card_y + card_h + round(6 * scale)), f"MATERIAL {index + 1:02d}", font=small_font, fill="#6B7280")


def compose_character_card(
    spec: Mapping[str, Any],
    images: Mapping[str, Image.Image | str | Path | None],
    *,
    title: str = "CHARACTER DESIGN SHEET",
    notes: str = "",
) -> Image.Image:
    """Compose a complete labeled character card from named slot images."""
    spec = resolve_layout_for_content(spec)
    validate_layout(spec)
    canvas_spec = spec["canvas"]
    width = int(canvas_spec["width"])
    height = int(canvas_spec["height"])
    scale = max(0.5, width / 2048.0)
    colors = {
        "background": _color(canvas_spec.get("background"), "#FFFFFF"),
        "text": _color(canvas_spec.get("text"), "#111827"),
        "muted": _color(canvas_spec.get("muted"), "#6B7280"),
        "border": _color(canvas_spec.get("border"), "#D1D5DB"),
        "placeholder": _color(canvas_spec.get("placeholder"), "#FFFFFF"),
        "accent": _color(canvas_spec.get("accent"), "#111827"),
    }
    card = Image.new("RGB", (width, height), colors["background"])
    draw = ImageDraw.Draw(card)

    title_text = str(title or spec.get("title") or "CHARACTER DESIGN SHEET").strip()
    edge = round(48 * scale)
    draw.text((edge, round(34 * scale)), title_text, font=_font(round(42 * scale), bold=True), fill=colors["text"])
    draw.text(
        (round(50 * scale), round(90 * scale)),
        str(spec.get("subtitle", "IDENTITY · TURNAROUND · FACIAL VIEWS")),
        font=_font(round(18 * scale)),
        fill=colors["muted"],
    )
    draw.line(
        (edge, round(124 * scale), width - edge, round(124 * scale)),
        fill=colors["accent"],
        width=max(1, round(4 * scale)),
    )

    for slot in spec["slots"]:
        name = str(slot["name"])
        label = str(slot.get("label") or name)
        x, y, w, h = (int(slot[key]) for key in ("x", "y", "w", "h"))
        box = (x, y, x + w, y + h)
        kind = str(slot.get("kind", "image"))
        draw.text(
            (x, max(0, y - round(30 * scale))),
            label,
            font=_font(max(12, round(17 * scale)), bold=True),
            fill=colors["text"],
        )

        if kind == "notes":
            draw.rounded_rectangle(
                box,
                radius=max(1, round(12 * scale)),
                fill="#FFFFFF",
                outline=colors["border"],
                width=max(1, round(2 * scale)),
            )
            note_font = _font(max(12, round(20 * scale)))
            line_height = max(1, round(30 * scale))
            note_padding_x = max(1, round(16 * scale))
            note_padding_y = max(1, round(14 * scale))
            for index, line in enumerate(_fit_text(draw, notes, w - note_padding_x * 2, note_font)):
                if note_padding_y + (index + 1) * line_height > h:
                    break
                draw.text(
                    (x + note_padding_x, y + note_padding_y + index * line_height),
                    line,
                    font=note_font,
                    fill=colors["text"],
                )
            continue

        if kind == "palette":
            _draw_palette_panel(draw, box, _palette_colors(images), scale)
            continue

        source = images.get(name)
        if source is None and slot.get("image"):
            source = str(slot["image"])
        if isinstance(source, (str, Path)):
            source_path = Path(source)
            source = Image.open(source_path) if source_path.is_file() else None
        if source is None:
            _placeholder(draw, box, label, colors, scale=scale)
            continue
        fit = str(slot.get("fit", "cover")).strip().lower()
        if fit == "contain":
            pasted = contain_fit(source, w, h, background=colors["background"])
        elif fit == "face_closeup":
            pasted = face_closeup_fit(
                source,
                w,
                h,
                background=colors["background"],
                background_tolerance=float(slot.get("background_tolerance", 28.0)),
            )
        elif fit == "subject_contain":
            pasted = margin_subject_contain_fit(
                source,
                w,
                h,
                margin_px=int(slot.get("margin_px", 0)),
                background=colors["background"],
                padding=float(slot.get("padding", 0.06)),
                background_tolerance=float(slot.get("background_tolerance", 28.0)),
            )
        elif fit == "cover":
            pasted = cover_crop(source, w, h, focal_y=float(slot.get("focal_y", 0.5)))
        else:
            raise ValueError(f"layout slot {name!r} has unsupported fit mode: {fit!r}")
        card.paste(pasted, (x, y))
        draw.rounded_rectangle(
            box,
            radius=max(1, round(10 * scale)),
            outline=colors["border"],
            width=max(1, round(2 * scale)),
        )

    return card


def save_character_card(
    spec: Mapping[str, Any],
    images: Mapping[str, Image.Image | str | Path | None],
    output: str | Path,
    *,
    title: str = "CHARACTER DESIGN SHEET",
    notes: str = "",
) -> Path:
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    card = compose_character_card(spec, images, title=title, notes=notes)
    card.save(output_path, format="PNG", optimize=True)
    return output_path.resolve()
