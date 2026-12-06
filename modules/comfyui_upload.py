"""Helpers for syncing local input media to remote ComfyUI instances."""

from __future__ import annotations

import json
import hashlib
import math
import mimetypes
import os
import shutil
import ssl
import subprocess
import uuid
import urllib.request
import urllib.error
from typing import Any


def workflow_load_images(workflow: dict[str, Any]) -> list[str]:
    """Return unique input media filenames referenced by a workflow."""
    media: list[str] = []
    seen: set[str] = set()

    def add_media(value: Any) -> None:
        if not isinstance(value, str) or not value.strip():
            return
        name = value.strip()
        if name not in seen:
            seen.add(name)
            media.append(name)

    def add_director_timeline(value: Any) -> None:
        if not isinstance(value, str) or not value.strip():
            return
        try:
            data = json.loads(value)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        for segment in data.get("segments", []) or []:
            if isinstance(segment, dict):
                add_media(segment.get("imageFile"))
                if segment.get("type") == "video":
                    add_media(segment.get("videoFile") or segment.get("imageFile"))
        for segment in data.get("audioSegments", []) or []:
            if isinstance(segment, dict):
                add_media(segment.get("audioFile"))
        for segment in data.get("motionSegments", []) or []:
            if isinstance(segment, dict):
                add_media(segment.get("videoFile"))
        retake_video = data.get("retakeVideo")
        if isinstance(retake_video, dict):
            add_media(retake_video.get("videoFile") or retake_video.get("imageFile"))

    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        class_type = node.get("class_type")
        inputs = node.get("inputs", {})
        input_name = (
            "image" if class_type == "LoadImage"
            else "file" if class_type == "LoadVideo"
            else "video" if class_type == "VHS_LoadVideo"
            else "audio" if class_type == "LoadAudio"
            else ""
        )
        if input_name:
            add_media(inputs.get(input_name))
        if class_type == "LTXDirector":
            add_director_timeline(inputs.get("timeline_data"))
        if class_type == "EZ_TTS_Service" or (class_type == "FireRedTTS3Speech" and inputs.get("voice_input_mode") != "音色设计"):
            add_media(inputs.get("reference_audio"))
    return media


def _local_input_path(input_dir: str, image_name: str) -> str:
    normalized = image_name.replace("\\", "/").lstrip("/")
    candidate = os.path.abspath(os.path.join(input_dir, normalized))
    input_root = os.path.abspath(input_dir)
    if os.path.commonpath([input_root, candidate]) != input_root:
        raise RuntimeError(f"非法参考图片路径: {image_name}")
    return candidate


def _local_reference_path(input_dir: str, image_name: str) -> str:
    input_path = _local_input_path(input_dir, image_name)
    if os.path.isfile(input_path):
        return input_path

    normalized = image_name.replace("\\", "/").lstrip("/")
    data_root = os.path.dirname(os.path.abspath(input_dir))
    output_root = os.path.abspath(os.path.join(data_root, "outputs"))
    output_path = os.path.abspath(os.path.join(output_root, normalized))
    if os.path.commonpath([output_root, output_path]) != output_root:
        raise RuntimeError(f"非法参考图片路径: {image_name}")
    return output_path


def _media_binary(name: str, explicit: str | None = None) -> str:
    candidates = [
        str(explicit or "").strip(),
        shutil.which(name) or "",
        f"/opt/homebrew/bin/{name}",
        f"/usr/local/bin/{name}",
        f"/usr/bin/{name}",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ""


def _positive_int(value: Any, fallback: int) -> int:
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        parsed = 0
    return parsed if parsed > 0 else fallback


def _h3_reference_video_nodes(workflow: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    h3_node = next(
        (
            node for node in workflow.values()
            if isinstance(node, dict) and node.get("class_type") == "MiniMaxH3ReferenceToVideo"
        ),
        None,
    )
    if not h3_node:
        return None, []
    load_nodes = [
        node for node in workflow.values()
        if isinstance(node, dict) and node.get("class_type") == "LoadVideo"
    ]
    return h3_node, load_nodes


def _probe_video(path: str, ffprobe: str) -> dict[str, Any]:
    result = subprocess.run(
        [
            ffprobe,
            "-v", "error",
            "-show_entries", "stream=codec_type,width,height,avg_frame_rate,sample_rate,channels:format=duration",
            "-of", "json",
            path,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "ffprobe failed").strip()
        raise RuntimeError(f"无法读取 H3 参考视频: {detail[:240]}")
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as error:
        raise RuntimeError("无法解析 H3 参考视频元数据") from error
    video_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"),
        None,
    )
    if not video_stream:
        raise RuntimeError("H3 参考视频缺少可解码的视频轨")
    try:
        duration = float((payload.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "width": _positive_int(video_stream.get("width"), 0),
        "height": _positive_int(video_stream.get("height"), 0),
        "duration": duration,
    }


def _h3_reference_dimensions(source_width: int, source_height: int, target_width: int, target_height: int) -> tuple[int, int]:
    if source_width <= 0 or source_height <= 0:
        raise RuntimeError("H3 参考视频尺寸无效")
    target_area = max(32 * 32, target_width * target_height)
    source_area = source_width * source_height
    scale = min(1.0, math.sqrt(target_area / source_area))
    width = max(32, (int(source_width * scale) // 32) * 32)
    height = max(32, (int(source_height * scale) // 32) * 32)
    return width, height


def _h3_aligned_reference_frames(duration: float, target_frames: int) -> int:
    source_frames = int(math.floor(max(0.0, duration) * 24.0 + 1e-6))
    frames = min(source_frames, max(5, target_frames))
    while frames >= 5 and frames % 17 != 5:
        frames -= 1
    if frames < 5:
        raise RuntimeError("MiniMax-H3 参考视频至少需要 5 帧（约 0.2 秒）")
    return frames


def prepare_h3_reference_videos(
    workflow: dict[str, Any],
    input_dir: str,
    *,
    ffmpeg_bin: str | None = None,
    ffprobe_bin: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize H3 reference videos to the frame and canvas contract used by Ref2VA.

    ComfyUI's H3 node consumes the decoded frame tensor as 24 fps and does not
    resample native-rate video. Keeping a 60 fps upload unchanged therefore
    changes the motion timing and can make long Turbo Ref2VA conditioning
    unstable. The original user asset is preserved; only LoadVideo is pointed
    at a deterministic cached runtime derivative.
    """
    h3_node, load_nodes = _h3_reference_video_nodes(workflow)
    if not h3_node or not load_nodes:
        return []
    ffmpeg = _media_binary("ffmpeg", ffmpeg_bin)
    ffprobe = _media_binary("ffprobe", ffprobe_bin)
    if not ffmpeg or not ffprobe:
        raise RuntimeError("MiniMax-H3 参考视频规范化需要 ffmpeg 和 ffprobe")

    h3_inputs = h3_node.get("inputs") or {}
    target_width = _positive_int(h3_inputs.get("width"), 864)
    target_height = _positive_int(h3_inputs.get("height"), 480)
    target_frames = _positive_int(h3_inputs.get("length"), 124)
    prepared: list[dict[str, Any]] = []

    for load_node in load_nodes:
        inputs = load_node.setdefault("inputs", {})
        source_name = str(inputs.get("file") or "").strip()
        if not source_name:
            continue
        if "_h3ref_24fps_" in os.path.basename(source_name):
            continue
        source_path = _local_reference_path(input_dir, source_name)
        if not os.path.isfile(source_path):
            continue

        probe = _probe_video(source_path, ffprobe)
        width, height = _h3_reference_dimensions(
            probe["width"], probe["height"], target_width, target_height
        )
        frames = _h3_aligned_reference_frames(probe["duration"], target_frames)
        stat = os.stat(source_path)
        cache_key = hashlib.sha256(
            f"{source_name}|{stat.st_size}|{stat.st_mtime_ns}|{width}x{height}|{frames}|24".encode("utf-8")
        ).hexdigest()[:12]
        normalized = source_name.replace("\\", "/").lstrip("/")
        folder = os.path.dirname(normalized)
        stem = os.path.splitext(os.path.basename(normalized))[0] or "video"
        safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in stem)[:80]
        filename = f"{safe_stem}_h3ref_24fps_{width}x{height}_{frames}f_{cache_key}.mp4"
        output_name = f"{folder}/{filename}" if folder else filename
        output_path = _local_input_path(input_dir, output_name)

        if not os.path.isfile(output_path):
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            temp_path = f"{output_path}.tmp-{uuid.uuid4().hex}.mp4"
            command = [
                ffmpeg,
                "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                "-i", source_path,
                "-map", "0:v:0", "-map", "0:a:0?",
                "-vf", f"fps=24,scale={width}:{height}:flags=lanczos",
                "-frames:v", str(frames),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "32000", "-ac", "2",
                "-movflags", "+faststart",
                temp_path,
            ]
            result = subprocess.run(command, capture_output=True, text=True, timeout=600, check=False)
            if result.returncode != 0 or not os.path.isfile(temp_path):
                try:
                    os.unlink(temp_path)
                except FileNotFoundError:
                    pass
                detail = (result.stderr or result.stdout or "ffmpeg failed").strip()
                raise RuntimeError(f"H3 参考视频规范化失败: {detail[:240]}")
            os.replace(temp_path, output_path)

        inputs["file"] = output_name
        prepared.append({
            "source": source_name,
            "runtime": output_name,
            "fps": 24,
            "width": width,
            "height": height,
            "frames": frames,
        })
    return prepared


def _h3_t8_keyframe_load_node(
    workflow: dict[str, Any],
    frame_link: Any,
) -> dict[str, Any] | None:
    """Resolve a T8 first/last-frame link through its optional ImageScale adapter."""
    link = frame_link
    for _ in range(3):
        if not isinstance(link, (list, tuple)) or not link:
            return None
        node = workflow.get(str(link[0]))
        if not isinstance(node, dict):
            return None
        class_type = str(node.get("class_type") or "")
        if class_type == "LoadImage":
            return node
        if class_type != "ImageScale":
            return None
        link = (node.get("inputs") or {}).get("image")
    return None


def _crop_h3_keyframe_to_canvas(image, target_width: int, target_height: int):
    """Fill the H3 canvas without distortion, center-cropping overflow."""
    from PIL import Image, ImageOps

    source = image.convert("RGB")
    width, height = source.size
    if width <= 0 or height <= 0:
        raise RuntimeError("H3 首帧图片尺寸无效")
    target_ratio = target_width / target_height
    source_ratio = width / height
    if abs(math.log(source_ratio / target_ratio)) < 0.002:
        return source.resize((target_width, target_height), Image.Resampling.LANCZOS), "resize"
    return (
        ImageOps.fit(
            source,
            (target_width, target_height),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        ),
        "center_crop",
    )


def prepare_h3_t8_keyframes(
    workflow: dict[str, Any],
    input_dir: str,
    target_width: int,
    target_height: int,
) -> list[dict[str, Any]]:
    """Fit T8 keyframes by preserving aspect ratio and center-cropping overflow.

    T8's native first-frame path plain-stretches an unmatched image. The graph
    also guards against that with ImageScale(center). This matching runtime
    derivative makes the crop explicit before upload and avoids blurred edge
    extension. Original uploads and history fields remain unchanged.
    """
    width = _positive_int(target_width, 0)
    height = _positive_int(target_height, 0)
    if width <= 0 or height <= 0:
        return []
    h3_node = next(
        (
            node for node in workflow.values()
            if isinstance(node, dict) and node.get("class_type") == "MiniMaxH3AudioConditioningT8"
        ),
        None,
    )
    if not h3_node:
        return []

    from PIL import Image, ImageOps

    prepared: list[dict[str, Any]] = []
    seen_load_nodes: set[int] = set()
    h3_inputs = h3_node.get("inputs") or {}
    for role in ("first_frame", "last_frame"):
        load_node = _h3_t8_keyframe_load_node(workflow, h3_inputs.get(role))
        if not load_node or id(load_node) in seen_load_nodes:
            continue
        seen_load_nodes.add(id(load_node))
        inputs = load_node.setdefault("inputs", {})
        source_name = str(inputs.get("image") or "").strip()
        if not source_name or "_h3crop_" in os.path.basename(source_name):
            continue
        source_path = _local_reference_path(input_dir, source_name)
        if not os.path.isfile(source_path):
            continue

        stat = os.stat(source_path)
        cache_key = hashlib.sha256(
            f"h3crop-v1|{source_name}|{stat.st_size}|{stat.st_mtime_ns}|{width}x{height}".encode("utf-8")
        ).hexdigest()[:12]
        normalized = source_name.replace("\\", "/").lstrip("/")
        folder = os.path.dirname(normalized)
        stem = os.path.splitext(os.path.basename(normalized))[0] or "image"
        safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in stem)[:80]
        filename = f"{safe_stem}_h3crop_{width}x{height}_{cache_key}.png"
        output_name = f"{folder}/{filename}" if folder else filename
        output_path = _local_input_path(input_dir, output_name)

        mode = "cached"
        if not os.path.isfile(output_path):
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            with Image.open(source_path) as opened:
                source = ImageOps.exif_transpose(opened).convert("RGB")
            fitted, mode = _crop_h3_keyframe_to_canvas(source, width, height)
            temp_path = f"{output_path}.tmp-{uuid.uuid4().hex}.png"
            fitted.save(temp_path, format="PNG", optimize=True)
            os.replace(temp_path, output_path)

        inputs["image"] = output_name
        prepared.append(
            {
                "role": role,
                "source": source_name,
                "runtime": output_name,
                "width": width,
                "height": height,
                "mode": mode,
            }
        )
    return prepared


def _qwen_frame_roll_degrees(field_values: dict[str, Any] | None) -> float:
    if not isinstance(field_values, dict):
        return 0.0
    try:
        value = float(field_values.get("__qwen_frame_roll") or 0)
    except (TypeError, ValueError):
        return 0.0
    if abs(value) < 0.5:
        return 0.0
    return max(-45.0, min(45.0, value))


def _workflow_has_qwen_multiangle(workflow: dict[str, Any]) -> bool:
    return any(
        isinstance(node, dict) and node.get("class_type") == "QwenMultiangleCameraNode"
        for node in workflow.values()
    )


def _rolled_image_name(image_name: str, degrees: float, max_size: int = 0) -> str:
    normalized = image_name.replace("\\", "/").lstrip("/")
    folder = os.path.dirname(normalized)
    stem = os.path.splitext(os.path.basename(normalized))[0] or "image"
    safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in stem)[:80]
    sign = "p" if degrees >= 0 else "m"
    token = f"{sign}{abs(int(round(degrees * 10))):03d}"
    size_token = f"_m{int(max_size)}" if max_size else ""
    filename = f"{safe_stem}_qwen_context_cover_roll_{token}{size_token}.png"
    return f"{folder}/{filename}" if folder else filename


def _resize_to_max_dimension(img, max_size: int):
    from PIL import Image

    max_size = int(max_size or 0)
    width, height = img.size
    if max_size <= 0 or max(width, height) <= max_size:
        return img
    scale = max_size / max(width, height)
    size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
    return img.resize(size, Image.Resampling.LANCZOS)


def _qwen_roll_geometry(width: int, height: int, degrees: float) -> dict[str, float | int]:
    angle = abs(math.radians(degrees))
    cos_a = abs(math.cos(angle))
    sin_a = abs(math.sin(angle))
    rotated_w = width * cos_a + height * sin_a
    rotated_h = width * sin_a + height * cos_a
    content_scale = min(1.0, width / rotated_w if rotated_w else 1.0, height / rotated_h if rotated_h else 1.0)
    content_scale = max(0.2, content_scale * 0.995)
    overscan = 1.025
    work_w = max(width, int(math.ceil(rotated_w * overscan)))
    work_h = max(height, int(math.ceil(rotated_h * overscan)))
    expanded_w = max(width, int(math.ceil(work_w / content_scale)))
    expanded_h = max(height, int(math.ceil(work_h / content_scale)))
    if expanded_w % 2 != width % 2:
        expanded_w += 1
    if expanded_h % 2 != height % 2:
        expanded_h += 1
    return {
        "content_scale": content_scale,
        "work_w": work_w,
        "work_h": work_h,
        "expanded_w": expanded_w,
        "expanded_h": expanded_h,
    }


def _paste_resized_patch(canvas, patch, box: tuple[int, int, int, int]) -> None:
    from PIL import Image

    left, top, right, bottom = box
    width = max(0, right - left)
    height = max(0, bottom - top)
    if width <= 0 or height <= 0:
        return
    canvas.paste(patch.resize((width, height), Image.Resampling.BICUBIC), (left, top))


def _context_cover_background(source, expanded_w: int, expanded_h: int):
    from PIL import Image, ImageFilter

    width, height = source.size
    scale = max(expanded_w / width if width else 1.0, expanded_h / height if height else 1.0)
    cover_size = (max(1, int(math.ceil(width * scale))), max(1, int(math.ceil(height * scale))))
    cover = source.resize(cover_size, Image.Resampling.LANCZOS)
    left = max(0, (cover.width - expanded_w) // 2)
    top = max(0, (cover.height - expanded_h) // 2)
    cover = cover.crop((left, top, left + expanded_w, top + expanded_h))
    blur_radius = max(12, min(expanded_w, expanded_h) // 18)
    return cover.filter(ImageFilter.GaussianBlur(radius=blur_radius))


def _edge_stretch_background(source, expanded_w: int, expanded_h: int, pad_x: int, pad_y: int):
    from PIL import Image, ImageFilter

    width, height = source.size
    canvas = Image.new("RGB", (expanded_w, expanded_h))
    strip_x = max(1, min(width, max(8, width // 8)))
    strip_y = max(1, min(height, max(8, height // 8)))
    if pad_x:
        left = source.crop((0, 0, strip_x, height))
        right = source.crop((width - strip_x, 0, width, height))
        _paste_resized_patch(canvas, left, (0, pad_y, pad_x, pad_y + height))
        _paste_resized_patch(canvas, right, (pad_x + width, pad_y, expanded_w, pad_y + height))
    if pad_y:
        top = source.crop((0, 0, width, strip_y))
        bottom = source.crop((0, height - strip_y, width, height))
        _paste_resized_patch(canvas, top, (pad_x, 0, pad_x + width, pad_y))
        _paste_resized_patch(canvas, bottom, (pad_x, pad_y + height, pad_x + width, expanded_h))
    if pad_x and pad_y:
        corners = [
            (source.crop((0, 0, strip_x, strip_y)), (0, 0, pad_x, pad_y)),
            (source.crop((width - strip_x, 0, width, strip_y)), (pad_x + width, 0, expanded_w, pad_y)),
            (source.crop((0, height - strip_y, strip_x, height)), (0, pad_y + height, pad_x, expanded_h)),
            (
                source.crop((width - strip_x, height - strip_y, width, height)),
                (pad_x + width, pad_y + height, expanded_w, expanded_h),
            ),
        ]
        for patch, box in corners:
            _paste_resized_patch(canvas, patch, box)
    canvas.paste(source, (pad_x, pad_y))
    return canvas.filter(ImageFilter.GaussianBlur(radius=max(4, min(expanded_w, expanded_h) // 96)))


def _expand_image_for_roll(img, expanded_w: int, expanded_h: int):
    from PIL import Image, ImageDraw, ImageFilter

    source = img.convert("RGB")
    width, height = source.size
    expanded_w = max(width, int(expanded_w or width))
    expanded_h = max(height, int(expanded_h or height))
    pad_x = max(0, (expanded_w - width) // 2)
    pad_y = max(0, (expanded_h - height) // 2)

    cover = _context_cover_background(source, expanded_w, expanded_h)
    stretched = _edge_stretch_background(source, expanded_w, expanded_h, pad_x, pad_y)
    canvas = Image.blend(cover, stretched, 0.45)

    mask = Image.new("L", (expanded_w, expanded_h), 0)
    ImageDraw.Draw(mask).rectangle((pad_x, pad_y, pad_x + width - 1, pad_y + height - 1), fill=255)
    feather = max(6, min(width, height, max(pad_x, pad_y)) // 16)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=feather))
    canvas.paste(source, (pad_x, pad_y), mask.crop((pad_x, pad_y, pad_x + width, pad_y + height)))
    return canvas


def _frame_roll_image(img, degrees: float, mode: str = "contain", max_size: int = 0):
    from PIL import Image

    img = _resize_to_max_dimension(img, max_size)
    width, height = img.size
    if img.mode != "RGB":
        img = img.convert("RGB")
    angle = abs(math.radians(degrees))
    if width > 0 and height > 0 and angle > 0:
        geo = _qwen_roll_geometry(width, height, degrees)
        expanded = _expand_image_for_roll(img, int(geo["expanded_w"]), int(geo["expanded_h"]))
        work = expanded.resize((int(geo["work_w"]), int(geo["work_h"])), Image.Resampling.LANCZOS)
        rotated = work.rotate(-degrees, resample=Image.Resampling.BICUBIC, expand=False)
        left = max(0, (rotated.width - width) // 2)
        top = max(0, (rotated.height - height) // 2)
        return rotated.crop((left, top, left + width, top + height))
    rotated = img.rotate(-degrees, resample=Image.Resampling.BICUBIC, expand=False)
    left = max(0, (rotated.width - width) // 2)
    top = max(0, (rotated.height - height) // 2)
    return rotated.crop((left, top, left + width, top + height))


def _save_rolled_input_image(input_dir: str, image_name: str, degrees: float, max_size: int = 0) -> str:
    from PIL import Image, ImageOps

    source_path = _local_reference_path(input_dir, image_name)
    if not os.path.isfile(source_path):
        raise RuntimeError(f"参考图片不存在，无法应用构图倾斜: {image_name}")

    rolled_name = _rolled_image_name(image_name, degrees, max_size)
    dest_path = _local_input_path(input_dir, rolled_name)
    if os.path.isfile(dest_path):
        return rolled_name

    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with Image.open(source_path) as img:
        img = ImageOps.exif_transpose(img)
        rotated = _frame_roll_image(img, degrees, mode="contain", max_size=max_size)
        rotated.save(dest_path, "PNG")
    return rolled_name


def _load_image_max_size(workflow: dict[str, Any], field_values: dict[str, Any] | None, load_node_id: str) -> int:
    for node_id, node in list(workflow.items()):
        if not isinstance(node, dict) or node.get("class_type") != "ImageScaleToMaxDimension":
            continue
        inputs = node.get("inputs") or {}
        if inputs.get("image") != [load_node_id, 0]:
            continue
        raw = (field_values or {}).get(f"{node_id}::largest_size", inputs.get("largest_size", 0))
        try:
            return max(0, int(float(raw or 0)))
        except (TypeError, ValueError):
            return 0
    return 0


def apply_qwen_frame_roll_to_workflow(
    workflow: dict[str, Any],
    field_values: dict[str, Any] | None,
    input_dir: str,
) -> list[dict[str, str]]:
    """Keep Qwen roll prompt-only.

    The UI now expresses Z-roll as diagonal composition text. Do not rotate,
    expand, mask, or replace LoadImage inputs here; otherwise the model sees a
    physically tilted reference instead of being asked to change composition.
    """
    return []


def upload_image_to_comfyui(base_url: str, image_path: str, image_name: str) -> dict:
    """Upload one input media file to ComfyUI's input folder via /upload/image."""
    boundary = f"----ez-comfyui-{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(image_name)[0] or "application/octet-stream"
    with open(image_path, "rb") as fh:
        content = fh.read()

    parts: list[bytes] = []

    def add_field(name: str, value: str) -> None:
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        parts.append(str(value).encode())
        parts.append(b"\r\n")

    add_field("type", "input")
    add_field("overwrite", "true")
    subfolder = os.path.dirname(image_name.replace("\\", "/")).strip("/")
    if subfolder:
        add_field("subfolder", subfolder)
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(
        (
            f'Content-Disposition: form-data; name="image"; filename="{os.path.basename(image_name)}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode()
    )
    parts.append(content)
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())

    req = urllib.request.Request(
        base_url.rstrip("/") + "/upload/image",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with _urlopen_upload(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"HTTP {e.code}: {body[:300] or e.reason}") from e
    except Exception as e:
        raise RuntimeError(str(e)) from e


def _urlopen_upload(req: urllib.request.Request, timeout: int = 60):
    if str(req.full_url).lower().startswith("https://"):
        return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
    return urllib.request.urlopen(req, timeout=timeout)


def ensure_workflow_images_available(
    workflow: dict[str, Any],
    input_dir: str,
    base_url: str,
    *,
    required: bool = False,
) -> None:
    """Upload local LoadImage/LoadVideo files to the selected remote ComfyUI instance."""
    for image_name in workflow_load_images(workflow):
        image_path = _local_reference_path(input_dir, image_name)
        if not os.path.isfile(image_path):
            if required:
                raise RuntimeError(f"参考媒体不存在，拒绝使用远端或样片同名文件: {image_name}")
            continue
        try:
            upload_image_to_comfyui(base_url, image_path, image_name)
        except Exception as e:
            raise RuntimeError(f"参考媒体同步到 ComfyUI 失败: {image_name}: {e}") from e
