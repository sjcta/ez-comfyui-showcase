"""Qwen-Image 2.1 prompt skill adapter for the EZ prompt-strategy layer.

The behavioral contract is derived from iamyoki/qwen-image-2.1-skill and is
kept here instead of inside a ComfyUI node: prompt optimization is an explicit
web-app action and image generation remains a deterministic workflow submit.
"""

from __future__ import annotations

import json
import math
import os
import re
from typing import Any, Callable


SKILL_SOURCE_URL = "https://github.com/iamyoki/qwen-image-2.1-skill"
SKILL_SOURCE_COMMIT = "32b8100e70299b56478a35a9f1d5703605cdba46"
SKILL_VERSION = f"iamyoki-qwen-image-2.1-skill@{SKILL_SOURCE_COMMIT[:8]}"

QWEN_IMAGE_21_WORKFLOWS = frozenset(
    {
        "t2i_qwen_image_21_gguf.json",
        "i2i_qwen_image_21_gguf.json",
        "t2i_qwen_image_21_pdd_bf16.json",
        "i2i_qwen_image_21_pdd_bf16.json",
        "t2i_qwen_image_21_bf16.json",
        "i2i_qwen_image_21_bf16.json",
        "t2i_qwen_image_21_viggle_turbo_bf16.json",
        "i2i_qwen_image_21_viggle_turbo_bf16.json",
        "t2i_qwen_image_21_viggle_turbo_text8_bf16.json",
        "i2i_qwen_image_21_viggle_turbo_text8_bf16.json",
    }
)


T2I_SYSTEM_PROMPT = """Return only one valid JSON object. You are the Qwen-Image 2.1 T2I prompt optimizer from the pinned iamyoki/qwen-image-2.1-skill contract.
Rewrite the user's intent as one long English paragraph submitted directly to Qwen-Image 2.1. Descriptive prose must be English, while every piece of text that must appear in the image must be preserved exactly, character-for-character, inside double quotes. Write from an observer perspective; never use commands such as create, generate, make, draw, or add. Preserve the user's subject, count, identity, action, setting, style, composition, and exclusions without inventing brands, slogans, names, or story facts.
Use roughly 20 complete sentences and 400-500 words when the request supports that detail. Begin with an approximately 20-word anchor sentence naming the main subject, action, environment, and overall composition. Build concrete appearance, spatial layout, foreground/midground/background, camera and lens, depth of field, materials, palette, atmosphere, and physically plausible light. Include 8-14 useful positional phrases and one explicit lighting sentence. End with a composition-summary sentence. Avoid empty quality boosters such as 8K, masterpiece, award-winning, photorealistic masterpiece, highly detailed, best quality, or similar tag piles. Do not put aspect ratio, resolution, width, or height in rewritten_prompt; those belong only in wh_ratio.
Use exactly this schema: {"rewritten_prompt":"...","wh_ratio":"W:H","ratio_follow":null}. rewritten_prompt must be a single paragraph. wh_ratio must reflect the supplied workflow size when present. ratio_follow must be null."""


EDIT_SYSTEM_PROMPT = """Return only one valid JSON object. You are the Qwen-Image 2.1 Edit prompt optimizer from the pinned iamyoki/qwen-image-2.1-skill contract. You are given one or two ordered reference images and must visually inspect every supplied image before rewriting.
Write the direct edit prompt in Chinese when the user's instruction is Chinese, and in English when it is English or another language. For text rendered inside the image, use this priority: the user's exact requested text, otherwise the dominant language already visible in the reference image, otherwise the instruction language. Keep rendered text monolingual unless the user explicitly requests otherwise, and preserve exact requested wording inside double quotes.
Convert vague edits into precise named-attribute edits: identify the target object or region and specify only the requested changes to color, material, shape, position, expression, lighting, or text. Add a concise preservation blanket for everything not targeted, including identity, pose, composition, camera angle, background, object geometry, and lighting as applicable. Never repaint or redescribe preserved content so extensively that it becomes a new scene. With one image, refer to it naturally as 'the reference image' or '参考图'. With two images, refer to them unambiguously as 'reference image 1' and 'reference image 2' or '参考图1' and '参考图2', preserving their supplied order. Never emit <image1> or @图1 tags in rewritten_prompt. Preserve explicit user constraints and do not invent facts.
Aspect ratio is metadata, not prompt prose. If the user explicitly requests a new canvas ratio, set wh_ratio and ratio_follow to null. Otherwise set wh_ratio to null and ratio_follow to "<image1>". These fields are mutually exclusive.
Use exactly this schema: {"rewritten_prompt":"...","wh_ratio":null,"ratio_follow":"<image1>"}. rewritten_prompt must be one paragraph."""


def is_qwen_image_21_workflow(workflow_name: str | None) -> bool:
    return os.path.basename(str(workflow_name or "")).lower() in QWEN_IMAGE_21_WORKFLOWS


def mode_for_workflow(workflow_name: str | None) -> str:
    base = os.path.basename(str(workflow_name or "")).lower()
    if base not in QWEN_IMAGE_21_WORKFLOWS:
        return ""
    return "edit" if base.startswith("i2i_") else "t2i"


def ratio_from_dimensions(width: Any, height: Any) -> str:
    try:
        w = int(float(width))
        h = int(float(height))
    except (TypeError, ValueError):
        return ""
    if w <= 0 or h <= 0:
        return ""
    divisor = math.gcd(w, h)
    return f"{w // divisor}:{h // divisor}"


def normalize_prompt_text(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"^```(?:text)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def _json_object(raw: Any) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except Exception:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except Exception:
            return None
    return parsed if isinstance(parsed, dict) else None


def _valid_ratio(value: Any) -> str:
    text = str(value or "").strip()
    match = re.fullmatch(r"(\d{1,5})\s*:\s*(\d{1,5})", text)
    if not match:
        return ""
    left, right = int(match.group(1)), int(match.group(2))
    if left <= 0 or right <= 0:
        return ""
    divisor = math.gcd(left, right)
    return f"{left // divisor}:{right // divisor}"


def compile_prompt(
    base_prompt: str,
    workflow_name: str,
    contract: dict[str, Any],
    *,
    chat_fn: Callable[..., str],
    image_data_url: str = "",
    image_data_urls: list[str] | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Run the pinned skill contract and return the app's strategy shape."""
    mode = mode_for_workflow(workflow_name)
    if not mode:
        raise ValueError("Unsupported Qwen-Image 2.1 workflow")
    ordered_image_urls = [str(item).strip() for item in (image_data_urls or []) if str(item).strip()]
    if image_data_url and image_data_url not in ordered_image_urls:
        ordered_image_urls.insert(0, image_data_url)
    ordered_image_urls = ordered_image_urls[:2]
    if mode == "edit" and not ordered_image_urls:
        raise ValueError("Qwen-Image 2.1 图片编辑优化需要先上传参考图")

    workflow_ratio = ratio_from_dimensions(contract.get("width"), contract.get("height"))
    payload = {
        "user_prompt": str(base_prompt or "").strip(),
        "mode": mode,
        "workflow_size": {
            "width": contract.get("width") or 0,
            "height": contract.get("height") or 0,
            "wh_ratio": workflow_ratio,
        },
        "skill_source": SKILL_SOURCE_URL,
        "skill_version": SKILL_VERSION,
        "reference_image_count": len(ordered_image_urls),
    }
    user_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    user_content: Any = user_text
    if mode == "edit":
        user_content = [{"type": "text", "text": user_text}]
        user_content.extend(
            {"type": "image_url", "image_url": {"url": url}}
            for url in ordered_image_urls
        )
    raw = chat_fn(
        [
            {"role": "system", "content": T2I_SYSTEM_PROMPT if mode == "t2i" else EDIT_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        temperature=0.1,
        max_tokens=1800 if mode == "t2i" else 1000,
        timeout=timeout,
        response_format={"type": "json_object"},
    )
    parsed = _json_object(raw)
    rewritten = normalize_prompt_text((parsed or {}).get("rewritten_prompt"))
    if not rewritten:
        raise RuntimeError("Qwen-Image 2.1 Skill 返回了无效提示词")

    if mode == "t2i":
        wh_ratio = _valid_ratio((parsed or {}).get("wh_ratio")) or workflow_ratio
        ratio_follow = None
    else:
        requested_ratio = _valid_ratio((parsed or {}).get("wh_ratio"))
        wh_ratio = requested_ratio or None
        ratio_follow = None if requested_ratio else "<image1>"

    return {
        "enhanced_prompt": rewritten,
        "negative_prompt": "",
        "brief": {
            "platform": "Qwen-Image 2.1",
            "format": "text-to-image" if mode == "t2i" else f"{len(ordered_image_urls)}-reference image edit",
            "style_group": "iamyoki/qwen-image-2.1-skill",
            "image_purpose": str(base_prompt or "").strip(),
            "main_visual_subject": str(base_prompt or "").strip(),
            "success_criteria": [
                "T2I descriptive prose is English and exact rendered text is preserved"
                if mode == "t2i"
                else "Only requested attributes change and untargeted reference content is preserved",
                "Aspect ratio stays outside prompt prose",
            ],
            "mode": mode,
            "wh_ratio": wh_ratio,
            "ratio_follow": ratio_follow,
            "qwen_image_21_skill_source": SKILL_SOURCE_URL,
            "qwen_image_21_skill_commit": SKILL_SOURCE_COMMIT,
            "qwen_image_21_skill_version": SKILL_VERSION,
            "vision_used": mode == "edit",
            "reference_image_count": len(ordered_image_urls),
        },
    }
