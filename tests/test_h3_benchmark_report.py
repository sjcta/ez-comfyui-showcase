import json
from pathlib import Path

from modules.h3_benchmark_report import build_h3_benchmark_report
from scripts.run_ez_workflow_canary import synchronize_seed_fields


def test_report_accepts_current_ez_image_result_field(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    artifacts.mkdir(parents=True)
    result = {
        "job": {
            "id": "job-1",
            "status": "done",
            "image": "user/date/video.mp4",
            "thumb": "user/date/video_thumb.jpg",
            "performance": {"durations": {"total_sec": 12.5, "execution_sec": 11.0}},
        }
    }
    (artifacts / "mmx-h3-add-ez-fl2va-ref2va-lora-4step_seed4242_result.json").write_text(
        json.dumps(result), encoding="utf-8"
    )

    report = build_h3_benchmark_report(tmp_path)
    row = report["rows"][0]

    assert row["status"] == "done"
    assert row["video_url"] == "/api/images/user/date/video.mp4"
    assert row["total_sec"] == 12.5
    assert report["summary"]["completed"] == 1


def test_official_bf16_is_reported_as_blocked_even_after_runtime_error(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    artifacts.mkdir(parents=True)
    (artifacts / "fasth3_preview_v1_480p_seed4242_result.json").write_text(
        json.dumps({"job": {"status": "error", "message": "runtime stopped"}}),
        encoding="utf-8",
    )

    report = build_h3_benchmark_report(tmp_path)
    row = next(item for item in report["rows"] if item["slug"] == "mmx-h3-fasth3-preview-v1")

    assert row["status"] == "blocked"
    assert "OOM" in row["disabled_reason"]


def test_benchmark_page_assets_exist():
    root = Path(__file__).resolve().parents[1]
    html = (root / "static" / "h3-benchmark.html").read_text(encoding="utf-8")

    assert "MMX-H3 工作流评测" in html
    assert "static/js/h3-benchmark.js?v=5" in html
    assert "seedSelect" in html
    assert "scatterChart" in html
    assert "radarChart" in html
    assert "metricMatrix" in html
    assert (root / "static" / "css" / "h3-benchmark.css").is_file()


def test_canary_seed_overrides_sampler_seed_fields():
    fields = {"129::noise_seed": 4242, "9::noise_seed": 4242, "22::seed": 7, "7::steps": 8}

    synchronized = synchronize_seed_fields(fields, 92821)

    assert synchronized["129::noise_seed"] == 92821
    assert synchronized["9::noise_seed"] == 92821
    assert synchronized["22::seed"] == 92821
    assert synchronized["7::steps"] == 8


def test_report_marks_content_failure_and_uses_performance_override(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    analysis_dir = artifacts / "analysis" / "mmx-h3-add-ez-hybrid-lora-4step_seed92821"
    analysis_dir.mkdir(parents=True)
    result = {"job": {"id": "cached", "status": "done", "image": "cached.mp4", "performance": {"durations": {"total_sec": 0.7, "execution_sec": 0.2}}}}
    (artifacts / "mmx-h3-add-ez-hybrid-lora-4step_seed92821_result.json").write_text(json.dumps(result), encoding="utf-8")
    (analysis_dir / "analysis.json").write_text(json.dumps({"visual_metrics": {"sharpness_laplacian": {"mean": 24}}, "audio_metrics": {"integrated_lufs": -42, "asr": {"character_error_rate": 0.9}}}), encoding="utf-8")
    (artifacts / "performance_overrides.json").write_text(json.dumps({"overrides": {"mmx-h3-add-ez-hybrid-lora-4step:seed92821": {"job_id": "real", "output": "real.mp4", "total_sec": 110, "execution_sec": 109}}}), encoding="utf-8")

    report = build_h3_benchmark_report(tmp_path, seed=92821)
    row = next(item for item in report["rows"] if item["slug"] == "mmx-h3-add-ez-hybrid-lora-4step")

    assert row["job_id"] == "real"
    assert row["total_sec"] == 110
    assert row["quality_status"] == "failed"
    assert report["summary"]["quality_failed"] == 1


def test_report_marks_positive_true_peak_as_content_warning(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    analysis_dir = artifacts / "analysis" / "mmx-h3-add-T8-hybrid-lora-8step_seed4242"
    analysis_dir.mkdir(parents=True)
    (artifacts / "mmx-h3-add-T8-hybrid-lora-8step_seed4242_result.json").write_text(
        json.dumps({"job": {"status": "done", "image": "video.mp4"}}), encoding="utf-8"
    )
    (analysis_dir / "analysis.json").write_text(
        json.dumps({"audio_metrics": {"true_peak_dbfs": 1.3, "asr": {"character_error_rate": 0}}}),
        encoding="utf-8",
    )

    report = build_h3_benchmark_report(tmp_path)
    row = next(item for item in report["rows"] if item["slug"] == "mmx-h3-add-T8-hybrid-lora-8step")

    assert row["quality_status"] == "warning"
    assert "+1.3 dBTP" in row["quality_reason"]
    assert report["summary"]["quality_warning"] == 1


def test_human_playback_verdict_overrides_automatic_metrics(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    analysis_dir = artifacts / "analysis" / "mmx-h3-fasth3-vsa-sol-ez-4step_seed4242"
    analysis_dir.mkdir(parents=True)
    (artifacts / "fasth3_vsa_sol_ez_4step_seed4242.json").write_text(
        json.dumps({"job": {"status": "done", "image": "video.mp4"}}), encoding="utf-8"
    )
    (analysis_dir / "analysis.json").write_text(
        json.dumps({"visual_metrics": {"sharpness_laplacian": {"mean": 100}}, "audio_metrics": {"integrated_lufs": -18}}),
        encoding="utf-8",
    )
    (artifacts / "analysis" / "session_visual_review_seed4242.json").write_text(
        json.dumps({"reviews": {"mmx-h3-fasth3-vsa-sol-ez-4step": {"human_verdict": "failed", "human_reason": "完整播放确认采样不足"}}}),
        encoding="utf-8",
    )

    report = build_h3_benchmark_report(tmp_path)
    row = next(item for item in report["rows"] if item["slug"] == "mmx-h3-fasth3-vsa-sol-ez-4step")

    assert row["quality_status"] == "failed"
    assert row["quality_reason"] == "完整播放确认采样不足"


def test_kijai_sample_rows_are_included_and_prompt_leak_fails_audio(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    slug = "mmx-h3-fasth3-vsa-kijai-ex3-realism-8step-test"
    analysis_dir = artifacts / "analysis" / f"{slug}_seed4242"
    analysis_dir.mkdir(parents=True)
    (artifacts / f"{slug}_seed4242_result.json").write_text(
        json.dumps({"job": {"status": "done", "image": "kijai.mp4"}}), encoding="utf-8"
    )
    (analysis_dir / "analysis.json").write_text(
        json.dumps({"audio_metrics": {"integrated_lufs": -11.4, "asr": {"character_error_rate": 0.9231}}}),
        encoding="utf-8",
    )

    report = build_h3_benchmark_report(tmp_path)
    row = next(item for item in report["rows"] if item["slug"] == slug)

    assert row["status"] == "done"
    assert row["branch"] == "Kijai"
    assert row["quality_status"] == "failed"
    assert "台词严重偏离" in row["quality_reason"]


def test_kijai_ez_prompt_safe_row_is_included(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    slug = "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-8step-test"
    analysis_dir = artifacts / "analysis" / f"{slug}_seed4242"
    analysis_dir.mkdir(parents=True)
    (artifacts / f"{slug}_seed4242_result.json").write_text(
        json.dumps({"job": {"status": "done", "image": "kijai-ez.mp4"}}), encoding="utf-8"
    )
    (analysis_dir / "analysis.json").write_text(
        json.dumps({"audio_metrics": {"integrated_lufs": -12.3, "asr": {"character_error_rate": 0.0}}}),
        encoding="utf-8",
    )

    report = build_h3_benchmark_report(tmp_path)
    row = next(item for item in report["rows"] if item["slug"] == slug)

    assert row["status"] == "done"
    assert row["branch"] == "EZ"
    assert row["quality_status"] == "passed"


def test_kijai_ez_uncen_row_is_included(tmp_path: Path):
    artifacts = tmp_path / "artifacts" / "minimax_h3_benchmark"
    slug = "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-uncen-8step-test"
    analysis_dir = artifacts / "analysis" / f"{slug}_seed4242"
    analysis_dir.mkdir(parents=True)
    (artifacts / f"{slug}_seed4242_result.json").write_text(
        json.dumps({"job": {"status": "done", "image": "kijai-ez-uncen.mp4"}}), encoding="utf-8"
    )
    (analysis_dir / "analysis.json").write_text(
        json.dumps({"audio_metrics": {"integrated_lufs": -13.4, "asr": {"character_error_rate": 0.0}}}),
        encoding="utf-8",
    )

    report = build_h3_benchmark_report(tmp_path)
    row = next(item for item in report["rows"] if item["slug"] == slug)

    assert row["status"] == "done"
    assert row["branch"] == "EZ Uncen"
    assert row["quality_status"] == "passed"
