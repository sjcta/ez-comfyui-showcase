"""
modules/instance_picker.py — 实例选择路由。

Ez ComfyUI v4.0 重构。
纯选择函数，根据工作流类型 + 实例状态，返回最佳实例。
不执行 cold-start，不检查 health（由调用方负责）。
不引用 app.py 的任何内容。

依赖: config.py (ModelGroup)
"""

import re
import os
from typing import Callable

from modules.config import ModelGroup
from modules.minimax_h3_workflow import H3_ADD_GUIDE_WORKFLOW_NAMES


# Older registered T2I workflows predate the t2i-/t2i_ filename convention.
# Keep these aliases explicit so metadata-backed legacy cards still follow the
# same A lane as current T2I workflows. Their i2i variants retain the i2i
# prefix and are matched by the normal rule below.
LEGACY_T2I_WORKFLOW_HINTS = (
    "flux2-klein-realistic",
    "ideogram4",
    "character_card_multi_model_text",
    "character_card_fast_3shot_text",
)

LEGACY_I2I_WORKFLOW_HINTS = (
    "character_card_multi_model_image",
    "character_card_fast_3shot_image",
)


def extract_model_group(workflow_name: str) -> str:
    """从工作流文件名中提取模型组名。

    代理到 config.ModelGroup.extract_model_group。

    Args:
        workflow_name: 工作流文件名（含路径或纯文件名）。

    Returns:
        模型组名。
    """
    return ModelGroup.extract_model_group(workflow_name)


def strict_preferred_instance_name(workflow_name: str) -> str:
    """Return the fixed routing lane for workflows that must not spill over."""
    profile = _workflow_profile(workflow_name)
    if profile.get("strict_preferred"):
        return str(profile.get("preferred") or "")
    return ""


async def pick_best_instance(
    instances: list[dict],
    workflow_name: str = "",
    affinity_getter: Callable[[str], str] = lambda _: "",
    health_check: Callable[[dict], bool] = lambda _: True,
    queue_size_getter: Callable[[dict], int] | None = None,
    group_getter: Callable[[str], str] | None = None,
) -> dict:
    """从可用实例中选择最佳实例。

    纯选择逻辑，不执行任何 IO（health/queue 查询通过注入的回调完成）。
    调用方负责传入实例列表、健康检查和队列深度查询。

    选择规则:
    1. 标准 T2I 固定走 A，标准 I2I 固定走 B；视频和放大继续遵守各自现有 lane，模型亲和性不能覆盖固定 lane。
       Bernini、H3、LTX25 等专用运行时继续固定走各自实例。
    2. 非固定 lane 才同时考虑远端 ComfyUI 队列和调用方注入的本地等待队列。
    3. 非固定 lane 优先复用同模型组，避免频繁卸载和重载模型。

    Args:
        instances: 实例字典列表，需含 name/url 字段。
        workflow_name: 工作流文件名，用于 T2I/I2I 路由和模型组提取。
        affinity_getter: 亲和性查询函数，参数为 (workflow_name)，返回实例名或空。
        health_check: 健康检查函数，参数为 (instance)，返回 bool。
        queue_size_getter: 队列深度查询函数，参数为 (instance)，返回队列大小。
                           None 表示不查询队列（可能阻塞）。
        group_getter: 实例模型组查询函数，参数为 (instance_name)，返回组名。
                      None 表示通过 extract_model_group 从 workflow_name 推断。

    Returns:
        选中的 instance dict。

    Raises:
        RuntimeError: 所有实例均不可用时抛出。
    """
    if not instances:
        raise RuntimeError("No available instances")

    # ── 过滤不可用实例 ─────────────────────────────────────────────────
    available = [
        inst for inst in instances
        if (str(inst.get("name") or "").upper() != "FIREREDTTS3"
            or os.path.basename(workflow_name.lower()).startswith("tts_fireredtts3_"))
        and health_check(inst)
    ]
    if not available:
        raise RuntimeError("No healthy instances available")

    # ── 获取队列大小（异步安全：通过回调注入） ──────────────────────────
    queue_sizes: dict[str, int] = {}
    if queue_size_getter:
        for inst in available:
            try:
                queue_sizes[inst["name"]] = queue_size_getter(inst)
            except Exception:
                queue_sizes[inst["name"]] = 999

    profile = _workflow_profile(workflow_name)
    strict_preferred = profile.get("strict_preferred")
    preferred = str(profile.get("preferred") or "")
    # A/B and dedicated model lanes are routing contracts, not scoring hints.
    # In particular, a loaded model on the other GPU must not pull t2i/i2i
    # across the user's selected A/B split.
    if strict_preferred and preferred:
        match = _find_instance(available, preferred)
        if match:
            return match
        raise RuntimeError(f"Required instance {preferred} is unavailable")

    # ── 计算亲和信息 ───────────────────────────────────────────────────
    wf_group = extract_model_group(workflow_name) if workflow_name else ""

    # ── Phase 1: 亲和性匹配（仅非固定 lane） ──────────────────────────
    if workflow_name:
        affinity_name = affinity_getter(workflow_name)
        if affinity_name:
            match = _find_instance(available, affinity_name)
            if match and queue_sizes.get(match["name"], 0) == 0:
                return match

    ranked = sorted(
        available,
        key=lambda inst: _instance_score(inst, queue_sizes, wf_group, group_getter, profile),
    )
    return ranked[0]


def _workflow_profile(workflow_name: str) -> dict:
    lower = (workflow_name or "").lower()
    basename = os.path.basename(lower)
    kind = "other"
    preferred = ""
    pressure = 2
    if basename.startswith("tts_fireredtts3_"):
        kind = "fireredtts3"
        preferred = "FireRedTTS3"
        pressure = 3
    elif "music3" in lower or "music_3" in lower or "music-3" in lower:
        kind = "minimax_music3"
        preferred = "Music3"
        pressure = 4
    # An LTX2.5 post-process workflow may contain "mmx_h3" because its
    # source is an MMX-H3 video.  The execution engine is still LTX25, so
    # resolve the more specific downstream lane before the H3 source hint.
    elif "ltx25" in lower or "ltx2.5" in lower or "ltx-2.5" in lower:
        kind = "ltx25"
        preferred = "LTX25"
        pressure = 4
    elif basename in {name.lower() for name in H3_ADD_GUIDE_WORKFLOW_NAMES}:
        kind = "minimax_h3_addguide"
        preferred = "H3AddGuide"
        pressure = 4
    elif "fasth3" in lower or "fastvideo" in lower:
        if "fasth3-v2" in basename:
            return {"kind": "fasth3_vsa", "preferred": "FastH3V2", "pressure": 4, "strict_preferred": True}
        # The older VSA+Sol-Attention card contains native MiniMax-H3
        # conditioning/sampling nodes.  Its filename includes ``fasth3``
        # because of the local weight/profile name, but it must stay on the
        # native H3 lane; the dedicated FastH3 lane only serves the official
        # FastVideo ``VideoGenerator``/``InferenceArgs`` graph.
        if "fasth3-vsa" in basename:
            kind = "fasth3_vsa"
            preferred = "FastH3VSA"
        else:
            kind = "fasth3"
            preferred = "FastH3"
        pressure = 4
    elif any(token in lower for token in ("minimax_h3", "minimax-h3", "mmx_h3", "mmx-h3")):
        kind = "minimax_h3"
        preferred = "H3"
        pressure = 4
    elif "bernini" in lower:
        kind = "bernini"
        preferred = "Bernini"
        pressure = 3
    elif "qwen_image_21_pdd" in lower:
        kind = "qwen_image_21_pdd"
        preferred = "Qwen21PDD"
        pressure = 3
    elif any(token in lower for token in ("qwen_image_21", "qwen-image-21", "qwen_image_2.1")):
        kind = "qwen_image_21"
        preferred = "Qwen21"
        pressure = 3
    elif any(hint in lower for hint in LEGACY_I2I_WORKFLOW_HINTS) or _has_token(lower, "i2i"):
        kind = "i2i"
        preferred = "B"
        pressure = 3
    elif _has_token(lower, "t2i") or any(hint in lower for hint in LEGACY_T2I_WORKFLOW_HINTS):
        kind = "t2i"
        preferred = "A"
        pressure = 1
    elif _has_token(lower, "t2v") or _has_token(lower, "i2v"):
        kind = "video"
        preferred = "B"
        pressure = 3
    elif "upscale" in lower or "seedvr" in lower:
        kind = "upscale"
        preferred = "A"
        pressure = 3
    strict_preferred = kind in {
        "fireredtts3",
        "t2i",
        "i2i",
        "upscale",
        "video",
        "bernini",
        "minimax_h3",
        "minimax_h3_addguide",
        "fasth3",
        "fasth3_vsa",
        "minimax_music3",
        "ltx25",
        "qwen_image_21",
        "qwen_image_21_pdd",
    }
    return {"kind": kind, "preferred": preferred, "pressure": pressure, "strict_preferred": strict_preferred}


def _has_token(text: str, token: str) -> bool:
    return bool(re.search(rf"(^|[-_]){re.escape(token)}($|[-_])", text or ""))


def _instance_score(
    inst: dict,
    queue_sizes: dict[str, int],
    workflow_group: str,
    group_getter: Callable[[str], str] | None,
    profile: dict,
) -> tuple[float, int, str]:
    name = inst.get("name", "")
    load = queue_sizes.get(name, 0)
    pressure = int(profile.get("pressure") or 2)
    preferred = str(profile.get("preferred") or "")
    score = float(load * (4 + pressure))

    if preferred and name == preferred:
        score -= 8 if pressure >= 3 else 3
    elif preferred:
        score += 2 if pressure >= 3 else 0

    loaded_group = _get_instance_group(name, group_getter)
    if workflow_group and loaded_group == workflow_group:
        score -= 5
    elif not loaded_group:
        score -= 1
    elif workflow_group:
        score += 2

    try:
        order = int(inst.get("sort_order", 9999))
    except (TypeError, ValueError):
        order = 9999
    return (score, order, name)


def _find_instance(instances: list[dict], name: str) -> dict | None:
    """按名称查找实例。

    Args:
        instances: 实例列表。
        name: 实例名称。

    Returns:
        实例字典或 None。
    """
    for inst in instances:
        if inst.get("name") == name:
            return inst
    return None


def _get_instance_group(
    instance_name: str,
    group_getter: Callable[[str], str] | None,
) -> str:
    """获取实例的当前模型组。

    Args:
        instance_name: 实例名称。
        group_getter: 模型组查询函数。

    Returns:
        模型组名或空字符串。
    """
    if group_getter:
        try:
            return group_getter(instance_name) or ""
        except Exception:
            return ""
    return ""
