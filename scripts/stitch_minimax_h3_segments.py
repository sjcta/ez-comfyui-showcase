#!/usr/bin/env python3
"""Stitch independently rendered MiniMax H3 segments with safe audio joins.

Raw MP4 concat/copy preserves AAC priming and packet boundaries from each
render.  That can create a short mute gap or an audible level jump at every
stage boundary.  This helper keeps the video boundary as a hard frame-accurate
join, crossfades the native H3 audio, then re-encodes one synchronized MP4.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


def _probe(path: Path) -> dict[str, object]:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=index,codec_type,duration",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(path),
    ]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def _duration_and_audio(path: Path) -> tuple[float, bool]:
    payload = _probe(path)
    streams = payload.get("streams") or []
    stream_entries = [entry for entry in streams if isinstance(entry, dict)]
    video_durations = [
        float(entry.get("duration") or 0.0)
        for entry in stream_entries
        if entry.get("codec_type") == "video"
    ]
    if not video_durations:
        raise ValueError(f"segment has no video stream: {path}")
    has_audio = any(entry.get("codec_type") == "audio" for entry in stream_entries)
    # The video is the master clock.  AAC encoders commonly add a small
    # priming/padding tail, so format.duration may be longer than the actual
    # frame sequence and would otherwise make the stitched A/V drift.
    duration = max(video_durations, default=0.0)
    if duration <= 0:
        raise ValueError(f"segment has no usable duration: {path}")
    return duration, bool(has_audio)


def stitch(segments: list[Path], output: Path, audio_crossfade: float) -> dict[str, object]:
    if len(segments) < 2:
        raise ValueError("at least two H3 segments are required")
    if audio_crossfade < 0:
        raise ValueError("audio crossfade must be non-negative")

    durations: list[float] = []
    for path in segments:
        duration, has_audio = _duration_and_audio(path)
        if not has_audio:
            raise ValueError(f"H3 segment has no native audio stream: {path}")
        if audio_crossfade and duration <= audio_crossfade:
            raise ValueError(
                f"audio crossfade ({audio_crossfade:.3f}s) must be shorter than each segment ({duration:.3f}s): {path}"
            )
        durations.append(duration)

    total_duration = sum(durations)
    video_inputs = "".join(f"[{index}:v:0]" for index in range(len(segments)))
    filters = [f"{video_inputs}concat=n={len(segments)}:v=1:a=0[video]"]

    audio_label = "[0:a:0]"
    for index in range(1, len(segments)):
        next_label = f"[audio{index}]"
        filters.append(
            f"{audio_label}[{index}:a:0]acrossfade=d={audio_crossfade:.6f}:c1=tri:c2=tri{next_label}"
        )
        audio_label = next_label
    filters.append(f"{audio_label}apad=whole_dur={total_duration:.6f},atrim=duration={total_duration:.6f}[audio]")

    output.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for path in segments:
        command.extend(["-i", str(path)])
    command.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[video]",
            "-map",
            "[audio]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            "-t",
            f"{total_duration:.6f}",
            str(output),
        ]
    )
    subprocess.run(command, check=True)
    result = {
        "segments": [str(path) for path in segments],
        "output": str(output),
        "segment_durations": [round(duration, 6) for duration in durations],
        "video_duration": round(total_duration, 6),
        "audio_crossfade_seconds": audio_crossfade,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audio-crossfade", type=float, default=0.2)
    parser.add_argument("segments", type=Path, nargs="+")
    args = parser.parse_args()
    stitch(args.segments, args.output, args.audio_crossfade)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
