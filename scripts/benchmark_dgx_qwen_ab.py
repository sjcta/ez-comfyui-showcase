#!/usr/bin/env python3
"""Repeatable text/VLM benchmark for OpenAI-compatible Qwen endpoints.

The script runs one endpoint at a time so DGX Spark engines can be rotated
without contaminating measurements through unified-memory contention. API keys
are read from files and are never written to the result JSON.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import re
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont


TEXT_SPEED_CASES = (
    {
        "id": "code",
        "prompt": (
            "Write a Python class LRUCache with O(1) get/put using OrderedDict, "
            "plus a small executable test. Return code only. /no_think"
        ),
        "max_tokens": 900,
    },
    {
        "id": "reasoning",
        "prompt": (
            "A train leaves Paris at 14:00 at 160 km/h toward Lyon (465 km). "
            "Another leaves Lyon at 14:30 at 120 km/h toward Paris. When do they "
            "meet? Show the calculation concisely. /no_think"
        ),
        "max_tokens": 700,
    },
    {
        "id": "free_prose_cn",
        "prompt": (
            "用自然、细腻但不过度华丽的中文，描写一场秋雨过后的林间散步，"
            "包括颜色、声音、气味和人物心绪。约500字。 /no_think"
        ),
        "max_tokens": 900,
    },
)


@dataclass(frozen=True)
class QualityCase:
    case_id: str
    prompt: str
    max_tokens: int
    scorer: Callable[[str], tuple[float, dict[str, Any]]]


def _extract_json(text: str) -> Any:
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.I | re.S)
    if fenced:
        stripped = fenced.group(1).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = min((i for i in (stripped.find("{"), stripped.find("[")) if i >= 0), default=-1)
        if start < 0:
            raise
        for end in range(len(stripped), start, -1):
            try:
                return json.loads(stripped[start:end])
            except json.JSONDecodeError:
                continue
        raise


def _score_exact_lines(text: str) -> tuple[float, dict[str, Any]]:
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    expected = ["FAST", "SMALL", "STABLE"]
    hits = sum(actual == wanted for actual, wanted in zip(lines, expected))
    score = (hits / 3.0) * (1.0 if len(lines) == 3 else 0.75)
    return score, {"lines": lines, "expected": expected}


def _score_json_transform(text: str) -> tuple[float, dict[str, Any]]:
    expected = {
        "scene": "小红书封面",
        "subject": "蓝色玻璃瓶",
        "style": "干净背景，柔和光线",
        "text": "夏日补水",
        "constraints": "保留瓶身标签",
    }
    try:
        data = _extract_json(text)
    except (ValueError, TypeError):
        return 0.0, {"valid_json": False}
    hits = sum(data.get(key) == value for key, value in expected.items()) if isinstance(data, dict) else 0
    return hits / len(expected), {"valid_json": isinstance(data, dict), "parsed": data, "expected": expected}


def _score_math(text: str) -> tuple[float, dict[str, Any]]:
    has_answer = bool(re.search(r"(?<!\d)144(?!\d)", text))
    has_work = all(token in text for token in ("48", "24", "72"))
    return (0.75 if has_answer else 0.0) + (0.25 if has_work else 0.0), {
        "has_answer_144": has_answer,
        "has_intermediate_values": has_work,
    }


def _score_constrained_cn(text: str) -> tuple[float, dict[str, Any]]:
    clean = text.strip()
    required = ("蓝色玻璃瓶", "木桌", "左侧暖光")
    hits = sum(term in clean for term in required)
    length_ok = 25 <= len(clean) <= 80
    no_markdown = not any(mark in clean for mark in ("```", "**", "# "))
    score = 0.7 * hits / len(required) + 0.2 * length_ok + 0.1 * no_markdown
    return score, {
        "required_hits": hits,
        "length": len(clean),
        "length_ok": length_ok,
        "no_markdown": no_markdown,
    }


QUALITY_CASES = (
    QualityCase(
        "exact_lines",
        "只输出三行，不能有编号、标点或解释：第一行 FAST，第二行 SMALL，第三行 STABLE。/no_think",
        40,
        _score_exact_lines,
    ),
    QualityCase(
        "json_transform",
        (
            "把以下信息转换成严格 JSON，只允许 scene、subject、style、text、constraints 五个键，"
            "不要 Markdown：场景=小红书封面；主体=蓝色玻璃瓶；风格=干净背景，柔和光线；"
            "文字=夏日补水；约束=保留瓶身标签。/no_think"
        ),
        180,
        _score_json_transform,
    ),
    QualityCase(
        "math",
        (
            "Natalia sold clips to 48 friends in April, half as many in May, and "
            "3x May's amount in June. How many clips did she sell in total? Answer "
            "in at most four short lines and include the calculation and final answer. /no_think"
        ),
        160,
        _score_math,
    ),
    QualityCase(
        "constrained_cn",
        (
            "写一句25到80个汉字的生图提示词，必须原样包含“蓝色玻璃瓶”“木桌”“左侧暖光”，"
            "不要标题、列表或 Markdown。/no_think"
        ),
        140,
        _score_constrained_cn,
    ),
)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _star(cx: int, cy: int, outer: int, inner: int) -> list[tuple[float, float]]:
    points = []
    for index in range(10):
        angle = -math.pi / 2 + index * math.pi / 5
        radius = outer if index % 2 == 0 else inner
        points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return points


def build_vlm_fixtures(directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)

    shapes = Image.new("RGB", (1024, 768), "white")
    draw = ImageDraw.Draw(shapes)
    for cx in (180, 510, 840):
        draw.ellipse((cx - 75, 105, cx + 75, 255), fill="#e53935", outline="#7f0000", width=6)
    for left in (250, 650):
        draw.rectangle((left, 355, left + 150, 505), fill="#1e88e5", outline="#0d47a1", width=6)
    draw.polygon(((512, 555), (410, 710), (614, 710)), fill="#43a047", outline="#1b5e20")
    shapes_path = directory / "vlm_shapes.png"
    shapes.save(shapes_path)

    spatial = Image.new("RGB", (1024, 768), "white")
    draw = ImageDraw.Draw(spatial)
    draw.polygon(_star(260, 190, 100, 42), fill="#fdd835", outline="#8d6e00")
    draw.rectangle((150, 390, 370, 620), fill="#8e24aa", outline="#4a148c", width=6)
    draw.ellipse((560, 170, 720, 330), fill="#fb8c00", outline="#e65100", width=6)
    draw.rectangle((785, 170, 945, 330), fill="#212121", outline="#000000", width=6)
    spatial_path = directory / "vlm_spatial.png"
    spatial.save(spatial_path)

    ocr = Image.new("RGB", (1200, 600), "white")
    draw = ImageDraw.Draw(ocr)
    draw.rounded_rectangle((50, 50, 1150, 550), radius=36, fill="#eef4ff", outline="#2457c5", width=8)
    draw.text((150, 125), "EZ-8008", fill="#111111", font=_font(112))
    draw.text((245, 325), "314159", fill="#b71c1c", font=_font(104))
    ocr_path = directory / "vlm_ocr.png"
    ocr.save(ocr_path)

    return {"shapes": shapes_path, "spatial": spatial_path, "ocr": ocr_path}


def _score_vlm_shapes(text: str) -> tuple[float, dict[str, Any]]:
    expected = {"red_circles": 3, "blue_squares": 2, "green_triangles": 1}
    try:
        data = _extract_json(text)
    except (ValueError, TypeError):
        return 0.0, {"valid_json": False, "expected": expected}
    hits = sum(data.get(key) == value for key, value in expected.items()) if isinstance(data, dict) else 0
    return hits / 3.0, {"valid_json": isinstance(data, dict), "parsed": data, "expected": expected}


def _score_vlm_spatial(text: str) -> tuple[float, dict[str, Any]]:
    expected = {"above": "yellow_star", "below": "purple_rectangle", "left": "orange_circle", "right": "black_square"}
    try:
        data = _extract_json(text)
    except (ValueError, TypeError):
        return 0.0, {"valid_json": False, "expected": expected}
    normalized = {str(key): str(value).lower().replace(" ", "_") for key, value in data.items()} if isinstance(data, dict) else {}
    hits = sum(normalized.get(key) == value for key, value in expected.items())
    return hits / 4.0, {"valid_json": isinstance(data, dict), "parsed": data, "expected": expected}


def _score_vlm_ocr(text: str) -> tuple[float, dict[str, Any]]:
    compact = re.sub(r"\s+", "", text).upper()
    hits = ["EZ-8008" in compact, "314159" in compact]
    return sum(hits) / 2.0, {"found_ez_8008": hits[0], "found_314159": hits[1]}


VLM_CASES = (
    {
        "id": "shapes",
        "prompt": (
            "Count only the visible geometric shapes. Return strict JSON with exactly these keys: "
            "red_circles, blue_squares, green_triangles. Values must be integers. /no_think"
        ),
        "scorer": _score_vlm_shapes,
    },
    {
        "id": "spatial",
        "prompt": (
            "Return strict JSON describing the four objects using exactly these keys: above, below, left, right. "
            "Use only yellow_star, purple_rectangle, orange_circle, black_square as values. /no_think"
        ),
        "scorer": _score_vlm_spatial,
    },
    {
        "id": "ocr",
        "prompt": "Read both text strings exactly. Return only the two strings, one per line. /no_think",
        "scorer": _score_vlm_ocr,
    },
)


class OpenAIEndpoint:
    def __init__(self, base_url: str, model: str, api_key: str, timeout: float):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key.strip()
        self.timeout = timeout

    def _request(self, path: str, body: dict[str, Any] | None = None):
        headers = {"Authorization": f"Bearer {self.api_key}"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return urllib.request.urlopen(
            urllib.request.Request(self.base_url + path, data=data, headers=headers),
            timeout=self.timeout,
        )

    def models(self) -> dict[str, Any]:
        with self._request("/models") as response:
            return json.load(response)

    def stream_chat(self, prompt: str, max_tokens: int, image_path: Path | None = None) -> dict[str, Any]:
        if image_path:
            encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
            content: Any = [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
                {"type": "text", "text": prompt},
            ]
        else:
            content = prompt
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"enable_thinking": False},
        }
        started = time.perf_counter()
        first = last = None
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        chunks = 0
        usage: dict[str, Any] = {}
        with self._request("/chat/completions", body) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                event = json.loads(line[6:])
                if event.get("usage"):
                    usage = event["usage"]
                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content_delta = delta.get("content") or ""
                reasoning_delta = delta.get("reasoning_content") or delta.get("reasoning") or ""
                if content_delta or reasoning_delta:
                    now = time.perf_counter()
                    first = first or now
                    last = now
                    chunks += 1
                    if content_delta:
                        text_parts.append(content_delta)
                    if reasoning_delta:
                        reasoning_parts.append(reasoning_delta)
        ended = time.perf_counter()
        output = "".join(text_parts).strip() or "".join(reasoning_parts).strip()
        completion_tokens = int(usage.get("completion_tokens") or chunks)
        decode_seconds = (last - first) if first is not None and last is not None and last > first else 0.0
        return {
            "ok": True,
            "ttft_s": round((first - started) if first is not None else ended - started, 4),
            "total_s": round(ended - started, 4),
            "decode_s": round(decode_seconds, 4),
            "completion_tokens": completion_tokens,
            "prompt_tokens": usage.get("prompt_tokens"),
            "decode_tok_s": round((completion_tokens - 1) / decode_seconds, 3) if decode_seconds > 0 and completion_tokens > 1 else None,
            "output": output,
            "used_reasoning_fallback": not bool(text_parts) and bool(reasoning_parts),
        }


def _safe_chat(endpoint: OpenAIEndpoint, *args, **kwargs) -> dict[str, Any]:
    try:
        return endpoint.stream_chat(*args, **kwargs)
    except urllib.error.HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", errors="replace")
        return {"ok": False, "error": f"HTTP {exc.code}: {detail}"}
    except Exception as exc:  # benchmark must record failures and continue
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _host_snapshot() -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    try:
        output = subprocess.check_output(["free", "-b"], text=True, timeout=5)
        line = next(line for line in output.splitlines() if line.startswith("Mem:"))
        values = line.split()
        snapshot["memory_total_bytes"] = int(values[1])
        snapshot["memory_used_bytes"] = int(values[2])
        snapshot["memory_available_bytes"] = int(values[6])
    except Exception:
        pass
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,temperature.gpu,utilization.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        snapshot["gpu"] = output
    except Exception:
        pass
    return snapshot


def _aggregate_speed(results: list[dict[str, Any]]) -> dict[str, Any]:
    successful = [item for item in results if item.get("ok")]
    values = lambda key: [float(item[key]) for item in successful if item.get(key) is not None]
    return {
        "successful": len(successful),
        "failed": len(results) - len(successful),
        "median_ttft_s": round(statistics.median(values("ttft_s")), 4) if values("ttft_s") else None,
        "median_total_s": round(statistics.median(values("total_s")), 4) if values("total_s") else None,
        "median_decode_tok_s": round(statistics.median(values("decode_tok_s")), 3) if values("decode_tok_s") else None,
    }


def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    key = Path(args.api_key_file).read_text(encoding="utf-8").strip()
    endpoint = OpenAIEndpoint(args.base_url, args.model, key, args.timeout)
    output_path = Path(args.output).expanduser().resolve()
    fixture_dir = Path(args.fixture_dir).expanduser().resolve() if args.fixture_dir else output_path.parent / "fixtures"
    fixtures = build_vlm_fixtures(fixture_dir)

    report: dict[str, Any] = {
        "label": args.label,
        "base_url": args.base_url,
        "model": args.model,
        "started_at": datetime.now().astimezone().isoformat(),
        "host_before": _host_snapshot(),
        "models_probe": {},
        "text_speed": [],
        "text_quality": [],
        "vlm": [],
    }
    try:
        report["models_probe"] = {"ok": True, "data": endpoint.models()}
    except Exception as exc:
        report["models_probe"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    if args.suite in {"all", "text"}:
        for case in TEXT_SPEED_CASES:
            for repeat in range(1, args.repeats + 1):
                result = _safe_chat(endpoint, case["prompt"], case["max_tokens"])
                result.update({"case": case["id"], "repeat": repeat})
                report["text_speed"].append(result)
        for case in QUALITY_CASES:
            result = _safe_chat(endpoint, case.prompt, case.max_tokens)
            if result.get("ok"):
                score, details = case.scorer(result.get("output", ""))
                result["score"] = round(score, 4)
                result["score_details"] = details
            result["case"] = case.case_id
            report["text_quality"].append(result)

    if args.suite in {"all", "vlm"}:
        for case in VLM_CASES:
            result = _safe_chat(endpoint, case["prompt"], 180, fixtures[case["id"]])
            if result.get("ok"):
                score, details = case["scorer"](result.get("output", ""))
                result["score"] = round(score, 4)
                result["score_details"] = details
            result.update({"case": case["id"], "fixture": str(fixtures[case["id"]])})
            report["vlm"].append(result)

    report["summary"] = {
        "text_speed": _aggregate_speed(report["text_speed"]),
        "text_quality_score": round(
            statistics.mean(item.get("score", 0.0) for item in report["text_quality"]), 4
        ) if report["text_quality"] else None,
        "vlm_accuracy_score": round(
            statistics.mean(item.get("score", 0.0) for item in report["vlm"]), 4
        ) if report["vlm"] else None,
        "text_quality_failures": sum(not item.get("ok") for item in report["text_quality"]),
        "vlm_failures": sum(not item.get("ok") for item in report["vlm"]),
    }
    report["host_after"] = _host_snapshot()
    report["finished_at"] = datetime.now().astimezone().isoformat()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True)
    parser.add_argument("--base-url", required=True, help="OpenAI API root, e.g. http://127.0.0.1:8008/v1")
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--fixture-dir")
    parser.add_argument("--suite", choices=("all", "text", "vlm"), default="all")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=900.0)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be >= 1")
    report = run_benchmark(args)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"result: {Path(args.output).expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
