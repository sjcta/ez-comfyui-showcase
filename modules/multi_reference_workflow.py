"""Mutators for still-image workflows that support multiple reference images."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from modules.minimax_h3_workflow import (
    H3_ADD_GUIDE_FPS,
    H3_ADD_GUIDE_GUIDE_FRAMES,
    H3_ADD_GUIDE_GUIDE_SECONDS,
    H3_ADD_GUIDE_NATIVE_MAX_FRAMES,
    H3_MULTISHOT_MAX_TOTAL_SECONDS,
    _h3_seconds_to_frames,
    h3_addguide_segment_frame_plan,
)


IMAGE_REFERENCE_MODE_FIELD = "__image_reference_mode"
MULTI_REFERENCE_IMAGES_FIELD = "__multi_reference_images"
MINIMAX_H3_REFERENCE_VIDEO_FIELD = "__reference_video"
MINIMAX_H3_REFERENCE_AUDIO_FIELD = "__reference_audio"
MINIMAX_H3_REFERENCE_VIDEOS_FIELD = "__multi_reference_videos"
MINIMAX_H3_REFERENCE_AUDIOS_FIELD = "__multi_reference_audios"
MAX_MULTI_REFERENCE_IMAGES = 5
MAX_MINIMAX_H3_PROMPTOR_IMAGES = 8
MAX_MINIMAX_H3_DIRECTOR_IMAGES = 9
MAX_MINIMAX_H3_REFERENCE_VIDEOS = 3
MAX_MINIMAX_H3_REFERENCE_AUDIOS = 3
MAX_SUPPORTED_REFERENCE_IMAGES = max(MAX_MINIMAX_H3_PROMPTOR_IMAGES, MAX_MINIMAX_H3_DIRECTOR_IMAGES)
MINIMAX_H3_TE_REVERSE_MAX_IMAGES = 2
MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER = "openai (qwen38)"
MINIMAX_H3_T8_INTERPOLATION_MODEL = "rife426.pth"
MINIMAX_H3_T8_OUTPUT_FPS = 24.0
MINIMAX_H3_T8_CADENCE_PERIOD_FRAMES = 24
MINIMAX_H3_T8_CADENCE_PHASE_FRAME = 4

_H3_ADD_GUIDE_TIMELINE_HEADER_RE = re.compile(
    # Match bracketed/inline ranges, the plain user form ``1-8秒: action``,
    # and the canonical H3 storyboard form ``[Shot 2] At 00:07.500, from
    # 7.50 to 15.00 seconds, ...``.  The latter is what EZ Director emits
    # after it normalizes an official prompt.
    r"(?m)^[ \t]*(?:\[\s*(?:"
    r"(?P<compact_start>\d+(?:\.\d+)?)\s*[–—-]\s*"
    r"(?P<compact_end>\d+(?:\.\d+)?)\s*(?:秒|s)\b[^\]\r\n]*\][ \t]*"
    r"|"
    r"Shot\s+\d+\s*\]\s*"
    r"(?:At\s+\d{1,2}:\d{2}(?:\.\d+)?\s*[,;:]?\s*)?"
    r"(?:from\s+)?"
    r"(?P<shot_start>\d+(?:\.\d+)?)\s*"
    r"(?:to|[-–—]\s*to\s*[-–—]?|[-–—])\s*"
    r"(?P<shot_end>\d+(?:\.\d+)?)\s*(?:seconds?|sec|s|秒)\b"
    r"[ \t]*[,;:，。.]?[ \t]*"
    r")|"
    r"(?P<plain_start>\d+(?:\.\d+)?)\s*[–—-]\s*"
    r"(?P<plain_end>\d+(?:\.\d+)?)\s*(?:seconds?|sec|s|秒)\b"
    r"[ \t]*[,;:，。.]?[ \t]*"
    r")",
    re.IGNORECASE,
)

_H3_ADD_GUIDE_TRAILING_SECTION_RE = re.compile(
    r"(?mi)^[ \t]*(?:"
    r"verbatim_voice_timing|overall_soundscape|non_diegetic_music|"
    r"negative_prompt|audio|soundscape|music"
    r")\s*:"
)

_H3_ADD_GUIDE_DIALOGUE_TAG_RE = re.compile(r"(?is)<d>.*?</d>")
_H3_ADD_GUIDE_DIALOGUE_QUOTE_RE = re.compile(r"[「『“\"]\s*[^」』”\"]+?\s*[」』”\"]")
_H3_ADD_GUIDE_DURATION_CLAIM_RE = re.compile(
    r"(?is)"
    r"The\s+final\s+(?:shot\s+reaches|frame\s+of\s+this\s+H3\s+sampling\s+stage\s+occurs|frame\s+of\s+the\s+target\s+video\s+occurs)"
    r"[^.\n]{0,180}?\d+(?:\.\d+)?\s*seconds?\.?"
    r"|The\s+target\s+video['’]s\s+final\s+frame\s+[^.\n]{0,120}?\d+(?:\.\d+)?\s*seconds?\.?"
    r"|最终(?:视频|成片|目标视频)(?:的)?[^。\n]{0,40}(?:最后一帧|最终帧|时长)[^。\n]{0,40}\d+(?:\.\d+)?\s*(?:秒|s)"
)

_H3_I2V_PROMPT_CUES = (
    "让这张图动起来",
    "让图片动起来",
    "把这张图做成视频",
    "以这张图为首帧",
    "作为首帧",
    "首帧",
    "第一帧",
    "从这张图开始",
    "图生视频",
    "动画化",
    "image to video",
    "image-to-video",
    "animate this image",
    "bring this image to life",
    "start from this image",
    "first frame",
    "i2v",
)

_H3_R2V_PROMPT_CUES = (
    "参考",
    "参照",
    "参考图",
    "参考图片",
    "以图中",
    "保持人物",
    "保持角色",
    "保持外观",
    "保持服装",
    "保持脸",
    "保持面部",
    "身份一致",
    "角色一致",
    "人物一致",
    "替换",
    "换成",
    "沿用",
    "reference",
    "refer to",
    "as a reference",
    "preserve identity",
    "same character",
    "character identity",
    "keep the same",
    "match the appearance",
    "replace",
    "swap",
    "r2v",
)

QWEN_EDIT_PLUS_WORKFLOWS = {
    "i2i-Qwen-Edit-v2511.json",
}

# FireRed 1.1 is built on the same Qwen image-edit encoder, but its official
# workflow wires image2/image3 directly from LoadImage.  Keep it separate from
# Qwen Image Edit 2511 because that workflow deliberately scales extra refs
# through FluxKontextImageScale before encoding them.
FIRERED_MULTI_REFERENCE_WORKFLOWS = {
    "i2i-FireRed-Edit-8step.json",
}

QWEN_RAPID_MULTI_REFERENCE_WORKFLOWS = {
    "i2i-Qwen-Rapid.json",
    "i2i-Qwen-Rapid-Q2.json",
    "i2i-Qwen-Rapid-seedVR2-4k.json",
}

QWEN_IMAGE_21_MULTI_REFERENCE_WORKFLOWS = {
    "i2i_qwen_image_21_pdd_bf16.json",
    "i2i_qwen_image_21_bf16.json",
    "i2i_qwen_image_21_gguf.json",
    "i2i_qwen_image_21_viggle_turbo_bf16.json",
    "i2i_qwen_image_21_viggle_turbo_text8_bf16.json",
}

FLUX2_MULTI_REFERENCE_WORKFLOWS = {
    "i2i_flux2_dev_turbo_q4km.json",
}

KREA2_OSTRIS_EDIT_MULTI_REFERENCE_WORKFLOWS = {
    "i2i_krea2_ostris_detail_enhancer_test.json",
}

LTX_MSR_MULTI_REFERENCE_WORKFLOWS = {
    "i2v_ltx23_msr_test.json",
}

LTX25_MULTI_MODE_WORKFLOWS = {
    "t2v_ltx25_distilled_nvfp4.json",
}

MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS = {
    "i2v_minimax_h3_spectrum_int8_nvfp4.json",
    "i2v_minimax_h3_uncen_int8_convrot.json",
    "i2v_minimax_h3_uncen_te_speed_int8_convrot.json",
    "mmx-h3-fasth3-vsa-kijai-ex1-turbo-realism-8step-test.json",
    "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-8step-test.json",
    "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-ez-8step-test.json",
    "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-8step-test.json",
}

# This candidate keeps the same ordered references in the EZ Director/8000
# Qwen3.6 API and H3 Ref2VA. Two images cover the current character + logo
# submission while avoiding an unreviewed general 9-image surface.
MINIMAX_H3_TE_REVERSE_WORKFLOWS = {
    "mmx-h3-te-reverse-te-speed-ref2va-int8.json",
}

MINIMAX_H3_TURBO_FL2VA_WORKFLOWS = {
    "i2v_minimax_h3_turbo_4step_dual_clock_int8.json",
}

# The attachment starts as an I2VA example, but the installed T8 node exposes
# the complete H3 task/media contract.  The adapter resolves the selected mode
# at submit time and fans out the matching first/last-frame and autogrow
# reference inputs.
MINIMAX_H3_T8_WORKFLOWS = {
    "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json",
    "mmx-h3-add-T8-fl2va-ref2va-lora-4step.json",
    "mmx-h3-add-T8-fl2va-ref2va-ess-20step.json",
    "mmx-h3-add-T8-hybrid-lora-4step.json",
    "mmx-h3-add-T8-hybrid-lora-8step.json",
    "mmx-h3-add-T8-hybrid-ess-20step.json",
}

# WorkFisher's dialogue graph is valuable for its learned low/high-resolution
# two-pass path, not for its bundled prompt text or attention stack. Keep the
# EZ adaptation isolated so the existing T8/AddGuide production matrix stays
# unchanged until the learned-upscaler route passes a real output review.
MINIMAX_H3_T8_TWO_PASS_EZ_WORKFLOWS = {
    "mmx-h3-fasth3-vsa-ez-learned-twopass-ref2va-test.json",
}

MINIMAX_H3_TURBO_REF2VA_WORKFLOWS = {
    "i2v_minimax_h3_turbo_4step_ref2va_dual_clock_int8.json",
}

# Video-editing attachments use VHS's decoded video tensor directly as the
# native H3 reference and also keep that same tensor available for the final
# output audio track.  They do not use the generic multi-reference fan-out,
# which would replace the VHS node with a separate LoadVideo/GetVideoComponents
# pair and lose the original-audio contract.
MINIMAX_H3_VIDEO_EDITOR_WORKFLOWS = set()

MINIMAX_H3_PROMPTOR_ALL_IN_ONE_WORKFLOWS = {
    "i2v_minimax_h3_promptor_allinone_ref2va_int8.json",
}
MINIMAX_H3_EZ_DIRECTOR_WORKFLOWS = {
    "mmx_h3_triple_accel_ez_h3_director_ref2va.json",
    "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-ez-8step-test.json",
}
# Long-video siblings: the first native H3 segment supports T2VA, I2VA, or
# Ref2VA. Later segments are fresh H3 latents whose generated predecessor tail
# is fed through MiniMaxH3AddGuide; user references are never misused as the
# continuation guide.
MINIMAX_H3_ADD_GUIDE_WORKFLOWS = {
    "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json",
    "mmx-h3-add-ez-fl2va-ref2va-lora-8step.json",
    "mmx-h3-add-ez-fl2va-ref2va-lora-4step.json",
    "mmx-h3-add-ez-hybrid-ess-20step.json",
    "mmx-h3-add-ez-hybrid-lora-8step.json",
    "mmx-h3-add-ez-hybrid-lora-4step.json",
    "mmx-h3-add-ez-uncen-kijai-ex1-vsa-turbo-realism-8step.json",
    "mmx-h3-add-ez-uncen-kijai-ex2-ref2va-fp8-turbo-realism-8step.json",
    "mmx-h3-add-ez-uncen-kijai-ex3-vsa-realism-8step.json",
}
MINIMAX_H3_MULTISHOT_WORKFLOWS = set()
MINIMAX_H3_PROMPTOR_REF2VA_TASK_TYPE = "Reference-to-Video-Audio (Ref2VA)"
MINIMAX_H3_PROMPTOR_MODE_FIELD = "__h3_mode"
MINIMAX_H3_PROMPTOR_OPTIMIZATION_MODE_FIELD = "__h3_promptor_mode"
MINIMAX_H3_PROMPTOR_OPTIMIZATION_MODES = {"auto", "manual"}
MINIMAX_H3_PROMPTOR_TASK_TYPES = {
    "t2v": "Text-to-Video (T2V)",
    "i2v": "Image-to-Video (I2V)",
    "first_last": "First-and-Last-Frame-to-Video (FL2VA)",
    "reference": MINIMAX_H3_PROMPTOR_REF2VA_TASK_TYPE,
}


def _configure_minimax_h3_hybrid_loader(
    workflow: dict[str, Any], mode: str, field_values: dict[str, Any] | None = None
) -> None:
    """Keep the Hybrid Loader aligned with the resolved H3 media contract.

    The JR hybrid profile is useful only for full-reference work.  Base and
    keyframe modes must retain the FL checkpoint semantics instead of carrying
    a partial REF overlay into a graph that no longer has reference media.
    """
    profile = "Recommended" if mode == "reference" else "Pure FL"
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") != "JR_H3_HybridLoader":
            continue
        inputs = node.setdefault("inputs", {})
        inputs["profile"] = profile
        if field_values is not None:
            field_values["127::profile"] = profile

# Community API workflow assembled from the latest T2V/I2V/R2V fast lanes.
# It keeps one EZ card while selecting the model/conditioning contract at
# submit time. The graph itself starts from the R2V branch so optional media
# inputs remain available to the quick form.
MINIMAX_H3_TRIPLE_ACCEL_WORKFLOWS = {
    "mmx_h3_triple_accel_tir2v.json",
}

# DGX Spark's GB10 runtime ships SageAttention3 for Blackwell. The community
# API workflow's older qk_int8/pv_fp8 mode is still listed by KJNodes, but its
# import symbol is absent from the deployed sageattention 1.0.6 package.
MINIMAX_H3_TRIPLE_SAGE_ATTENTION = "sageattn3"

MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS |= (
    MINIMAX_H3_T8_WORKFLOWS
    | MINIMAX_H3_T8_TWO_PASS_EZ_WORKFLOWS
    | MINIMAX_H3_TURBO_FL2VA_WORKFLOWS
    | MINIMAX_H3_TURBO_REF2VA_WORKFLOWS
    | MINIMAX_H3_PROMPTOR_ALL_IN_ONE_WORKFLOWS
    | MINIMAX_H3_EZ_DIRECTOR_WORKFLOWS
    | MINIMAX_H3_ADD_GUIDE_WORKFLOWS
    | MINIMAX_H3_MULTISHOT_WORKFLOWS
    | MINIMAX_H3_TRIPLE_ACCEL_WORKFLOWS
    | MINIMAX_H3_TE_REVERSE_WORKFLOWS
)

MULTI_REFERENCE_IMAGE_WORKFLOWS = (
    QWEN_EDIT_PLUS_WORKFLOWS
    | FIRERED_MULTI_REFERENCE_WORKFLOWS
    | QWEN_RAPID_MULTI_REFERENCE_WORKFLOWS
    | QWEN_IMAGE_21_MULTI_REFERENCE_WORKFLOWS
    | FLUX2_MULTI_REFERENCE_WORKFLOWS
    | KREA2_OSTRIS_EDIT_MULTI_REFERENCE_WORKFLOWS
    | LTX_MSR_MULTI_REFERENCE_WORKFLOWS
    | LTX25_MULTI_MODE_WORKFLOWS
    | MINIMAX_H3_VIDEO_EDITOR_WORKFLOWS
    | MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS
)

QWEN_TWO_REFERENCE_WORKFLOWS = {
    "i2i-Qwen-Edit-v2511.json",
} | QWEN_RAPID_MULTI_REFERENCE_WORKFLOWS | QWEN_IMAGE_21_MULTI_REFERENCE_WORKFLOWS


def _base_name(workflow_name: str | os.PathLike[str] | None) -> str:
    return os.path.basename(str(workflow_name or ""))


def _field_value(field_values: dict[str, Any] | None, field_name: str, default: Any = "") -> Any:
    values = field_values or {}
    if field_name in values:
        return values.get(field_name, default)
    suffix = "::" + field_name
    for key, value in values.items():
        if str(key).endswith(suffix):
            return value
    return default


def _h3_prompt_requests_ambient_only(prompt: str) -> bool:
    """Detect an explicit no-background-music request in a free-form brief."""
    text = re.sub(r"\s+", " ", str(prompt or "")).strip().casefold()
    return bool(
        re.search(
            r"(?:无|没有|不要|不需要|禁止|取消|去掉)\s*(?:任何\s*)?背景音乐"
            r"|(?:no|without|remove|exclude|omit)\s+(?:any\s+)?background\s+music"
            r"|(?:no|without)\s+(?:any\s+)?music\b",
            text,
            re.IGNORECASE,
        )
    )


def _minimax_h3_promptor_mode(
    field_values: dict[str, Any],
    refs: list[str],
    videos: list[str],
    audios: list[str],
) -> str:
    """Normalize the explicit H3 mode and reject incompatible media early."""
    raw = str(_field_value(field_values, MINIMAX_H3_PROMPTOR_MODE_FIELD, "auto") or "auto").strip().lower()
    aliases = {
        "auto": "auto",
        "text": "t2v",
        "t2va": "t2v",
        "文生视频": "t2v",
        "image": "i2v",
        "first_frame": "i2v",
        "i2va": "i2v",
        "首帧": "i2v",
        "图生视频": "i2v",
        "fl2va": "first_last",
        "first-last": "first_last",
        "first_last": "first_last",
        "首尾帧": "first_last",
        "reference": "reference",
        "ref2va": "reference",
        "r2v": "reference",
        "全能参考": "reference",
        "多参考": "reference",
    }
    mode = aliases.get(raw, raw)
    if mode == "auto":
        # Existing API callers without the new control keep the safe multi-
        # reference behavior; two images must not silently become FL2VA.
        mode = "reference" if (refs or videos) else "t2v"
    if mode not in MINIMAX_H3_PROMPTOR_TASK_TYPES:
        raise ValueError("不支持的 MiniMax-H3 视频模式")

    has_media = bool(refs or videos or audios)
    if mode == "t2v" and has_media:
        raise ValueError("MiniMax-H3 文生视频模式不能同时上传参考素材")
    if mode == "i2v":
        if len(refs) != 1:
            raise ValueError("MiniMax-H3 单图首帧模式需要且只能使用 1 张参考图")
        if videos or audios:
            raise ValueError("MiniMax-H3 单图首帧模式不能同时使用参考视频或参考音频")
    if mode == "first_last":
        if len(refs) != 2:
            raise ValueError("MiniMax-H3 首尾帧模式需要且只能使用 2 张参考图")
        if videos or audios:
            raise ValueError("MiniMax-H3 首尾帧模式不能同时使用参考视频或参考音频")
    if mode == "reference" and not refs and not videos:
        if audios:
            raise ValueError("MiniMax-H3 参考音频不能单独使用，请至少上传 1 张参考图或 1 个参考视频")
        raise ValueError("MiniMax-H3 全能参考模式至少需要 1 张参考图或 1 个参考视频")

    field_values[MINIMAX_H3_PROMPTOR_MODE_FIELD] = mode
    for key in list(field_values):
        if str(key).endswith("::" + MINIMAX_H3_PROMPTOR_MODE_FIELD):
            field_values[key] = mode
    return mode


def _minimax_h3_promptor_optimization_mode(field_values: dict[str, Any]) -> str:
    """Normalize whether the all-in-one card should execute its Promptor graph."""
    raw = str(
        _field_value(
            field_values,
            MINIMAX_H3_PROMPTOR_OPTIMIZATION_MODE_FIELD,
            "auto",
        )
        or "auto"
    ).strip().lower()
    aliases = {
        "auto": "auto",
        "automatic": "auto",
        "promptor": "auto",
        "自动": "auto",
        "自动优化": "auto",
        "manual": "manual",
        "direct": "manual",
        "手动": "manual",
        "手动优化": "manual",
    }
    mode = aliases.get(raw, raw)
    if mode not in MINIMAX_H3_PROMPTOR_OPTIMIZATION_MODES:
        raise ValueError("不支持的 MiniMax-H3 提示词优化方式")
    field_values[MINIMAX_H3_PROMPTOR_OPTIMIZATION_MODE_FIELD] = mode
    for key in list(field_values):
        if str(key).endswith("::" + MINIMAX_H3_PROMPTOR_OPTIMIZATION_MODE_FIELD):
            field_values[key] = mode
    return mode


def _workflow_multi_reference_limit(workflow_name: str | os.PathLike[str] | None) -> int:
    base = _base_name(workflow_name)
    if base in QWEN_TWO_REFERENCE_WORKFLOWS:
        return 2
    if base in LTX_MSR_MULTI_REFERENCE_WORKFLOWS:
        return 5
    if base in LTX25_MULTI_MODE_WORKFLOWS:
        return 5
    if base in MINIMAX_H3_TURBO_FL2VA_WORKFLOWS:
        return 1
    if base in MINIMAX_H3_T8_WORKFLOWS:
        return 9
    if base in MINIMAX_H3_T8_TWO_PASS_EZ_WORKFLOWS:
        return MAX_MINIMAX_H3_DIRECTOR_IMAGES
    if base in MINIMAX_H3_EZ_DIRECTOR_WORKFLOWS:
        return MAX_MINIMAX_H3_DIRECTOR_IMAGES
    if base in MINIMAX_H3_ADD_GUIDE_WORKFLOWS:
        return MAX_MINIMAX_H3_DIRECTOR_IMAGES
    if base in MINIMAX_H3_MULTISHOT_WORKFLOWS:
        return MAX_MINIMAX_H3_DIRECTOR_IMAGES
    if base in MINIMAX_H3_PROMPTOR_ALL_IN_ONE_WORKFLOWS:
        return MAX_MINIMAX_H3_PROMPTOR_IMAGES
    if base in MINIMAX_H3_TE_REVERSE_WORKFLOWS:
        return MINIMAX_H3_TE_REVERSE_MAX_IMAGES
    if base in MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS:
        return 5
    if base in MULTI_REFERENCE_IMAGE_WORKFLOWS:
        return 3
    return MAX_MULTI_REFERENCE_IMAGES


def _parse_reference_images(value: Any, max_images: int = MAX_MULTI_REFERENCE_IMAGES) -> list[str]:
    if value is None:
        return []
    raw = value
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            raw = parsed
        except Exception:
            raw = text.split(",")
    if not isinstance(raw, (list, tuple)):
        return []
    refs: list[str] = []
    for item in raw:
        ref = str(item or "").strip()
        if ref and ref not in refs:
            refs.append(ref)
    limit = max(1, min(int(max_images or MAX_MULTI_REFERENCE_IMAGES), MAX_SUPPORTED_REFERENCE_IMAGES))
    return refs[:limit]


def _parse_reference_media(value: Any, max_items: int) -> list[str]:
    """Parse an ordered media filename list without inheriting the image cap."""
    if value is None:
        return []
    raw = value
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            raw = json.loads(text)
        except Exception:
            raw = text.split(",")
    if not isinstance(raw, (list, tuple)):
        return []
    items: list[str] = []
    for item in raw:
        name = str(item or "").strip()
        if name and name not in items:
            items.append(name)
    return items[: max(0, int(max_items or 0))]


def _apply_minimax_h3_promptor_all_in_one(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    """Build the Promptor + H3 reference graph for the all-in-one card.

    The Promptor analyzer receives image/video tensors only. Standalone audio
    is intentionally counted and routed to H3, but is never sent to the VLM.
    """
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not h3_id:
        h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ImageToVideo")
    if not h3_id:
        raise ValueError("MiniMax-H3 Promptor workflow 缺少条件节点")
    official_composer_enabled = bool(
        _find_first_node_by_class(workflow, "EZ_H3_OfficialRef2VAComposer")
    )

    refs = _parse_reference_images(
        _field_value(field_values, MULTI_REFERENCE_IMAGES_FIELD, ""),
        MAX_MINIMAX_H3_PROMPTOR_IMAGES,
    )
    videos = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_VIDEOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_VIDEOS,
    )
    audios = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_AUDIOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_AUDIOS,
    )
    optimization_mode = _minimax_h3_promptor_optimization_mode(field_values)
    promptor_enabled = optimization_mode == "auto"
    field_values[MULTI_REFERENCE_IMAGES_FIELD] = json.dumps(refs, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_VIDEOS_FIELD] = json.dumps(videos, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_AUDIOS_FIELD] = json.dumps(audios, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = videos[0] if videos else ""
    field_values[MINIMAX_H3_REFERENCE_AUDIO_FIELD] = audios[0] if audios else ""

    h3_inputs = workflow[h3_id].setdefault("inputs", {})
    prompt_value = str(_field_value(field_values, "prompt", "") or "").strip()
    if not prompt_value and isinstance(h3_inputs.get("prompt"), str):
        prompt_value = h3_inputs.get("prompt", "").strip()
    try:
        duration = float(_field_value(field_values, "__duration_seconds", 5) or 5)
    except (TypeError, ValueError):
        duration = 5.0
    duration = max(4.0, min(15.0, duration))

    # Remove every dynamic slot from a previous mutation before rebuilding it.
    for node in (workflow.get(h3_id), workflow.get("600"), workflow.get("601"), workflow.get("602")):
        if not isinstance(node, dict):
            continue
        inputs = node.setdefault("inputs", {})
        for key in list(inputs):
            if str(key).startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
                inputs.pop(key, None)
    for index in range(MAX_MINIMAX_H3_PROMPTOR_IMAGES):
        node_id = "10" if index == 0 else str(102 + index - 1)
        workflow.pop(node_id, None)
        field_values.pop(f"{node_id}::image", None)
    for index in range(MAX_MINIMAX_H3_REFERENCE_VIDEOS):
        load_id = str(210 + index * 2)
        component_id = str(211 + index * 2)
        workflow.pop(load_id, None)
        workflow.pop(component_id, None)
        field_values.pop(f"{load_id}::file", None)
    for index in range(MAX_MINIMAX_H3_REFERENCE_AUDIOS):
        audio_id = str(310 + index)
        workflow.pop(audio_id, None)
        field_values.pop(f"{audio_id}::audio", None)

    provider = MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER
    _ensure_node(
        workflow,
        "600",
        "H3_Vision_Analyzer",
        {
            "global_image_mode": "Comprehensive",
            "global_video_mode": "Comprehensive",
            "custom_prompt_override": "",
            "output_language": "English",
            "provider": provider,
            "temperature": 0.2,
            "max_tokens": 2048,
        },
        "H3 Promptor 视觉分析（图像与视频）",
    )
    _ensure_node(
        workflow,
        "601",
        "H3_Promptor",
        {
            "task_type": MINIMAX_H3_PROMPTOR_REF2VA_TASK_TYPE if (refs or videos) else "Auto",
            "description": prompt_value,
            "duration": duration,
            "reference_images": str(len(refs)) if refs else "Auto",
            "reference_videos": str(len(videos)) if videos else "Auto",
            "reference_audios": str(len(audios)) if audios else "Auto",
            "output_language": "English",
            "provider": provider,
            "temperature": 0.4,
            "max_tokens": 4096,
            "vision_context": ["600", 0],
        },
        "H3 Promptor 提示词优化",
    )
    workflow["601"]["inputs"]["vision_context"] = ["600", 0]
    if refs and official_composer_enabled:
        _ensure_node(
            workflow,
            "602",
            "EZ_H3_OfficialRef2VAComposer",
            {
                "draft_prompt": ["601", 0],
                "vision_context": ["600", 0],
                "duration": duration,
                "reference_images": len(refs),
                "reference_videos": len(videos),
                "reference_audios": len(audios),
            },
            "H3 官方 Ref2VA 合同包装（确定性）",
        )
        h3_inputs["prompt"] = ["602", 0]
    else:
        if official_composer_enabled:
            workflow.pop("602", None)
        h3_inputs["prompt"] = ["601", 0]

    if not promptor_enabled:
        # Manual mode keeps the H3 graph's native prompt input. Remove every
        # optimizer node so this path cannot execute Promptor as a side effect.
        for node_id in ("600", "601", "602"):
            workflow.pop(node_id, None)
        for key in ("602::reference_images", "602::reference_videos", "602::reference_audios"):
            field_values.pop(key, None)
        h3_inputs["prompt"] = prompt_value

    if not refs and not videos:
        if audios:
            raise ValueError("MiniMax-H3 参考音频不能单独使用，请至少上传 1 张参考图或 1 个参考视频")
        _configure_minimax_h3_hybrid_loader(workflow, "t2v", field_values)
        _switch_minimax_h3_to_text_to_video(workflow, field_values, h3_id)
        if promptor_enabled:
            workflow["601"]["inputs"]["reference_images"] = "Auto"
            workflow["601"]["inputs"]["reference_videos"] = "Auto"
            workflow["601"]["inputs"]["reference_audios"] = "Auto"
        return

    _configure_minimax_h3_hybrid_loader(workflow, "reference", field_values)
    workflow[h3_id]["class_type"] = "MiniMaxH3ReferenceToVideo"
    workflow[h3_id].setdefault("_meta", {})["title"] = "MiniMax-H3 Promptor 全能 Ref2VA"
    h3_inputs["audio_vae"] = h3_inputs.get("audio_vae", ["4", 0])
    h3_inputs["ref_image_size"] = h3_inputs.get("ref_image_size", "match")

    for index, image_name in enumerate(refs):
        load_id = "10" if index == 0 else str(102 + index - 1)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"MiniMax-H3 Promptor 参考图 {index + 1}",
        )
        field_values[f"{load_id}::image"] = image_name
        h3_inputs[f"ref_images.ref_image_{index}"] = [load_id, 0]
        if promptor_enabled:
            workflow["600"].setdefault("inputs", {})[f"ref_images.image_{index}"] = [load_id, 0]

    for index, video_name in enumerate(videos):
        load_id = str(210 + index * 2)
        component_id = str(211 + index * 2)
        _ensure_node(
            workflow,
            load_id,
            "LoadVideo",
            {"file": video_name},
            f"MiniMax-H3 Promptor 参考视频 {index + 1}",
        )
        _ensure_node(
            workflow,
            component_id,
            "GetVideoComponents",
            {"video": [load_id, 0]},
            f"MiniMax-H3 Promptor 参考视频组件 {index + 1}",
        )
        field_values[f"{load_id}::file"] = video_name
        h3_inputs[f"ref_videos.ref_video_{index}"] = [component_id, 0]
        h3_inputs[f"ref_video_audios.ref_video_audio_{index}"] = [component_id, 1]
        if promptor_enabled:
            workflow["600"].setdefault("inputs", {})[f"ref_videos.video_{index}"] = [load_id, 0]

    for index, audio_name in enumerate(audios):
        audio_id = str(310 + index)
        _ensure_node(
            workflow,
            audio_id,
            "LoadAudio",
            {"audio": audio_name},
            f"MiniMax-H3 Promptor 独立参考音频 {index + 1}",
        )
        field_values[f"{audio_id}::audio"] = audio_name
        h3_inputs[f"ref_audios.ref_audio_{index}"] = [audio_id, 0]


def _apply_minimax_h3_ez_director(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    """Build the native H3 graph around EZ's multimodal prompt director.

    The director receives the same decoded image/video/audio slots as the
    native H3 node.  Audio is intentionally not sent to the VLM for semantic
    analysis; it remains an independent native H3 reference.
    """
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not h3_id:
        raise ValueError("EZ H3 Director workflow 缺少 MiniMaxH3ReferenceToVideo 节点")

    refs = _parse_reference_images(
        _field_value(field_values, MULTI_REFERENCE_IMAGES_FIELD, ""),
        MAX_MINIMAX_H3_DIRECTOR_IMAGES,
    )
    videos = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_VIDEOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_VIDEOS,
    )
    audios = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_AUDIOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_AUDIOS,
    )
    if not refs and not videos:
        if audios:
            raise ValueError("EZ H3 Director 参考音频不能单独使用，请至少上传 1 张参考图或 1 个参考视频")
        raise ValueError("EZ H3 Director workflow 至少需要 1 张参考图或 1 个参考视频")

    existing_director_inputs = (workflow.get("600") or {}).get("inputs") or {}
    prompt_value = str(
        _field_value(
            field_values,
            "creative_brief",
            _field_value(
                field_values,
                "prompt",
                field_values.get("__user_prompt", existing_director_inputs.get("creative_brief", "")),
            ),
        )
        or existing_director_inputs.get("creative_brief", "")
    ).strip()
    if not prompt_value:
        raise ValueError("EZ H3 Director 需要提示词")
    try:
        duration = float(_field_value(field_values, "__duration_seconds", 5) or 5)
    except (TypeError, ValueError):
        duration = 5.0
    duration = max(1.0, min(15.0, duration))
    audio_mode = str(_field_value(field_values, "__audio_mode", "native") or "native").strip()
    if audio_mode not in {"native", "ambient_only", "silent"}:
        audio_mode = "native"
    if audio_mode == "native" and _h3_prompt_requests_ambient_only(prompt_value):
        audio_mode = "ambient_only"
    field_values["__audio_mode"] = audio_mode
    for key in list(field_values):
        if str(key).endswith("::__audio_mode"):
            field_values[key] = audio_mode
    creative_profile = str(
        _field_value(field_values, "__h3_creative_profile", "")
        or _field_value(field_values, "creative_profile", "")
        or "auto"
    ).strip() or "auto"
    if creative_profile == "auto":
        try:
            brief = json.loads(str(field_values.get("__prompt_strategy_brief") or ""))
        except (TypeError, ValueError, json.JSONDecodeError):
            brief = {}
        if isinstance(brief, dict):
            creative_profile = str(brief.get("creative_skill_profile") or "auto").strip() or "auto"

    h3_inputs = workflow[h3_id].setdefault("inputs", {})
    _ensure_node(
        workflow,
        "600",
        "EZ_H3_MultimodalPromptDirector",
        {
            "creative_brief": prompt_value,
            "task_mode": "Ref2VA",
            "duration": duration,
            "audio_mode": audio_mode,
            "creative_profile": creative_profile,
            "temperature": 0.0,
            "max_tokens": 2400,
        },
        "EZ H3 多模态提示词导演（替换 Promptor）",
    )
    director_inputs = workflow["600"].setdefault("inputs", {})
    director_inputs.update(
        {
            "creative_brief": prompt_value,
            "task_mode": "Ref2VA",
            "duration": duration,
            "audio_mode": audio_mode,
            "creative_profile": creative_profile,
            "temperature": 0.0,
            "max_tokens": 2400,
        }
    )
    h3_inputs["prompt"] = ["600", 0]
    h3_inputs["ref_image_size"] = h3_inputs.get("ref_image_size", "max")
    h3_inputs["audio_vae"] = h3_inputs.get("audio_vae", ["120", 0])
    workflow[h3_id].setdefault("_meta", {})["title"] = "MiniMax-H3 EZ Director Ref2VA"

    for node in (workflow.get(h3_id), workflow.get("600")):
        if not isinstance(node, dict):
            continue
        inputs = node.setdefault("inputs", {})
        for key in list(inputs):
            key_text = str(key)
            is_director_media_slot = (
                key_text.startswith(("image_", "video_", "audio_"))
                and key_text.rsplit("_", 1)[-1].isdigit()
            )
            if key_text.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")) or is_director_media_slot:
                inputs.pop(key, None)
    existing_image_ids = _load_image_node_ids(workflow)
    primary_image_id = existing_image_ids[0] if existing_image_ids else (
        "10"
        if not isinstance(workflow.get("10"), dict)
        or workflow["10"].get("class_type") == "LoadImage"
        else "102"
    )
    for node_id in ("10", *(str(102 + i) for i in range(MAX_MINIMAX_H3_DIRECTOR_IMAGES - 1))):
        candidate = workflow.get(node_id)
        if node_id != primary_image_id and isinstance(candidate, dict) and candidate.get("class_type") == "LoadImage":
            workflow.pop(node_id, None)
            field_values.pop(f"{node_id}::image", None)
    for index in range(MAX_MINIMAX_H3_REFERENCE_VIDEOS):
        workflow.pop(str(210 + index * 2), None)
        workflow.pop(str(211 + index * 2), None)
        field_values.pop(f"{210 + index * 2}::file", None)
    for index in range(MAX_MINIMAX_H3_REFERENCE_AUDIOS):
        workflow.pop(str(310 + index), None)
        field_values.pop(f"{310 + index}::audio", None)

    for index, image_name in enumerate(refs):
        load_id = primary_image_id if index == 0 else str(102 + index - 1)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"EZ H3 Director 参考图 {index + 1}",
        )
        workflow[load_id].setdefault("inputs", {})["image"] = image_name
        field_values[f"{load_id}::image"] = image_name
        h3_inputs[f"ref_images.ref_image_{index}"] = [load_id, 0]
        director_inputs[f"image_{index + 1}"] = [load_id, 0]

    for index, video_name in enumerate(videos):
        load_id = str(210 + index * 2)
        component_id = str(211 + index * 2)
        _ensure_node(
            workflow,
            load_id,
            "LoadVideo",
            {"file": video_name},
            f"EZ H3 Director 参考视频 {index + 1}",
        )
        _ensure_node(
            workflow,
            component_id,
            "GetVideoComponents",
            {"video": [load_id, 0]},
            f"EZ H3 Director 参考视频组件 {index + 1}",
        )
        field_values[f"{load_id}::file"] = video_name
        h3_inputs[f"ref_videos.ref_video_{index}"] = [component_id, 0]
        h3_inputs[f"ref_video_audios.ref_video_audio_{index}"] = [component_id, 1]
        director_inputs[f"video_{index + 1}"] = [load_id, 0]

    for index, audio_name in enumerate(audios):
        audio_id = str(310 + index)
        _ensure_node(
            workflow,
            audio_id,
            "LoadAudio",
            {"audio": audio_name},
            f"EZ H3 Director 独立参考音频 {index + 1}",
        )
        workflow[audio_id].setdefault("inputs", {})["audio"] = audio_name
        field_values[f"{audio_id}::audio"] = audio_name
        h3_inputs[f"ref_audios.ref_audio_{index}"] = [audio_id, 0]
        director_inputs[f"audio_{index + 1}"] = [audio_id, 0]

    field_values["600::creative_brief"] = prompt_value
    field_values["600::task_mode"] = "Ref2VA"
    field_values["600::duration"] = duration
    field_values["600::audio_mode"] = audio_mode
    field_values["600::creative_profile"] = creative_profile


def _h3_addguide_timeline_blocks(prompt: str) -> tuple[str, list[dict[str, Any]]]:
    """Split a story brief into one global context and explicit timeline blocks.

    Long AddGuide requests used to pass the complete story to every director
    stage.  That made a continuation stage see old dialogue and old shots as
    fresh instructions.  A timeline written as ``[0-8秒...]`` or ``[0-8s...]``
    or an official H3 ``[Shot N] ... from 0.00 to 8.00 seconds`` marker is
    unambiguous enough to compile into stage-local briefs while leaving
    prompts without an explicit timeline unchanged.
    """
    text = str(prompt or "").strip()
    matches = list(_H3_ADD_GUIDE_TIMELINE_HEADER_RE.finditer(text))
    if not matches:
        return text, []
    context_parts = [text[: matches[0].start()].strip()]
    blocks: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        start_text = (
            match.group("compact_start")
            or match.group("shot_start")
            or match.group("plain_start")
        )
        end_text = (
            match.group("compact_end")
            or match.group("shot_end")
            or match.group("plain_end")
        )
        if not start_text or not end_text:
            continue
        start = float(start_text)
        end = float(end_text)
        if end <= start:
            continue
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end() : body_end].strip()
        if index == len(matches) - 1:
            trailing_match = _H3_ADD_GUIDE_TRAILING_SECTION_RE.search(body)
            if trailing_match:
                context_parts.append(body[trailing_match.start() :].strip())
                body = body[: trailing_match.start()].rstrip()
        body = re.split(r"\n\s*\[EZ long-video segment contract\]", body, maxsplit=1)[0].strip()
        body = body.lstrip(" \t,.;:，。")
        if body:
            blocks.append({"start": start, "end": end, "body": body})
    context = "\n\n".join(part for part in context_parts if part)
    if not blocks:
        return context, blocks

    # Official H3 output keeps exact dialogue in a separate section.  When
    # that section has no timestamps, preserve its lines by source order and
    # attach them to the corresponding storyboard block instead of exposing
    # every line to every AddGuide stage.  Explicit ranges, when present, win.
    voice_lines: list[str] = []
    context_lines: list[str] = []
    for line in context.splitlines():
        stripped = line.strip()
        has_dialogue_tag = bool(_H3_ADD_GUIDE_DIALOGUE_TAG_RE.search(stripped))
        has_dialogue_quote = bool(
            _H3_ADD_GUIDE_DIALOGUE_QUOTE_RE.search(stripped)
            and re.search(
                r"说|对白|旁白|开口|逐字|says|say|speaks|dialogue|voice",
                stripped,
                re.IGNORECASE,
            )
        )
        if stripped and (has_dialogue_tag or has_dialogue_quote):
            voice_lines.append(stripped)
        else:
            context_lines.append(line)
    context = "\n".join(context_lines).strip()
    context = re.sub(
        r"(?mi)^[ \t]*(?:verbatim_voice_timing)\s*:\s*(?:\n|$)",
        "",
        context,
    ).strip()

    def voice_target(line: str) -> int | None:
        timed = re.search(
            r"(?<!\d)(?P<start>\d+(?:\.\d+)?)\s*[–—-]\s*"
            r"(?P<end>\d+(?:\.\d+)?)\s*(?:秒|s|seconds?)\b",
            line,
            re.IGNORECASE,
        )
        if not timed:
            return None
        start = float(timed.group("start"))
        end = float(timed.group("end"))
        for block_index, block in enumerate(blocks):
            if float(block["end"]) > start and float(block["start"]) < end:
                return block_index
        return None

    for voice_index, line in enumerate(voice_lines):
        target = voice_target(line)
        if target is None:
            target = min(
                len(blocks) - 1,
                voice_index * len(blocks) // max(1, len(voice_lines)),
            )
        blocks[target].setdefault("voice_lines", []).append(line)
    return context, blocks


def _h3_addguide_prompt_frame_plan(total_seconds: float, prompt: str) -> list[int]:
    """Prefer story/shot boundaries while respecting native H3 stage limits."""
    default_plan = h3_addguide_segment_frame_plan(total_seconds)
    _, blocks = _h3_addguide_timeline_blocks(prompt)
    if not blocks:
        return default_plan
    total_frames = max(1, round(float(total_seconds) * H3_ADD_GUIDE_FPS))
    source_boundaries = {0, total_frames}
    for block in blocks:
        source_boundaries.add(max(0, min(total_frames, round(block["start"] * H3_ADD_GUIDE_FPS))))
        source_boundaries.add(max(0, min(total_frames, round(block["end"] * H3_ADD_GUIDE_FPS))))
    boundaries = sorted(source_boundaries)
    min_stage_frames = round(4 * H3_ADD_GUIDE_FPS)
    first_capacity = round(15 * H3_ADD_GUIDE_FPS)
    continuation_capacity = H3_ADD_GUIDE_NATIVE_MAX_FRAMES - H3_ADD_GUIDE_GUIDE_FRAMES
    chosen: list[int] = [0]
    current = 0
    while current < total_frames:
        capacity = first_capacity if current == 0 else continuation_capacity
        remaining = total_frames - current
        if remaining <= capacity:
            chosen.append(total_frames)
            break
        candidates = [
            boundary
            for boundary in boundaries
            if current + min_stage_frames <= boundary <= current + capacity
        ]
        next_boundary = max(candidates) if candidates else current + capacity
        # Keep a final short tail attached to the preceding stage.  Each H3
        # stage remains at least four seconds unless the complete request is
        # itself shorter than that lower bound.
        if 0 < total_frames - next_boundary < min_stage_frames:
            next_boundary = total_frames
        if next_boundary <= current:
            return default_plan
        chosen.append(next_boundary)
        current = next_boundary
    return [end - start for start, end in zip(chosen, chosen[1:])]


def _h3_addguide_stage_brief(
    prompt: str,
    start_seconds: float,
    end_seconds: float,
    *,
    localize_timeline: bool = False,
) -> str:
    """Return common context plus only one stage's story blocks.

    ``localize_timeline`` re-bases the selected source window to ``0`` so a
    continuation stage receives e.g. ``0-5s`` instead of the original
    ``15-20s`` clock.  This is the prompt contract for all long-video
    AddGuide stages; the flag remains explicit for callers that only need the
    timeline selector as a utility.
    """
    context, blocks = _h3_addguide_timeline_blocks(prompt)
    if not blocks:
        return str(prompt or "").strip()
    context = _H3_ADD_GUIDE_DURATION_CLAIM_RE.sub("", context).strip()
    selected: list[str] = []
    for block in blocks:
        if block["end"] <= start_seconds or block["start"] >= end_seconds:
            continue
        block_start = max(float(block["start"]), start_seconds)
        block_end = min(float(block["end"]), end_seconds)
        if localize_timeline:
            block_start -= start_seconds
            block_end -= start_seconds
        stage_body = str(block["body"] or "").strip()
        voice_lines = block.get("voice_lines") or []
        if voice_lines:
            stage_body = "\n".join(
                part
                for part in (
                    stage_body,
                    "verbatim_voice_timing:",
                    "\n".join(str(line) for line in voice_lines),
                )
                if part
            )
        selected.append(f"[{block_start:g}–{block_end:g}秒｜本段时间窗]\n{stage_body}")
    if not selected:
        fallback_start = 0.0 if localize_timeline else start_seconds
        fallback_end = (
            max(0.0, end_seconds - start_seconds)
            if localize_timeline
            else end_seconds
        )
        selected.append(
            f"[{fallback_start:g}–{fallback_end:g}秒｜本段时间窗]\n"
            "延续当前画面与声音状态。"
        )
    if start_seconds > 0 and context:
        # Earlier literal dialogue remains useful for the opening-stage brief,
        # but exposing it again to a continuation director can make H3 repeat
        # the line. Later dialogue still survives in the selected local block.
        context = re.sub(
            r"「[^」]*」",
            "先前对白（已完成，不得复述）",
            context,
        )
    if localize_timeline and context:
        context = f"[公共连续性信息]\n{context}"
    parts = [part for part in (context, "\n\n".join(selected)) if part]
    result = "\n\n".join(parts).strip()
    if start_seconds > 0:
        # Continuation directors receive the previous audiovisual guide, not
        # the original still-image slots. Keep the role semantics while
        # avoiding dangling <Picture N> references in later H3 stages.
        result = re.sub(
            r"(?:@图\s*1|<Picture\s*1>)",
            "S1's static protagonist character card",
            result,
            flags=re.IGNORECASE,
        )
        result = re.sub(
            r"(?:@图\s*2|<Picture\s*2>)",
            "S3's static supporting-character card",
            result,
            flags=re.IGNORECASE,
        )
        result = re.sub(
            r"(?:@图\s*3|<Picture\s*3>)",
            "the static classmates ensemble card",
            result,
            flags=re.IGNORECASE,
        )
    return result


def _apply_minimax_h3_add_guide(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    workflow_name: str | os.PathLike[str] | None = None,
) -> None:
    """Build one I2VA opening followed by zero or more AddGuide segments."""
    # Every regular EZ AddGuide sibling uses the same stage-local prompt
    # contract.  The workflow name is kept as the gate so this mutator cannot
    # accidentally alter a different MiniMax-H3 lane with a distinct sampler.
    local_stage_prompts = _base_name(workflow_name) in MINIMAX_H3_ADD_GUIDE_WORKFLOWS
    add_guide_id = _find_first_node_by_class(workflow, "MiniMaxH3AddGuide")
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ImageToVideo")
    if not h3_id:
        h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not add_guide_id or not h3_id:
        raise ValueError("MiniMax-H3 AddGuide workflow 缺少 AddGuide 或 H3 条件节点")

    refs = _parse_reference_images(
        _field_value(field_values, MULTI_REFERENCE_IMAGES_FIELD, ""),
        MAX_MINIMAX_H3_DIRECTOR_IMAGES,
    )
    videos = _parse_reference_media(
        _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEOS_FIELD, ""),
        MAX_MINIMAX_H3_REFERENCE_VIDEOS,
    )
    if not videos:
        videos = _parse_reference_media(
            _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, ""),
            MAX_MINIMAX_H3_REFERENCE_VIDEOS,
        )
    audios = _parse_reference_media(
        _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIOS_FIELD, ""),
        MAX_MINIMAX_H3_REFERENCE_AUDIOS,
    )
    if not audios:
        audios = _parse_reference_media(
            _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, ""),
            MAX_MINIMAX_H3_REFERENCE_AUDIOS,
        )
    mode = _minimax_h3_promptor_mode(field_values, refs, videos, audios)

    prompt_value = str(
        _field_value(
            field_values,
            "creative_brief",
            _field_value(field_values, "prompt", field_values.get("__user_prompt", "")),
        )
        or ""
    ).strip()
    if not prompt_value:
        raise ValueError("MiniMax-H3 AddGuide 长视频需要提示词")
    try:
        total_duration = float(_field_value(field_values, "__duration_seconds", 15) or 15)
    except (TypeError, ValueError):
        total_duration = 15.0
    segment_output_frames = _h3_addguide_prompt_frame_plan(total_duration, prompt_value)
    segments = [frames / H3_ADD_GUIDE_FPS for frames in segment_output_frames]
    audio_mode = str(_field_value(field_values, "__audio_mode", "native") or "native").strip()
    if audio_mode not in {"native", "ambient_only", "silent"}:
        audio_mode = "native"
    if audio_mode == "native" and _h3_prompt_requests_ambient_only(prompt_value):
        # A free-form brief saying "无背景音乐" is an explicit user audio
        # constraint. Do not let the native-audio default silently re-enable a
        # score; keep the normalized value in every field alias for capture and
        # the later audio-mode mutator.
        audio_mode = "ambient_only"
    field_values["__audio_mode"] = audio_mode
    for key in list(field_values):
        if str(key).endswith("::__audio_mode"):
            field_values[key] = audio_mode

    if audio_mode == "ambient_only":
        stage_audio_rule = (
            "Keep unspoken intervals limited to action and synchronized environmental sound. "
            "Use no additional audience-only audio layer. "
        )
        continuation_audio_rule = (
            "Continue only the environmental sound phase from the audiovisual guide; "
            "the guide must not introduce an additional audio layer. "
        )
    elif audio_mode == "silent":
        stage_audio_rule = "Keep unspoken intervals visual-only and generate no audio. "
        continuation_audio_rule = "Use visual continuity only; do not add audio from the guide. "
    else:
        stage_audio_rule = (
            "Keep every spoken line in its assigned global time window and let unspoken "
            "intervals contain action, environment sound and music. "
        )
        continuation_audio_rule = "Continue the audio phase from the audiovisual guide, including its music phase. "

    h3_inputs = workflow[h3_id].get("inputs", {})
    sampler_inputs = workflow.get("125", {}).get("inputs", {})
    guider_inputs = workflow.get("126", {}).get("inputs", {})
    director_inputs = workflow.get("600", {}).get("inputs", {})
    required_links = {
        "width": h3_inputs.get("width"),
        "height": h3_inputs.get("height"),
        "clip": h3_inputs.get("clip"),
        "vae": h3_inputs.get("vae"),
        "model": guider_inputs.get("model"),
        "sampler": sampler_inputs.get("sampler"),
        "sigmas": sampler_inputs.get("sigmas"),
    }
    if any(value in (None, "") for value in required_links.values()):
        raise ValueError("MiniMax-H3 AddGuide workflow 缺少长视频串联所需基础接线")

    original_output = workflow.get("146", {}).get("inputs", {})
    original_noise = workflow.get("129", {}).get("inputs", {}).get("noise_seed", 0)
    try:
        base_seed = int(original_noise)
    except (TypeError, ValueError):
        base_seed = 0
    dynamic_ids = {
        "121", "122", "125", "126", "129", "131", "132", "136", "137",
        "145", "146", "600", "210", "211",
    }
    rebuilt = {
        str(node_id): node
        for node_id, node in workflow.items()
        if str(node_id) not in dynamic_ids
    }
    image_links: list[list[Any]] = []
    video_links: list[list[Any]] = []
    video_audio_links: list[list[Any]] = []
    audio_links: list[list[Any]] = []
    first_stage_director_media: dict[str, Any] = {}
    for index, image_name in enumerate(refs):
        load_id = str(900 + index)
        rebuilt[load_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": image_name},
            "_meta": {"title": f"MiniMax-H3 长视频参考图 {index + 1}"},
        }
        image_links.append([load_id, 0])
        first_stage_director_media[f"image_{index + 1}"] = [load_id, 0]
        field_values[f"{load_id}::image"] = image_name
    for index, video_name in enumerate(videos):
        load_id = str(930 + index * 2)
        component_id = str(931 + index * 2)
        rebuilt[load_id] = {
            "class_type": "LoadVideo",
            "inputs": {"file": video_name},
            "_meta": {"title": f"MiniMax-H3 长视频参考视频 {index + 1}"},
        }
        rebuilt[component_id] = {
            "class_type": "GetVideoComponents",
            "inputs": {"video": [load_id, 0]},
            "_meta": {"title": f"参考视频组件 {index + 1}"},
        }
        video_links.append([component_id, 0])
        video_audio_links.append([component_id, 1])
        first_stage_director_media[f"video_{index + 1}"] = [load_id, 0]
        field_values[f"{load_id}::file"] = video_name
    for index, audio_name in enumerate(audios):
        load_id = str(950 + index)
        rebuilt[load_id] = {
            "class_type": "LoadAudio",
            "inputs": {"audio": audio_name},
            "_meta": {"title": f"MiniMax-H3 长视频参考音频 {index + 1}"},
        }
        audio_links.append([load_id, 0])
        first_stage_director_media[f"audio_{index + 1}"] = [load_id, 0]
        field_values[f"{load_id}::audio"] = audio_name

    previous_images: list[Any] | None = None
    previous_audio: list[Any] | None = None
    stitched_images: list[Any] | None = None
    stitched_audio: list[Any] | None = None
    elapsed = 0.0
    stage_prompt_plan: list[dict[str, Any]] = []
    for index, contribution_frames in enumerate(segment_output_frames, start=1):
        segment_duration = contribution_frames / H3_ADD_GUIDE_FPS
        base_id = 1000 + index * 20
        director_id = str(base_id)
        conditioning_id = str(base_id + 1)
        add_id = str(base_id + 2)
        noise_id = str(base_id + 3)
        guider_id = str(base_id + 4)
        sampler_id = str(base_id + 5)
        video_decode_id = str(base_id + 6)
        audio_decode_id = str(base_id + 7)
        last_frame_id = str(base_id + 8)
        audio_tail_id = str(base_id + 9)
        output_slice_id = str(base_id + 10)
        output_audio_id = str(base_id + 11)
        required_frames = contribution_frames + (
            H3_ADD_GUIDE_GUIDE_FRAMES if index > 1 else 0
        )
        segment_frames = _h3_seconds_to_frames(required_frames / H3_ADD_GUIDE_FPS)
        director_duration = min(15.0, segment_frames / H3_ADD_GUIDE_FPS)
        segment_end = elapsed + segment_duration
        if local_stage_prompts:
            stage_instruction = (
                f"\n\n[EZ long-video segment contract]\n"
                f"This is stage {index} of {len(segments)}. The brief above has already been split "
                "into common continuity information and this stage's local timeline. The local timeline "
                f"starts at 0 seconds and covers exactly {segment_duration:g} seconds of newly retained "
                "content. Use only this local timeline for new action and speech; do not convert it back "
                "to a full-video clock or import earlier stage events. Earlier stages are complete. "
                "Keep every quoted line in the local window exactly once. "
                + stage_audio_rule
                + (
                    {
                        "t2v": "Use the text brief to establish the opening. ",
                        "i2v": "Use the uploaded image as the exact opening frame. ",
                        "first_last": "Use the two uploaded images as the opening and ending frames. ",
                        "reference": "Use the supplied visual references for the opening while preserving their declared roles. ",
                    }[mode]
                    if index == 1
                    else (
                        f"The first {H3_ADD_GUIDE_GUIDE_SECONDS:g}s of the raw continuation sample are an "
                        "audiovisual guide overlap. Use that prefix only for subject motion, camera direction, "
                        "lighting trajectory. "
                        + continuation_audio_rule
                        + "It is not a new local dialogue or action "
                        "interval. The retained content after the guide follows the local timeline above. "
                        "Never repeat dialogue from an earlier stage. Spoken language is allowed only when "
                        "the current local timeline contains a quoted line; otherwise generate no voice or speech. "
                    )
                )
                + (
                    "Finish on the stable final composition."
                    if index == len(segments)
                    else "Finish at a natural motion or shot boundary that can continue without a visible cut."
                )
            )
        else:
            stage_instruction = (
                f"\n\n[EZ long-video segment contract]\n"
                f"This is segment {index} of {len(segments)}, covering the global timeline "
                f"from {elapsed:g}s to {segment_end:g}s of a {total_duration:g}s video. "
                "The local action brief immediately above is the complete story instruction for this stage. "
                "Earlier story blocks have already been rendered; the continuation guide supplies visual motion "
                "continuity only. "
                + stage_audio_rule
                + (
                    {
                        "t2v": "Use the text brief to establish the opening. ",
                        "i2v": "Use the uploaded image as the exact opening frame. ",
                        "first_last": "Use the two uploaded images as the opening and ending frames. ",
                        "reference": "Use the supplied visual references for the opening while preserving their declared roles. ",
                    }[mode]
                    if index == 1
                    else (
                        f"The opening {H3_ADD_GUIDE_GUIDE_SECONDS:g}s is an audiovisual guide from global time "
                        f"{max(0.0, elapsed - H3_ADD_GUIDE_GUIDE_SECONDS):g}s to {elapsed:g}s. Continue its "
                        "subject motion, camera direction, and lighting trajectory into the current "
                        "time window. "
                        + continuation_audio_rule
                        + "The guide is continuity evidence, not a new dialogue cue. Never repeat "
                        "dialogue from an earlier global time window. Spoken language is allowed only when the "
                        "current local action brief contains a quoted line assigned inside this segment; otherwise "
                        "generate no voice or speech. "
                    )
                )
                + (
                    "Finish on the stable final composition."
                    if index == len(segments)
                    else "Finish at a natural motion or shot boundary that can continue without a visible cut."
                )
            )
        stage_prompt = _h3_addguide_stage_brief(
            prompt_value,
            elapsed,
            segment_end,
            localize_timeline=local_stage_prompts,
        )
        stage_prompt_plan.append(
            {
                "stage": index,
                "source_window": [elapsed, segment_end],
                "local_window": [0.0, segment_duration],
                "director_duration": segment_duration if local_stage_prompts else director_duration,
                "prompt_scope": "stage_local" if local_stage_prompts else "global_window",
                "guide_seconds": H3_ADD_GUIDE_GUIDE_SECONDS if index > 1 else 0.0,
            }
        )
        stage_director_inputs = {
            "creative_brief": stage_prompt + stage_instruction,
            "task_mode": {
                "t2v": "T2VA",
                "i2v": "I2VA",
                "first_last": "FL2VA",
                "reference": "Ref2VA",
            }[mode] if index == 1 else "Ref2VA",
            "duration": segment_duration if local_stage_prompts else director_duration,
            "audio_mode": audio_mode,
            "temperature": director_inputs.get("temperature", 0.0),
            "max_tokens": director_inputs.get("max_tokens", 1400),
        }
        if index == 1:
            stage_director_inputs.update(first_stage_director_media)
        else:
            stage_director_inputs["video_1"] = previous_images
            stage_director_inputs["audio_1"] = previous_audio
        director_meta = {"title": f"EZ H3 长视频导演 · 第{index}段"}
        if local_stage_prompts:
            director_meta.update(
                {
                    "h3_addguide_prompt_scope": "stage_local",
                    "h3_addguide_source_window": [elapsed, segment_end],
                    "h3_addguide_local_window": [0.0, segment_duration],
                }
            )
        rebuilt[director_id] = {
            "class_type": "EZ_H3_MultimodalPromptDirector",
            "inputs": stage_director_inputs,
            "_meta": director_meta,
        }
        stage_h3_inputs = {
            "prompt": [director_id, 0],
            "width": required_links["width"],
            "height": required_links["height"],
            "length": segment_frames,
            "clip": required_links["clip"],
            "vae": required_links["vae"],
        }
        conditioning_class = "MiniMaxH3ImageToVideo"
        if index == 1 and mode == "i2v":
            stage_h3_inputs["first_frame"] = image_links[0]
        elif index == 1 and mode == "first_last":
            stage_h3_inputs["first_frame"] = image_links[0]
            stage_h3_inputs["last_frame"] = image_links[1]
        elif index == 1 and mode == "reference":
            conditioning_class = "MiniMaxH3ReferenceToVideo"
            stage_h3_inputs.update(
                {
                    "audio_vae": ["120", 0],
                    "ref_image_size": "match",
                    **{
                        f"ref_images.ref_image_{slot}": link
                        for slot, link in enumerate(image_links)
                    },
                    **{
                        f"ref_videos.ref_video_{slot}": link
                        for slot, link in enumerate(video_links)
                    },
                    **{
                        f"ref_video_audios.ref_video_audio_{slot}": link
                        for slot, link in enumerate(video_audio_links)
                    },
                    **{
                        f"ref_audios.ref_audio_{slot}": link
                        for slot, link in enumerate(audio_links)
                    },
                }
            )
        conditioning_meta = {
            "title": f"MiniMax-H3 长视频条件 · 第{index}段",
            "h3_addguide_chain_stage": index,
        }
        if local_stage_prompts:
            conditioning_meta["h3_addguide_prompt_scope"] = "stage_local"
        rebuilt[conditioning_id] = {
            "class_type": conditioning_class,
            "inputs": stage_h3_inputs,
            "_meta": conditioning_meta,
        }
        conditioning_link: list[Any] = [conditioning_id, 0]
        if index > 1:
            rebuilt[add_id] = {
                "class_type": "MiniMaxH3AddGuide",
                "inputs": {
                    "positive": conditioning_link,
                    "latent": [conditioning_id, 1],
                    "vae": required_links["vae"],
                    "audio_vae": ["120", 0],
                    "image": previous_images,
                    "audio": previous_audio,
                    "frame_idx": 0,
                },
                "_meta": {"title": f"MiniMax-H3 AddGuide 自动续接 · 第{index}段"},
            }
            conditioning_link = [add_id, 0]
        rebuilt[noise_id] = {
            "class_type": "RandomNoise",
            "inputs": {"noise_seed": (base_seed + index - 1) % (2**32)},
            "_meta": {"title": f"长视频种子 · 第{index}段"},
        }
        rebuilt[guider_id] = {
            "class_type": "BasicGuider",
            "inputs": {"model": required_links["model"], "conditioning": conditioning_link},
            "_meta": {"title": f"长视频 Guider · 第{index}段"},
        }
        rebuilt[sampler_id] = {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": [noise_id, 0],
                "guider": [guider_id, 0],
                "sampler": required_links["sampler"],
                "sigmas": required_links["sigmas"],
                "latent_image": [conditioning_id, 1],
            },
            "_meta": {"title": f"MiniMax-H3 长视频采样 · 第{index}段"},
        }
        rebuilt[video_decode_id] = {
            "class_type": "VAEDecode",
            "inputs": {"samples": [sampler_id, 0], "vae": required_links["vae"]},
            "_meta": {"title": f"视频解码 · 第{index}段"},
        }
        rebuilt[audio_decode_id] = {
            "class_type": "VAEDecodeAudio",
            "inputs": {"samples": [sampler_id, 0], "vae": ["120", 0]},
            "_meta": {"title": f"音频解码 · 第{index}段"},
        }
        overlap_frames = H3_ADD_GUIDE_GUIDE_FRAMES if index > 1 else 0
        overlap_seconds = H3_ADD_GUIDE_GUIDE_SECONDS if index > 1 else 0.0
        rebuilt[output_slice_id] = {
            "class_type": "ImageFromBatch",
            "inputs": {
                "image": [video_decode_id, 0],
                "batch_index": overlap_frames,
                "length": contribution_frames,
            },
            "_meta": {
                "title": (
                    f"裁掉{H3_ADD_GUIDE_GUIDE_FRAMES}帧音画重叠 · 第{index}段"
                    if index > 1
                    else f"首段精确时间线 · 第{index}段"
                )
            },
        }
        rebuilt[output_audio_id] = {
            "class_type": "TrimAudioDuration",
            "inputs": {
                "audio": [audio_decode_id, 0],
                "start_index": overlap_seconds,
                "duration": segment_duration,
            },
            "_meta": {"title": f"精确音频时间线 · 第{index}段"},
        }
        stage_images: list[Any] = [output_slice_id, 0]
        stage_audio: list[Any] = [output_audio_id, 0]
        if index < len(segment_output_frames):
            rebuilt[last_frame_id] = {
                "class_type": "ImageFromBatch",
                "inputs": {
                    "image": stage_images,
                    "batch_index": -H3_ADD_GUIDE_GUIDE_FRAMES,
                    "length": H3_ADD_GUIDE_GUIDE_FRAMES,
                },
                "_meta": {"title": f"运动趋势窗口39帧 · 第{index}段"},
            }
            rebuilt[audio_tail_id] = {
                "class_type": "TrimAudioDuration",
                "inputs": {
                    "audio": stage_audio,
                    "start_index": -H3_ADD_GUIDE_GUIDE_SECONDS,
                    "duration": H3_ADD_GUIDE_GUIDE_SECONDS,
                },
                "_meta": {"title": f"音乐节奏窗口{H3_ADD_GUIDE_GUIDE_SECONDS:g}秒 · 第{index}段"},
            }
        if stitched_images is None:
            stitched_images = stage_images
            stitched_audio = stage_audio
        else:
            image_join_id = str(2200 + index * 2)
            audio_join_id = str(2201 + index * 2)
            rebuilt[image_join_id] = {
                "class_type": "ImageBatch",
                "inputs": {"image1": stitched_images, "image2": stage_images},
                "_meta": {"title": f"视频拼接 · 前{index}段"},
            }
            rebuilt[audio_join_id] = {
                "class_type": "AudioConcat",
                "inputs": {"audio1": stitched_audio, "audio2": stage_audio, "direction": "after"},
                "_meta": {"title": f"音频拼接 · 前{index}段"},
            }
            stitched_images = [image_join_id, 0]
            stitched_audio = [audio_join_id, 0]
        if index < len(segment_output_frames):
            previous_images = [last_frame_id, 0]
            previous_audio = [audio_tail_id, 0]
        elapsed = segment_end

    final_frames = max(1, round(total_duration * 24))
    rebuilt["3000"] = {
        "class_type": "ImageFromBatch",
        "inputs": {"image": stitched_images, "batch_index": 0, "length": final_frames},
        "_meta": {"title": f"裁切到精确 {total_duration:g} 秒视频"},
    }
    rebuilt["3001"] = {
        "class_type": "TrimAudioDuration",
        "inputs": {"audio": stitched_audio, "start_index": 0.0, "duration": total_duration},
        "_meta": {"title": f"裁切到精确 {total_duration:g} 秒音频"},
    }
    rebuilt["3002"] = {
        "class_type": "CreateVideo",
        "inputs": {"images": ["3000", 0], "audio": ["3001", 0], "fps": 24.0, "bit_depth": 8},
        "_meta": {"title": "MiniMax-H3 AddGuide 长视频音画合成"},
    }
    rebuilt["3003"] = {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["3002", 0],
            "filename_prefix": original_output.get("filename_prefix", "video/MMX_H3_AddGuide_Long"),
            "format": original_output.get("format", "mp4"),
            "codec": original_output.get("codec", "h264"),
        },
        "_meta": {"title": "MiniMax-H3 AddGuide 长视频输出"},
    }
    workflow.clear()
    workflow.update(rebuilt)

    field_values[MULTI_REFERENCE_IMAGES_FIELD] = json.dumps(refs, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_VIDEOS_FIELD] = json.dumps(videos, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_AUDIOS_FIELD] = json.dumps(audios, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = videos[0] if videos else ""
    field_values[MINIMAX_H3_REFERENCE_AUDIO_FIELD] = audios[0] if audios else ""
    field_values["__h3_addguide_segment_plan"] = json.dumps(segments)
    if local_stage_prompts:
        field_values["__h3_addguide_stage_prompt_plan"] = json.dumps(
            stage_prompt_plan,
            ensure_ascii=False,
        )
    else:
        field_values.pop("__h3_addguide_stage_prompt_plan", None)
    field_values["__h3_addguide_guide_frames"] = H3_ADD_GUIDE_GUIDE_FRAMES


def _apply_minimax_h3_multishot(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    """Wire ordered references into the official H3 chain sampler.

    The memory sampler keeps the Ref2VA reference-row contract while adding a
    latent handoff between shots.  The legacy one-node sampler remains
    supported for imported workflows, so this mutator must handle both node
    classes instead of assuming the static graph is always the legacy one.
    """
    sampler_id = next(
        (
            node_id
            for node_id, node in (workflow or {}).items()
            if isinstance(node, dict)
            and node.get("class_type") in {"H3MultishotSampler", "H3MultishotMemorySampler"}
        ),
        None,
    )
    director_id = _find_first_node_by_class(workflow, "EZ_H3_MultishotPromptDirector")
    controls_id = _find_first_node_by_class(workflow, "H3StudioControls")
    if not sampler_id or not director_id or not controls_id:
        raise ValueError("MiniMax-H3 Multishot workflow 缺少控制、导演或采样节点")

    refs = _parse_reference_images(
        _field_value(field_values, MULTI_REFERENCE_IMAGES_FIELD, ""),
        MAX_MINIMAX_H3_DIRECTOR_IMAGES,
    )
    videos = _parse_reference_media(
        _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEOS_FIELD, ""),
        MAX_MINIMAX_H3_REFERENCE_VIDEOS,
    )
    audios = _parse_reference_media(
        _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIOS_FIELD, ""),
        MAX_MINIMAX_H3_REFERENCE_AUDIOS,
    )
    prompt_value = str(
        _field_value(
            field_values,
            "creative_brief",
            _field_value(field_values, "prompt", field_values.get("__user_prompt", "")),
        )
        or ""
    ).strip()
    if not prompt_value:
        raise ValueError("EZ H3 Multishot 需要提示词")
    try:
        duration = float(
            _field_value(
                field_values,
                "take_seconds",
                _field_value(field_values, "__duration_seconds", 30),
            )
            or 30
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("MiniMax-H3 Multishot 总时长必须是数字") from exc
    if not 5.0 <= duration <= H3_MULTISHOT_MAX_TOTAL_SECONDS:
        raise ValueError(
            "MiniMax-H3 Multishot 总时长必须在 "
            f"5~{H3_MULTISHOT_MAX_TOTAL_SECONDS:g} 秒内"
        )
    audio_mode = str(_field_value(field_values, "__audio_mode", "native") or "native").strip()
    if audio_mode not in {"native", "ambient_only", "silent"}:
        audio_mode = "native"

    controls_inputs = workflow[controls_id].setdefault("inputs", {})
    controls_inputs["take_seconds"] = duration
    controls_inputs["window"] = "243"
    field_values[f"{controls_id}::take_seconds"] = duration
    field_values[f"{controls_id}::window"] = "243"
    field_values["__duration_seconds"] = duration

    director_inputs = workflow[director_id].setdefault("inputs", {})
    director_inputs.update(
        {
            "creative_brief": prompt_value,
            "total_duration": duration,
            "frames_per_shot": [controls_id, 2],
            "shot_count": [controls_id, 6],
            "audio_mode": audio_mode,
            "temperature": 0.2,
            "max_tokens": 4096,
        }
    )
    sampler_inputs = workflow[sampler_id].setdefault("inputs", {})
    sampler_inputs["script"] = [director_id, 0]
    sampler_inputs["shot_count"] = [controls_id, 6]
    sampler_inputs["frames_per_shot"] = [controls_id, 2]
    sampler_inputs["steps"] = [controls_id, 3]
    sampler_inputs["sampler_override"] = [controls_id, 4]
    sampler_inputs["scheduler_override"] = [controls_id, 5]
    sampler_inputs.pop("start_image", None)
    sampler_inputs.pop("reference_images", None)
    sampler_inputs.pop("voice_ref", None)
    if workflow[sampler_id].get("class_type") == "H3MultishotMemorySampler":
        # Keep the Ref2VA reference rows, but use the sampler's native latent
        # handoff instead of its weaker single-frame first-frame chain.  This
        # path does not require the optional Motion-Context custom node.
        sampler_inputs["memory_frames"] = 0
        sampler_inputs["anchor_frames"] = 0
        sampler_inputs["continuity"] = "latent_handoff"
        sampler_inputs["handoff_release"] = 0.3
        sampler_inputs["handoff_taper"] = 4
        sampler_inputs["handoff_depth"] = "block"
        sampler_inputs["audio_lock"] = True
        sampler_inputs["master_normalize"] = "luma+contrast"

    # Dynamic nodes use a private range outside the static graph. Rebuilding
    # the range on every submit prevents stale references after a user removes
    # or reorders media in the quick form.
    for node_id in [
        *(str(100 + index) for index in range(MAX_MINIMAX_H3_DIRECTOR_IMAGES)),
        *(str(150 + index) for index in range(1, MAX_MINIMAX_H3_DIRECTOR_IMAGES)),
        *(str(160 + index) for index in range(MAX_MINIMAX_H3_REFERENCE_VIDEOS)),
        *(str(170 + index) for index in range(MAX_MINIMAX_H3_REFERENCE_AUDIOS)),
    ]:
        workflow.pop(node_id, None)
        for suffix in ("image", "file", "audio"):
            field_values.pop(f"{node_id}::{suffix}", None)
    for key in list(director_inputs):
        if re.match(r"^(image|video|audio)_\d+$", str(key)):
            director_inputs.pop(key, None)

    image_nodes: list[str] = []
    for index, image_name in enumerate(refs):
        load_id = str(100 + index)
        image_nodes.append(load_id)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"EZ H3 Multishot 参考图 {index + 1}",
        )
        workflow[load_id].setdefault("inputs", {})["image"] = image_name
        field_values[f"{load_id}::image"] = image_name
        director_inputs[f"image_{index + 1}"] = [load_id, 0]

    if image_nodes:
        batch_source = image_nodes[0]
        for index, image_node in enumerate(image_nodes[1:], start=1):
            batch_id = str(150 + index)
            _ensure_node(
                workflow,
                batch_id,
                "ImageBatch",
                {"image1": [batch_source, 0], "image2": [image_node, 0]},
                f"EZ H3 Multishot 参考图批次 {index + 1}",
            )
            batch_source = batch_id
        sampler_inputs["reference_images"] = [batch_source, 0]

    for index, video_name in enumerate(videos):
        load_id = str(160 + index)
        _ensure_node(
            workflow,
            load_id,
            "LoadVideo",
            {"file": video_name},
            f"EZ H3 Multishot 参考视频 {index + 1}",
        )
        field_values[f"{load_id}::file"] = video_name
        director_inputs[f"video_{index + 1}"] = [load_id, 0]

    for index, audio_name in enumerate(audios):
        load_id = str(170 + index)
        _ensure_node(
            workflow,
            load_id,
            "LoadAudio",
            {"audio": audio_name},
            f"EZ H3 Multishot 参考音频 {index + 1}",
        )
        field_values[f"{load_id}::audio"] = audio_name
        director_inputs[f"audio_{index + 1}"] = [load_id, 0]
        if index == 0:
            sampler_inputs["voice_ref"] = [load_id, 0]

    field_values[f"{director_id}::creative_brief"] = prompt_value
    field_values[f"{director_id}::total_duration"] = duration
    field_values[f"{director_id}::audio_mode"] = audio_mode


def finalize_minimax_h3_multishot(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    workflow_name: str | os.PathLike[str] | None,
) -> None:
    if _base_name(workflow_name) in MINIMAX_H3_MULTISHOT_WORKFLOWS:
        _apply_minimax_h3_multishot(workflow, field_values)


def finalize_minimax_h3_promptor_all_in_one(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    workflow_name: str | os.PathLike[str] | None,
) -> None:
    """Reconcile the final Promptor graph immediately before submission.

    The all-in-one card has two independent consumers for image references:
    ``H3_Vision_Analyzer`` and ``MiniMaxH3ReferenceToVideo``.  A later mode
    mutator or an older worker can silently leave only the first dynamic slot
    or replace the H3 prompt link with a literal string.  Both cases produce a
    valid ComfyUI prompt, so the generic API graph validator cannot catch
    them.  Reconcile the contract at the last safe point instead of allowing a
    quality-degrading partial submission.

    Existing video input filenames are preserved because the upload layer may
    already have replaced them with normalized 24 fps runtime derivatives.
    """
    base = _base_name(workflow_name)
    if base not in MINIMAX_H3_PROMPTOR_ALL_IN_ONE_WORKFLOWS:
        return
    if not isinstance(workflow, dict) or not isinstance(field_values, dict):
        return

    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not h3_id:
        h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ImageToVideo")
    if not h3_id:
        raise ValueError("MiniMax-H3 Promptor workflow 缺少条件节点")
    official_composer_enabled = bool(
        _find_first_node_by_class(workflow, "EZ_H3_OfficialRef2VAComposer")
    )

    refs = _parse_reference_images(
        _field_value(field_values, MULTI_REFERENCE_IMAGES_FIELD, ""),
        MAX_MINIMAX_H3_PROMPTOR_IMAGES,
    )
    videos = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_VIDEOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_VIDEOS,
    )
    audios = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_AUDIOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_AUDIOS,
    )
    mode = _minimax_h3_promptor_mode(field_values, refs, videos, audios)
    optimization_mode = _minimax_h3_promptor_optimization_mode(field_values)
    promptor_enabled = optimization_mode == "auto"
    _configure_minimax_h3_hybrid_loader(workflow, mode, field_values)

    try:
        promptor_duration = float(_field_value(field_values, "__duration_seconds", 5) or 5)
    except (TypeError, ValueError):
        promptor_duration = 5.0
    promptor_duration = max(4.0, min(15.0, promptor_duration))
    h3_inputs = workflow[h3_id].setdefault("inputs", {})
    _ensure_node(
        workflow,
        "600",
        "H3_Vision_Analyzer",
        {
            "global_image_mode": "Comprehensive",
            "global_video_mode": "Comprehensive",
            "custom_prompt_override": "",
            "output_language": "English",
            "provider": MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER,
            "temperature": 0.2,
            "max_tokens": 2048,
        },
        "H3 Promptor 视觉分析（图像与视频）",
    )
    _ensure_node(
        workflow,
        "601",
        "H3_Promptor",
        {
            "task_type": MINIMAX_H3_PROMPTOR_TASK_TYPES[mode],
            "description": str(_field_value(field_values, "prompt", "") or "").strip(),
            "duration": promptor_duration,
            "reference_images": str(len(refs)) if refs else "Auto",
            "reference_videos": str(len(videos)) if videos else "Auto",
            "reference_audios": str(len(audios)) if audios else "Auto",
            "output_language": "English",
            "provider": MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER,
            "temperature": 0.4,
            "max_tokens": 4096,
            "vision_context": ["600", 0],
        },
        "H3 Promptor 提示词优化",
    )
    analyzer = workflow["600"]
    promptor = workflow["601"]
    analyzer_inputs = analyzer.setdefault("inputs", {})
    promptor_inputs = promptor.setdefault("inputs", {})
    promptor_inputs["vision_context"] = ["600", 0]
    if str(_field_value(field_values, "prompt", "") or "").strip():
        promptor_inputs["description"] = str(_field_value(field_values, "prompt", "") or "").strip()

    # This link is the quality-critical part: full-reference prompts first pass
    # through the deterministic official-contract composer. Other H3 modes keep
    # Promptor's native output and are never misrepresented as Ref2VA.
    if promptor_enabled and refs and official_composer_enabled:
        _ensure_node(
            workflow,
            "602",
            "EZ_H3_OfficialRef2VAComposer",
            {
                "draft_prompt": ["601", 0],
                "vision_context": ["600", 0],
                "duration": promptor_duration,
                "reference_images": len(refs),
                "reference_videos": len(videos),
                "reference_audios": len(audios),
            },
            "H3 官方 Ref2VA 合同包装（确定性）",
        )
        h3_inputs["prompt"] = ["602", 0]
        field_values["602::reference_images"] = len(refs)
        field_values["602::reference_videos"] = len(videos)
        field_values["602::reference_audios"] = len(audios)
    else:
        if official_composer_enabled:
            workflow.pop("602", None)
        h3_inputs["prompt"] = ["601", 0] if promptor_enabled else str(_field_value(field_values, "prompt", "") or "").strip()
        for key in ("602::reference_images", "602::reference_videos", "602::reference_audios"):
            field_values.pop(key, None)

    if not promptor_enabled:
        # Manual mode must bypass both visual analysis and Promptor entirely.
        for node_id in ("600", "601", "602"):
            workflow.pop(node_id, None)
        analyzer_inputs = {}

    for inputs in (h3_inputs, analyzer_inputs):
        for key in list(inputs):
            if str(key).startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
                inputs.pop(key, None)
    for index, image_name in enumerate(refs):
        load_id = "10" if index == 0 else str(102 + index - 1)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"MiniMax-H3 Promptor 参考图 {index + 1}",
        )
        workflow[load_id].setdefault("inputs", {})["image"] = image_name
        field_values[f"{load_id}::image"] = image_name
        h3_inputs[f"ref_images.ref_image_{index}"] = [load_id, 0]
        analyzer_inputs[f"ref_images.image_{index}"] = [load_id, 0]

    for index, video_name in enumerate(videos):
        load_id = str(210 + index * 2)
        component_id = str(211 + index * 2)
        _ensure_node(
            workflow,
            load_id,
            "LoadVideo",
            {"file": video_name},
            f"MiniMax-H3 Promptor 参考视频 {index + 1}",
        )
        _ensure_node(
            workflow,
            component_id,
            "GetVideoComponents",
            {"video": [load_id, 0]},
            f"MiniMax-H3 Promptor 参考视频组件 {index + 1}",
        )
        load_inputs = workflow[load_id].setdefault("inputs", {})
        load_inputs.setdefault("file", video_name)
        field_values[f"{load_id}::file"] = load_inputs.get("file") or video_name
        h3_inputs[f"ref_videos.ref_video_{index}"] = [component_id, 0]
        h3_inputs[f"ref_video_audios.ref_video_audio_{index}"] = [component_id, 1]
        analyzer_inputs[f"ref_videos.video_{index}"] = [load_id, 0]

    for index, audio_name in enumerate(audios):
        audio_id = str(310 + index)
        _ensure_node(
            workflow,
            audio_id,
            "LoadAudio",
            {"audio": audio_name},
            f"MiniMax-H3 Promptor 独立参考音频 {index + 1}",
        )
        workflow[audio_id].setdefault("inputs", {})["audio"] = audio_name
        field_values[f"{audio_id}::audio"] = audio_name
        h3_inputs[f"ref_audios.ref_audio_{index}"] = [audio_id, 0]

    h3_inputs.pop("first_frame", None)
    h3_inputs.pop("last_frame", None)
    if mode == "reference":
        workflow[h3_id]["class_type"] = "MiniMaxH3ReferenceToVideo"
        workflow[h3_id].setdefault("_meta", {})["title"] = (
            "MiniMax-H3 Promptor 全能 Ref2VA"
            if promptor_enabled
            else "MiniMax-H3 手动提示词 全能 Ref2VA"
        )
        h3_inputs.setdefault("audio_vae", ["4", 0])
        h3_inputs.setdefault("ref_image_size", "match")
    else:
        workflow[h3_id]["class_type"] = "MiniMaxH3ImageToVideo"
        workflow[h3_id].setdefault("_meta", {})["title"] = {
            "t2v": "MiniMax-H3 Promptor 文生视频",
            "i2v": "MiniMax-H3 Promptor 单图首帧",
            "first_last": "MiniMax-H3 Promptor 首尾帧",
        }[mode]
        h3_inputs.pop("audio_vae", None)
        h3_inputs.pop("ref_image_size", None)
        if mode == "i2v":
            h3_inputs["first_frame"] = ["10", 0]
        elif mode == "first_last":
            h3_inputs["first_frame"] = ["10", 0]
            h3_inputs["last_frame"] = ["102", 0]
        for key in list(h3_inputs):
            if str(key).startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
                h3_inputs.pop(key, None)
        if mode == "t2v":
            _remove_unreferenced_minimax_h3_images(workflow, field_values)


def _reference_mode(field_values: dict[str, Any] | None, refs: list[str]) -> str:
    raw = str(_field_value(field_values, IMAGE_REFERENCE_MODE_FIELD, "") or "").strip().lower()
    if raw in {"multi", "multiple", "multi_image", "multi-reference", "多图"}:
        return "multi"
    if raw in {"single", "single_image", "单图"}:
        return "single"
    return "multi" if len(refs) >= 2 else "single"


def _fasth3_v2_use_first_frame(workflow: dict[str, Any], field_values: dict[str, Any]) -> bool:
    """The kept FastH3 V2 graph is text-only unless the user supplied a first frame."""
    mode = str(_field_value(field_values, "__h3_mode", "auto") or "auto").strip().lower()
    image = str(field_values.get("17::image") or "").strip()
    node = workflow.get("17")
    if not image and isinstance(node, dict):
        image = str((node.get("inputs") or {}).get("image") or "").strip()
    if mode in {"t2v", "t2va", "text", "文生视频"}:
        return False
    if mode in {"i2v", "i2va", "image", "first_frame", "首帧", "图生视频"}:
        if not image:
            raise ValueError("FastH3 单图首帧模式需要上传 1 张首帧图片")
        return True
    return bool(image)


def finalize_minimax_h3_ez_director(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    workflow_name: str | os.PathLike[str] | None,
) -> None:
    """Rebuild the EZ Director media fan-out immediately before submission."""
    base = _base_name(workflow_name)
    if base in {"mmx-h3-fasth3-v2-8step.json", "mmx-h3-fasth3-v2-i2v-8step.json"}:
        # These fixed T2VA/I2VA lanes never use the Ref2VA graph builder.
        # The I2V file also accepts a missing first frame and then runs as T2VA.
        is_i2v_graph = base == "mmx-h3-fasth3-v2-i2v-8step.json"
        use_first_frame = _fasth3_v2_use_first_frame(workflow, field_values) if is_i2v_graph else False
        director = workflow["600"]["inputs"]
        # Accept submissions from the old T2VA form and history without
        # allowing its literal prompt field to bypass the new Director.
        brief = str(field_values.get("600::creative_brief") or field_values.get("7::prompt") or director.get("creative_brief", "")).strip()
        director["creative_brief"] = brief
        field_values["600::creative_brief"] = brief
        field_values.pop("7::prompt", None)
        workflow["7"]["inputs"]["prompt"] = ["600", 0]
        duration = float(_field_value(field_values, "__duration_seconds", 5) or 5)
        director["duration"] = max(1.0, min(15.0, duration))
        director["task_mode"] = "I2VA" if use_first_frame else "T2VA"
        field_values["600::duration"] = director["duration"]
        field_values["600::task_mode"] = director["task_mode"]
        # The runner reloads the graph after API preflight; carry its selected
        # canvas into the adapter too, including portrait and retry requests.
        if use_first_frame:
            for dimension in ("width", "height"):
                value = int(field_values.get(f"7::{dimension}", workflow["7"]["inputs"][dimension]))
                workflow["18"]["inputs"][dimension] = value
                field_values[f"18::{dimension}"] = value
        elif is_i2v_graph:
            workflow["7"]["inputs"].pop("first_frame", None)
            director.pop("image_1", None)
            workflow.pop("17", None)
            workflow.pop("18", None)
            field_values["17::image"] = ""
        return
    if _base_name(workflow_name) not in MINIMAX_H3_EZ_DIRECTOR_WORKFLOWS:
        return
    _apply_minimax_h3_ez_director(workflow, field_values)


def _load_image_node_ids(workflow: dict[str, Any]) -> list[str]:
    return [
        str(node_id)
        for node_id, node in (workflow or {}).items()
        if isinstance(node, dict) and str(node.get("class_type") or "") == "LoadImage"
    ]


def _set_primary_reference_image(workflow: dict[str, Any], field_values: dict[str, Any], image_name: str) -> str:
    load_ids = _load_image_node_ids(workflow)
    if not load_ids:
        return ""
    primary_id = load_ids[0]
    workflow[primary_id].setdefault("inputs", {})["image"] = image_name
    field_values[f"{primary_id}::image"] = image_name
    return primary_id


def _ensure_node(workflow: dict[str, Any], node_id: str, class_type: str, inputs: dict[str, Any], title: str) -> None:
    node = workflow.get(node_id)
    if not isinstance(node, dict) or str(node.get("class_type") or "") != class_type:
        workflow[node_id] = {
            "class_type": class_type,
            "inputs": dict(inputs),
            "_meta": {"title": title},
        }
        return
    node.setdefault("inputs", {}).update(inputs)
    node.setdefault("_meta", {}).setdefault("title", title)


def _remove_qwen_extra_reference_nodes(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    start_index: int,
) -> None:
    for idx in range(max(2, start_index), MAX_MULTI_REFERENCE_IMAGES + 1):
        load_id = str(920 + idx)
        scale_id = str(930 + idx)
        workflow.pop(load_id, None)
        workflow.pop(scale_id, None)
        field_values.pop(f"{load_id}::image", None)


def _remove_flux2_extra_reference_nodes(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    start_index: int,
) -> None:
    for idx in range(max(2, start_index), MAX_MULTI_REFERENCE_IMAGES + 1):
        base = 140 + (idx - 2) * 5
        for node_id in range(base, base + 4):
            workflow.pop(str(node_id), None)
        field_values.pop(f"{base}::image", None)


def _remove_minimax_h3_extra_reference_nodes(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    h3_node_id: str,
    start_index: int,
) -> None:
    inputs = workflow[h3_node_id].setdefault("inputs", {})
    for idx in range(max(2, start_index), MAX_MULTI_REFERENCE_IMAGES + 1):
        load_id = str(100 + idx)
        workflow.pop(load_id, None)
        field_values.pop(f"{load_id}::image", None)
        inputs.pop(f"ref_images.ref_image_{idx - 1}", None)


def _remove_minimax_h3_optional_media_nodes(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    h3_node_id: str,
) -> None:
    inputs = workflow[h3_node_id].setdefault("inputs", {})
    for node_id, field in (("210", "file"), ("211", "video"), ("310", "audio")):
        workflow.pop(node_id, None)
        field_values.pop(f"{node_id}::{field}", None)
    inputs.pop("ref_videos.ref_video_0", None)
    inputs.pop("ref_video_audios.ref_video_audio_0", None)
    inputs.pop("ref_audios.ref_audio_0", None)


def _workflow_references_node(workflow: dict[str, Any], target_id: str) -> bool:
    """Return whether any API prompt input still links to ``target_id``."""
    target = str(target_id)

    def contains_link(value: Any) -> bool:
        if isinstance(value, (list, tuple)):
            if value and str(value[0]) == target:
                return True
            return any(contains_link(item) for item in value)
        if isinstance(value, dict):
            return any(contains_link(item) for item in value.values())
        return False

    for node in (workflow or {}).values():
        if not isinstance(node, dict):
            continue
        if contains_link(node.get("inputs", {})):
            return True
    return False


def _remove_unreferenced_minimax_h3_images(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    """Drop reference LoadImage nodes after switching to text-to-video."""
    for load_id in _load_image_node_ids(workflow):
        if _workflow_references_node(workflow, load_id):
            continue
        workflow.pop(load_id, None)
        field_values.pop(f"{load_id}::image", None)


def _switch_minimax_h3_to_text_to_video(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    h3_node_id: str,
) -> None:
    """Use the official optional-keyframe node when no reference media exists."""
    node = workflow[h3_node_id]
    node["class_type"] = "MiniMaxH3ImageToVideo"
    node.setdefault("_meta", {})["title"] = "MiniMax-H3 文生视频"
    inputs = node.setdefault("inputs", {})
    for key in list(inputs):
        if key.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
            inputs.pop(key, None)
    inputs.pop("audio_vae", None)
    inputs.pop("ref_image_size", None)
    _remove_minimax_h3_extra_reference_nodes(workflow, field_values, h3_node_id, 1)
    _remove_minimax_h3_optional_media_nodes(workflow, field_values, h3_node_id)
    _remove_unreferenced_minimax_h3_images(workflow, field_values)


def _apply_qwen_edit_plus_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    mode: str,
) -> None:
    for node in (workflow or {}).values():
        if not isinstance(node, dict) or str(node.get("class_type") or "") != "TextEncodeQwenImageEditPlus":
            continue
        inputs = node.setdefault("inputs", {})
        for field in ("image2", "image3"):
            inputs.pop(field, None)

    active_count = len(refs) if mode == "multi" else 1
    _remove_qwen_extra_reference_nodes(workflow, field_values, active_count + 1)

    if mode != "multi":
        return
    if len(refs) < 2:
        raise ValueError("多图模式至少需要 2 张参考图")

    for idx, image_name in enumerate(refs[1:], start=2):
        load_id = str(920 + idx)
        scale_id = str(930 + idx)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"Multi Reference Image {idx}",
        )
        _ensure_node(
            workflow,
            scale_id,
            "FluxKontextImageScale",
            {"image": [load_id, 0]},
            f"Scale Multi Reference {idx}",
        )
        field_values[f"{load_id}::image"] = image_name

        image_field = f"image{idx}"
        for node in workflow.values():
            if not isinstance(node, dict) or str(node.get("class_type") or "") != "TextEncodeQwenImageEditPlus":
                continue
            inputs = node.setdefault("inputs", {})
            if "image1" not in inputs:
                continue
            inputs[image_field] = [scale_id, 0]


def _apply_qwen_rapid_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    mode: str,
) -> None:
    for node in (workflow or {}).values():
        if not isinstance(node, dict) or str(node.get("class_type") or "") != "TextEncodeQwenImageEditPlus":
            continue
        inputs = node.setdefault("inputs", {})
        for field in ("image2", "image3"):
            inputs.pop(field, None)

    active_count = len(refs) if mode == "multi" else 1
    _remove_qwen_extra_reference_nodes(workflow, field_values, active_count + 1)

    if mode != "multi":
        return
    if len(refs) < 2:
        raise ValueError("多图模式至少需要 2 张参考图")

    for idx, image_name in enumerate(refs[1:], start=2):
        load_id = str(920 + idx)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"Rapid Multi Reference Image {idx}",
        )
        field_values[f"{load_id}::image"] = image_name

        image_field = f"image{idx}"
        for node in workflow.values():
            if not isinstance(node, dict) or str(node.get("class_type") or "") != "TextEncodeQwenImageEditPlus":
                continue
            inputs = node.setdefault("inputs", {})
            if "image1" not in inputs:
                continue
            inputs[image_field] = [load_id, 0]


def _apply_qwen_image_21_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    mode: str,
) -> None:
    encoders = [
        node
        for node in (workflow or {}).values()
        if isinstance(node, dict) and str(node.get("class_type") or "") == "TextEncodeQwenImage21"
    ]
    for node in encoders:
        node.setdefault("inputs", {}).pop("images.image_2", None)
    workflow.pop("922", None)
    field_values.pop("922::image", None)

    if mode != "multi":
        return
    if len(refs) < 2:
        raise ValueError("多图模式至少需要 2 张参考图")

    _ensure_node(
        workflow,
        "922",
        "LoadImage",
        {"image": refs[1]},
        "Qwen-Image 2.1 参考图 2",
    )
    field_values["922::image"] = refs[1]
    for node in encoders:
        node.setdefault("inputs", {})["images.image_2"] = ["922", 0]


def _apply_firered_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    mode: str,
) -> None:
    """Wire FireRed refs exactly like the official 1.1 ComfyUI graph.

    FireRed's ``TextEncodeQwenImageEditPlus`` consumes the first image through
    the existing FluxKontext scale node, while image2/image3 are raw images.
    Both positive and negative conditioning nodes receive all active images.
    """
    encoder_nodes = [
        node
        for node in (workflow or {}).values()
        if isinstance(node, dict)
        and str(node.get("class_type") or "") == "TextEncodeQwenImageEditPlus"
    ]
    for node in encoder_nodes:
        inputs = node.setdefault("inputs", {})
        inputs.pop("image2", None)
        inputs.pop("image3", None)

    active_count = len(refs) if mode == "multi" else 1
    # Remove dynamic refs that are no longer active and any legacy scale nodes.
    # The official FireRed graph does not scale image2/image3.
    for idx in range(2, MAX_MULTI_REFERENCE_IMAGES + 1):
        load_id = str(920 + idx)
        scale_id = str(930 + idx)
        if idx > active_count:
            workflow.pop(load_id, None)
            field_values.pop(f"{load_id}::image", None)
        workflow.pop(scale_id, None)

    if mode != "multi":
        return
    if len(refs) < 2:
        raise ValueError("多图模式至少需要 2 张参考图")

    for idx, image_name in enumerate(refs[1:], start=2):
        load_id = str(920 + idx)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"FireRed Multi Reference Image {idx}",
        )
        field_values[f"{load_id}::image"] = image_name
        for node in encoder_nodes:
            node.setdefault("inputs", {})[f"image{idx}"] = [load_id, 0]


def _find_first_node_by_class(workflow: dict[str, Any], class_type: str) -> str:
    for node_id, node in (workflow or {}).items():
        if isinstance(node, dict) and str(node.get("class_type") or "") == class_type:
            return str(node_id)
    return ""


def _apply_minimax_h3_video_editor_reference(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    """Wire the uploaded source video into the native H3 video-editor graph.

    This attachment uses VHS_LoadVideo rather than the generic LoadVideo /
    GetVideoComponents pair.  Keeping the VHS node is intentional: its audio
    output is also the source audio track muxed into the edited result.
    """
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not h3_id:
        raise ValueError("MiniMax-H3 视频换背景 workflow 缺少 Ref2VA 条件节点")

    video_id = _find_first_node_by_class(workflow, "VHS_LoadVideo")
    if not video_id:
        raise ValueError("MiniMax-H3 视频换背景 workflow 缺少 VHS 源视频节点")

    video_name = ""
    for key, value in field_values.items():
        if str(key).endswith(f"::{MINIMAX_H3_REFERENCE_VIDEO_FIELD}"):
            video_name = str(value or "").strip()
            if video_name:
                break
    if not video_name:
        video_name = str(
            _field_value(
                field_values,
                MINIMAX_H3_REFERENCE_VIDEO_FIELD,
                (workflow.get(video_id, {}).get("inputs", {}) or {}).get("video", ""),
            )
            or ""
        ).strip()
    if not video_name:
        raise ValueError("MiniMax-H3 视频换背景需要上传源视频")

    video_inputs = workflow[video_id].setdefault("inputs", {})
    video_inputs["video"] = video_name
    field_values[f"{video_id}::video"] = video_name
    field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = video_name

    h3_inputs = workflow[h3_id].setdefault("inputs", {})
    for key in list(h3_inputs):
        if str(key).startswith(("ref_images.", "ref_videos.")):
            h3_inputs.pop(key, None)
    h3_inputs["ref_videos.ref_video_0"] = [video_id, 0]


def _minimax_h3_target_dimensions(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    h3_node_id: str,
) -> tuple[int, int]:
    """Read the final H3 canvas size for the Turbo first-frame adapter."""
    inputs = workflow.get(h3_node_id, {}).get("inputs", {})

    def positive_int(value: Any, fallback: int) -> int:
        try:
            parsed = int(float(value))
        except (TypeError, ValueError):
            parsed = 0
        return parsed if parsed > 0 else fallback

    width = positive_int(_field_value(field_values, "width", inputs.get("width")), 864)
    height = positive_int(_field_value(field_values, "height", inputs.get("height")), 480)
    return width, height


def _minimax_h3_triple_mode(
    field_values: dict[str, Any],
    refs: list[str],
    reference_video: str,
    reference_audio: str,
) -> str:
    raw = str(_field_value(field_values, "__h3_mode", "auto") or "auto").strip().lower()
    aliases = {
        "text": "t2v",
        "text_to_video": "t2v",
        "文生视频": "t2v",
        "image": "i2v",
        "image_to_video": "i2v",
        "图生视频": "i2v",
        "reference": "r2v",
        "reference_to_video": "r2v",
        "参考生视频": "r2v",
    }
    raw = aliases.get(raw, raw)
    if raw not in {"auto", "t2v", "i2v", "r2v"}:
        raw = "auto"
    has_video = bool(str(reference_video or "").strip())
    has_audio = bool(str(reference_audio or "").strip())
    if raw == "auto":
        if has_video or has_audio or len(refs) >= 2:
            raw = "r2v"
        elif len(refs) == 1:
            prompt = " ".join(str(_field_value(field_values, "prompt", "") or "").lower().split())
            if any(cue in prompt for cue in _H3_I2V_PROMPT_CUES):
                raw = "i2v"
            elif any(cue in prompt for cue in _H3_R2V_PROMPT_CUES):
                raw = "r2v"
            else:
                # A single image most commonly means "animate this image";
                # require explicit reference language before using Ref2VA.
                raw = "i2v"
        else:
            raw = "t2v"
    if raw == "t2v" and (refs or has_video or has_audio):
        raise ValueError("MMX-H3 T2V 模式不能同时上传参考图、参考视频或参考音频")
    if raw == "i2v":
        if len(refs) != 1:
            raise ValueError("MMX-H3 I2V 模式需要且只能使用 1 张首帧图片")
        if has_video or has_audio:
            raise ValueError("MMX-H3 I2V 模式不能同时使用参考视频或参考音频")
    if raw == "r2v":
        if not refs and not has_video:
            if has_audio:
                raise ValueError("MMX-H3 R2V 不能只上传参考音频，请同时提供参考图或参考视频")
            raise ValueError("MMX-H3 R2V 模式需要至少 1 张参考图或 1 个参考视频")
    return raw


def _minimax_h3_triple_model_and_clip(
    workflow: dict[str, Any],
    mode: str,
) -> None:
    model_names = {
        "t2v": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "i2v": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "r2v": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
    }
    clip_names = {
        "t2v": "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
        "i2v": "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
        "r2v": "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
    }
    unet_id = _find_first_node_by_class(workflow, "UNETLoader")
    clip_id = _find_first_node_by_class(workflow, "CLIPLoader")
    sage_id = _find_first_node_by_class(workflow, "PathchSageAttentionKJ")
    if not unet_id or not clip_id or not sage_id:
        raise ValueError("MMX-H3 三重加速版缺少 UNETLoader、CLIPLoader 或 SageAttention 节点")
    workflow[unet_id].setdefault("inputs", {})["unet_name"] = model_names[mode]
    workflow[clip_id].setdefault("inputs", {})["clip_name"] = clip_names[mode]
    workflow[sage_id].setdefault("inputs", {})["sage_attention"] = MINIMAX_H3_TRIPLE_SAGE_ATTENTION


def _clear_minimax_h3_triple_reference_inputs(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    h3_node_id: str,
) -> None:
    inputs = workflow[h3_node_id].setdefault("inputs", {})
    for key in list(inputs):
        if key.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
            inputs.pop(key, None)
    inputs.pop("audio_vae", None)
    inputs.pop("ref_image_size", None)
    inputs.pop("first_frame", None)
    inputs.pop("last_frame", None)
    _remove_minimax_h3_extra_reference_nodes(workflow, field_values, h3_node_id, 1)
    _remove_minimax_h3_optional_media_nodes(workflow, field_values, h3_node_id)


def _apply_minimax_h3_triple_mode(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    reference_video: str,
    reference_audio: str,
) -> None:
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not h3_id:
        h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ImageToVideo")
    if not h3_id:
        raise ValueError("MMX-H3 三重加速版缺少 MiniMaxH3 条件节点")

    mode = _minimax_h3_triple_mode(field_values, refs, reference_video, reference_audio)
    field_values["__h3_mode"] = mode
    for key in list(field_values):
        if str(key).endswith("::__h3_mode"):
            field_values[key] = mode

    _minimax_h3_triple_model_and_clip(workflow, mode)
    h3 = workflow[h3_id]
    inputs = h3.setdefault("inputs", {})
    workflow.pop("150", None)

    if mode == "r2v":
        h3["class_type"] = "MiniMaxH3ReferenceToVideo"
        h3.setdefault("_meta", {})["title"] = "MMX-H3 R2V（三重加速）"
        inputs.pop("first_frame", None)
        inputs.pop("last_frame", None)
        _apply_minimax_h3_references(
            workflow,
            field_values,
            refs,
            reference_video=reference_video,
            reference_audio=reference_audio,
        )
        return

    h3["class_type"] = "MiniMaxH3ImageToVideo"
    h3.setdefault("_meta", {})["title"] = (
        "MMX-H3 文生视频（三重加速）" if mode == "t2v" else "MMX-H3 图生视频（三重加速）"
    )
    _clear_minimax_h3_triple_reference_inputs(workflow, field_values, h3_id)

    if mode == "t2v":
        _remove_unreferenced_minimax_h3_images(workflow, field_values)
        return

    primary_image_ids = _load_image_node_ids(workflow)
    primary_image_id = primary_image_ids[0] if primary_image_ids else "137"
    _ensure_node(
        workflow,
        primary_image_id,
        "LoadImage",
        {"image": refs[0]},
        "MMX-H3 I2V 首帧图片",
    )
    field_values[f"{primary_image_id}::image"] = refs[0]
    target_width, target_height = _minimax_h3_target_dimensions(
        workflow, field_values, h3_id
    )
    _ensure_node(
        workflow,
        "150",
        "ImageScale",
        {
            "image": [primary_image_id, 0],
            "upscale_method": "lanczos",
            "width": target_width,
            "height": target_height,
            "crop": "center",
        },
        "MMX-H3 I2V 首帧比例适配（中心裁切）",
    )
    inputs["first_frame"] = ["150", 0]


def _apply_flux2_multi_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    mode: str,
) -> None:
    guider_id = _find_first_node_by_class(workflow, "BasicGuider")
    vae_id = _find_first_node_by_class(workflow, "VAELoader")
    base_ref_id = _find_first_node_by_class(workflow, "ReferenceLatent")
    if not guider_id or not base_ref_id:
        return

    workflow[guider_id].setdefault("inputs", {})["conditioning"] = [base_ref_id, 0]
    active_count = len(refs) if mode == "multi" else 1
    _remove_flux2_extra_reference_nodes(workflow, field_values, active_count + 1)

    if mode != "multi":
        return
    if len(refs) < 2:
        raise ValueError("多图模式至少需要 2 张参考图")

    tail_id = base_ref_id
    for idx, image_name in enumerate(refs[1:], start=2):
        base = 140 + (idx - 2) * 5
        load_id = str(base)
        scale_id = str(base + 1)
        vae_encode_id = str(base + 2)
        reference_id = str(base + 3)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"Multi Reference Image {idx}",
        )
        _ensure_node(
            workflow,
            scale_id,
            "ImageScaleToTotalPixels",
            {
                "image": [load_id, 0],
                "upscale_method": "lanczos",
                "megapixels": 1.0,
                "resolution_steps": 1,
            },
            f"Scale Multi Reference {idx}",
        )
        _ensure_node(
            workflow,
            vae_encode_id,
            "VAEEncode",
            {"pixels": [scale_id, 0], "vae": [vae_id, 0] if vae_id else None},
            f"Encode Multi Reference {idx}",
        )
        if not vae_id:
            workflow[vae_encode_id].setdefault("inputs", {}).pop("vae", None)
        _ensure_node(
            workflow,
            reference_id,
            "ReferenceLatent",
            {"conditioning": [tail_id, 0], "latent": [vae_encode_id, 0]},
            f"Apply Multi Reference {idx}",
        )
        field_values[f"{load_id}::image"] = image_name
        tail_id = reference_id

    workflow[guider_id].setdefault("inputs", {})["conditioning"] = [tail_id, 0]


def _apply_krea2_ostris_edit_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    mode: str,
) -> None:
    for node in (workflow or {}).values():
        if not isinstance(node, dict) or str(node.get("class_type") or "") != "TextEncodeKrea2OstrisEdit":
            continue
        inputs = node.setdefault("inputs", {})
        for field in ("image2", "image3"):
            inputs.pop(field, None)

    active_count = len(refs) if mode == "multi" else 1
    _remove_qwen_extra_reference_nodes(workflow, field_values, active_count + 1)

    if mode != "multi":
        return
    if len(refs) < 2:
        raise ValueError("多图模式至少需要 2 张参考图")

    for idx, image_name in enumerate(refs[1:], start=2):
        load_id = str(920 + idx)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"Krea2 Ostris Multi Reference Image {idx}",
        )
        field_values[f"{load_id}::image"] = image_name

        image_field = f"image{idx}"
        for node in workflow.values():
            if not isinstance(node, dict) or str(node.get("class_type") or "") != "TextEncodeKrea2OstrisEdit":
                continue
            inputs = node.setdefault("inputs", {})
            if "image1" not in inputs:
                continue
            inputs[image_field] = [load_id, 0]


def _apply_ltx_msr_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
) -> None:
    if len(refs) < 2:
        raise ValueError("LTX MSR 至少需要 2 张参考图，最后一张必须是背景图")

    msr_id = _find_first_node_by_class(workflow, "LiconMSR")
    if not msr_id:
        return

    subject_node_ids = ("269", "270", "271", "273")
    background_node_id = "272"
    inputs = workflow[msr_id].setdefault("inputs", {})
    for slot in ("1", "2", "3", "4", "background"):
        inputs.pop(slot, None)

    for index, image_name in enumerate(refs[:-1], start=1):
        load_id = subject_node_ids[index - 1]
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"MSR Subject Reference {index}",
        )
        field_values[f"{load_id}::image"] = image_name
        inputs[str(index)] = [load_id, 0]

    for load_id in subject_node_ids[len(refs) - 1 :]:
        workflow.pop(load_id, None)
        field_values.pop(f"{load_id}::image", None)

    background_name = refs[-1]
    _ensure_node(
        workflow,
        background_node_id,
        "LoadImage",
        {"image": background_name},
        "MSR Background Reference",
    )
    field_values[f"{background_node_id}::image"] = background_name
    inputs["background"] = [background_node_id, 0]

    try:
        duration = float(workflow["320:301"]["inputs"]["value"])
        frame_rate = float(workflow["320:300"]["inputs"]["value"])
    except (KeyError, TypeError, ValueError):
        return
    target_frames = int(round(duration * frame_rate)) + 1
    compatible_counts = [count for count in (17, 25, 33, 41, 49, 57, 65) if count <= target_frames]
    if not compatible_counts:
        raise ValueError("LTX MSR 目标视频至少需要 17 帧")
    inputs["frame_count"] = str(compatible_counts[-1])


def _apply_minimax_h3_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
    reference_video: str = "",
    reference_audio: str = "",
) -> None:
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ReferenceToVideo")
    if not h3_id:
        h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ImageToVideo")
    if not h3_id:
        return
    reference_video = str(reference_video or "").strip()
    reference_audio = str(reference_audio or "").strip()
    if not refs and not reference_video:
        if reference_audio:
            raise ValueError("MiniMax-H3 参考音频不能单独使用，请至少上传 1 张参考图或 1 个参考视频")
        _switch_minimax_h3_to_text_to_video(workflow, field_values, h3_id)
        return

    inputs = workflow[h3_id].setdefault("inputs", {})
    primary_image_ids = _load_image_node_ids(workflow)
    primary_image_id = primary_image_ids[0] if primary_image_ids else "10"
    if refs:
        _ensure_node(
            workflow,
            primary_image_id,
            "LoadImage",
            {"image": refs[0]},
            "MiniMax-H3 Reference Image 1",
        )
        field_values[f"{primary_image_id}::image"] = refs[0]
        inputs["ref_images.ref_image_0"] = [primary_image_id, 0]
    else:
        workflow.pop(primary_image_id, None)
        field_values.pop(f"{primary_image_id}::image", None)
        inputs.pop("ref_images.ref_image_0", None)
    _remove_minimax_h3_extra_reference_nodes(workflow, field_values, h3_id, len(refs) + 1)
    _remove_minimax_h3_optional_media_nodes(workflow, field_values, h3_id)

    for idx, image_name in enumerate(refs[1:], start=2):
        load_id = str(100 + idx)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"MiniMax-H3 Reference Image {idx}",
        )
        field_values[f"{load_id}::image"] = image_name
        inputs[f"ref_images.ref_image_{idx - 1}"] = [load_id, 0]

    if reference_video:
        _ensure_node(
            workflow,
            "210",
            "LoadVideo",
            {"file": reference_video},
            "MiniMax-H3 Reference Video 1",
        )
        _ensure_node(
            workflow,
            "211",
            "GetVideoComponents",
            {"video": ["210", 0]},
            "MiniMax-H3 Reference Video Components 1",
        )
        field_values["210::file"] = reference_video
        inputs["ref_videos.ref_video_0"] = ["211", 0]
        inputs["ref_video_audios.ref_video_audio_0"] = ["211", 1]

    if reference_audio:
        _ensure_node(
            workflow,
            "310",
            "LoadAudio",
            {"audio": reference_audio},
            "MiniMax-H3 Reference Audio 1",
        )
        field_values["310::audio"] = reference_audio
        inputs["ref_audios.ref_audio_0"] = ["310", 0]

    # Workflows with the EZ H3 Director must inspect the same live references
    # that are wired into H3 conditioning. Otherwise the UI upload can update
    # H3 while the director silently keeps analysing a bundled sample asset.
    director_id = _find_first_node_by_class(workflow, "EZ_H3_MultimodalPromptDirector")
    if director_id:
        director_inputs = workflow[director_id].setdefault("inputs", {})
        for key in list(director_inputs):
            key_text = str(key)
            if key_text.startswith(("image_", "video_", "audio_")) and key_text.rsplit("_", 1)[-1].isdigit():
                director_inputs.pop(key, None)
        for index, _image_name in enumerate(refs):
            load_id = primary_image_id if index == 0 else str(101 + index)
            director_inputs[f"image_{index + 1}"] = [load_id, 0]
        if reference_audio:
            director_inputs["audio_1"] = ["310", 0]

        # This branch predates the full EZ Director rebuild and therefore does
        # not pass through finalize_minimax_h3_ez_director. Resolve both the
        # current field and the legacy Chinese field here so an already-open
        # browser cannot silently leave the Director on its bundled default.
        prompt_value = str(
            _field_value(field_values, "creative_brief", "")
            or _field_value(field_values, "提示词", "")
            or field_values.get("__user_prompt", "")
            or director_inputs.get("creative_brief", "")
        ).strip()
        if prompt_value:
            director_inputs["creative_brief"] = prompt_value
            field_values[f"{director_id}::creative_brief"] = prompt_value
        legacy_prompt_key = next(
            (str(key) for key in list(field_values) if str(key).endswith("::提示词")),
            "",
        )
        if legacy_prompt_key:
            field_values.pop(legacy_prompt_key, None)
        director_inputs.pop("提示词", None)

        try:
            duration = float(_field_value(field_values, "__duration_seconds", director_inputs.get("duration", 5.0)) or 5.0)
        except (TypeError, ValueError):
            duration = 5.0
        director_inputs["duration"] = max(1.0, min(15.0, duration))
        audio_mode = str(_field_value(field_values, "__audio_mode", director_inputs.get("audio_mode", "native")) or "native").strip()
        if audio_mode not in {"native", "ambient_only", "silent"}:
            audio_mode = "native"
        director_inputs["audio_mode"] = audio_mode
        field_values[f"{director_id}::duration"] = director_inputs["duration"]
        field_values[f"{director_id}::audio_mode"] = audio_mode


def _apply_minimax_h3_turbo_fl2va_reference(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
) -> None:
    """Wire the Turbo FL2VA lane's single optional image as first_frame."""
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3ImageToVideo")
    if not h3_id:
        return

    inputs = workflow[h3_id].setdefault("inputs", {})
    for key in list(inputs):
        if key.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
            inputs.pop(key, None)
    inputs.pop("first_frame", None)
    inputs.pop("last_frame", None)
    _remove_minimax_h3_extra_reference_nodes(workflow, field_values, h3_id, 1)
    _remove_minimax_h3_optional_media_nodes(workflow, field_values, h3_id)
    # The upstream MiniMaxH3ImageToVideo node stretches first_frame to the
    # target canvas. Keep this adapter in the workflow so the source geometry
    # is preserved before H3 sees it; only the unavoidable aspect mismatch is
    # handled by a center crop.
    workflow.pop("11", None)

    primary_image_ids = _load_image_node_ids(workflow)
    primary_image_id = primary_image_ids[0] if primary_image_ids else "10"
    if not refs:
        _remove_unreferenced_minimax_h3_images(workflow, field_values)
        return

    _ensure_node(
        workflow,
        primary_image_id,
        "LoadImage",
        {"image": refs[0]},
        "MiniMax-H3 Turbo 首帧参考图",
    )
    field_values[f"{primary_image_id}::image"] = refs[0]
    target_width, target_height = _minimax_h3_target_dimensions(workflow, field_values, h3_id)
    _ensure_node(
        workflow,
        "11",
        "ImageScale",
        {
            "image": [primary_image_id, 0],
            "upscale_method": "lanczos",
            "width": target_width,
            "height": target_height,
            "crop": "center",
        },
        "Turbo 首帧比例适配（中心裁切）",
    )
    inputs["first_frame"] = ["11", 0]


def _apply_minimax_h3_t8_reference(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
) -> None:
    """Resolve the T8 task type and wire its dynamic H3 media inputs.

    The attached graph is an I2VA example, while the installed T8 node also
    supports T2VA, FL2VA, L2VA, Ref2VA, and Hybrid.  Keep the graph's original
    node IDs where possible, then create API-format LoadImage/LoadVideo/
    LoadAudio fan-out nodes for the selected autogrow slots.
    """
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3AudioConditioningT8")
    if not h3_id:
        return

    raw_mode = str(_field_value(field_values, "__h3_mode", "i2v") or "i2v").strip().lower()
    mode_aliases = {
        "auto": "auto",
        "t2v": "t2v",
        "t2va": "t2v",
        "text": "t2v",
        "i2v": "i2v",
        "i2va": "i2v",
        "image": "i2v",
        "fl2v": "first_last",
        "fl2va": "first_last",
        "first_last": "first_last",
        "first-last": "first_last",
        "l2v": "last_frame",
        "l2va": "last_frame",
        "last_frame": "last_frame",
        "ref2v": "reference",
        "ref2va": "reference",
        "reference": "reference",
        "r2v": "reference",
        "hybrid": "hybrid",
    }
    mode = mode_aliases.get(raw_mode, raw_mode)
    if mode not in {"auto", "t2v", "i2v", "first_last", "last_frame", "reference", "hybrid"}:
        raise ValueError("不支持的 MiniMax-H3 T8 视频模式")

    videos = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_VIDEOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_VIDEOS,
    )
    audios = _parse_reference_media(
        _field_value(
            field_values,
            MINIMAX_H3_REFERENCE_AUDIOS_FIELD,
            _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, ""),
        ),
        MAX_MINIMAX_H3_REFERENCE_AUDIOS,
    )
    field_values[MULTI_REFERENCE_IMAGES_FIELD] = json.dumps(refs, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_VIDEOS_FIELD] = json.dumps(videos, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_AUDIOS_FIELD] = json.dumps(audios, ensure_ascii=False)
    field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = videos[0] if videos else ""
    field_values[MINIMAX_H3_REFERENCE_AUDIO_FIELD] = audios[0] if audios else ""

    if mode == "auto":
        mode = "reference" if (refs or videos or audios) else "t2v"
    if mode == "t2v" and (refs or videos or audios):
        raise ValueError("MMX-H3 T8 文生视频模式不能同时上传参考素材")
    if mode == "i2v":
        if len(refs) != 1 or videos or audios:
            raise ValueError("MMX-H3 T8 单图首帧模式需要且只能使用 1 张参考图")
    elif mode == "first_last":
        if len(refs) != 2 or videos or audios:
            raise ValueError("MMX-H3 T8 首尾帧模式需要且只能使用 2 张参考图")
    elif mode == "last_frame":
        if len(refs) != 1 or videos or audios:
            raise ValueError("MMX-H3 T8 末帧模式需要且只能使用 1 张参考图")
    elif mode == "reference" and not (refs or videos or audios):
        raise ValueError("MMX-H3 T8 多参考模式至少需要 1 个参考素材")
    elif mode == "hybrid" and (not refs or not (len(refs) > 1 or videos or audios)):
        raise ValueError("MMX-H3 T8 混合模式需要首帧图片，以及至少 1 个额外参考素材")

    inputs = workflow[h3_id].setdefault("inputs", {})
    for key in list(inputs):
        if str(key).startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
            inputs.pop(key, None)
    inputs.pop("first_frame", None)
    inputs.pop("last_frame", None)
    inputs["task_type"] = {
        "t2v": "T2VA",
        "i2v": "I2VA",
        "first_last": "FL2VA",
        "last_frame": "L2VA",
        "reference": "Ref2VA",
        "hybrid": "Hybrid",
    }[mode]
    field_values["__h3_mode"] = mode
    for key in list(field_values):
        if str(key).endswith("::__h3_mode"):
            field_values[key] = mode

    # Remove dynamic slots from a prior submit.  Node 37 is the attachment's
    # original LoadImage and is reused as the first active slot.  Nodes 39/40
    # are rebuilt below as aspect-preserving first/last-frame adapters; the T8
    # node otherwise plain-stretches first_frame to the generation canvas.
    for scale_id in ("39", "40"):
        workflow.pop(scale_id, None)
    for index in range(1, 9):
        load_id = str(101 + index)
        workflow.pop(load_id, None)
        field_values.pop(f"{load_id}::image", None)
        inputs.pop(f"ref_images.ref_image_{index}", None)
    for index in range(MAX_MINIMAX_H3_REFERENCE_VIDEOS):
        load_id = str(210 + index * 2)
        component_id = str(211 + index * 2)
        workflow.pop(load_id, None)
        workflow.pop(component_id, None)
        field_values.pop(f"{load_id}::file", None)
        inputs.pop(f"ref_videos.ref_video_{index}", None)
        inputs.pop(f"ref_video_audios.ref_video_audio_{index}", None)
    for index in range(MAX_MINIMAX_H3_REFERENCE_AUDIOS):
        load_id = str(310 + index)
        workflow.pop(load_id, None)
        field_values.pop(f"{load_id}::audio", None)
        inputs.pop(f"ref_audios.ref_audio_{index}", None)
    workflow.pop("38", None)
    field_values.pop("38::image", None)

    def ensure_image(node_id: str, image_name: str, title: str) -> list[str]:
        _ensure_node(workflow, node_id, "LoadImage", {"image": image_name}, title)
        field_values[f"{node_id}::image"] = image_name
        return [node_id, 0]

    def ensure_keyframe(
        load_id: str,
        scale_id: str,
        image_name: str,
        title: str,
    ) -> list[str]:
        image_link = ensure_image(load_id, image_name, title)
        _ensure_node(
            workflow,
            scale_id,
            "ImageScale",
            {
                "image": image_link,
                "upscale_method": "lanczos",
                "width": inputs.get("width", 864),
                "height": inputs.get("height", 480),
                "crop": "center",
            },
            f"{title}比例适配（中心裁切）",
        )
        return [scale_id, 0]

    if mode == "i2v":
        inputs["first_frame"] = ensure_keyframe(
            "37", "39", refs[0], "MMX-H3 T8 首帧参考图"
        )
    elif mode == "first_last":
        inputs["first_frame"] = ensure_keyframe(
            "37", "39", refs[0], "MMX-H3 T8 首帧参考图"
        )
        inputs["last_frame"] = ensure_keyframe(
            "38", "40", refs[1], "MMX-H3 T8 尾帧参考图"
        )
    elif mode == "last_frame":
        inputs["last_frame"] = ensure_keyframe(
            "37", "40", refs[0], "MMX-H3 T8 尾帧参考图"
        )
    elif mode == "reference":
        inputs["ref_images.ref_image_0"] = ensure_image("37", refs[0], "MMX-H3 T8 参考图 1")
        for index, image_name in enumerate(refs[1:], start=1):
            inputs[f"ref_images.ref_image_{index}"] = ensure_image(
                str(101 + index), image_name, f"MMX-H3 T8 参考图 {index + 1}"
            )
    elif mode == "hybrid":
        inputs["first_frame"] = ensure_keyframe(
            "37", "39", refs[0], "MMX-H3 T8 混合模式首帧"
        )
        for index, image_name in enumerate(refs[1:], start=0):
            inputs[f"ref_images.ref_image_{index}"] = ensure_image(
                str(101 + index), image_name, f"MMX-H3 T8 混合参考图 {index + 1}"
            )

    if mode in {"reference", "hybrid"}:
        for index, video_name in enumerate(videos):
            load_id = str(210 + index * 2)
            component_id = str(211 + index * 2)
            _ensure_node(workflow, load_id, "LoadVideo", {"file": video_name}, f"MMX-H3 T8 参考视频 {index + 1}")
            _ensure_node(workflow, component_id, "GetVideoComponents", {"video": [load_id, 0]}, f"MMX-H3 T8 参考视频组件 {index + 1}")
            field_values[f"{load_id}::file"] = video_name
            inputs[f"ref_videos.ref_video_{index}"] = [component_id, 0]
            inputs[f"ref_video_audios.ref_video_audio_{index}"] = [component_id, 1]
        for index, audio_name in enumerate(audios):
            load_id = str(310 + index)
            _ensure_node(workflow, load_id, "LoadAudio", {"audio": audio_name}, f"MMX-H3 T8 参考音频 {index + 1}")
            field_values[f"{load_id}::audio"] = audio_name
            inputs[f"ref_audios.ref_audio_{index}"] = [load_id, 0]

    if mode == "t2v":
        _remove_unreferenced_minimax_h3_images(workflow, field_values)


def _apply_minimax_h3_t8_two_pass_ez_reference(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
) -> None:
    """Wire one Ref2VA media set into both learned two-pass conditions.

    The low- and high-resolution passes must see the same prompt and reference
    ordering. The EZ Director receives those exact decoded media nodes, while
    the two H3 conditioning nodes consume the Director's final H3 prompt.
    """
    _apply_minimax_h3_t8_reference(workflow, field_values, refs)

    h3_ids = [
        str(node_id)
        for node_id, node in workflow.items()
        if isinstance(node, dict)
        and node.get("class_type") == "MiniMaxH3AudioConditioningT8"
    ]
    if len(h3_ids) != 2:
        raise ValueError("EZ H3 learned two-pass workflow 必须包含两个 T8 conditioning 节点")

    low_id = next(
        (
            node_id
            for node_id in h3_ids
            if not isinstance(workflow[node_id].get("inputs", {}).get("width"), (list, tuple))
            or str(workflow[node_id]["inputs"]["width"][0]) != "13"
        ),
        h3_ids[0],
    )
    high_id = next((node_id for node_id in h3_ids if node_id != low_id), "")
    low_inputs = workflow[low_id].setdefault("inputs", {})
    high_inputs = workflow[high_id].setdefault("inputs", {})
    if low_inputs.get("task_type") != "Ref2VA":
        raise ValueError("EZ H3 learned two-pass workflow 当前仅支持 Ref2VA 多参考模式")

    media_prefixes = (
        "ref_images.",
        "ref_videos.",
        "ref_video_audios.",
        "ref_audios.",
    )
    for key in list(high_inputs):
        if str(key).startswith(media_prefixes) or key in {"first_frame", "last_frame"}:
            high_inputs.pop(key, None)
    for key, value in low_inputs.items():
        if str(key).startswith(media_prefixes):
            high_inputs[key] = value
    high_inputs["task_type"] = "Ref2VA"

    director = workflow.get("600")
    if not isinstance(director, dict) or director.get("class_type") != "EZ_H3_MultimodalPromptDirector":
        raise ValueError("EZ H3 learned two-pass workflow 缺少 EZ Director 节点")
    director_inputs = director.setdefault("inputs", {})
    prompt_value = str(
        _field_value(
            field_values,
            "creative_brief",
            _field_value(
                field_values,
                "prompt",
                field_values.get("__user_prompt", director_inputs.get("creative_brief", "")),
            ),
        )
        or director_inputs.get("creative_brief", "")
    ).strip()
    if not prompt_value:
        raise ValueError("EZ H3 learned two-pass workflow 需要创作要求")
    try:
        duration = float(_field_value(field_values, "__duration_seconds", 15) or 15)
    except (TypeError, ValueError):
        duration = 15.0
    duration = max(1.0, min(15.0, duration))
    audio_mode = str(_field_value(field_values, "__audio_mode", "native") or "native").strip()
    if audio_mode not in {"native", "ambient_only", "silent"}:
        audio_mode = "native"
    creative_profile = str(
        _field_value(field_values, "__h3_creative_profile", "")
        or _field_value(field_values, "creative_profile", "")
        or "h3_prompt_writing"
    ).strip() or "h3_prompt_writing"

    for key in list(director_inputs):
        key_text = str(key)
        if key_text.startswith(("image_", "video_", "audio_")) and key_text.rsplit("_", 1)[-1].isdigit():
            director_inputs.pop(key, None)
    director_inputs.update(
        {
            "creative_brief": prompt_value,
            "task_mode": "Ref2VA",
            "duration": duration,
            "audio_mode": audio_mode,
            "creative_profile": creative_profile,
            "temperature": 0.0,
            "max_tokens": 4096,
        }
    )
    for index in range(MAX_MINIMAX_H3_DIRECTOR_IMAGES):
        link = low_inputs.get(f"ref_images.ref_image_{index}")
        if link:
            director_inputs[f"image_{index + 1}"] = link
    for index in range(MAX_MINIMAX_H3_REFERENCE_VIDEOS):
        link = low_inputs.get(f"ref_videos.ref_video_{index}")
        if link:
            director_inputs[f"video_{index + 1}"] = link
    for index in range(MAX_MINIMAX_H3_REFERENCE_AUDIOS):
        link = low_inputs.get(f"ref_audios.ref_audio_{index}")
        if link:
            director_inputs[f"audio_{index + 1}"] = link

    for node_id in h3_ids:
        workflow[node_id].setdefault("inputs", {})["prompt"] = ["600", 0]
    for capture_id, source_id in (("601", low_id), ("602", high_id)):
        capture = workflow.get(capture_id)
        if isinstance(capture, dict) and capture.get("class_type") == "EZ_H3_FinalPromptCapture":
            capture["inputs"] = {"prompt": ["600", 0]}
            meta = capture.setdefault("_meta", {})
            meta["h3_prompt_capture"] = True
            meta["h3_prompt_source_node"] = source_id

    field_values["600::creative_brief"] = prompt_value
    field_values["600::task_mode"] = "Ref2VA"
    field_values["600::duration"] = duration
    field_values["600::audio_mode"] = audio_mode
    field_values["600::creative_profile"] = creative_profile


def _append_minimax_h3_t8_cadence_repair(
    workflow: dict[str, Any],
    source_images: list[Any],
    frame_count: int,
    interpolation_model: list[Any],
) -> list[Any]:
    """Replace T8's once-per-second bad frame from its stable neighbours.

    T8's decoded 24fps stream has a repeatable content discontinuity at frame
    ``4 mod 24`` after the first second.  Upsampling the untouched stream only
    preserves that bad frame.  Rebuild exactly that one frame between its two
    stable neighbours first, while retaining the original frame count.
    """
    bad_frames = list(range(
        MINIMAX_H3_T8_CADENCE_PERIOD_FRAMES + MINIMAX_H3_T8_CADENCE_PHASE_FRAME,
        max(0, int(frame_count) - 1),
        MINIMAX_H3_T8_CADENCE_PERIOD_FRAMES,
    ))
    if not bad_frames:
        return source_images

    pieces: list[list[Any]] = []
    cursor = 0
    node_id = 6100
    for bad_frame in bad_frames:
        prefix_length = bad_frame - 1 - cursor
        if prefix_length > 0:
            prefix_id = str(node_id)
            node_id += 1
            workflow[prefix_id] = {
                "class_type": "ImageFromBatch",
                "inputs": {
                    "image": source_images,
                    "batch_index": cursor,
                    "length": prefix_length,
                },
                "_meta": {"title": f"T8 原始稳定帧 · {cursor}-{bad_frame - 2}"},
            }
            pieces.append([prefix_id, 0])

        left_id = str(node_id)
        right_id = str(node_id + 1)
        anchors_id = str(node_id + 2)
        repair_id = str(node_id + 3)
        node_id += 4
        workflow[left_id] = {
            "class_type": "ImageFromBatch",
            "inputs": {
                "image": source_images,
                "batch_index": bad_frame - 1,
                "length": 1,
            },
            "_meta": {"title": f"T8 稳定左锚帧 · {bad_frame - 1}"},
        }
        workflow[right_id] = {
            "class_type": "ImageFromBatch",
            "inputs": {
                "image": source_images,
                "batch_index": bad_frame + 1,
                "length": 1,
            },
            "_meta": {"title": f"T8 稳定右锚帧 · {bad_frame + 1}"},
        }
        workflow[anchors_id] = {
            "class_type": "ImageBatch",
            "inputs": {"image1": [left_id, 0], "image2": [right_id, 0]},
            "_meta": {"title": f"T8 跳帧双锚点 · {bad_frame}"},
        }
        workflow[repair_id] = {
            "class_type": "FrameInterpolate",
            "inputs": {
                "interp_model": interpolation_model,
                "images": [anchors_id, 0],
                "multiplier": 2,
            },
            "_meta": {"title": f"T8 重建异常帧 · {bad_frame}"},
        }
        pieces.append([repair_id, 0])
        cursor = bad_frame + 2

    if cursor < frame_count:
        tail_id = str(node_id)
        node_id += 1
        workflow[tail_id] = {
            "class_type": "ImageFromBatch",
            "inputs": {
                "image": source_images,
                "batch_index": cursor,
                "length": frame_count - cursor,
            },
            "_meta": {"title": "T8 原始稳定尾帧"},
        }
        pieces.append([tail_id, 0])

    repaired = pieces[0]
    for index, piece in enumerate(pieces[1:], start=1):
        join_id = str(node_id)
        node_id += 1
        workflow[join_id] = {
            "class_type": "ImageBatch",
            "inputs": {"image1": repaired, "image2": piece},
            "_meta": {"title": f"T8 24fps 修复帧序列 · {index}"},
        }
        repaired = [join_id, 0]
    return repaired


def _apply_minimax_h3_t8_add_guide(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    """Expand a T8 request beyond 15 seconds into audiovisual AddGuide stages."""
    try:
        total_duration = float(_field_value(field_values, "__duration_seconds", 5) or 5)
    except (TypeError, ValueError) as exc:
        raise ValueError("MMX-H3 T8 视频时长必须是数字") from exc
    h3_id = _find_first_node_by_class(workflow, "MiniMaxH3AudioConditioningT8")
    sampler_setup_id = _find_first_node_by_class(workflow, "MiniMaxH3DualClockSamplerT8")
    decoder_id = _find_first_node_by_class(workflow, "MiniMaxH3AVDecodeT8")
    add_guide_id = _find_first_node_by_class(workflow, "MiniMaxH3AddGuide")
    if not all((h3_id, sampler_setup_id, decoder_id, add_guide_id)):
        raise ValueError("MMX-H3 T8 AddGuide workflow 缺少 T8 或 AddGuide 关键节点")

    h3_inputs = dict(workflow[h3_id].get("inputs") or {})
    sampler_setup_inputs = dict(workflow[sampler_setup_id].get("inputs") or {})
    decoder_inputs = dict(workflow[decoder_id].get("inputs") or {})
    required = {
        "model": sampler_setup_inputs.get("model"),
        "clip": h3_inputs.get("clip"),
        "video_vae": h3_inputs.get("video_vae"),
        "audio_vae": h3_inputs.get("audio_vae"),
    }
    if any(value in (None, "") for value in required.values()):
        raise ValueError("MMX-H3 T8 AddGuide workflow 缺少长视频串联所需基础接线")

    prompt_value = str(
        _field_value(field_values, "prompt", field_values.get("__user_prompt", "")) or ""
    ).strip()
    if not prompt_value:
        prompt_node = workflow.get("36", {}).get("inputs", {})
        prompt_value = str(prompt_node.get("prompt", "") or "").strip()
    audio_mode = str(_field_value(field_values, "__audio_mode", "native") or "native").strip()
    if audio_mode not in {"native", "ambient_only", "silent"}:
        audio_mode = "native"
    if audio_mode == "native" and _h3_prompt_requests_ambient_only(prompt_value):
        audio_mode = "ambient_only"
    field_values["__audio_mode"] = audio_mode
    for key in list(field_values):
        if str(key).endswith("::__audio_mode"):
            field_values[key] = audio_mode
    if audio_mode == "ambient_only":
        t8_audio_contract = (
            "\nnon_diegetic_music: N/A\n"
            "Use synchronized environmental sound only and no additional audience-only audio layer."
        )
        t8_continuity_audio = (
            "Continue only the environmental sound phase; do not introduce an additional audio layer. "
        )
    elif audio_mode == "silent":
        t8_audio_contract = "\noverall_soundscape: N/A\nnon_diegetic_music: N/A\nGenerate no audio."
        t8_continuity_audio = "Do not add audio from the guide. "
    else:
        t8_audio_contract = ""
        t8_continuity_audio = (
            "Preserve tempo, meter, downbeat phase, tonal center, melodic motif, instrumentation and loudness; "
            "do not restart the music or introduce a new tune unless explicitly scheduled. "
        )
    if total_duration <= 15.0:
        # The isolated AddGuide runtime intentionally does not carry the legacy
        # VHS or Comfyroll text-node packs.  Normalize the short T8 route to the
        # same core video output nodes used by the long AddGuide graph.
        original_output = workflow.get("12", {}).get("inputs", {})
        workflow[h3_id]["inputs"]["prompt"] = prompt_value + t8_audio_contract
        workflow.pop("12", None)
        workflow.pop("36", None)
        exact_frames = max(1, round(total_duration * H3_ADD_GUIDE_FPS))
        workflow["6000"] = {
            "class_type": "ImageFromBatch",
            "inputs": {
                "image": [decoder_id, 0],
                "batch_index": 0,
                "length": exact_frames,
            },
            "_meta": {"title": f"裁切到精确 {total_duration:g} 秒视频"},
        }
        workflow["6001"] = {
            "class_type": "TrimAudioDuration",
            "inputs": {
                "audio": [decoder_id, 1],
                "start_index": 0.0,
                "duration": total_duration,
            },
            "_meta": {"title": f"裁切到精确 {total_duration:g} 秒音频"},
        }
        workflow["6010"] = {
            "class_type": "FrameInterpolationModelLoader",
            "inputs": {"model_name": MINIMAX_H3_T8_INTERPOLATION_MODEL},
            "_meta": {"title": "T8 RIFE 运动插帧模型"},
        }
        repaired_images = _append_minimax_h3_t8_cadence_repair(
            workflow,
            ["6000", 0],
            exact_frames,
            ["6010", 0],
        )
        workflow["6002"] = {
            "class_type": "CreateVideo",
            "inputs": {
                "images": repaired_images,
                "audio": ["6001", 0],
                "fps": MINIMAX_H3_T8_OUTPUT_FPS,
                "bit_depth": 8,
            },
            "_meta": {"title": "MMX-H3 T8 24fps 短视频音画合成"},
        }
        workflow["6003"] = {
            "class_type": "SaveVideo",
            "inputs": {
                "video": ["6002", 0],
                "filename_prefix": original_output.get(
                    "filename_prefix", "video/MMX_H3_T8_Short"
                ),
                "format": "mp4",
                "codec": "h264",
            },
            "_meta": {"title": "MMX-H3 T8 短视频输出"},
        }
        field_values.pop("__h3_addguide_stage_prompt_plan", None)
        return

    if not prompt_value:
        raise ValueError("MMX-H3 T8 AddGuide 长视频需要提示词")

    segment_output_frames = h3_addguide_segment_frame_plan(total_duration)
    original_seed = workflow.get("9", {}).get("inputs", {}).get("noise_seed", 0)
    try:
        base_seed = int(original_seed)
    except (TypeError, ValueError):
        base_seed = 0
    original_output = workflow.get("12", {}).get("inputs", {})
    core_ids = {
        "6", "7", "8", "9", "10", "11", "12", "14", "15", "18", "19", "20", "36",
    }
    rebuilt = {
        str(node_id): node
        for node_id, node in workflow.items()
        if str(node_id) not in core_ids
    }

    task_type = str(h3_inputs.get("task_type", "T2VA"))
    previous_images: list[Any] | None = None
    previous_audio: list[Any] | None = None
    stitched_images: list[Any] | None = None
    stitched_audio: list[Any] | None = None
    elapsed = 0.0
    stage_count = len(segment_output_frames)
    stage_prompt_plan: list[dict[str, Any]] = []

    for index, contribution_frames in enumerate(segment_output_frames, start=1):
        contribution_seconds = contribution_frames / H3_ADD_GUIDE_FPS
        required_frames = contribution_frames + (
            H3_ADD_GUIDE_GUIDE_FRAMES if index > 1 else 0
        )
        segment_frames = _h3_seconds_to_frames(required_frames / H3_ADD_GUIDE_FPS)
        segment_end = elapsed + contribution_seconds
        base_id = 4000 + index * 20
        conditioning_id = str(base_id + 1)
        add_id = str(base_id + 2)
        sampler_config_id = str(base_id + 3)
        noise_id = str(base_id + 4)
        guider_id = str(base_id + 5)
        sampler_id = str(base_id + 6)
        decode_id = str(base_id + 7)
        last_frame_id = str(base_id + 8)
        audio_tail_id = str(base_id + 9)
        output_slice_id = str(base_id + 10)
        output_audio_id = str(base_id + 11)

        stage_prompt = _h3_addguide_stage_brief(
            prompt_value,
            elapsed,
            segment_end,
            localize_timeline=True,
        )
        stage_prompt_plan.append(
            {
                "stage": index,
                "source_window": [elapsed, segment_end],
                "local_window": [0.0, contribution_seconds],
                "prompt_scope": "stage_local",
                "guide_seconds": H3_ADD_GUIDE_GUIDE_SECONDS if index > 1 else 0.0,
            }
        )
        continuity_contract = (
            f"\n\n[T8 AddGuide segment {index}/{stage_count}] "
            f"This stage starts its prompt timeline at 0 seconds and covers exactly "
            f"{contribution_seconds:g} seconds of newly retained content. Use only the "
            "local timeline above for new action and speech; do not convert it back to the "
            "full-video clock or import earlier stage events. Earlier stages are complete. "
        )
        if index == 1:
            continuity_contract += (
                f"Use the selected {task_type} opening contract and supplied references. "
            )
        else:
            continuity_contract += (
                f"The first {H3_ADD_GUIDE_GUIDE_SECONDS:g}s of the raw continuation sample are an overlapping audiovisual "
                "guide from the preceding segment. Continue object velocity, acceleration, "
                "travel and rotation direction, and camera pan/dolly/orbit trend; never reverse "
                "or reset them unless the script explicitly requests it. "
                + t8_continuity_audio
                + "The guide prefix is continuity evidence, not a new local action or dialogue "
                "interval. Never repeat dialogue from an earlier stage; spoken language is "
                "allowed only when the local timeline above contains a quoted line. "
            )
        continuity_contract += (
            "End on a stable final composition."
            if index == stage_count
            else "End at a natural motion or shot boundary that can continue without a visible cut."
        )

        stage_h3_inputs = dict(h3_inputs)
        stage_h3_inputs["prompt"] = stage_prompt + continuity_contract + t8_audio_contract
        stage_h3_inputs["length"] = segment_frames
        if index > 1:
            stage_h3_inputs["task_type"] = "T2VA"
            stage_h3_inputs.pop("first_frame", None)
            stage_h3_inputs.pop("last_frame", None)
            for key in list(stage_h3_inputs):
                if str(key).startswith(
                    ("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")
                ):
                    stage_h3_inputs.pop(key, None)
        rebuilt[conditioning_id] = {
            "class_type": "MiniMaxH3AudioConditioningT8",
            "inputs": stage_h3_inputs,
            "_meta": {
                "title": f"MMX-H3 T8 长视频条件 · 第{index}段",
                "h3_addguide_chain_stage": index,
                "h3_addguide_prompt_scope": "stage_local",
                "h3_addguide_source_window": [elapsed, segment_end],
                "h3_addguide_local_window": [0.0, contribution_seconds],
            },
        }

        conditioning_link: list[Any] = [conditioning_id, 0]
        if index > 1:
            rebuilt[add_id] = {
                "class_type": "MiniMaxH3AddGuide",
                "inputs": {
                    "positive": conditioning_link,
                    "latent": [conditioning_id, 1],
                    "vae": required["video_vae"],
                    "audio_vae": required["audio_vae"],
                    "image": previous_images,
                    "audio": previous_audio,
                    "frame_idx": 0,
                },
                "_meta": {"title": f"MMX-H3 T8 AddGuide 续接 · 第{index}段"},
            }
            conditioning_link = [add_id, 0]

        stage_sampler_inputs = dict(sampler_setup_inputs)
        stage_sampler_inputs["av_latent"] = [conditioning_id, 1]
        sampler_steps = int(stage_sampler_inputs.get("steps", 8) or 8)
        rebuilt[sampler_config_id] = {
            "class_type": "MiniMaxH3DualClockSamplerT8",
            "inputs": stage_sampler_inputs,
            "_meta": {"title": f"T8 双时钟 {sampler_steps}步 · 第{index}段"},
        }
        rebuilt[noise_id] = {
            "class_type": "RandomNoise",
            "inputs": {"noise_seed": (base_seed + index - 1) % (2**32)},
            "_meta": {"title": f"T8 长视频种子 · 第{index}段"},
        }
        rebuilt[guider_id] = {
            "class_type": "BasicGuider",
            "inputs": {"model": [sampler_config_id, 0], "conditioning": conditioning_link},
            "_meta": {"title": f"T8 AddGuide Guider · 第{index}段"},
        }
        rebuilt[sampler_id] = {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": [noise_id, 0],
                "guider": [guider_id, 0],
                "sampler": [sampler_config_id, 1],
                "sigmas": [sampler_config_id, 2],
                "latent_image": [conditioning_id, 1],
            },
            "_meta": {"title": f"T8 AddGuide 采样 · 第{index}段"},
        }
        stage_decoder_inputs = dict(decoder_inputs)
        stage_decoder_inputs["av_latent"] = [sampler_id, 0]
        rebuilt[decode_id] = {
            "class_type": "MiniMaxH3AVDecodeT8",
            "inputs": stage_decoder_inputs,
            "_meta": {"title": f"T8 音画解码 · 第{index}段"},
        }

        overlap_frames = H3_ADD_GUIDE_GUIDE_FRAMES if index > 1 else 0
        overlap_seconds = H3_ADD_GUIDE_GUIDE_SECONDS if index > 1 else 0.0
        rebuilt[output_slice_id] = {
            "class_type": "ImageFromBatch",
            "inputs": {
                "image": [decode_id, 0],
                "batch_index": overlap_frames,
                "length": contribution_frames,
            },
            "_meta": {"title": f"裁掉重叠视频 · 第{index}段"},
        }
        rebuilt[output_audio_id] = {
            "class_type": "TrimAudioDuration",
            "inputs": {
                "audio": [decode_id, 1],
                "start_index": overlap_seconds,
                "duration": contribution_seconds,
            },
            "_meta": {"title": f"裁掉重叠音频 · 第{index}段"},
        }
        stage_images: list[Any] = [output_slice_id, 0]
        stage_audio: list[Any] = [output_audio_id, 0]
        if index < stage_count:
            rebuilt[last_frame_id] = {
                "class_type": "ImageFromBatch",
                "inputs": {
                    "image": stage_images,
                    "batch_index": -H3_ADD_GUIDE_GUIDE_FRAMES,
                    "length": H3_ADD_GUIDE_GUIDE_FRAMES,
                },
                "_meta": {"title": f"运动趋势窗口39帧 · 第{index}段"},
            }
            rebuilt[audio_tail_id] = {
                "class_type": "TrimAudioDuration",
                "inputs": {
                    "audio": stage_audio,
                    "start_index": -H3_ADD_GUIDE_GUIDE_SECONDS,
                    "duration": H3_ADD_GUIDE_GUIDE_SECONDS,
                },
                "_meta": {"title": f"音乐节奏窗口 · 第{index}段"},
            }

        if stitched_images is None:
            stitched_images = stage_images
            stitched_audio = stage_audio
        else:
            image_join_id = str(5000 + index * 2)
            audio_join_id = str(5001 + index * 2)
            rebuilt[image_join_id] = {
                "class_type": "ImageBatch",
                "inputs": {"image1": stitched_images, "image2": stage_images},
                "_meta": {"title": f"T8 视频拼接 · 前{index}段"},
            }
            rebuilt[audio_join_id] = {
                "class_type": "AudioConcat",
                "inputs": {"audio1": stitched_audio, "audio2": stage_audio, "direction": "after"},
                "_meta": {"title": f"T8 音频拼接 · 前{index}段"},
            }
            stitched_images = [image_join_id, 0]
            stitched_audio = [audio_join_id, 0]
        if index < stage_count:
            previous_images = [last_frame_id, 0]
            previous_audio = [audio_tail_id, 0]
        elapsed = segment_end

    final_frames = max(1, round(total_duration * H3_ADD_GUIDE_FPS))
    rebuilt["6000"] = {
        "class_type": "ImageFromBatch",
        "inputs": {"image": stitched_images, "batch_index": 0, "length": final_frames},
        "_meta": {"title": f"裁切到精确 {total_duration:g} 秒视频"},
    }
    rebuilt["6001"] = {
        "class_type": "TrimAudioDuration",
        "inputs": {"audio": stitched_audio, "start_index": 0.0, "duration": total_duration},
        "_meta": {"title": f"裁切到精确 {total_duration:g} 秒音频"},
    }
    rebuilt["6010"] = {
        "class_type": "FrameInterpolationModelLoader",
        "inputs": {"model_name": MINIMAX_H3_T8_INTERPOLATION_MODEL},
        "_meta": {"title": "T8 RIFE 运动插帧模型"},
    }
    repaired_images = _append_minimax_h3_t8_cadence_repair(
        rebuilt,
        ["6000", 0],
        final_frames,
        ["6010", 0],
    )
    rebuilt["6002"] = {
        "class_type": "CreateVideo",
        "inputs": {
            "images": repaired_images,
            "audio": ["6001", 0],
            "fps": MINIMAX_H3_T8_OUTPUT_FPS,
            "bit_depth": 8,
        },
        "_meta": {"title": "MMX-H3 T8 AddGuide 24fps 长视频音画合成"},
    }
    rebuilt["6003"] = {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["6002", 0],
            "filename_prefix": original_output.get(
                "filename_prefix", "video/MMX_H3_T8_AddGuide_Long"
            ),
            "format": "mp4",
            "codec": "h264",
        },
        "_meta": {"title": "MMX-H3 T8 AddGuide 长视频输出"},
    }
    workflow.clear()
    workflow.update(rebuilt)
    field_values["__h3_addguide_segment_plan"] = json.dumps(
        [frames / H3_ADD_GUIDE_FPS for frames in segment_output_frames]
    )
    field_values["__h3_addguide_stage_prompt_plan"] = json.dumps(
        stage_prompt_plan,
        ensure_ascii=False,
    )
    field_values["__h3_addguide_guide_frames"] = H3_ADD_GUIDE_GUIDE_FRAMES


def _ltx25_guide_frame_indices(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    reference_count: int,
) -> list[int]:
    """Map ordered reference images onto the generated 24 fps timeline."""
    if reference_count <= 0:
        return []
    if reference_count == 1:
        return [0]
    if reference_count == 2:
        return [0, -1]

    duration = field_values.get(
        "405:362::value",
        workflow.get("405:362", {}).get("inputs", {}).get("value", 5),
    )
    frame_rate = field_values.get(
        "405:361::value",
        workflow.get("405:361", {}).get("inputs", {}).get("value", 24),
    )
    try:
        last_frame = max(1, int(round(float(duration) * float(frame_rate))))
    except (TypeError, ValueError):
        last_frame = 120

    positions = [round(index * last_frame / (reference_count - 1)) for index in range(reference_count)]
    positions[-1] = -1
    return positions


def _remove_ltx25_reference_nodes(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
) -> None:
    for index in range(MAX_MULTI_REFERENCE_IMAGES):
        load_id = str(510 + index)
        workflow.pop(load_id, None)
        workflow.pop(str(520 + index), None)
        workflow.pop(str(530 + index), None)
        field_values.pop(f"{load_id}::image", None)
    workflow.pop("540", None)
    workflow.pop("541", None)


def _apply_ltx25_multi_mode_references(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    refs: list[str],
) -> None:
    """Select T2V/I2V/FLF2V/multi-keyframe mode from reference count."""
    required_nodes = {
        "405:365",
        "405:377",
        "405:340",
        "405:356",
        "405:348",
        "405:367",
        "405:369",
        "405:374",
        "405:385",
        "405:388",
        "405:391",
    }
    if not required_nodes.issubset(workflow):
        raise ValueError("LTX2.5 多模式工作流缺少关键采样节点")

    _remove_ltx25_reference_nodes(workflow, field_values)
    workflow["405:377"].setdefault("inputs", {})["video_latent"] = ["405:356", 0]
    workflow["405:340"].setdefault("inputs", {})["video_latent"] = ["405:348", 0]
    workflow["405:348"].setdefault("inputs", {})["samples"] = ["405:367", 0]
    workflow["405:374"].setdefault("inputs", {})["samples"] = ["405:369", 0]
    for guider_id in ("405:388", "405:391"):
        guider_inputs = workflow[guider_id].setdefault("inputs", {})
        guider_inputs["positive"] = ["405:365", 0]
        guider_inputs["negative"] = ["405:365", 1]

    if not refs:
        field_values["__ltx25_video_mode"] = "t2v"
        return

    modes = {
        1: "i2v_first_frame",
        2: "flf2v",
    }
    field_values["__ltx25_video_mode"] = modes.get(len(refs), "multi_keyframe")
    frame_indices = _ltx25_guide_frame_indices(workflow, field_values, len(refs))

    low_conditioning = ("405:365", 0, 1)
    low_latent = ["405:356", 0]

    for index, (image_name, frame_idx) in enumerate(zip(refs, frame_indices)):
        load_id = str(510 + index)
        low_guide_id = str(520 + index)
        _ensure_node(
            workflow,
            load_id,
            "LoadImage",
            {"image": image_name},
            f"LTX2.5 Keyframe {index + 1}",
        )
        field_values[f"{load_id}::image"] = image_name

        _ensure_node(
            workflow,
            low_guide_id,
            "LTXVAddGuide",
            {
                "positive": [low_conditioning[0], low_conditioning[1]],
                "negative": [low_conditioning[0], low_conditioning[2]],
                "vae": ["405:385", 0],
                "latent": low_latent,
                "image": [load_id, 0],
                "frame_idx": frame_idx,
                "strength": 1.0,
            },
            f"LTX2.5 Stage 1 Guide {index + 1}",
        )
        low_conditioning = (low_guide_id, 0, 1)
        low_latent = [low_guide_id, 2]

    workflow["405:377"]["inputs"]["video_latent"] = low_latent
    workflow["405:388"]["inputs"]["positive"] = [low_conditioning[0], 0]
    workflow["405:388"]["inputs"]["negative"] = [low_conditioning[0], 1]

    _ensure_node(
        workflow,
        "540",
        "LTXVCropGuides",
        {
            "positive": [low_conditioning[0], 0],
            "negative": [low_conditioning[0], 1],
            "latent": ["405:367", 0],
        },
        "LTX2.5 Stage 1 Crop Guides",
    )
    workflow["405:348"]["inputs"]["samples"] = ["540", 2]

    high_conditioning = ("540", 0, 1)
    high_latent = ["405:348", 0]
    for index, (image_name, frame_idx) in enumerate(zip(refs, frame_indices)):
        load_id = str(510 + index)
        high_guide_id = str(530 + index)
        _ensure_node(
            workflow,
            high_guide_id,
            "LTXVAddGuide",
            {
                "positive": [high_conditioning[0], high_conditioning[1]],
                "negative": [high_conditioning[0], high_conditioning[2]],
                "vae": ["405:385", 0],
                "latent": high_latent,
                "image": [load_id, 0],
                "frame_idx": frame_idx,
                "strength": 1.0,
            },
            f"LTX2.5 Stage 2 Guide {index + 1}",
        )
        high_conditioning = (high_guide_id, 0, 1)
        high_latent = [high_guide_id, 2]

    workflow["405:340"]["inputs"]["video_latent"] = high_latent
    workflow["405:391"]["inputs"]["positive"] = [high_conditioning[0], 0]
    workflow["405:391"]["inputs"]["negative"] = [high_conditioning[0], 1]
    _ensure_node(
        workflow,
        "541",
        "LTXVCropGuides",
        {
            "positive": [high_conditioning[0], 0],
            "negative": [high_conditioning[0], 1],
            "latent": ["405:369", 0],
        },
        "LTX2.5 Stage 2 Crop Guides",
    )
    workflow["405:374"]["inputs"]["samples"] = ["541", 2]


def apply_multi_reference_image_mode_to_workflow(
    workflow: dict[str, Any],
    field_values: dict[str, Any],
    workflow_name: str | os.PathLike[str] | None,
) -> None:
    """Apply single/multi reference image wiring for supported workflows."""
    base = _base_name(workflow_name)
    if base not in MULTI_REFERENCE_IMAGE_WORKFLOWS:
        return
    if not isinstance(workflow, dict) or not isinstance(field_values, dict):
        return

    max_refs = _workflow_multi_reference_limit(base)
    refs = _parse_reference_images(_field_value(field_values, MULTI_REFERENCE_IMAGES_FIELD, ""), max_refs)
    mode = _reference_mode(field_values, refs)
    field_values[IMAGE_REFERENCE_MODE_FIELD] = mode
    field_values[MULTI_REFERENCE_IMAGES_FIELD] = json.dumps(refs, ensure_ascii=False)
    if refs:
        _set_primary_reference_image(workflow, field_values, refs[0])

    if base in FIRERED_MULTI_REFERENCE_WORKFLOWS:
        _apply_firered_references(workflow, field_values, refs, mode)
    elif base in QWEN_EDIT_PLUS_WORKFLOWS:
        _apply_qwen_edit_plus_references(workflow, field_values, refs, mode)
    elif base in QWEN_RAPID_MULTI_REFERENCE_WORKFLOWS:
        _apply_qwen_rapid_references(workflow, field_values, refs, mode)
    elif base in QWEN_IMAGE_21_MULTI_REFERENCE_WORKFLOWS:
        _apply_qwen_image_21_references(workflow, field_values, refs, mode)
    elif base in FLUX2_MULTI_REFERENCE_WORKFLOWS:
        _apply_flux2_multi_references(workflow, field_values, refs, mode)
    elif base in KREA2_OSTRIS_EDIT_MULTI_REFERENCE_WORKFLOWS:
        _apply_krea2_ostris_edit_references(workflow, field_values, refs, mode)
    elif base in LTX_MSR_MULTI_REFERENCE_WORKFLOWS:
        _apply_ltx_msr_references(workflow, field_values, refs)
    elif base in LTX25_MULTI_MODE_WORKFLOWS:
        _apply_ltx25_multi_mode_references(workflow, field_values, refs)
    elif base in MINIMAX_H3_VIDEO_EDITOR_WORKFLOWS:
        _apply_minimax_h3_video_editor_reference(workflow, field_values)
    elif base in MINIMAX_H3_T8_TWO_PASS_EZ_WORKFLOWS:
        _apply_minimax_h3_t8_two_pass_ez_reference(workflow, field_values, refs)
    elif base in MINIMAX_H3_T8_WORKFLOWS:
        _apply_minimax_h3_t8_reference(workflow, field_values, refs)
        _apply_minimax_h3_t8_add_guide(workflow, field_values)
    elif base in MINIMAX_H3_TURBO_FL2VA_WORKFLOWS:
        _apply_minimax_h3_turbo_fl2va_reference(workflow, field_values, refs)
    elif base in MINIMAX_H3_ADD_GUIDE_WORKFLOWS:
        _apply_minimax_h3_add_guide(workflow, field_values, base)
    elif base in MINIMAX_H3_EZ_DIRECTOR_WORKFLOWS:
        _apply_minimax_h3_ez_director(workflow, field_values)
    elif base in MINIMAX_H3_MULTISHOT_WORKFLOWS:
        _apply_minimax_h3_multishot(workflow, field_values)
    elif base in MINIMAX_H3_PROMPTOR_ALL_IN_ONE_WORKFLOWS:
        _apply_minimax_h3_promptor_all_in_one(workflow, field_values)
    elif base in MINIMAX_H3_TE_REVERSE_WORKFLOWS:
        if not 1 <= len(refs) <= MINIMAX_H3_TE_REVERSE_MAX_IMAGES:
            raise ValueError(
                "TE 反推 H3 实验 workflow 需要 1~2 张参考图"
            )
        _apply_minimax_h3_references(workflow, field_values, refs)
    elif base in MINIMAX_H3_TRIPLE_ACCEL_WORKFLOWS:
        reference_video = _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, "")
        reference_audio = _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, "")
        field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = str(reference_video or "").strip()
        field_values[MINIMAX_H3_REFERENCE_AUDIO_FIELD] = str(reference_audio or "").strip()
        _apply_minimax_h3_triple_mode(
            workflow,
            field_values,
            refs,
            reference_video=reference_video,
            reference_audio=reference_audio,
        )
    elif base in MINIMAX_H3_TURBO_REF2VA_WORKFLOWS:
        reference_video = _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, "")
        reference_audio = _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, "")
        field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = str(reference_video or "").strip()
        field_values[MINIMAX_H3_REFERENCE_AUDIO_FIELD] = str(reference_audio or "").strip()
        _apply_minimax_h3_references(
            workflow,
            field_values,
            refs,
            reference_video=reference_video,
            reference_audio=reference_audio,
        )
    elif base in MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS:
        reference_video = _field_value(field_values, MINIMAX_H3_REFERENCE_VIDEO_FIELD, "")
        reference_audio = _field_value(field_values, MINIMAX_H3_REFERENCE_AUDIO_FIELD, "")
        field_values[MINIMAX_H3_REFERENCE_VIDEO_FIELD] = str(reference_video or "").strip()
        field_values[MINIMAX_H3_REFERENCE_AUDIO_FIELD] = str(reference_audio or "").strip()
        _apply_minimax_h3_references(
            workflow,
            field_values,
            refs,
            reference_video=reference_video,
            reference_audio=reference_audio,
        )
