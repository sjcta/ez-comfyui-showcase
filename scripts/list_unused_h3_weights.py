#!/usr/bin/env python3
"""List H3 weights that enabled workflows no longer reference.

Dry run only. This script never deletes files. Run it on the DGX, where the
weights actually live, and review the printed paths before any cleanup.

    python3 scripts/list_unused_h3_weights.py --models /path/to/ComfyUI/models
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules.h3_catalog import is_h3_generation_workflow  # noqa: E402

# Linked by Tela 0.4.22 or still used by the two kept Comfy H3 workflows.
KEEP_BASENAMES = {
    "minimax_h3_fl2va_int8_convrot.safetensors",
    "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "minimax_h3_ref2va_int8_convrot.safetensors",
    "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors",
    "minimax_h3_video_vae_fp16.safetensors",
    "minimax_h3_audio_vae_fp32.safetensors",
    "minimax_h3_video_vae_int8_convrot.safetensors",
    "minimax_h3_audio_vae_int8_convrot.safetensors",
}

# Present on the DGX according to the operator note, but not required by the
# three remaining H3 cards or by Tela INT8. Confirm before deleting.
KNOWN_CANDIDATES = {
    "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors": "only the deactivated Hybrid H3 workflows",
    "minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors": "turbo LoRA; Tela runs with --lora none",
    "minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors": "turbo LoRA; Tela runs with --lora none",
    "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors": "turbo LoRA; Tela runs with --lora none",
    "minimax_h3_turbo_v4_step600_ema_comfyui.safetensors": "turbo LoRA; Tela runs with --lora none",
    "h3-realism-people-t2v-i2v-r2v.safetensors": "style LoRA on deactivated H3 cards",
    "minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors": "deactivated FastH3 VSA card",
    "minimax_h3_ref2va_pruned_fp8_scaled.safetensors": "deactivated Ref2VA fp8 experiments",
    "minimax_h3_latent_upscaler_3d_fp16.safetensors": "deactivated H3 latent upscaler",
    "minimax_h3_ref2va_pruned_int8_convrot.safetensors": "pruned Ref2VA; Tela uses the unpruned INT8 checkpoint",
}


def _weight_names(path: Path) -> set[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    names: set[str] = set()

    def visit(value) -> None:
        if isinstance(value, dict):
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, str) and value.endswith((".safetensors", ".gguf", ".pt", ".ckpt")):
            names.add(os.path.basename(value))

    visit(payload)
    return names


def _enabled_map(meta_path: Path) -> dict[str, bool]:
    manifest = json.loads(meta_path.read_text(encoding="utf-8"))
    return {name: bool(entry.get("enabled", True)) for name, entry in manifest.items()}


def _du(path: Path) -> str:
    completed = subprocess.run(["du", "-shL", str(path)], capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        return "size unknown"
    return completed.stdout.split()[0] if completed.stdout.split() else "size unknown"


def _find(root: Path, basename: str) -> list[Path]:
    if not root.is_dir():
        return []
    return [item for item in root.rglob(basename) if item.is_file() or item.is_symlink()]


def _protected_realpaths(tela_models: Path) -> set[Path]:
    protected: set[Path] = set()
    if not tela_models.is_dir():
        return protected
    for basename in KEEP_BASENAMES:
        for path in _find(tela_models, basename):
            try:
                protected.add(path.resolve())
            except OSError:
                continue
    return protected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default=os.environ.get("COMFYUI_MODELS", ""), help="ComfyUI models directory")
    parser.add_argument("--tela-models", default=os.environ.get("TELA_MODELS") or os.environ.get("EZ_TELA_MODELS") or "/home/sjcta/tela-eval/models")
    parser.add_argument("--meta", default=str(ROOT / "data" / "wf_meta.json"))
    args = parser.parse_args()

    enabled = _enabled_map(Path(args.meta))
    workflow_root = ROOT / "data" / "workflows"
    used_by_enabled: set[str] = set()
    used_by_disabled_h3: dict[str, list[str]] = {}
    for path in workflow_root.rglob("*.json"):
        name = path.name
        names = _weight_names(path)
        if enabled.get(name, True):
            used_by_enabled.update(names)
            continue
        if is_h3_generation_workflow(name):
            for weight in names:
                used_by_disabled_h3.setdefault(weight, []).append(name)

    candidates = {
        weight: workflows
        for weight, workflows in used_by_disabled_h3.items()
        if weight not in used_by_enabled and weight not in KEEP_BASENAMES
    }
    for weight, reason in KNOWN_CANDIDATES.items():
        if weight not in used_by_enabled and weight not in KEEP_BASENAMES:
            candidates.setdefault(weight, [reason])

    models_root = Path(args.models) if args.models else None
    tela_models = Path(args.tela_models)
    protected = _protected_realpaths(tela_models)

    print("# DRY RUN — this script does not delete files")
    print(f"# enabled workflows still reference {len(used_by_enabled)} weight files")
    print(f"# Tela model dir: {tela_models}")
    print(f"# ComfyUI models dir: {models_root or '(not set; sizes stay unknown until you pass --models)'}")
    print()

    if not candidates:
        print("No unused H3 weight candidates.")
        return 0

    for weight in sorted(candidates):
        reason = ", ".join(sorted(set(candidates[weight]))[:4])
        locations = _find(models_root, weight) if models_root else []
        if not locations and tela_models.is_dir():
            locations = _find(tela_models, weight)
        if not locations:
            print(f"CANDIDATE  {weight}")
            print("  status: not found on this machine; size unknown until run on the DGX")
            print(f"  why: {reason}")
            print(f"  # rm -f -- '<models>/**/{weight}'")
            print()
            continue
        for path in locations:
            try:
                real = path.resolve()
            except OSError:
                real = path
            if real in protected or path.name in KEEP_BASENAMES:
                print(f"KEEP       {path}")
                print("  why: real path is a Tela or active-workflow weight")
                print()
                continue
            print(f"CANDIDATE  {path}")
            print(f"  size: {_du(path)}")
            print(f"  why: {reason}")
            print(f"  # rm -f -- {str(path)!r}")
            print()
    print("Review every CANDIDATE on the DGX before deleting. Do not remove KEEP lines.")
    print("Pika Flex Ref2VA LoRA is not installed; do not download it, INT4, or W4A8.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
