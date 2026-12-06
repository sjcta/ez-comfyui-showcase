"""Read-only report builder for the MiniMax-H3 workflow comparison page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


WORKFLOWS = [
    ("mmx-h3-add-ez-fl2va-ref2va-lora-4step", "EZ · FL2VA/Ref2VA · LoRA 4步", "EZ", "FL2VA/Ref2VA", "LoRA 4步"),
    ("mmx-h3-add-ez-fl2va-ref2va-lora-8step", "EZ · FL2VA/Ref2VA · LoRA 8步", "EZ", "FL2VA/Ref2VA", "LoRA 8步"),
    ("mmx-h3-add-ez-fl2va-ref2va-ess-20step", "EZ · FL2VA/Ref2VA · ESS 20步", "EZ", "FL2VA/Ref2VA", "ESS 20步"),
    ("mmx-h3-add-ez-hybrid-lora-4step", "EZ · Hybrid · LoRA 4步", "EZ", "Hybrid", "LoRA 4步"),
    ("mmx-h3-add-ez-hybrid-lora-8step", "EZ · Hybrid · LoRA 8步", "EZ", "Hybrid", "LoRA 8步"),
    ("mmx-h3-add-ez-hybrid-ess-20step", "EZ · Hybrid · ESS 20步", "EZ", "Hybrid", "ESS 20步"),
    ("mmx-h3-add-T8-fl2va-ref2va-lora-8step", "T8 · FL2VA/Ref2VA · LoRA 8步", "T8", "FL2VA/Ref2VA", "LoRA 8步"),
    ("mmx-h3-add-T8-fl2va-ref2va-lora-4step", "T8 · FL2VA/Ref2VA · LoRA 4步", "T8", "FL2VA/Ref2VA", "LoRA 4步"),
    ("mmx-h3-add-T8-fl2va-ref2va-ess-20step", "T8 · FL2VA/Ref2VA · ESS 20步", "T8", "FL2VA/Ref2VA", "ESS 20步"),
    ("mmx-h3-add-T8-hybrid-lora-4step", "T8 · Hybrid · LoRA 4步", "T8", "Hybrid", "LoRA 4步"),
    ("mmx-h3-add-T8-hybrid-lora-8step", "T8 · Hybrid · LoRA 8步", "T8", "Hybrid", "LoRA 8步"),
    ("mmx-h3-add-T8-hybrid-ess-20step", "T8 · Hybrid · ESS 20步", "T8", "Hybrid", "ESS 20步"),
    ("mmx-h3-fasth3-vsa-sol-int8-1080p", "FastH3 VSA + Sol Attention · INT8", "VSA", "FL2VA/Ref2VA", "FastH3 4步"),
    ("mmx-h3-fasth3-vsa-sol-ez-4step", "FastH3 VSA + Sol · EZ 4步", "EZ", "FastH3 VSA", "FastH3 4步"),
    ("mmx-h3-fasth3-vsa-sol-t8-4step-exp", "FastH3 VSA + Sol · T8 4步", "T8", "FastH3 VSA", "FastH3 4步"),
    ("mmx-h3-fasth3-vsa-kijai-ex3-realism-8step-test", "Kijai Ex3 · VSA + Realism · 8步", "Kijai", "FastH3 VSA Ref2VA", "Realism 8步"),
    ("mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-8step-test", "Kijai Ex3 · VSA + Realism + EZ · 8步", "EZ", "FastH3 VSA Ref2VA", "Realism 8步"),
    ("mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-uncen-8step-test", "Kijai Ex3 · VSA + Realism + EZ Uncen · 8步", "EZ Uncen", "FastH3 VSA Ref2VA", "Realism 8步"),
    ("mmx-h3-fasth3-vsa-kijai-ex1-turbo-realism-8step-test", "Kijai Ex1 · VSA + Turbo + Realism · 8步", "Kijai", "FastH3 VSA Ref2VA", "Turbo+Realism 8步"),
    ("mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-8step-test", "Kijai Ex2 · FP8 + Turbo + Realism · 8步", "Kijai", "MiniMax-H3 Ref2VA FP8", "Turbo+Realism 8步"),
    ("mmx-h3-fasth3-preview-v1", "FastH3 Preview v1 · 官方 BF16", "官方", "T2VA", "FastH3 4步"),
]


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _result_file(artifact_dir: Path, slug: str, seed: int) -> Path:
    aliases = {
        "mmx-h3-fasth3-vsa-sol-int8-1080p": f"fasth3_vsa_480p_seed{seed}_result.json",
        "mmx-h3-fasth3-vsa-sol-ez-4step": f"fasth3_vsa_sol_ez_4step_seed{seed}.json",
        "mmx-h3-fasth3-preview-v1": f"fasth3_preview_v1_480p_seed{seed}_result.json",
    }
    candidates = [
        artifact_dir / f"{slug}_seed{seed}_result.json",
        artifact_dir / f"{slug.replace('-', '_')}_seed{seed}_result.json",
    ]
    if slug in aliases:
        candidates.insert(0, artifact_dir / aliases[slug])
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def _analysis_file(artifact_dir: Path, slug: str, seed: int) -> Path:
    return artifact_dir / "analysis" / f"{slug}_seed{seed}" / "analysis.json"


def _job_output(job: dict[str, Any]) -> str:
    return str(job.get("image") or job.get("image_path") or job.get("filename") or "").replace("\\", "/").lstrip("/")


def _performance_override(artifact_dir: Path, slug: str, seed: int) -> dict[str, Any]:
    overrides = _read_json(artifact_dir / "performance_overrides.json").get("overrides", {})
    if not isinstance(overrides, dict):
        return {}
    value = overrides.get(f"{slug}:seed{seed}", {})
    return value if isinstance(value, dict) else {}


def _quality_verdict(analysis: dict[str, Any]) -> tuple[str, str]:
    visual = analysis.get("visual_metrics") if isinstance(analysis.get("visual_metrics"), dict) else {}
    sharpness = visual.get("sharpness_laplacian") if isinstance(visual.get("sharpness_laplacian"), dict) else {}
    audio = analysis.get("audio_metrics") if isinstance(analysis.get("audio_metrics"), dict) else {}
    asr = audio.get("asr") if isinstance(audio.get("asr"), dict) else {}
    reasons = []
    if isinstance(sharpness.get("mean"), (int, float)) and sharpness["mean"] < 40:
        reasons.append("画面细节严重不足")
    if isinstance(audio.get("integrated_lufs"), (int, float)) and audio["integrated_lufs"] < -30:
        reasons.append("音频过低或近静音")
    if isinstance(asr.get("character_error_rate"), (int, float)) and asr["character_error_rate"] > 0.5:
        reasons.append("台词严重偏离")
    if reasons:
        return "failed", "、".join(reasons)
    true_peak = audio.get("true_peak_dbfs")
    if isinstance(true_peak, (int, float)) and true_peak > 0:
        return "warning", f"音频 true peak +{true_peak:g} dBTP，存在削顶风险"
    return "passed", ""


def _cross_seed_summary(artifact_dir: Path, slug: str) -> dict[str, Any]:
    samples = []
    for sample_seed in (4242, 92821):
        result = _read_json(_result_file(artifact_dir, slug, sample_seed))
        job = result.get("job") if isinstance(result.get("job"), dict) else {}
        analysis = _read_json(_analysis_file(artifact_dir, slug, sample_seed))
        performance = job.get("performance") if isinstance(job.get("performance"), dict) else {}
        durations = performance.get("durations") if isinstance(performance.get("durations"), dict) else {}
        override = _performance_override(artifact_dir, slug, sample_seed)
        visual = analysis.get("visual_metrics") if isinstance(analysis.get("visual_metrics"), dict) else {}
        sharpness = visual.get("sharpness_laplacian") if isinstance(visual.get("sharpness_laplacian"), dict) else {}
        audio = analysis.get("audio_metrics") if isinstance(analysis.get("audio_metrics"), dict) else {}
        asr = audio.get("asr") if isinstance(audio.get("asr"), dict) else {}
        if job.get("status") == "done" and analysis:
            samples.append({
                "seed": sample_seed,
                "total_sec": override.get("total_sec", durations.get("total_sec")),
                "sharpness": sharpness.get("mean"),
                "cer": asr.get("character_error_rate"),
            })
    sharpness_values = [item["sharpness"] for item in samples if isinstance(item.get("sharpness"), (int, float))]
    time_values = [item["total_sec"] for item in samples if isinstance(item.get("total_sec"), (int, float))]
    cer_values = [item["cer"] for item in samples if isinstance(item.get("cer"), (int, float))]
    return {
        "sample_count": len(samples),
        "samples": samples,
        "mean_total_sec": round(sum(time_values) / len(time_values), 3) if time_values else None,
        "mean_sharpness": round(sum(sharpness_values) / len(sharpness_values), 3) if sharpness_values else None,
        "sharpness_range": round(max(sharpness_values) - min(sharpness_values), 3) if sharpness_values else None,
        "worst_cer": max(cer_values) if cer_values else None,
    }


def build_h3_benchmark_report(project_root: Path, *, seed: int = 4242) -> dict[str, Any]:
    artifact_dir = project_root / "artifacts" / "minimax_h3_benchmark"
    session_review = _read_json(artifact_dir / "analysis" / f"session_visual_review_seed{seed}.json")
    session_reviews = session_review.get("reviews") if isinstance(session_review.get("reviews"), dict) else {}
    rows: list[dict[str, Any]] = []
    for slug, label, branch, family, acceleration in WORKFLOWS:
        result = _read_json(_result_file(artifact_dir, slug, seed))
        job = result.get("job") if isinstance(result.get("job"), dict) else {}
        analysis = _read_json(_analysis_file(artifact_dir, slug, seed))
        if isinstance(session_reviews.get(slug), dict):
            analysis["vlm_review"] = {
                **session_reviews[slug],
                "route": "codex_session_vision",
                "scope_note": session_review.get("scope_note", ""),
            }
        status = str(job.get("status") or "pending")
        disabled_reason = ""
        if slug == "mmx-h3-fasth3-preview-v1":
            status = "blocked"
            disabled_reason = "官方 BF16 在 DGX Spark 标准 EZ 链路触发整机级统一内存 OOM，已停用，等待量化权重。"
        performance = job.get("performance") if isinstance(job.get("performance"), dict) else {}
        durations = performance.get("durations") if isinstance(performance.get("durations"), dict) else {}
        override = _performance_override(artifact_dir, slug, seed)
        output = str(override.get("output") or _job_output(job))
        quality_status, quality_reason = _quality_verdict(analysis)
        visual_review = analysis.get("vlm_review") if isinstance(analysis.get("vlm_review"), dict) else {}
        human_verdict = str(visual_review.get("human_verdict") or "").strip().lower()
        if human_verdict in {"failed", "warning", "passed"}:
            quality_status = human_verdict
            quality_reason = str(visual_review.get("human_reason") or quality_reason).strip()
        row = {
            "slug": slug,
            "workflow": f"{slug}.json",
            "label": label,
            "branch": branch,
            "family": family,
            "acceleration": acceleration,
            "seed": seed,
            "status": status,
            "disabled_reason": disabled_reason,
            "job_id": str(override.get("job_id") or job.get("id") or result.get("submission", {}).get("job_id") or ""),
            "prompt_id": str(job.get("prompt_id") or ""),
            "output": output,
            "video_url": f"/api/images/{output}" if output else "",
            "thumbnail_url": f"/api/thumbs/{job.get('thumb')}" if job.get("thumb") else "",
            "cold_start": performance.get("cold_start"),
            "total_sec": override.get("total_sec", durations.get("total_sec")),
            "startup_sec": durations.get("startup_sec"),
            "execution_sec": override.get("execution_sec", durations.get("execution_sec")),
            "quality_status": quality_status if status == "done" else "unknown",
            "quality_reason": quality_reason,
            "cross_seed": _cross_seed_summary(artifact_dir, slug),
            "analysis": analysis,
        }
        rows.append(row)
    completed = sum(row["status"] == "done" and bool(row["output"]) for row in rows)
    failed = sum(row["status"] in {"error", "failed"} for row in rows)
    quality_failed = sum(row["quality_status"] == "failed" for row in rows)
    quality_warning = sum(row["quality_status"] == "warning" for row in rows)
    return {
        "title": "MiniMax-H3 5秒 480p 统一脚本评测",
        "seed": seed,
        "acceptance": "必须由 EZ /api/generate 标准链路完成并写入历史记录",
        "rows": rows,
        "summary": {"total": len(rows), "completed": completed, "failed": failed, "quality_failed": quality_failed, "quality_warning": quality_warning, "pending": len(rows) - completed - failed},
    }
