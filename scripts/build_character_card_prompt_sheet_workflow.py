#!/usr/bin/env python3
"""Build the single-pass, prompt-only character design sheet workflow."""

from __future__ import annotations

import copy
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "data" / "workflows" / "t2i_Qwen_Image_2512_4steps.json"
WORKFLOW_NAME = "character_card_prompt_sheet_qwen.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME

WIDTH = 1536
HEIGHT = 2048
SEED = 4242424242

PROMPT = (
    "One single polished character design reference sheet on a portrait 3:4 canvas, "
    "pure white studio background, exactly three horizontal bands separated by clean white gutters, "
    "no overlapping panels, no collage of unrelated images. "
    "CHARACTER: one adult Asian woman, 28 years old, exceptionally beautiful and charming, "
    "the exact same person in every view, identical facial structure, hairstyle, hair color, eye color, "
    "skin tone, body proportions, outfit construction, accessories, colors and materials. "
    "TOP BAND, about 28 percent of the canvas: three equal portrait panels arranged left to right, "
    "front facial close-up, 45-degree three-quarter facial close-up, strict 90-degree right-facing profile; "
    "head only from crown to chin and upper neck, face large and clearly readable, no shoulders or torso. "
    "MIDDLE BAND, about 42 percent: three equal full-body panels arranged left to right, "
    "front view, 45-degree three-quarter view, strict 90-degree right-facing profile; "
    "complete figure from head to feet, shoes fully visible, identical scale and ground line, neutral relaxed A-pose. "
    "BOTTOM BAND, about 30 percent: one clean horizontal row of five small isolated detail panels, "
    "left to right: magnified eye and hair detail, jewelry or accessory detail, handheld prop detail, "
    "shoe plus garment seam or fabric detail, and the character's dominant color swatches with material samples. "
    "All detail panels belong to the same character and show only close-up objects or materials, no extra people. "
    "High-end realistic character concept art, precise linework, clear facial features, consistent soft studio lighting, "
    "high detail, coherent material rendering, no written labels or lettering."
)

NEGATIVE_PROMPT = (
    "low quality, blurry, soft focus, noisy, bad anatomy, malformed face, asymmetrical eyes, extra limbs, "
    "missing limbs, duplicate character, extra person, inconsistent identity, different hairstyle, different hair color, "
    "different outfit, inconsistent accessories, half-body middle row, cropped head, cropped feet, missing shoes, "
    "wrong view angle, merged panels, overlapping panels, random collage, scenic background, text, letters, labels, "
    "watermark, logo, signature, subtitle, UI, frame"
)


def _set_field(config: dict, key: str, **updates: object) -> None:
    for field in config.get("fields", []):
        if field.get("key") == key:
            field.update(updates)
            return
    raise KeyError(key)


def build_workflow() -> tuple[dict, dict]:
    workflow = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    workflow = copy.deepcopy(workflow)
    workflow["60"]["inputs"]["filename_prefix"] = "character-card/prompt-sheet-qwen"
    workflow["60"]["_meta"]["title"] = "保存单次角色设定图"
    workflow["76:58"]["inputs"].update({"width": WIDTH, "height": HEIGHT, "batch_size": 1})
    workflow["76:6"]["inputs"]["text"] = PROMPT
    workflow["76:6"]["_meta"]["title"] = "角色设定图纯提示词"
    workflow["76:7"]["inputs"]["text"] = NEGATIVE_PROMPT
    workflow["76:7"]["_meta"]["title"] = "角色设定图反向提示词"
    workflow["76:3"]["inputs"]["seed"] = SEED
    workflow["76:86"]["inputs"]["value"] = False
    workflow["76:86"]["_meta"]["title"] = "使用稳定 20 步模式"

    config = json.loads(
        (ROOT / "data" / "wf_configs" / "t2i_Qwen_Image_2512_4steps.json").read_text(encoding="utf-8")
    )
    config["workflow"] = WORKFLOW_NAME
    _set_field(config, "76:6::text", zone="user_input", visible=True, label="角色设定提示词", order=0, type="textarea", value=PROMPT)
    _set_field(config, "76:7::text", zone="advanced", visible=True, label="反向提示词", order=1, type="textarea", value=NEGATIVE_PROMPT)
    _set_field(config, "76:3::seed", zone="advanced", visible=True, label="锁定 Seed", order=2, type="seed", value=SEED)
    _set_field(config, "76:58::width", zone="hidden", visible=False, value=WIDTH)
    _set_field(config, "76:58::height", zone="hidden", visible=False, value=HEIGHT)
    _set_field(config, "76:58::batch_size", zone="hidden", visible=False, value=1)
    _set_field(config, "76:86::value", zone="hidden", visible=False, value=False)
    _set_field(config, "60::filename_prefix", zone="hidden", visible=False, value="character-card/prompt-sheet-qwen")
    return workflow, config


def main() -> None:
    workflow, config = build_workflow()
    WORKFLOW_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    WORKFLOW_PATH.write_text(json.dumps(workflow, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"generated {WORKFLOW_PATH}")
    print(f"generated {CONFIG_PATH}")


if __name__ == "__main__":
    main()
