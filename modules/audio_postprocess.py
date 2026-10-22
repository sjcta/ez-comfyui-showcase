"""Audio post-processing shared by the ComfyUI generation paths."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Any


OUTPUT_EXTENSIONS = {"wav": ".wav", "mp3": ".mp3", "ogg": ".ogg"}
TRAILING_SILENCE_SECONDS = 0.7
TRAILING_SILENCE_THRESHOLD = "-45dB"


def _resolve_ffmpeg_binary(explicit: str | None = None) -> str | None:
    """Resolve ffmpeg without relying on an interactive shell PATH.

    The app can run as a macOS LaunchAgent, whose default PATH intentionally
    excludes Homebrew.  Music3 post-processing still needs the same project
    media binary used by thumbnails and uploads, so check the configured and
    project-local locations before falling back to PATH discovery.
    """
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
    configured = str(explicit or os.environ.get("EZ_COMFYUI_FFMPEG", "")).strip()
    candidates = [
        configured,
        os.path.join(project_root, ".venv", "bin", "ffmpeg"),
        os.path.join(project_root, "bin", "ffmpeg"),
        os.path.join(project_root, "tools", "ffmpeg", "ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
        shutil.which("ffmpeg") or "",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _field_value(fields: dict[str, Any] | None, suffix: str, default: Any = "") -> Any:
    wanted = "::" + str(suffix or "").lstrip(":")
    for key, value in (fields or {}).items():
        if str(key).endswith(wanted):
            return value
    return default


def _target_format(fields: dict[str, Any] | None) -> str:
    value = str(_field_value(fields, "output_format", "mp3") or "mp3").strip().lower()
    return value if value in OUTPUT_EXTENSIONS else "mp3"


def _target_duration(fields: dict[str, Any] | None) -> float:
    try:
        value = float(_field_value(fields, "duration_seconds", 60.0))
    except (TypeError, ValueError):
        value = 60.0
    return max(0.04, min(300.0, value))


def _ffmpeg_args(input_path: str, output_path: str, duration: float, output_format: str) -> list[str]:
    # Music3's max_duration is an upper bound.  Do not pad a short result:
    # trim the requested window first, then remove a genuinely silent tail so
    # the exported file ends with the musical content instead of empty audio.
    audio_filter = (
        f"atrim=duration={duration:.3f},"
        "silenceremove="
        "stop_periods=1:"
        f"stop_duration={TRAILING_SILENCE_SECONDS:.3f}:"
        f"stop_threshold={TRAILING_SILENCE_THRESHOLD}:"
        "stop_mode=all"
    )
    args = [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        input_path,
        "-af",
        audio_filter,
        "-t",
        f"{duration:.3f}",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-map_metadata",
        "-1",
    ]
    if output_format == "wav":
        args += ["-c:a", "pcm_s16le"]
    elif output_format == "mp3":
        args += ["-c:a", "libmp3lame", "-b:a", "320k"]
    else:
        # macOS/Homebrew ffmpeg builds may expose the native `vorbis` encoder
        # without the optional libvorbis wrapper.
        args += ["-c:a", "vorbis", "-q:a", "6", "-strict", "-2"]
    args.append(output_path)
    return args


def postprocess_music3_audio_files(
    paths: list[str] | tuple[str, ...],
    fields: dict[str, Any] | None,
    *,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Convert Music3 outputs and enforce the user-selected duration.

    ComfyUI's official node documents ``max_duration`` as an upper bound: the
    autoregressive model may stop earlier.  This final deterministic pass is
    therefore required for the card's promised duration and output formats.
    """
    paths = [str(path) for path in paths if path and os.path.isfile(path)]
    if not paths:
        return []
    ffmpeg = _resolve_ffmpeg_binary(ffmpeg_bin)
    if not ffmpeg:
        raise RuntimeError("Music3 结果需要 ffmpeg 才能按目标时长导出 WAV/MP3/OGG")
    output_format = _target_format(fields)
    duration = _target_duration(fields)
    ext = OUTPUT_EXTENSIONS[output_format]
    converted: list[str] = []
    for source in paths:
        root, _source_ext = os.path.splitext(source)
        target = root + ext
        # Avoid clobbering a source file while ffmpeg is still reading it.
        fd, temp_path = tempfile.mkstemp(prefix=".music3-", suffix=ext, dir=os.path.dirname(source) or None)
        os.close(fd)
        try:
            command = [ffmpeg, "-nostdin", *_ffmpeg_args(source, temp_path, duration, output_format)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=max(120, int(duration * 8)))
            if result.returncode != 0 or not os.path.isfile(temp_path) or os.path.getsize(temp_path) == 0:
                detail = (result.stderr or result.stdout or "").strip()[-500:]
                raise RuntimeError(f"Music3 音频导出失败: {detail or 'ffmpeg exited with an error'}")
            os.replace(temp_path, target)
            if os.path.abspath(source) != os.path.abspath(target):
                try:
                    os.unlink(source)
                except OSError:
                    pass
            converted.append(target)
        finally:
            if os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
    return converted


__all__ = ["_resolve_ffmpeg_binary", "postprocess_music3_audio_files"]
