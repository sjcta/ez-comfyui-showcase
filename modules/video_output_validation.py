"""Lightweight post-generation validation for video outputs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Any


class VideoOutputValidationError(ValueError):
    """Raised when a video container exists but its media payload is invalid."""


def _tool(name: str) -> str | None:
    candidates = [
        shutil.which(name),
        f"/opt/homebrew/bin/{name}",
        f"/usr/local/bin/{name}",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _run(command: list[str], timeout: float = 90.0) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoOutputValidationError(f"视频媒体校验工具执行失败: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise VideoOutputValidationError(
            "视频媒体校验失败" + (f": {detail[-1][:180]}" if detail else "")
        )
    return result


def _float_values(text: str, key: str) -> list[float]:
    values: list[float] = []
    pattern = re.compile(
        rf"lavfi\.signalstats\.{re.escape(key)}=([-+]?\d+(?:\.\d+)?)"
    )
    for match in pattern.finditer(text or ""):
        try:
            values.append(float(match.group(1)))
        except ValueError:
            pass
    return values


def validate_video_output(path: str, *, require_audio: bool = True) -> dict[str, Any]:
    """Validate video luma and optional audio level before history persistence."""

    if not path or not os.path.isfile(path):
        raise VideoOutputValidationError("视频输出文件不存在")
    ffprobe = _tool("ffprobe")
    ffmpeg = _tool("ffmpeg")
    if not ffprobe or not ffmpeg:
        raise VideoOutputValidationError("缺少 ffprobe/ffmpeg，无法验收视频输出")

    probe = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,duration",
            "-of",
            "json",
            path,
        ],
        timeout=15.0,
    )
    try:
        metadata = json.loads(probe.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise VideoOutputValidationError("ffprobe 返回了无效 JSON") from exc
    streams = [item for item in metadata.get("streams", []) if isinstance(item, dict)]
    video_streams = [item for item in streams if item.get("codec_type") == "video"]
    audio_streams = [item for item in streams if item.get("codec_type") == "audio"]
    if not video_streams:
        raise VideoOutputValidationError("视频输出缺少 video stream")
    if require_audio and not audio_streams:
        raise VideoOutputValidationError("H3 视频输出缺少 audio stream")

    try:
        duration = float((metadata.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0.0:
        raise VideoOutputValidationError("视频输出时长无效")

    visual = _run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            path,
            "-vf",
            "fps=1,signalstats,metadata=mode=print",
            "-an",
            "-f",
            "null",
            "-",
        ],
        timeout=90.0,
    )
    visual_text = f"{visual.stdout}\n{visual.stderr}"
    yavg = _float_values(visual_text, "YAVG")
    ymax = _float_values(visual_text, "YMAX")
    if not yavg or not ymax:
        raise VideoOutputValidationError("无法读取视频亮度采样")
    if max(yavg) <= 17.5 and max(ymax) <= 18.5:
        raise VideoOutputValidationError(
            f"视频画面全黑 (sampled_yavg_max={max(yavg):.1f}, sampled_ymax_max={max(ymax):.1f})"
        )

    report: dict[str, Any] = {
        "duration_sec": round(duration, 3),
        "video_width": int(video_streams[0].get("width") or 0),
        "video_height": int(video_streams[0].get("height") or 0),
        "sampled_frames": len(yavg),
        "sampled_yavg_max": round(max(yavg), 3),
        "sampled_ymax_max": round(max(ymax), 3),
        "audio_checked": bool(require_audio),
    }
    if require_audio:
        audio = _run(
            [
                ffmpeg,
                "-hide_banner",
                "-i",
                path,
                "-af",
                "volumedetect",
                "-vn",
                "-f",
                "null",
                "-",
            ],
            timeout=90.0,
        )
        audio_text = f"{audio.stdout}\n{audio.stderr}"
        match = re.search(
            r"max_volume:\s*([-+]?\d+(?:\.\d+)?)\s*dB",
            audio_text,
        )
        if not match:
            raise VideoOutputValidationError("无法读取视频音频音量")
        max_volume = float(match.group(1))
        report["audio_max_volume_db"] = max_volume
        if max_volume <= -89.5:
            raise VideoOutputValidationError(
                f"视频音频全静音 (max_volume={max_volume:.1f}dB)"
            )
    return report
