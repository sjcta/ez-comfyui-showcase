#!/usr/bin/env python3
"""Run an isolated MiniMax-H3 Ref2V LoRA comparison."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "i2v_minimax_h3_turbo_4step_ref2va_dual_clock_int8.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
REF2V_LORA = "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors"
CURRENT_LORA = "minimax_h3_turbo_v4_step600_ema_comfyui.safetensors"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.h3_benchmark import (  # noqa: E402
    BenchmarkProfile,
    run_profile,
)
from modules.multi_reference_workflow import (  # noqa: E402
    MULTI_REFERENCE_IMAGES_FIELD,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt  # noqa: E402


def _nodes(workflow: dict[str, Any], class_type: str) -> list[tuple[str, dict[str, Any]]]:
    return [
        (str(node_id), node)
        for node_id, node in workflow.items()
        if isinstance(node, dict) and node.get("class_type") == class_type
    ]


def _one(workflow: dict[str, Any], class_type: str) -> tuple[str, dict[str, Any]]:
    matches = _nodes(workflow, class_type)
    if len(matches) != 1:
        raise ValueError(f"expected one {class_type}, got {len(matches)}")
    return matches[0]


def prepare_workflow(
    *,
    mode: str,
    prompt: str,
    reference_image: str,
    width: int,
    height: int,
    frames: int,
    seed: int,
    filename_prefix: str,
) -> dict[str, Any]:
    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    h3_id, h3_node = _one(workflow, "MiniMaxH3ReferenceToVideo")

    fields = {
        f"{h3_id}::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps([reference_image]),
        f"{h3_id}::__multi_reference_videos": "[]",
        f"{h3_id}::__multi_reference_audios": "[]",
    }
    apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
    h3_node.setdefault("inputs", {}).update(
        {
            "prompt": prompt,
            "width": width,
            "height": height,
            "length": frames,
            "ref_image_size": "match",
        }
    )

    lora_id, lora_node = _one(workflow, "LoraLoaderBypassModelOnly")
    if mode == "current":
        lora_node.setdefault("inputs", {})["lora_name"] = CURRENT_LORA
        model_ref = [lora_id, 0]
    elif mode == "lightx2v":
        workflow[lora_id] = {
            "inputs": {
                "model": ["1", 0],
                "lora_name": REF2V_LORA,
                "strength_model": 1.0,
            },
            "class_type": "LoraLoaderModelOnly",
            "_meta": {"title": "LightX2V Ref2V 4-step LoRA"},
        }
        sampler_id, _ = _one(workflow, "MiniMaxH3DualClockEulerSampler")
        workflow[sampler_id] = {
            "inputs": {"sampler_name": "euler"},
            "class_type": "KSamplerSelect",
            "_meta": {"title": "LightX2V Ref2V official Euler"},
        }
        workflow["50"] = {
            "inputs": {
                "model": [lora_id, 0],
                "shift_video": 12.0,
                "shift_audio": 3.0,
            },
            "class_type": "MiniMaxH3SigmaShift",
            "_meta": {"title": "LightX2V Ref2V flow shift 12/3"},
        }
        model_ref = ["50", 0]
    else:
        raise ValueError(f"unsupported mode: {mode}")

    for class_type in ("BasicGuider", "BasicScheduler"):
        _, node = _one(workflow, class_type)
        node.setdefault("inputs", {})["model"] = model_ref
    _, scheduler = _one(workflow, "BasicScheduler")
    scheduler.setdefault("inputs", {}).update(
        {"steps": 4, "scheduler": "simple", "denoise": 1.0}
    )
    _, noise = _one(workflow, "RandomNoise")
    noise.setdefault("inputs", {})["noise_seed"] = seed
    _, save_video = _one(workflow, "SaveVideo")
    save_video.setdefault("inputs", {})["filename_prefix"] = filename_prefix

    issues = validate_api_prompt(workflow)
    if issues:
        raise ValueError(f"invalid Ref2V API prompt: {issues}")
    return workflow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("current", "lightx2v"), default="lightx2v")
    parser.add_argument("--endpoint", default="http://10.10.10.75:8193")
    parser.add_argument("--reference-image", default="codex-smoke/te_speed_smoke_ref_20260804.png")
    parser.add_argument("--prompt", default=(
        "<Picture 1> is the identity and appearance reference. "
        "The subject turns slowly toward the camera in a cinematic medium shot with stable identity, "
        "natural motion, realistic lighting, and clean native stereo audio. "
        "overall_soundscape: quiet room tone and soft fabric movement. "
        "non_diegetic_music: N/A."
    ))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--width", type=int, default=608)
    parser.add_argument("--height", type=int, default=352)
    parser.add_argument("--frames", type=int, default=39)
    parser.add_argument("--seed", type=int, default=20260817)
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.width % 32 or args.height % 32:
        parser.error("width and height must be multiples of 32")
    if args.frames < 5 or (args.frames - 5) % 17:
        parser.error("frames must follow the MiniMax-H3 17k+5 contract")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    workflow = prepare_workflow(
        mode=args.mode,
        prompt=args.prompt,
        reference_image=args.reference_image,
        width=args.width,
        height=args.height,
        frames=args.frames,
        seed=args.seed,
        filename_prefix=f"h3_lightx2v_ref2v/{args.mode}_4step",
    )
    if args.dry_run:
        path = args.output_dir / f"{args.mode}_4step.workflow.json"
        path.write_text(json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8")
        print(path)
        return 0

    profile = BenchmarkProfile(f"{args.mode}_ref2v_4", WORKFLOW_NAME, 4, "ref2v")
    result = run_profile(
        args.endpoint,
        profile,
        workflow,
        timeout=args.timeout,
        output_dir=args.output_dir,
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
