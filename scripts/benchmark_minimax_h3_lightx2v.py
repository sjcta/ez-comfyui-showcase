#!/usr/bin/env python3
"""Benchmark MiniMax-H3 FL2VA accelerators with one fixed I2V task.

This is deliberately a benchmark-only harness.  It materializes API prompts
from the existing FL2VA workflow without registering or changing any product
workflow, config, metadata, or SQLite row.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = (
    ROOT / "data" / "workflows" / "DGX Spark" /
    "i2v_minimax_h3_turbo_4step_dual_clock_int8.json"
)

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.h3_benchmark import (  # noqa: E402
    download_outputs,
    missing_node_types,
    output_descriptors,
    request_json,
    run_profile,
)
from modules.workflow_validation import validate_api_prompt  # noqa: E402


BASE_DIT = "minimax_h3_fl2va_int8_convrot.safetensors"
BASE_CLIP = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
LIGHTX2V_LORA = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
OLD_TURBO_LORA = "minimax_h3_turbo_4step_comfyui.safetensors"


@dataclass(frozen=True)
class Profile:
    name: str
    steps: int
    family: str
    description: str


PROFILES = {
    "native_20": Profile(
        "native_20", 20, "matched_20", "FL2VA INT8 native, RES multistep"
    ),
    "te_speed_20": Profile(
        "te_speed_20", 20, "matched_20", "FL2VA INT8 + TE-Speed"
    ),
    "spectrum_20": Profile(
        "spectrum_20", 20, "matched_20", "FL2VA INT8 + Spectrum"
    ),
    "triple_20": Profile(
        "triple_20", 20, "matched_20", "FL2VA INT8 + SageAttention3 + SolAttn + EasyCache"
    ),
    "old_turbo_4": Profile(
        "old_turbo_4", 4, "distilled_4", "FL2VA INT8 + existing Turbo LoRA + dual-clock sampler"
    ),
    "lightx2v_4": Profile(
        "lightx2v_4", 4, "distilled_4", "FL2VA INT8 + LightX2V v1.0 768p LoRA + official 6/3 shift"
    ),
}


def _node(workflow: dict[str, Any], class_type: str) -> tuple[str, dict[str, Any]]:
    matches = [
        (str(node_id), value)
        for node_id, value in workflow.items()
        if isinstance(value, dict) and value.get("class_type") == class_type
    ]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one {class_type}, got {len(matches)}")
    return matches[0]


def _set_model_consumers(workflow: dict[str, Any], model_ref: list[Any]) -> None:
    for class_type in ("BasicGuider", "BasicScheduler"):
        _, node = _node(workflow, class_type)
        node.setdefault("inputs", {})["model"] = deepcopy(model_ref)


def _remove_lora(workflow: dict[str, Any]) -> None:
    lora_nodes = [
        node_id
        for node_id, value in workflow.items()
        if isinstance(value, dict)
        and value.get("class_type") == "LoraLoaderBypassModelOnly"
    ]
    for node_id in lora_nodes:
        workflow.pop(node_id, None)


def _use_res_multistep(workflow: dict[str, Any], steps: int) -> None:
    sampler_id, sampler = _node(workflow, "MiniMaxH3DualClockEulerSampler")
    workflow[sampler_id] = {
        "inputs": {"sampler_name": "res_multistep"},
        "class_type": "KSamplerSelect",
        "_meta": {"title": "Benchmark RES multistep"},
    }
    _, scheduler = _node(workflow, "BasicScheduler")
    scheduler.setdefault("inputs", {})["steps"] = steps


def _use_euler_with_shift(workflow: dict[str, Any], steps: int) -> None:
    sampler_id, _ = _node(workflow, "MiniMaxH3DualClockEulerSampler")
    workflow[sampler_id] = {
        "inputs": {"sampler_name": "euler"},
        "class_type": "KSamplerSelect",
        "_meta": {"title": "LightX2V official training Euler"},
    }
    _, scheduler = _node(workflow, "BasicScheduler")
    scheduler.setdefault("inputs", {})["steps"] = steps


def _use_dual_clock(workflow: dict[str, Any], steps: int) -> None:
    _, scheduler = _node(workflow, "BasicScheduler")
    scheduler.setdefault("inputs", {})["steps"] = steps


def _add_te_speed(workflow: dict[str, Any]) -> list[Any]:
    workflow["50"] = {
        "inputs": {
            "model": ["1", 0],
            "processing_control_value": 0.12,
            "processing_percent_1": 0.1,
            "processing_percent_2": 0.9,
            "mcs": 2,
            "device": "auto",
            "cache_depth": 0.75,
        },
        "class_type": "TESpeedMiniMaxH3",
        "_meta": {"title": "Benchmark TE-Speed"},
    }
    return ["50", 0]


def _add_spectrum(workflow: dict[str, Any]) -> list[Any]:
    workflow["50"] = {
        "inputs": {
            "model": ["1", 0],
            "enabled": True,
            "blend_weight": 0.5,
            "degree": 4,
            "ridge_lambda": 0.1,
            "window_size": 2.0,
            "flex_window": 0.75,
            "warmup_steps": 5,
            "tail_actual_steps": 1,
            "max_history": 8,
            "history_storage": "system_ram",
            "debug": False,
        },
        "class_type": "SpectrumApplyMiniMaxH3",
        "_meta": {"title": "Benchmark Spectrum"},
    }
    return ["50", 0]


def _add_triple(workflow: dict[str, Any]) -> list[Any]:
    workflow["50"] = {
        "inputs": {"model": ["1", 0], "sage_attention": "sageattn3", "allow_compile": False},
        "class_type": "PathchSageAttentionKJ",
        "_meta": {"title": "Benchmark SageAttention3"},
    }
    workflow["51"] = {
        "inputs": {
            "model": ["50", 0],
            "tau": 1.2,
            "start_percent": 0.2,
            "end_percent": 0.9,
            "min_tokens": 4096,
            "int8_qk": False,
            "sink_conditioning": "exact_kv",
            "morton": True,
            "morton_curve": "3d",
            "int8_pv": False,
            "verbose": False,
            "use_tma": False,
            "dense_blocks": "",
        },
        "class_type": "SolAttnPatch",
        "_meta": {"title": "Benchmark SolAttn"},
    }
    workflow["52"] = {
        "inputs": {
            "model": ["51", 0],
            "reuse_threshold": 0.3,
            "start_percent": 0.2,
            "end_percent": 0.9,
            "verbose": False,
        },
        "class_type": "EasyCache",
        "_meta": {"title": "Benchmark EasyCache"},
    }
    return ["52", 0]


def _add_lightx2v(workflow: dict[str, Any]) -> list[Any]:
    workflow["5"] = {
        "inputs": {
            "model": ["1", 0],
            "lora_name": LIGHTX2V_LORA,
            "strength_model": 1.0,
        },
        "class_type": "LoraLoaderBypassModelOnly",
        "_meta": {"title": "LightX2V v1.0 768p LoRA, alpha 128"},
    }
    workflow["50"] = {
        "inputs": {"model": ["5", 0], "shift_video": 6.0, "shift_audio": 3.0},
        "class_type": "MiniMaxH3SigmaShift",
        "_meta": {"title": "LightX2V official flow shift 6/3"},
    }
    return ["50", 0]


def _add_old_turbo(workflow: dict[str, Any]) -> list[Any]:
    workflow["5"] = {
        "inputs": {
            "model": ["1", 0],
            "lora_name": OLD_TURBO_LORA,
            "strength_model": 1.0,
        },
        "class_type": "LoraLoaderBypassModelOnly",
        "_meta": {"title": "Existing Turbo LoRA"},
    }
    return ["5", 0]


def prepare_workflow(
    profile: Profile,
    *,
    prompt: str,
    reference_image: str,
    width: int,
    height: int,
    frames: int,
    seed: int,
    filename_prefix: str,
) -> dict[str, Any]:
    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    workflow["1"]["inputs"]["unet_name"] = BASE_DIT
    workflow["2"]["inputs"]["clip_name"] = BASE_CLIP
    workflow["10"]["inputs"]["image"] = reference_image
    workflow["11"]["inputs"].update({"width": width, "height": height})
    workflow["20"]["inputs"].update(
        {"prompt": prompt, "width": width, "height": height, "length": frames}
    )
    workflow["30"]["inputs"]["noise_seed"] = seed
    workflow["43"]["inputs"]["filename_prefix"] = filename_prefix

    if profile.name == "native_20":
        _remove_lora(workflow)
        _use_res_multistep(workflow, profile.steps)
        model_ref = ["1", 0]
    elif profile.name == "te_speed_20":
        _remove_lora(workflow)
        _use_res_multistep(workflow, profile.steps)
        model_ref = _add_te_speed(workflow)
    elif profile.name == "spectrum_20":
        _remove_lora(workflow)
        _use_res_multistep(workflow, profile.steps)
        model_ref = _add_spectrum(workflow)
    elif profile.name == "triple_20":
        _remove_lora(workflow)
        _use_res_multistep(workflow, profile.steps)
        model_ref = _add_triple(workflow)
    elif profile.name == "old_turbo_4":
        _use_dual_clock(workflow, profile.steps)
        model_ref = _add_old_turbo(workflow)
    elif profile.name == "lightx2v_4":
        _use_euler_with_shift(workflow, profile.steps)
        model_ref = _add_lightx2v(workflow)
    else:
        raise ValueError(profile.name)

    _set_model_consumers(workflow, model_ref)
    issues = validate_api_prompt(workflow)
    if issues:
        raise ValueError(f"{profile.name}: invalid API prompt: {issues}")
    return workflow


def _ffprobe(path: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,channels,sample_rate",
                "-of", "json", path,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        return {"error": str(exc)}


def _write_manifest(
    output_dir: Path,
    *,
    prompt: str,
    reference_image: str,
    width: int,
    height: int,
    frames: int,
    seed: int,
) -> None:
    manifest = {
        "task": "MiniMax-H3 FL2VA I2V with one fixed first-frame image",
        "base_diffusion_model": BASE_DIT,
        "text_encoder": BASE_CLIP,
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
        "reference_image": reference_image,
        "prompt": prompt,
        "width": width,
        "height": height,
        "frames": frames,
        "fps": 24,
        "seed": seed,
        "profiles": {
            name: {
                "steps": profile.steps,
                "family": profile.family,
                "description": profile.description,
            }
            for name, profile in PROFILES.items()
        },
        "lightx2v_artifact": {
            "repo": "lightx2v/Minimax-h3-Turbo",
            "file": LIGHTX2V_LORA,
            "sha256": "c396a9a06f58399e9df9754b18299818d84a2ddd371724ba48fe4a41221437dc",
            "training_alpha": 128,
            "official_video_flow_shift": 6,
            "official_audio_flow_shift": 3,
        },
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://10.10.10.75:8193")
    parser.add_argument("--profile", action="append", choices=sorted(PROFILES))
    parser.add_argument("--prompt", default=(
        "A woman in a red raincoat walks slowly along a neon-lit riverside at night; "
        "the camera makes a gentle forward tracking move while rain ripples the puddles. "
        "overall_soundscape: steady rain, soft footsteps on wet pavement, and a distant river. "
        "non_diegetic_music: N/A."
    ))
    parser.add_argument("--reference-image", default="codex-smoke/te_speed_smoke_ref_20260804.png")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--width", type=int, default=608)
    parser.add_argument("--height", type=int, default=352)
    parser.add_argument("--frames", type=int, default=39)
    parser.add_argument("--seed", type=int, default=20260813)
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.width % 32 or args.height % 32:
        parser.error("width and height must be multiples of 32")
    if args.frames < 5 or (args.frames - 5) % 17:
        parser.error("frames must follow the MiniMax-H3 17k+5 contract")

    profiles = [PROFILES[name] for name in (args.profile or list(PROFILES))]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    _write_manifest(
        args.output_dir,
        prompt=args.prompt,
        reference_image=args.reference_image,
        width=args.width,
        height=args.height,
        frames=args.frames,
        seed=args.seed,
    )

    results: list[dict[str, Any]] = []
    for profile in profiles:
        workflow = prepare_workflow(
            profile,
            prompt=args.prompt,
            reference_image=args.reference_image,
            width=args.width,
            height=args.height,
            frames=args.frames,
            seed=args.seed,
            filename_prefix=f"h3_lightx2v_benchmark/{profile.name}",
        )
        if args.dry_run:
            path = args.output_dir / f"{profile.name}.workflow.json"
            path.write_text(json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"prepared {path}")
            continue

        from modules.h3_benchmark import BenchmarkProfile

        benchmark_profile = BenchmarkProfile(
            profile.name,
            "benchmark_materialized_fl2va.json",
            profile.steps,
            profile.family,
        )
        started = time.time()
        result = run_profile(
            args.endpoint,
            benchmark_profile,
            workflow,
            timeout=args.timeout,
            output_dir=args.output_dir,
        )
        result["description"] = profile.description
        result["task_family"] = profile.family
        result["elapsed_wall_seconds"] = round(time.time() - started, 3)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False))

    if results:
        rows = [
            "# MiniMax-H3 FL2VA LightX2V benchmark",
            "",
            "All profiles use the same FL2VA INT8 ConvRot DiT, INT8 ConvRot text encoder, "
            "first-frame image, prompt, seed, canvas, frame count, and native audio output.",
            "",
            "| Profile | Family | Steps | Status | Wall time | Output |",
            "|---|---|---:|---|---:|---|",
        ]
        for result in results:
            output = ", ".join(result.get("outputs") or [])
            rows.append(
                f"| {result['profile']} | {result['task_family']} | {result['steps']} | "
                f"{result['status']} | {result['wall_seconds']:.3f}s | {output} |"
            )
        rows.extend([
            "",
            "`matched_20` compares model/runtime accelerators at 20 steps.",
            "`distilled_4` compares the existing Turbo LoRA and LightX2V v1.0 at 4 steps; "
            "these are product-speed profiles, not bit-identical sampling trajectories.",
        ])
        (args.output_dir / "REPORT.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
        print(f"wrote {args.output_dir / 'REPORT.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
