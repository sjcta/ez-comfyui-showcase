#!/usr/bin/env python3
"""Analyze one H3 benchmark video with media metrics, ASR, and VLM review."""

from __future__ import annotations

import argparse
import base64
import json
import math
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import _transcribe_audio_bytes, _vlm_chat_route_for_current_load  # noqa: E402
from modules.video_output_validation import validate_video_output  # noqa: E402


def run(command: list[str], *, timeout: float = 180.0) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"command failed: {command[0]}")
    return result


def parse_float(text: str, pattern: str) -> float | None:
    match = re.search(pattern, text, re.MULTILINE)
    return float(match.group(1)) if match else None


def normalized_text(text: str) -> str:
    return "".join(
        char.lower()
        for char in unicodedata.normalize("NFKC", text or "")
        if char.isalnum() or "\u4e00" <= char <= "\u9fff"
    )


def edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for index, left_char in enumerate(left, 1):
        current = [index]
        for column, right_char in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[column] + 1, previous[column - 1] + (left_char != right_char)))
        previous = current
    return previous[-1]


def probe_video(video: Path) -> dict:
    result = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels",
        "-of", "json", str(video),
    ], timeout=30)
    return json.loads(result.stdout)


def extract_frame_metrics(video: Path, output_dir: Path, sample_count: int = 12) -> tuple[dict, Path]:
    capture = cv2.VideoCapture(str(video))
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    if frame_count <= 0 or fps <= 0:
        raise RuntimeError("OpenCV could not read video frames")
    indexes = np.linspace(0, frame_count - 1, min(sample_count, frame_count), dtype=int)
    frames: list[np.ndarray] = []
    sharpness: list[float] = []
    labels: list[str] = []
    for frame_index in indexes:
        capture.set(cv2.CAP_PROP_POS_FRAMES, int(frame_index))
        ok, frame = capture.read()
        if not ok:
            continue
        frames.append(frame)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        sharpness.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
        labels.append(f"{frame_index / fps:.2f}s")
    capture.release()
    if len(frames) < 2:
        raise RuntimeError("Not enough readable frames")

    differences: list[float] = []
    affine_motion: list[float] = []
    repeated = 0
    for previous, current in zip(frames, frames[1:]):
        prev_gray = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
        curr_gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
        difference = float(np.mean(cv2.absdiff(prev_gray, curr_gray)))
        differences.append(difference)
        if difference < 0.65:
            repeated += 1
        points = cv2.goodFeaturesToTrack(prev_gray, maxCorners=250, qualityLevel=0.01, minDistance=8)
        if points is None or len(points) < 8:
            continue
        tracked, status, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, points, None)
        if tracked is None or status is None:
            continue
        source = points[status.ravel() == 1]
        target = tracked[status.ravel() == 1]
        if len(source) < 8:
            continue
        matrix, _ = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC)
        if matrix is not None:
            affine_motion.append(float(math.hypot(matrix[0, 2], matrix[1, 2])))

    tile_width = 432
    tiles: list[np.ndarray] = []
    for frame, label in zip(frames, labels):
        scale = tile_width / frame.shape[1]
        tile = cv2.resize(frame, (tile_width, max(1, round(frame.shape[0] * scale))))
        cv2.rectangle(tile, (0, 0), (105, 30), (8, 10, 15), -1)
        cv2.putText(tile, label, (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(tile)
    columns = 3
    rows = math.ceil(len(tiles) / columns)
    tile_height = max(tile.shape[0] for tile in tiles)
    montage = np.zeros((rows * tile_height, columns * tile_width, 3), dtype=np.uint8)
    for index, tile in enumerate(tiles):
        y = (index // columns) * tile_height
        x = (index % columns) * tile_width
        montage[y:y + tile.shape[0], x:x + tile.shape[1]] = tile
    montage_path = output_dir / "frame_montage.jpg"
    cv2.imwrite(str(montage_path), montage, [cv2.IMWRITE_JPEG_QUALITY, 92])

    metrics = {
        "sample_count": len(frames),
        "sharpness_laplacian": {
            "mean": round(float(np.mean(sharpness)), 3),
            "min": round(float(np.min(sharpness)), 3),
            "max": round(float(np.max(sharpness)), 3),
        },
        "sampled_frame_difference": {
            "mean": round(float(np.mean(differences)), 3),
            "max": round(float(np.max(differences)), 3),
        },
        "repeated_pair_ratio": round(repeated / max(1, len(differences)), 4),
        "global_affine_motion_px": {
            "mean": round(float(np.mean(affine_motion)), 3) if affine_motion else None,
            "max": round(float(np.max(affine_motion)), 3) if affine_motion else None,
            "samples": len(affine_motion),
            "note": "Camera and subject motion are mixed; this is a jitter clue, not a verdict.",
        },
    }
    return metrics, montage_path


def analyze_audio(video: Path, output_dir: Path, expected_dialogue: str) -> dict:
    ebur = run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "ebur128=peak=true", "-f", "null", "-"], timeout=120)
    volume = run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-"], timeout=120)
    silence = run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "silencedetect=noise=-45dB:d=0.25", "-vn", "-f", "null", "-"], timeout=120)
    combined = ebur.stderr + "\n" + volume.stderr
    loudness_values = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", ebur.stderr)
    true_peak_values = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", ebur.stderr)
    silence_durations = [float(value) for value in re.findall(r"silence_duration:\s*(\d+(?:\.\d+)?)", silence.stderr)]
    wav_path = output_dir / "audio_16k_mono.wav"
    run(["ffmpeg", "-y", "-hide_banner", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path)], timeout=120)
    asr_error = ""
    try:
        asr = _transcribe_audio_bytes(wav_path.read_bytes(), wav_path.name)
    except Exception as exc:
        asr = {"ok": False, "text": ""}
        asr_error = str(exc)
    expected = normalized_text(expected_dialogue)
    transcript = normalized_text(str(asr.get("text") or ""))
    distance = edit_distance(expected, transcript) if expected else 0
    asr.update({
        "expected_dialogue": expected_dialogue,
        "normalized_transcript": transcript,
        "character_error_rate": round(distance / max(1, len(expected)), 4) if expected else None,
    })
    if asr_error:
        asr["error"] = asr_error
    return {
        "integrated_lufs": float(loudness_values[-1]) if loudness_values else None,
        "true_peak_dbfs": float(true_peak_values[-1]) if true_peak_values else None,
        "mean_volume_db": parse_float(combined, r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB"),
        "max_volume_db": parse_float(combined, r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB"),
        "silence_duration_sec": round(sum(silence_durations), 3),
        "asr": asr,
    }


def extract_json_object(text: str) -> dict:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return {}
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else {}


def vlm_review(montage_path: Path) -> dict:
    data_url = "data:image/jpeg;base64," + base64.b64encode(montage_path.read_bytes()).decode("ascii")
    chat_fn, model, route = _vlm_chat_route_for_current_load()
    prompt = """You are reviewing a 5-second AI-generated video from a montage of 12 chronological frames. Return only JSON. Judge visible evidence conservatively. Scores are integers 0-100, higher is better. For defect severity, 0 means none and 100 means severe. Do not claim to hear audio or prove lip-sync from still frames. Required schema: {\"detail_score\":0,\"face_consistency\":0,\"hand_object_integrity\":0,\"texture_detail\":0,\"motion_continuity\":0,\"jitter_severity\":0,\"ghosting_severity\":0,\"lip_sync_visual_plausibility\":0,\"visible_defects\":[],\"strengths\":[],\"confidence\":\"low|medium|high\",\"summary\":\"\"}. Focus on facial identity drift, eyes/teeth, fingers touching the cup, double edges, trails, temporal warping, background flicker, and detail stability."""
    raw = chat_fn(
        [
            {"role": "system", "content": "Return one valid JSON object and no markdown."},
            {"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": data_url}}]},
        ],
        model=model,
        temperature=0.05,
        max_tokens=1200,
        timeout=300,
        response_format={"type": "json_object"},
    )
    review = extract_json_object(raw)
    review["route"] = route
    review["raw"] = raw
    review["scope_note"] = "Frame-montage visual review only; audio and true lip-sync require separate evidence."
    return review


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--expected-dialogue", default="今天的咖啡，香气刚刚好。")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--skip-vlm", action="store_true")
    args = parser.parse_args()
    video = args.video.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "workflow": args.workflow,
        "seed": args.seed,
        "video": str(video),
        "probe": probe_video(video),
        "basic_validation": validate_video_output(str(video), require_audio=True),
    }
    report["visual_metrics"], montage_path = extract_frame_metrics(video, output_dir)
    report["audio_metrics"] = analyze_audio(video, output_dir, args.expected_dialogue)
    if not args.skip_vlm:
        try:
            report["vlm_review"] = vlm_review(montage_path)
        except Exception as exc:
            report["vlm_review"] = {"error": str(exc)}
    report_path = output_dir / "analysis.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
