#!/usr/bin/env python3
"""Compare all completed H3 benchmark montages in one VLM request."""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import _vlm_chat_route_for_current_load  # noqa: E402


def parse_json(text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip(), flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise ValueError("VLM result is not a JSON object")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis-root", type=Path, default=ROOT / "artifacts" / "minimax_h3_benchmark" / "analysis")
    args = parser.parse_args()
    entries: list[tuple[str, Path, Path]] = []
    for report_path in sorted(args.analysis_root.glob("*/analysis.json")):
        montage = report_path.parent / "frame_montage.jpg"
        if montage.is_file():
            entries.append((report_path.parent.name.rsplit("_seed", 1)[0], montage, report_path))
    if not entries:
        raise RuntimeError("No benchmark montages found")

    chat_fn, model, route = _vlm_chat_route_for_current_load()
    reviews: dict = {}
    for offset in range(0, len(entries), 3):
        batch = entries[offset:offset + 3]
        content: list[dict] = [{
            "type": "text",
            "text": """Compare the chronological frame montages that follow using one fixed scoring rubric. Each image is labeled by workflow slug. Return only one JSON object whose keys are the exact slugs. For every workflow return: detail_score, face_consistency, hand_object_integrity, texture_detail, motion_continuity (all 0-100, higher is better), jitter_severity and ghosting_severity (0-100, lower is better), visible_defects (array), strengths (array), confidence (low/medium/high), summary (concise Chinese). Judge only visible evidence. Do not claim audio or true lip-sync. Check facial drift, eyes/teeth, fingers and cup contact, double edges, trails, deformation, background flicker, and stable fine detail. Calibrate 50 as visibly flawed but usable, 70 as good, 85 as excellent.""",
        }]
        for slug, montage, _ in batch:
            data_url = "data:image/jpeg;base64," + base64.b64encode(montage.read_bytes()).decode("ascii")
            content.extend([
                {"type": "text", "text": f"workflow_slug: {slug}"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ])
        raw = chat_fn(
            [
                {"role": "system", "content": "You are a conservative video quality evaluator. Return valid JSON only."},
                {"role": "user", "content": content},
            ],
            model=model,
            temperature=0.05,
            max_tokens=1800,
            timeout=600,
            response_format={"type": "json_object"},
        )
        reviews.update(parse_json(raw))
    for slug, _, report_path in entries:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        review = reviews.get(slug)
        if isinstance(review, dict):
            review["route"] = route
            review["scope_note"] = "12-frame montage comparison only; audio and true lip-sync are evaluated separately."
            report["vlm_review"] = review
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    output = {"route": route, "reviewed": len(entries), "reviews": reviews}
    output_path = args.analysis_root / "vlm_comparison.json"
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
