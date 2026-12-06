#!/usr/bin/env python3
"""Build the five missing T8/AddGuide workflow matrix variants."""

from __future__ import annotations

import copy
import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"
META_PATH = ROOT / "data" / "wf_meta.json"
DB_PATH = ROOT / "data" / "generation.db"
BASE_NAME = "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json"
FL_MODEL = "minimax_h3_fl2va_int8_convrot.safetensors"
HYBRID_MODEL = "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors"
T8_LORA = "minimax_h3_turbo_v4_step600_ema_comfyui.safetensors"
FOUR_STEP_LORA = "minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors"
EIGHT_STEP_LORA = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"


VARIANTS = (
    {
        "name": "mmx-h3-add-T8-fl2va-ref2va-lora-4step.json",
        "family": "FL2VA/Ref2VA",
        "model": FL_MODEL,
        "acceleration": "LoRA 4步",
        "steps": 4,
        "lora": FOUR_STEP_LORA,
        "sort_order": -24,
    },
    {
        "name": "mmx-h3-add-T8-fl2va-ref2va-ess-20step.json",
        "family": "FL2VA/Ref2VA",
        "model": FL_MODEL,
        "acceleration": "ESS 20步",
        "steps": 20,
        "lora": None,
        "sort_order": -25,
    },
    {
        "name": "mmx-h3-add-T8-hybrid-lora-4step.json",
        "family": "Hybrid",
        "model": HYBRID_MODEL,
        "acceleration": "LoRA 4步",
        "steps": 4,
        "lora": FOUR_STEP_LORA,
        "sort_order": -26,
    },
    {
        "name": "mmx-h3-add-T8-hybrid-lora-8step.json",
        "family": "Hybrid",
        "model": HYBRID_MODEL,
        "acceleration": "LoRA 8步",
        "steps": 8,
        "lora": EIGHT_STEP_LORA,
        "sort_order": -27,
    },
    {
        "name": "mmx-h3-add-T8-hybrid-ess-20step.json",
        "family": "Hybrid",
        "model": HYBRID_MODEL,
        "acceleration": "ESS 20步",
        "steps": 20,
        "lora": None,
        "sort_order": -28,
    },
)


def _write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _ess_nodes() -> dict[str, dict]:
    return {
        "17": {
            "class_type": "PathchSageAttentionKJ",
            "inputs": {"model": ["1", 0], "sage_attention": "sageattn3", "allow_compile": False},
        },
        "21": {
            "class_type": "SolAttnPatch",
            "inputs": {
                "model": ["17", 0], "tau": 1.2, "start_percent": 0.2,
                "end_percent": 0.9, "min_tokens": 12288, "int8_qk": True,
                "sink_conditioning": "exact_kv_and_rows", "morton": True,
                "morton_curve": "2d_frame", "int8_pv": True, "verbose": False,
                "use_tma": False, "dense_blocks": "",
            },
        },
        "22": {
            "class_type": "EasyCache",
            "inputs": {
                "model": ["21", 0], "reuse_threshold": 0.3,
                "start_percent": 0.2, "end_percent": 0.9, "verbose": False,
            },
        },
    }


def build_workflow(base: dict, variant: dict) -> dict:
    workflow = copy.deepcopy(base)
    workflow["1"]["inputs"]["unet_name"] = variant["model"]
    workflow["7"]["inputs"]["steps"] = variant["steps"]
    workflow["12"]["inputs"]["filename_prefix"] = f"video/{variant['name'][:-5]}"
    if variant["lora"]:
        workflow["2"]["inputs"]["lora_name"] = variant["lora"]
        workflow["2"]["inputs"]["model"] = ["1", 0]
        workflow["7"]["inputs"]["model"] = ["2", 0]
    else:
        workflow.pop("2", None)
        workflow.update(_ess_nodes())
        workflow["7"]["inputs"]["model"] = ["22", 0]
    return workflow


def build_config(base: dict, variant: dict) -> dict:
    config = copy.deepcopy(base)
    family = variant["family"]
    acceleration = variant["acceleration"]
    steps = variant["steps"]
    experimental = "（实验）" if variant["lora"] else ""
    config["workflow"] = variant["name"]
    config["display_name"] = f"MMX-H3-Add · T8 · {family} · {acceleration}{experimental}"
    if variant["lora"] == FOUR_STEP_LORA:
        acceleration_note = f"T8 双时钟 {steps}步 + LightX2V LoRA v1.1，不叠加 ESS"
    elif variant["lora"]:
        acceleration_note = f"T8 双时钟 {steps}步 + {acceleration}，不叠加 ESS"
    else:
        acceleration_note = "T8 双时钟 20步，模型链实际接入 Sage Attention + Sol Attention + EasyCache"
    config["description"] = (
        f"{family} 权重；{acceleration_note}。15秒以内单段生成，20秒以上按15秒上限串联 AddGuide；"
        "最终按原生24fps输出并执行 T8 固定相位异常帧修正。"
    )
    required = [
        f"diffusion_models/{variant['model']}",
        "text_encoders/qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
        "vae/minimax_h3_video_vae_fp16.safetensors",
        "vae/minimax_h3_audio_vae_fp32.safetensors",
    ]
    if variant["lora"]:
        required.append(f"loras/{variant['lora']}")
    required.append("frame_interpolation/rife426.pth")
    config["required_models"] = required
    fields = []
    for field in config["fields"]:
        key = field.get("key")
        if key in {"2::lora_name", "2::strength_model"} and not variant["lora"]:
            continue
        item = copy.deepcopy(field)
        if key == "1::unet_name":
            item["label"] = f"本地 {family} INT8 扩散模型"
            item["value"] = variant["model"]
        elif key == "2::lora_name":
            item["label"] = acceleration
            item["value"] = variant["lora"]
        elif key == "7::steps":
            item["label"] = f"T8 双时钟 {steps}步"
            item["value"] = steps
        elif key == "12::filename_prefix":
            item["value"] = f"video/{variant['name'][:-5]}"
        fields.append(item)
    config["fields"] = fields
    config["notes"] = (
        f"T8 {family} / {acceleration} 独立实验分支。短片与 AddGuide 长片共用相同的 {steps}步采样合同；"
        "需要单独通过 EZ 标准提交链路验证，不能从 EZ 节点分支的结果推断。"
    )
    return config


def main() -> None:
    base_workflow = json.loads((WORKFLOW_DIR / BASE_NAME).read_text(encoding="utf-8"))
    base_config = json.loads((CONFIG_DIR / BASE_NAME).read_text(encoding="utf-8"))
    meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    records = []
    for variant in VARIANTS:
        workflow = build_workflow(base_workflow, variant)
        config = build_config(base_config, variant)
        _write_json(WORKFLOW_DIR / variant["name"], workflow)
        _write_json(CONFIG_DIR / variant["name"], config)
        tags = ["视频(MMX-H3)", "T8", "AddGuide", variant["family"], variant["acceleration"]]
        if variant["lora"]:
            tags.append("实验")
        source = config["description"]
        meta[variant["name"]] = {
            "name": config["display_name"], "tags": tags, "owner_id": "1ec621fd",
            "shared": False, "enabled": True, "source": source,
            "sort_order": variant["sort_order"], "new_since": "2026-08-30 00:00:00", "is_new": True,
        }
        records.append((variant, config, tags, source))
    _write_json(META_PATH, meta)

    with sqlite3.connect(DB_PATH) as connection:
        for variant, config, tags, source in records:
            connection.execute(
                """INSERT INTO workflow_meta
                   (filename,name,tags_json,owner_id,shared,source,sort_order,is_new,new_since,enabled)
                   VALUES (?,?,?,?,?,?,?,?,?,1)
                   ON CONFLICT(filename) DO UPDATE SET name=excluded.name,tags_json=excluded.tags_json,
                   owner_id=excluded.owner_id,shared=excluded.shared,source=excluded.source,
                   sort_order=excluded.sort_order,is_new=excluded.is_new,new_since=excluded.new_since,enabled=1,
                   updated_at=datetime('now','localtime')""",
                (variant["name"], config["display_name"], json.dumps(tags, ensure_ascii=False),
                 "1ec621fd", 0, source, variant["sort_order"], 1, "2026-08-30 00:00:00"),
            )
            connection.execute(
                """INSERT INTO workflow_editor_config
                   (workflow_filename,config_scope,user_id,config_json)
                   VALUES (?,'global','',?)
                   ON CONFLICT(workflow_filename,config_scope,user_id) DO UPDATE SET
                   config_json=excluded.config_json,updated_at=datetime('now','localtime')""",
                (variant["name"], json.dumps(config, ensure_ascii=False)),
            )
    print("\n".join(variant["name"] for variant in VARIANTS))


if __name__ == "__main__":
    main()
