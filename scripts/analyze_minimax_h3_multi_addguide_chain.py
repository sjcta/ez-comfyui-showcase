#!/usr/bin/env python3
"""Measure visual and native-audio stability across a MiniMax H3 chain."""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw
from scipy.signal import stft


def _probe(path: Path) -> dict[str, Any]:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,duration,nb_read_frames,sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _read_frames(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    capture = cv2.VideoCapture(str(path))
    frames: list[np.ndarray] = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    if not frames:
        raise RuntimeError(f"no decodable video frames: {path}")
    return frames[0], frames[len(frames) // 2], frames[-1], len(frames)


def _ssim(left: np.ndarray, right: np.ndarray) -> float:
    left_gray = cv2.cvtColor(left, cv2.COLOR_BGR2GRAY).astype(np.float64)
    right_gray = cv2.cvtColor(right, cv2.COLOR_BGR2GRAY).astype(np.float64)
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    mu_left = cv2.GaussianBlur(left_gray, (11, 11), 1.5)
    mu_right = cv2.GaussianBlur(right_gray, (11, 11), 1.5)
    mu_left_sq = mu_left * mu_left
    mu_right_sq = mu_right * mu_right
    mu_both = mu_left * mu_right
    sigma_left = cv2.GaussianBlur(left_gray * left_gray, (11, 11), 1.5) - mu_left_sq
    sigma_right = cv2.GaussianBlur(right_gray * right_gray, (11, 11), 1.5) - mu_right_sq
    sigma_both = cv2.GaussianBlur(left_gray * right_gray, (11, 11), 1.5) - mu_both
    score = ((2 * mu_both + c1) * (2 * sigma_both + c2)) / (
        (mu_left_sq + mu_right_sq + c1) * (sigma_left + sigma_right + c2)
    )
    return float(np.mean(score))


def _audio(path: Path, sample_rate: int = 32000) -> np.ndarray:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "f32le",
            "-",
        ],
        check=True,
        capture_output=True,
    )
    return np.frombuffer(result.stdout, dtype=np.float32)


def _db(value: float, *, power: bool = False) -> float:
    if value <= 1e-15:
        return -300.0
    return float((10 if power else 20) * math.log10(value))


def _audio_metrics(samples: np.ndarray, sample_rate: int = 32000) -> dict[str, float]:
    if samples.size < 1024:
        raise RuntimeError("audio is too short to analyze")
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    peak = float(np.max(np.abs(samples)))
    signs = np.signbit(samples)
    zero_crossing_rate = float(np.mean(signs[1:] != signs[:-1]))
    _, _, spectrum = stft(
        samples,
        fs=sample_rate,
        window="hann",
        nperseg=1024,
        noverlap=512,
        boundary=None,
        padded=False,
    )
    power = np.square(np.abs(spectrum), dtype=np.float64) + 1e-18
    arithmetic = np.mean(power, axis=0)
    flatness = np.exp(np.mean(np.log(power), axis=0)) / arithmetic
    frequencies = np.fft.rfftfreq(1024, d=1.0 / sample_rate)
    high_power = float(np.mean(power[frequencies >= 6000]))
    total_power = float(np.mean(power))
    frame_length = max(1, round(sample_rate * 0.05))
    usable = samples[: samples.size - (samples.size % frame_length)]
    windows = usable.reshape(-1, frame_length)
    window_rms = np.sqrt(np.mean(np.square(windows, dtype=np.float64), axis=1))
    return {
        "rms_dbfs": round(_db(rms), 4),
        "peak_dbfs": round(_db(peak), 4),
        "zero_crossing_rate": round(zero_crossing_rate, 6),
        "spectral_flatness_mean": round(float(np.mean(flatness)), 6),
        "high_frequency_over_total_db": round(_db(high_power / total_power, power=True), 4),
        "p10_window_rms_dbfs": round(_db(float(np.percentile(window_rms, 10))), 4),
    }


def _black_events(path: Path) -> list[dict[str, float]]:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-vf",
            "blackdetect=d=0.08:pix_th=0.10:pic_th=0.98",
            "-an",
            "-f",
            "null",
            "-",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    events: list[dict[str, float]] = []
    for start, end, duration in re.findall(
        r"black_start:([0-9.]+) black_end:([0-9.]+) black_duration:([0-9.]+)",
        result.stderr,
    ):
        events.append({"start": float(start), "end": float(end), "duration": float(duration)})
    return events


def _to_pil(frame: np.ndarray, width: int = 240) -> Image.Image:
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    image = Image.fromarray(rgb)
    height = round(image.height * width / image.width)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def _save_boundary_sheet(
    frames: list[tuple[np.ndarray, np.ndarray, np.ndarray, int]], output: Path
) -> None:
    tile_width = 240
    tile_height = round(frames[0][0].shape[0] * tile_width / frames[0][0].shape[1])
    label_height = 24
    sheet = Image.new("RGB", (tile_width * 2, (tile_height + label_height) * (len(frames) - 1)), "white")
    draw = ImageDraw.Draw(sheet)
    for index in range(len(frames) - 1):
        row_y = index * (tile_height + label_height)
        sheet.paste(_to_pil(frames[index][2], tile_width), (0, row_y + label_height))
        sheet.paste(_to_pil(frames[index + 1][0], tile_width), (tile_width, row_y + label_height))
        draw.text((5, row_y + 4), f"stage {index + 1} last", fill="black")
        draw.text((tile_width + 5, row_y + 4), f"stage {index + 2} first", fill="black")
    sheet.save(output)


def _save_midpoint_sheet(
    frames: list[tuple[np.ndarray, np.ndarray, np.ndarray, int]], output: Path
) -> None:
    tile_width = 200
    tile_height = round(frames[0][0].shape[0] * tile_width / frames[0][0].shape[1])
    label_height = 24
    columns = 3
    rows = math.ceil(len(frames) / columns)
    sheet = Image.new("RGB", (tile_width * columns, (tile_height + label_height) * rows), "white")
    draw = ImageDraw.Draw(sheet)
    for index, entry in enumerate(frames):
        x = (index % columns) * tile_width
        y = (index // columns) * (tile_height + label_height)
        draw.text((x + 5, y + 4), f"stage {index + 1} midpoint", fill="black")
        sheet.paste(_to_pil(entry[1], tile_width), (x, y + label_height))
    sheet.save(output)


def analyze(segments: list[Path], stitched: list[Path], output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    frame_sets = [_read_frames(path) for path in segments]
    segment_reports: list[dict[str, Any]] = []
    audio_samples: list[np.ndarray] = []
    for index, (path, frame_set) in enumerate(zip(segments, frame_sets), start=1):
        samples = _audio(path)
        audio_samples.append(samples)
        probe = _probe(path)
        segment_reports.append(
            {
                "stage": index,
                "path": str(path),
                "probe": probe,
                "decoded_frames": frame_set[3],
                "black_events": _black_events(path),
                "audio": _audio_metrics(samples),
            }
        )

    boundaries: list[dict[str, Any]] = []
    edge_samples = round(0.125 * 32000)
    for index in range(len(segments) - 1):
        previous_audio = audio_samples[index][-edge_samples:]
        next_audio = audio_samples[index + 1][:edge_samples]
        prev_rms = float(np.sqrt(np.mean(np.square(previous_audio, dtype=np.float64))))
        next_rms = float(np.sqrt(np.mean(np.square(next_audio, dtype=np.float64))))
        boundaries.append(
            {
                "boundary": f"{index + 1}->{index + 2}",
                "visual_ssim": round(_ssim(frame_sets[index][2], frame_sets[index + 1][0]), 6),
                "audio_edge_rms_delta_db": round(_db(next_rms) - _db(prev_rms), 4),
                "raw_sample_jump": round(float(abs(next_audio[0] - previous_audio[-1])), 7),
            }
        )

    stitched_reports = [
        {
            "path": str(path),
            "probe": _probe(path),
            "black_events": _black_events(path),
            "audio": _audio_metrics(_audio(path)),
        }
        for path in stitched
    ]
    _save_boundary_sheet(frame_sets, output_dir / "all_boundaries_contact_sheet.png")
    _save_midpoint_sheet(frame_sets, output_dir / "all_stage_midpoints_contact_sheet.png")
    report = {
        "segments": segment_reports,
        "boundaries": boundaries,
        "stitched": stitched_reports,
        "summary": {
            "minimum_boundary_ssim": round(min(item["visual_ssim"] for item in boundaries), 6),
            "maximum_boundary_ssim": round(max(item["visual_ssim"] for item in boundaries), 6),
            "segments_with_black_events": [
                item["stage"] for item in segment_reports if item["black_events"]
            ],
            "stitched_with_black_events": [
                item["path"] for item in stitched_reports if item["black_events"]
            ],
        },
    }
    (output_dir / "analysis.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--stitched", type=Path, action="append", default=[])
    parser.add_argument("segments", type=Path, nargs="+")
    args = parser.parse_args()
    report = analyze(args.segments, args.stitched, args.output_dir)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(json.dumps(report["boundaries"], ensure_ascii=False, indent=2))
    print(
        json.dumps(
            [{"stage": item["stage"], **item["audio"]} for item in report["segments"]],
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
