from __future__ import annotations

import json
import os
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from vision_core import OperationRequest, ResultCard, RunResult, run_operation


TIMEOUT_SECONDS = 120
DEFAULT_LLM_BASE_URL = os.environ.get("VISIONLAB_LLM_BASE_URL", "https://imdjj.cn:8000/v1").rstrip("/")
DEFAULT_VLM_MODEL = os.environ.get("VISIONLAB_VLM_MODEL", "qwen38").strip()
DEFAULT_TEXT_MODEL = os.environ.get("VISIONLAB_TEXT_MODEL", DEFAULT_VLM_MODEL).strip()
DEFAULT_LLM_API_KEY = os.environ.get("VISIONLAB_LLM_API_KEY", "").strip()
IMAGE_REQUIRED_OPERATIONS = {"reverse_image"}
ABSENT_VALUE_RE = re.compile(r"^(无|没有|未见|不可见|不适用|无明显.*|没有可见.*|none|null|n/a|空)$", re.IGNORECASE)
GENERIC_NEGATIVE_MARKERS = (
    "低质量",
    "失焦",
    "模糊主体",
    "过曝",
    "欠曝",
    "曝光",
    "噪点",
    "压缩",
    "伪影",
    "畸形",
    "多余",
    "错误文字",
    "乱码",
    "水印",
    "签名",
    "边框",
    "裁切错误",
    "比例错误",
    "变形",
    "断裂",
    "重复主体",
)


DIRECT_SYSTEM_PROMPT = (
    "你是 Vision Lab 的创作引擎。直接输出最终结果，不要解释你的推理过程，不要输出 Markdown 代码块。"
)

REVERSE_IMAGE_PROMPT = """请基于上传图片反推出可直接用于生成模型的提示词。

要求：
1. 按可见事实描述主体、场景、光线、构图、镜头、色彩、材质、风格。
2. 不要写“这是一张图片/截图”等解释语。
3. 如果用户有补充要求，融入结果，但不要捏造图片里没有的核心主体。
4. {output_contract}

用户补充：{text}
输出语言：{output_language}
{advanced_context}
"""

OPTIMIZE_PROMPT = """请结合上传图片和用户输入，优化生成提示词。

原始内容：
{text}

要求：
1. 保留用户核心意图。
2. 如有参考图，以图片中的主体、场景、光线、构图、质感和色彩作为约束；如无参考图，只基于用户文本补齐生成细节。
3. 删除空泛词和重复词。
4. 风格偏好指文案描述的风格和走向，不是模型或视频动作参数。
5. {output_contract}

文案风格：{style}
输出语言：{output_language}
{advanced_context}
"""

VIDEO_SCRIPT_PROMPT = """请结合上传图片和用户补充，反推出适合视频生成的故事脚本与分镜描述。

素材/意图：
{text}

要求：
1. 输出适合图生视频或文生视频的短片脚本。
2. 如有参考图，以图片里的主体、环境、服装/材质、空间关系和光影为基础，保证主体连续性；如无参考图，只基于用户文本生成脚本。
3. 强调镜头语言、景别变化、镜头运动、表演/场景节奏、光影变化和结尾状态。
4. 不给用户暴露模型参数、节点、seed、workflow。
5. 根据视频长度拆分分镜，避免每个镜头信息重复。
6. {output_contract}

镜头语言：{style}
视频长度：{duration}
输出语言：{output_language}
{advanced_context}
"""


def normalize_provider(provider: dict[str, Any] | None, *, default_id: str = "visionlab-vlm") -> dict[str, Any]:
    provider = provider if isinstance(provider, dict) else {}
    provider_id = str(provider.get("id") or default_id)
    provider_type = str(provider.get("type") or provider.get("providerType") or "")
    if provider_id == "mock":
        provider_type = "local"
    elif not provider_type:
        provider_type = "openai-compatible"
    model = str(provider.get("model") or "").strip()
    if provider_id == "mock" and not model:
        model = "vision-lab-mock"
    if provider_id == "visionlab-vlm" and not model:
        model = DEFAULT_VLM_MODEL
    base_url = str(provider.get("baseUrl") or provider.get("base_url") or "").strip().rstrip("/")
    if provider_id == "visionlab-vlm" and not base_url:
        base_url = DEFAULT_LLM_BASE_URL
    label = str(provider.get("label") or ("Vision Lab 默认 VLM" if provider_id == "visionlab-vlm" else "Vision Lab Mock"))
    api_key = str(provider.get("apiKey") or provider.get("api_key") or "").strip()
    if provider_id == "visionlab-vlm" and not api_key:
        api_key = DEFAULT_LLM_API_KEY
    return {
        "id": provider_id,
        "label": label,
        "type": provider_type,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
    }


def provider_from_options(options: dict[str, Any]) -> dict[str, Any]:
    provider = options.get("provider") if isinstance(options.get("provider"), dict) else {}
    return normalize_provider(provider)


def is_mock_provider(provider: dict[str, Any]) -> bool:
    return provider.get("id") == "mock"


def run_provider_operation(
    request: OperationRequest,
    image_data_url: str | None = None,
    image_asset: dict | None = None,
    request_headers: dict[str, str] | None = None,
) -> tuple[RunResult | None, dict | None, int]:
    if request.operation in IMAGE_REQUIRED_OPERATIONS and not request.image_id:
        return None, {"ok": False, "error": "image_required", "detail": "请先上传一张参考图片"}, 400
    if request.operation in IMAGE_REQUIRED_OPERATIONS and request.image_id and not image_data_url:
        return None, {"ok": False, "error": "image_asset_missing", "detail": "图片上传未完成或图片资产不存在，请重新上传图片"}, 400

    provider = provider_from_options(request.options)
    if is_mock_provider(provider):
        result = run_operation(request)
        result.metadata = {**result.metadata, "provider": "vision-lab-mock", "provider_mode": "mock"}
        return result, None, 200
    if not provider["base_url"] or not provider["model"]:
        return None, {"ok": False, "error": "provider_not_configured", "detail": "Base URL 或 Model 为空"}, 400

    payload = build_chat_payload(request, provider, image_data_url)
    response, error, status = openai_compatible_json(provider, "/chat/completions", payload, timeout=TIMEOUT_SECONDS)
    if error:
        return None, error, status
    content = extract_message_content(response)
    if not content:
        return None, {"ok": False, "error": "empty_provider_response", "detail": "模型没有返回内容"}, 502

    parsed = parse_model_output(content)
    advanced = normalized_advanced_options((request.options if isinstance(request.options, dict) else {}).get("advanced"))
    if request.operation == "reverse_image":
        parsed = normalize_reverse_image_structured_output(parsed, advanced)
    title = title_for_operation(request.operation, advanced)
    primary = primary_result_for_operation(request.operation, advanced, parsed, content, request.options)
    metadata = {
        "provider": provider["label"],
        "model": provider["model"],
        "provider_mode": "vision-lab-openai-compatible",
        "english": parsed.get("prompt_en", ""),
        "structured_prompt_json": parsed.get("json", ""),
        "raw_model_output": content,
    }
    metadata = {key: value for key, value in metadata.items() if value not in ("", None)}
    return (
        RunResult(
            ok=True,
            run_id=str(response.get("id") or f"vl_{int(time.time() * 1000)}"),
            operation=request.operation,
            cards=[ResultCard(type="video_script" if request.operation == "write_video_script" else "prompt", title=title, content=primary)],
            quality={"score": 90, "warnings": [f"结果来自 {provider['label']} / {provider['model']}。"]},
            metadata=metadata,
        ),
        None,
        200,
    )


def primary_result_for_operation(
    operation: str,
    advanced: dict[str, Any],
    parsed: dict[str, str],
    content: str,
    options: dict[str, Any] | None = None,
) -> str:
    if operation == "reverse_image":
        display_prompt = reverse_image_display_prompt(parsed, advanced, options)
        if display_prompt:
            return display_prompt
    return (
        parsed.get("prompt_zh")
        or parsed.get("prompt_en")
        or parsed.get("video_script")
        or parsed.get("text")
        or content
    )


def test_provider(provider: dict[str, Any], request_headers: dict[str, str] | None = None) -> tuple[dict, int]:
    normalized = normalize_provider(provider, default_id="custom")
    if is_mock_provider(normalized):
        return {"ok": True, "provider": "Vision Lab Mock", "detail": "Mock Provider 可用"}, 200
    if not normalized["base_url"] or not normalized["model"]:
        return {"ok": False, "error": "provider_not_configured", "detail": "Base URL 或 Model 为空"}, 400

    _, models_error, models_status = openai_compatible_json(normalized, "/models", None, method="GET", timeout=12)
    if models_error:
        return {**models_error, "stage": "models"}, models_status

    payload = {
        "model": normalized["model"],
        "messages": [{"role": "user", "content": provider_user_content(normalized, "回复 OK，用于 Vision Lab Provider 连通性测试。")}],
        "temperature": 0,
        "max_tokens": 16,
    }
    apply_provider_payload_options(payload, normalized)
    response, chat_error, chat_status = openai_compatible_json(normalized, "/chat/completions", payload, timeout=30)
    if chat_error:
        return {**chat_error, "stage": "chat"}, chat_status
    return {
        "ok": True,
        "provider": normalized["label"],
        "model": normalized["model"],
        "detail": extract_message_content(response) or "Provider 连通，模型返回为空文本。",
    }, 200


def build_chat_payload(request: OperationRequest, provider: dict[str, Any], image_data_url: str | None) -> dict[str, Any]:
    user_prompt = build_user_prompt(request)
    advanced = normalized_advanced_options((request.options if isinstance(request.options, dict) else {}).get("advanced"))
    content: str | list[dict[str, Any]]
    if image_data_url:
        content = [
            {"type": "text", "text": provider_user_content(provider, user_prompt)},
            {"type": "image_url", "image_url": {"url": image_data_url}},
        ]
    else:
        content = provider_user_content(provider, user_prompt)
    payload = {
        "model": provider["model"],
        "messages": [
            {"role": "system", "content": DIRECT_SYSTEM_PROMPT + " 严格遵守用户消息中的输出格式要求。"},
            {"role": "user", "content": content},
        ],
        "temperature": 0.18 if request.operation != "write_video_script" else 0.22,
        "max_tokens": max_tokens_for_request(request.operation, advanced),
    }
    apply_provider_payload_options(payload, provider)
    return payload


def max_tokens_for_request(operation: str, advanced: dict[str, Any]) -> int:
    depth = str(advanced.get("depth") or "standard")
    if depth == "expert":
        if operation == "reverse_image":
            return 6144
        return 3600 if operation != "write_video_script" else 4200
    if depth == "advanced":
        if operation == "reverse_image":
            return 5120
        return 2400 if operation != "write_video_script" else 3400
    return 1800 if operation != "write_video_script" else 2200


def provider_user_content(provider: dict[str, Any], text: str) -> str:
    text = str(text or "").strip()
    if provider_needs_no_think(provider) and not text.startswith("/no_think"):
        return f"/no_think\n{text}"
    return text


def provider_needs_no_think(provider: dict[str, Any]) -> bool:
    model = str(provider.get("model") or "").lower()
    return "qwen" in model


def apply_provider_payload_options(payload: dict[str, Any], provider: dict[str, Any]) -> None:
    if provider_needs_no_think(provider):
        payload["chat_template_kwargs"] = {"enable_thinking": False}


def build_user_prompt(request: OperationRequest) -> str:
    options = request.options if isinstance(request.options, dict) else {}
    style = str(options.get("style") or "自然").strip()
    duration = str(options.get("duration") or "8秒").strip()
    output_language = str(options.get("output_language") or "中文").strip()
    advanced = normalized_advanced_options(options.get("advanced"))
    output_contract = build_output_contract(request.operation, advanced, output_language)
    advanced_context = build_advanced_context(request.operation, advanced)
    default_text = "无补充要求。"
    if request.operation == "optimize_prompt":
        default_text = "请基于图片优化生成提示词。"
    elif request.operation == "write_video_script":
        default_text = "请基于图片生成视频故事脚本。"
    text = str(request.text or "").strip() or default_text
    if request.operation == "write_video_script":
        return VIDEO_SCRIPT_PROMPT.format(
            text=text,
            style=style,
            duration=duration,
            output_language=output_language,
            output_contract=output_contract,
            advanced_context=advanced_context,
        )
    if request.operation == "optimize_prompt":
        return OPTIMIZE_PROMPT.format(
            text=text,
            style=style,
            output_language=output_language,
            output_contract=output_contract,
            advanced_context=advanced_context,
        )
    return REVERSE_IMAGE_PROMPT.format(
        text=text,
        style=style,
        output_language=output_language,
        output_contract=output_contract,
        advanced_context=advanced_context,
    )


def normalized_advanced_options(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        value = {}
    outputs = value.get("outputs") if isinstance(value.get("outputs"), dict) else {}
    depth = str(value.get("depth") or "standard").strip()
    if depth not in {"standard", "advanced", "expert"}:
        depth = "standard"
    depth_label = str(value.get("depth_label") or {"standard": "标准", "advanced": "高级", "expert": "专家"}.get(depth, depth)).strip()
    requested_json = outputs.get("json")
    return {
        "depth": depth,
        "depth_label": depth_label,
        "outputs": {
            "json": bool(requested_json) or (depth in {"advanced", "expert"} and requested_json is not False),
        },
    }


def reverse_image_standard_contract(prompt_language: str) -> str:
    return (
        "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
        "输出必须以 { 开头、以 } 结尾；所有键必须用英文双引号；禁止 JSON 外文本。"
        "顶层键固定为 visual_spec, keyword_prompt, negative_prompt。"
        "visual_spec 是简短视觉规格，只写 picture_summary、subject、scene、light_color、camera_style 五个键；每个键用一句高密度可见事实。"
        f"keyword_prompt 是给用户默认复制的纯提示词，只输出一种语言，必须使用{prompt_language}，中文不超过 220 个汉字，英文不超过 95 个英文词。"
        "negative_prompt 只允许通用品质/结构瑕疵短语，例如低质量、过曝、欠曝、多余肢体、畸形手部、错误文字、水印；不得写与 keyword_prompt 对立的图像语义。"
        "严禁出现 prompt_zh、prompt_en、semantic_structure、professional_angles、angle、content、图片概述、反推提示词 等旧字段。"
    )


def reverse_image_advanced_contract(prompt_language: str) -> str:
    return (
        "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
        "本格式对齐 ez-comfyui 图片反推高级模板：目标是 1:1 复刻精度的图片反推，先写可见事实，再组织为可用于生图复刻的结构化 JSON。"
        "输出必须以 { 开头、以 } 结尾；所有键必须用英文双引号；禁止 JSON 外文本。"
        "顶层键固定为 visual_spec, visual_evidence, keyword_prompt, negative_prompt。"
        "visual_spec 等同结构化视觉规格书，必须按图像内容自适应组织，优先使用这些章节："
        "画面总体概述、构图与镜头、主体拆解、空间关系与层次、重要物体细节、人物高精度分析（如有）、服装与材质（如有）、光线、颜色与色调、风格与质感、关键保留点、复刻注意点。"
        "复刻注意点只能使用正向锁定表达，例如“保持闭眼神情、保持低饱和冷绿色调、保持走廊背景虚化”，不得写“禁止/避免/不要”或与正向内容相反的状态。"
        "visual_evidence 是内部证据简表，只记录正向可见证据；无证据字段直接省略或用空数组/空对象，绝对不要写“无、不可见、不适用、没有”。可覆盖这些键："
        "primary_subject, subject_type, aspect_ratio, visible_body_range, support_points, hand_endpoints, foot_or_shoe_contact, "
        "clothing_materials, visible_text_confidence, nsfw_visible_evidence, foreground_background_regions。"
        "先确定 primary_subject 和 subject_type；subject_type 只能使用 person、object、animal、scene、vehicle、building、food、text、abstract。"
        "人物主体才写躯干关节、手脚、服装和暴露内容；非人物主体只写其外观、结构、材质、数量和空间关系。"
        "不要单独输出 spatial_coordinates 或“空间坐标”字段；所有坐标控图信息必须内嵌在 visual_spec 对应对象的描述句中。"
        "描述人物、头部、手部、腿脚、服装边界、道具、支撑点、前景、背景时，必须在该对象自己的句子里写九宫格位置、自然画面位置、前中后景、镜头近端/远端、时钟方向、端点链路或接触遮挡关系。"
        "主体拆解或人物高精度分析按图像内容自适应细分主体外貌、肢体动作、手脚关节、表情脸部、服装妆容、材质纹理、暴露内容或其他必要维度。"
        "构图与镜头、光线、颜色与色调用于摄影参数、颜色光影和画面风格；只有画面确实存在文字/水印/Logo/编号/UI 字样时才写文字标识。"
        "每个维度必须写具体可见事实，不能只写一个词；不同维度必须互补，不要把同一句事实换词重复写入多个字段。"
        "颜色光影按对象输出色卡：肤色、头发/服装、背景/道具、光源色温、阴影高光写近似 HEX。"
        "构图必须写真画幅比例、主体占比、视角、裁切线、画面倾斜、镜头俯仰角度、采光入射角、阴影投射方向和高光落点。"
        "人物姿态必须按可见骨架链描述：头部 yaw/pitch/roll、头颈连接、肩线、胸腔、腰线、骨盆、胯线、脊柱线、肩-上臂-肘-前臂-腕-掌-指链路、髋-大腿-膝-小腿-踝-脚链路、支撑点、接触和遮挡。"
        "看不见、不确定、常识补全、二选一和猜测词不得进入 keyword_prompt；用户结果中不要输出设备型号、具体地点、精确年龄等不影响复刻的无证据不确定项。"
        f"keyword_prompt 是最终纯词汇摘要，只输出一种语言，必须使用{prompt_language}，不要同时输出中英双语；中文不超过 260 个汉字，英文不超过 110 个英文词。"
        "negative_prompt 只允许通用品质/结构瑕疵短语，例如低质量、过曝、欠曝、多余肢体、畸形手部、错误文字、水印；不得写与 keyword_prompt 对立的图像语义，例如睁眼、微笑、明亮暖光、清晰背景、现代数码感、高饱和度。"
        "严禁出现 professional_angles、angle、content、expert_name、prompt_zh、prompt_en、semantic_structure、画面判断、复刻结构、图片维度数据、易错点与禁止项、不确定项 等字段。"
    )


def reverse_image_expert_contract(prompt_language: str) -> str:
    return (
        "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
        "本格式对齐 ez-comfyui 图片反推专家团模板：只能提交一次图片，但需要在一次视觉读取中完成内部专家分工、互相校验和统一 JSON 输出。"
        "输出必须以 { 开头、以 } 结尾；所有键必须用英文双引号；禁止 JSON 外文本。"
        "顶层键固定为 visual_spec, visual_evidence, expert_plan, fact_cards, expert_observations, expert_review, keyword_prompt, negative_prompt。"
        "visual_spec 是最终结构化视觉规格书，必须只包含 基本概述、主体、前景、背景、整体画面 五个一级键。"
        "基本概述只能短写一句定位：图像类型、主体、风格和重点；不要写道具清单、姿态链、颜色长列表、背景细节或重复主体字段。"
        "专家团必须让 主体 成为最细部分；人物的外貌、头发、表情、躯干、左右手、手持物、腿脚、服装、暴露内容和遮挡都写入 主体。"
        "当 subject_type=person 时，主体必须是对象，固定字段为 主体身份与外观、空间支撑、躯干链、头部表情、画面左侧手臂链、画面右侧手臂链、腿脚链、服装材质、遮挡接触。"
        "每个主体字段必须用“对象 + 画面位置/方向 + 链式动作/属性 + 接触或遮挡”的句式写 1-3 句；禁止输出裸名词、裸数字、裸百分比、裸角度、裸动作词或模板字段碎片。"
        "前景只写非主体近景道具和地面，背景只写墙面/环境，整体画面只写构图、镜头、光线、颜色、风格；道具不能混进主体，除非是手持道具互动。"
        "visual_evidence 是内部证据简表，只记录正向可见证据；无证据字段直接省略或用空数组/空对象，绝对不要写“无、不可见、不适用、没有”。可覆盖 primary_subject, subject_type, aspect_ratio, visible_body_range, support_points, hand_endpoints, foot_or_shoe_contact, clothing_materials, visible_text_confidence, nsfw_visible_evidence, foreground_background_regions。"
        "expert_plan 是总观察员第一眼看图任务：识别主体、非主体区域、复杂度、是否有人物/文字/道具/暴露内容，并自行生成最符合该图的专家组；主体相关专家数量必须多于非主体背景专家。"
        "fact_cards 是专家观点的唯一事实来源，每张卡必须包含 dimension, visible_content, location, evidence, confidence, allow_positive；只写可见证据。"
        "expert_observations 必须是一维对象，第一层 key 用中文观点标签，例如 构图、摄影、色彩、氛围、肢体、表情、暴露内容、服装、材质、文字标识；value 只能是一句话高密度观点，禁止嵌套 JSON、数组、省略号、模板词和 基本描述/观察/细节 等字段名。"
        "自适应维度：按图像内容新增中文观点标签；主体可以拆更多维度，非主体合并；每个观点必须提供新信息，互补去重。"
        "坐标规则：只用中文九宫格 左上、上中、右上、中左、中心、中右、左下、下中、右下；方向用时钟方向；不要输出 aa/bb/cc 或单独的 spatial_coordinates/空间坐标字段，坐标必须嵌入对象自己的句子。"
        "主体类型门控：先写 primary_subject 和 subject_type；只有 subject_type=person 或可见人体/拟人角色时才启用人物规则，非人物主体不要输出人体骨架字段。"
        "人物规则：脸朝向、眼睛视线、身体朝向、人物站位角度分开写；肢体必须写头部 yaw/pitch/roll、头颈连接、肩线、胸腔、腰线、骨盆、胯线、脊柱线、肩-上臂-肘-前臂-腕-掌-指链路、髋-大腿-膝-小腿-踝-脚链路、支撑点、接触和遮挡；坐/蹲/跪必须分类。"
        "末梢规则：头部写鼻尖方向、下巴关系、视线落点和头发遮挡；手写手腕、掌心/手背、指尖方向和接触点；脚/鞋写脚尖、鞋底、承重点和透视远近。"
        "颜色规则：颜色必须绑定对象，关键色写近似 #RRGGBB 且放在括号中，例如暖白肤色（#E8CDBA）；覆盖肤色、发色、服装、背景、光源、阴影和高光。"
        "风格规则：写媒介类型、成像质感、视觉语言、后期痕迹和情绪基调；不能只写写实、自然、柔和、氛围好。"
        "文字规则：有文字、水印、Logo、编号或 UI 字样才写 visible_text 的位置、原文、颜色、遮挡和可信度；没有任何文字标识时省略对应证据或使用空对象，不要写“无文字/无 Logo”。"
        "暴露内容规则：只写可见事实；年龄无明确成人依据时只写非性化可见暴露和衣物边界。"
        "expert_review 是对象，必须包含 summary, passed_experts, weak_experts, unsupported_claims；只做内部判定。"
        f"keyword_prompt 是正向复刻短段，只输出一种语言，必须使用{prompt_language}，不要同时输出中英双语。"
        "negative_prompt 只允许通用品质/结构瑕疵短语，例如低质量、过曝、欠曝、多余肢体、畸形手部、错误文字、水印；不得写与 keyword_prompt 对立的图像语义，例如睁眼、微笑、明亮暖光、清晰背景、现代数码感、高饱和度。"
        "严禁出现 professional_angles、angle、content、expert_name、prompt_zh、prompt_en、semantic_structure、图片概述、专业视角、专家补充 等旧字段。"
    )


def build_output_contract(operation: str, advanced: dict[str, Any], output_language: str) -> str:
    depth = str(advanced.get("depth") or "standard")
    wants_json = bool((advanced.get("outputs") or {}).get("json"))
    prompt_language = "英文" if output_language == "英文" else "中文"
    if operation == "write_video_script":
        result_name = "视频脚本"
    elif output_language == "英文":
        result_name = "英文提示词"
    elif output_language == "双语":
        result_name = "中英双语提示词"
    else:
        result_name = "中文提示词"
    if operation == "reverse_image":
        if depth == "standard":
            return reverse_image_standard_contract(prompt_language)
        if depth == "expert":
            return reverse_image_expert_contract(prompt_language)
        return reverse_image_advanced_contract(prompt_language)
    if depth == "standard" and wants_json and operation == "write_video_script":
        return (
            "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
            "结构必须是："
            '{"脚本概述":"一句话说明视频主体、场景、时长与镜头基调",'
            '"视频脚本":"可直接复制的视频生成脚本",'
            '"分镜":{"0-2秒":"该时间段的画面、镜头和动作"},'
            '"连续性提醒":["需要保持一致的主体、空间或光影"]}。'
        )
    if depth == "standard" and wants_json and operation == "optimize_prompt":
        return (
            "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
            "结构必须是："
            '{"输入概述":"一句话概括用户输入与参考图的目标",'
            '"优化提示词":"可直接复制使用的生成提示词",'
            '"关键增强":["主体、场景、光线、风格中最关键的增强点"]}。'
        )
    if depth == "standard":
        return f"只输出一段自然语言{result_name}，不要附加 JSON、Markdown 标题或解释。"
    if operation == "write_video_script":
        if depth == "expert":
            return (
                "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
                "结构必须是："
                '{"脚本概述":"概括视频主体、场景、时长、镜头基调和结尾状态",'
                '"视频脚本":"完整可复制的视频生成脚本",'
                '"分镜":{"0-2秒":"该时间段的画面、镜头和动作",'
                '"2-4秒":"该时间段的画面、镜头和动作"},'
                '"专业视角":{"镜头运动":"只写这个视角在脚本中的具体安排",'
                '"主体连续性":"只写这个视角在脚本中的具体安排",'
                '"表演节奏":"只写这个视角在脚本中的具体安排",'
                '"光影变化":"只写这个视角在脚本中的具体安排",'
                '"结尾状态":"只写这个视角在脚本中的具体安排"},'
                '"反向提醒":["生成时应避免的歧义或错误"]}。'
                "严禁出现 professional_angles、angle、content、expert_name、video_script、shots 等字段。"
            )
        return (
            "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
            "结构必须是："
            '{"脚本概述":"概括视频主体、场景、时长、镜头基调和结尾状态",'
            '"视频脚本":"完整可复制的视频生成脚本",'
            '"分镜":{"0-2秒":"该时间段的画面、镜头和动作",'
            '"2-4秒":"该时间段的画面、镜头和动作"},'
            '"连续性提醒":["主体、服装、空间或光影需要保持一致的点"]}。'
            "严禁出现 professional_angles、angle、content、video_script、shots 等字段。"
        )
    if depth == "expert":
        return (
            "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
            "结构必须是："
            '{"输入概述":"概括用户输入与参考图的创作目标",'
            '"优化提示词":"可直接复制使用的中文生成提示词",'
            '"专业视角":{"主体表达":"只写该视角的优化内容",'
            '"画面约束":"只写该视角的优化内容",'
            '"光影色彩":"只写该视角的优化内容",'
            '"风格质感":"只写该视角的优化内容",'
            '"可生成性":"只写该视角的优化内容"},'
            '"反向提醒":["生成时应避免的歧义或错误"]}。'
            "严禁出现 professional_angles、angle、content、expert_name、prompt_zh、semantic_structure 等字段。"
        )
    return (
        "只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
        "结构必须是："
        '{"输入概述":"概括用户输入与参考图的创作目标",'
        '"优化提示词":"可直接复制使用的中文生成提示词",'
        '"优化拆解":{"主体":"主体表达如何加强",'
        '"场景":"场景和空间如何加强",'
        '"光线色彩":"光线与色彩如何加强",'
        '"构图风格":"构图和风格如何加强"},'
        '"反向提醒":["生成时应避免的歧义或错误"]}。'
        "严禁出现 professional_angles、angle、content、prompt_zh、semantic_structure 等字段。"
    )


def build_advanced_context(operation: str, advanced: dict[str, Any]) -> str:
    depth = str(advanced.get("depth") or "standard")
    detail_notes = {
        "standard": "标准：用自然语言加强结果，适合直接复制使用。",
        "advanced": "高级：输出结构化 JSON，加强可复制结果与关键语义拆解。",
        "expert": "专家：输出更完整的结构化 JSON，包含专业维度、约束和复核信息。",
    }
    if operation == "reverse_image":
        detail_notes.update(
            {
                "advanced": "高级：对齐 ez-comfyui 图片反推高级模板，输出 visual_spec、visual_evidence、keyword_prompt、negative_prompt。",
                "expert": "专家：对齐 ez-comfyui 图片反推专家团模板，额外输出 expert_plan、fact_cards、expert_observations、expert_review。",
            }
        )
    lines = [
        "",
        "输出要求：",
        f"- 详细程度：{advanced.get('depth_label') or '标准'}",
        f"- 详细程度说明：{detail_notes.get(depth, detail_notes['standard'])}",
    ]
    if operation in {"reverse_image", "optimize_prompt"}:
        lines.append("- 画幅比例：跟随上传图片本身，不要另设比例，也不要为了比例改写主体。")
    if operation == "write_video_script":
        lines.append("- 视频脚本：按照视频长度拆分镜头，镜头之间要有连续性，不要堆砌无关动作。")
    return "\n".join(lines)


def openai_compatible_json(
    provider: dict[str, Any],
    route: str,
    payload: dict | None,
    *,
    method: str = "POST",
    timeout: int = TIMEOUT_SECONDS,
) -> tuple[dict, dict | None, int]:
    base_url = provider["base_url"].rstrip("/") + "/"
    url = urljoin(base_url, route.lstrip("/"))
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if provider.get("api_key"):
        headers["Authorization"] = f"Bearer {provider['api_key']}"
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw or "{}"), None, response.status
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:800]
        if exc.code in {401, 403} and re.search(r"invalid api key|unauthori[sz]ed|forbidden|api key", detail, re.IGNORECASE):
            detail = (
                "模型服务拒绝访问：请在 Vision Lab 的“设置 → 模型与 API”填写 API Key，"
                "或在本地部署环境配置 VISIONLAB_LLM_API_KEY。"
            )
        return {}, {"ok": False, "error": "provider_http_error", "status": exc.code, "detail": detail}, exc.code
    except URLError as exc:
        return {}, {"ok": False, "error": "provider_unreachable", "detail": str(exc.reason)}, 502
    except TimeoutError:
        return {}, {"ok": False, "error": "provider_timeout", "detail": "Provider 请求超时"}, 504
    except (json.JSONDecodeError, OSError) as exc:
        return {}, {"ok": False, "error": "provider_invalid_response", "detail": str(exc)}, 502


def extract_message_content(response: dict[str, Any]) -> str:
    try:
        message = response["choices"][0]["message"]
        return str(message.get("content") or "").strip()
    except Exception:
        return ""


def parse_model_output(text: str) -> dict[str, str]:
    text = str(text or "").strip()
    parsed = extract_json_object(text)
    result: dict[str, str] = {"text": cleanup_output_text(text)}
    if parsed:
        result["json"] = json.dumps(parsed, ensure_ascii=False, indent=2)
        prompt_value = extract_structured_prompt(parsed)
        if prompt_value:
            result["prompt_zh"] = prompt_value
        for key in ("video_script", "script", "视频脚本"):
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                result["video_script"] = str(value).strip()
                if "prompt_zh" not in result:
                    result["prompt_zh"] = result["video_script"]
                break
        for key in ("prompt_en", "en", "english_prompt"):
            if parsed.get(key):
                result["prompt_en"] = str(parsed.get(key)).strip()
                break
    if "prompt_zh" not in result and "video_script" not in result:
        result["prompt_zh"] = first_section(text)
    if "prompt_en" not in result:
        result["prompt_en"] = extract_labeled_section(text, ("英文 Prompt", "English Prompt", "Prompt"))
    if "json" not in result:
        json_section = extract_labeled_section(text, ("JSON", "结构化输出"))
        if json_section:
            result["json"] = json_section
    return result


def extract_structured_prompt(parsed: dict[str, Any]) -> str:
    preferred_keys = (
        "keyword_prompt",
        "优化提示词",
        "视频脚本",
        "prompt",
        "display_prompt",
        "optimized_prompt",
        "prompt_zh",
        "zh",
        "中文提示词",
        "反推提示词",
        "脚本正文",
    )
    for key in preferred_keys:
        value = parsed.get(key)
        if isinstance(value, str) and value.strip():
            return cleanup_output_text(value)
    for key in ("result", "content", "text"):
        value = parsed.get(key)
        if isinstance(value, str) and value.strip():
            return cleanup_output_text(value)
    return ""


def reverse_image_display_prompt(
    parsed: dict[str, str],
    advanced: dict[str, Any],
    options: dict[str, Any] | None = None,
) -> str:
    depth = str(advanced.get("depth") or "standard")
    keyword = parsed.get("prompt_zh") or parsed.get("prompt_en") or ""
    if depth == "standard":
        return keyword

    structured = load_structured_prompt_json(parsed.get("json", ""))
    if not structured:
        return keyword

    language = (
        "英文"
        if str((options or {}).get("output_language") or "").strip() == "英文"
        else "中文"
    )
    keyword = extract_structured_prompt(structured) or keyword
    if depth == "expert":
        return build_expert_reverse_display_prompt(structured, keyword, language) or keyword
    return build_advanced_reverse_display_prompt(structured, keyword, language) or keyword


def load_structured_prompt_json(value: str) -> dict[str, Any] | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def build_advanced_reverse_display_prompt(
    structured: dict[str, Any],
    keyword: str,
    language: str,
) -> str:
    visual = as_dict(structured.get("visual_spec"))
    evidence = as_dict(structured.get("visual_evidence"))
    sections = [
        (
            "",
            "",
            keyword
            or section_text(visual, ("画面总体概述", "picture_summary", "summary", "基本概述")),
        ),
        (
            "主体与姿态",
            "Subject and pose",
            merge_display_text(
                section_text(
                    visual,
                    ("主体拆解", "subject", "人物高精度分析（如有）", "人物高精度分析"),
                ),
                evidence_text(
                    evidence,
                    (
                        "primary_subject",
                        "visible_body_range",
                        "support_points",
                        "hand_endpoints",
                        "clothing_materials",
                    ),
                ),
            ),
        ),
        (
            "空间与构图",
            "Space and composition",
            merge_display_text(
                section_text(visual, ("构图与镜头", "camera_style", "composition", "camera")),
                section_text(
                    visual,
                    ("空间关系与层次", "scene", "foreground_background_regions"),
                ),
                section_text(visual, ("重要物体细节", "foreground", "props")),
            ),
        ),
        (
            "光线与色彩",
            "Light and color",
            merge_display_text(
                section_text(visual, ("光线", "light", "lighting", "light_color")),
                section_text(visual, ("颜色与色调", "color", "colors", "palette")),
            ),
        ),
        (
            "风格与复刻控制",
            "Style and reconstruction control",
            merge_display_text(
                section_text(visual, ("风格与质感", "style", "texture")),
                section_text(
                    visual,
                    ("关键保留点", "复刻注意点", "must_keep", "control_points"),
                ),
            ),
        ),
    ]
    return format_display_sections(sections, language, max_chars=1300)


def build_expert_reverse_display_prompt(
    structured: dict[str, Any],
    keyword: str,
    language: str,
) -> str:
    visual = as_dict(structured.get("visual_spec"))
    evidence = as_dict(structured.get("visual_evidence"))
    observations = as_dict(structured.get("expert_observations"))
    review = as_dict(structured.get("expert_review"))
    fact_cards = (
        structured.get("fact_cards")
        if isinstance(structured.get("fact_cards"), list)
        else []
    )
    sections = [
        (
            "",
            "",
            keyword
            or section_text(visual, ("基本概述", "画面总体概述", "picture_summary", "summary")),
        ),
        (
            "主体骨架与动作控制",
            "Subject anatomy and action control",
            merge_display_text(
                section_text(visual, ("主体", "subject")),
                observation_text(observations, ("肢体", "姿态", "表情", "服装", "暴露内容")),
                evidence_text(
                    evidence,
                    (
                        "visible_body_range",
                        "support_points",
                        "hand_endpoints",
                        "foot_or_shoe_contact",
                    ),
                ),
            ),
        ),
        (
            "镜头、空间与遮挡",
            "Camera, space, and occlusion",
            merge_display_text(
                section_text(
                    visual,
                    ("前景", "背景", "整体画面", "foreground", "background", "overall"),
                ),
                observation_text(observations, ("构图", "摄影", "文字标识")),
                evidence_text(evidence, ("foreground_background_regions",)),
            ),
        ),
        (
            "光线、色彩与材质",
            "Light, color, and materials",
            merge_display_text(
                observation_text(observations, ("色彩", "光线", "材质", "服装")),
                section_text(visual, ("整体画面", "light_color", "style")),
            ),
        ),
        (
            "可见证据锁定",
            "Visible evidence lock",
            merge_display_text(
                fact_cards_text(fact_cards),
                review.get("summary") if isinstance(review.get("summary"), str) else "",
            ),
        ),
        (
            "生成控制重点",
            "Generation control focus",
            merge_display_text(
                observation_text(observations, ("氛围", "风格", "情绪")),
                section_text(visual, ("关键保留点", "复刻注意点")),
            ),
        ),
    ]
    return format_display_sections(sections, language, max_chars=1800)


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def section_text(source: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        if key in source:
            text = merge_display_text(source.get(key))
            if text:
                return text
    return ""


def evidence_text(evidence: dict[str, Any], keys: tuple[str, ...]) -> str:
    parts = []
    for key in keys:
        value = merge_display_text(evidence.get(key))
        if value:
            parts.append(value)
    return merge_display_text(*parts)


def observation_text(observations: dict[str, Any], keys: tuple[str, ...]) -> str:
    parts = []
    for key, value in observations.items():
        if any(marker in str(key) for marker in keys):
            text = merge_display_text(value)
            if text:
                parts.append(text)
    return merge_display_text(*parts)


def fact_cards_text(cards: list[Any]) -> str:
    parts = []
    for card in cards:
        if not isinstance(card, dict) or card.get("allow_positive") is False:
            continue
        content = merge_display_text(card.get("visible_content") or card.get("evidence"))
        if not content:
            continue
        dimension = str(card.get("dimension") or "").strip()
        location = str(card.get("location") or "").strip()
        prefix = f"{dimension}：" if dimension else ""
        suffix = f"（{location}）" if location and not is_low_signal_text(location) else ""
        parts.append(f"{prefix}{content}{suffix}")
        if len(parts) >= 5:
            break
    return merge_display_text(*parts)


def merge_display_text(*values: Any, max_items: int = 8) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for value in values:
        for item in collect_display_text(value):
            key = display_fingerprint(item)
            if not key or key in seen:
                continue
            seen.add(key)
            parts.append(item)
            if len(parts) >= max_items:
                return "；".join(parts)
    return "；".join(parts)


def collect_display_text(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = cleanup_output_text(value).strip().strip("。；;")
        return [] if is_low_signal_text(text) else [text]
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            result.extend(collect_display_text(item))
        return result
    if isinstance(value, dict):
        result = []
        for key, item in value.items():
            if str(key) in {"confidence", "allow_positive", "unsupported_claims", "weak_experts"}:
                continue
            result.extend(collect_display_text(item))
        return result
    return []


def is_low_signal_text(value: str) -> bool:
    text = str(value or "").strip().strip("。.!！ ")
    if not text or is_absent_value(text):
        return True
    lower = text.lower()
    if lower in {
        "person",
        "object",
        "animal",
        "scene",
        "vehicle",
        "building",
        "food",
        "text",
        "abstract",
    }:
        return True
    if re.fullmatch(r"[\w_-]{1,18}", text) and not re.search(r"[\u4e00-\u9fff]", text):
        return True
    return False


def display_fingerprint(value: str) -> str:
    return re.sub(r"\s+|[，,。.;；:：()（）#]", "", str(value or "").lower())[:120]


def format_display_sections(
    sections: list[tuple[str, str, str]],
    language: str,
    max_chars: int,
) -> str:
    lines = []
    seen: set[str] = set()
    use_english_labels = language == "英文"
    for zh_label, en_label, value in sections:
        text = merge_display_text(value, max_items=10)
        key = display_fingerprint(text)
        if not text or key in seen:
            continue
        seen.add(key)
        label = en_label if use_english_labels else zh_label
        lines.append(f"{label}: {text}" if label else text)
    prompt = cleanup_output_text("\n".join(lines))
    if len(prompt) <= max_chars:
        return prompt
    return prompt[:max_chars].rstrip("；;，,\n ") + "..."


def normalize_reverse_image_structured_output(parsed: dict[str, str], advanced: dict[str, Any]) -> dict[str, str]:
    depth = str(advanced.get("depth") or "standard")
    if depth == "standard" or not parsed.get("json"):
        return parsed
    try:
        structured = json.loads(parsed["json"])
    except Exception:
        return parsed
    if not isinstance(structured, dict):
        return parsed
    changed = sanitize_reverse_image_object(structured, depth)
    if not changed:
        return parsed
    normalized = dict(parsed)
    normalized["json"] = json.dumps(structured, ensure_ascii=False, indent=2)
    return normalized


def sanitize_reverse_image_object(structured: dict[str, Any], depth: str) -> bool:
    changed = False
    visual_spec = structured.get("visual_spec")
    if isinstance(visual_spec, dict):
        noisy_keys = ("易错点与禁止项", "不确定项", "禁止项", "反向提醒", "negative_notes")
        if depth == "advanced":
            for key in noisy_keys:
                if key in visual_spec:
                    visual_spec.pop(key, None)
                    changed = True
        changed = prune_absent_values(visual_spec) or changed

    visual_evidence = structured.get("visual_evidence")
    if isinstance(visual_evidence, dict):
        changed = prune_absent_values(visual_evidence) or changed

    negative_prompt = structured.get("negative_prompt")
    if isinstance(negative_prompt, str):
        items = [item.strip() for item in re.split(r"[,，、;\n]+", negative_prompt) if item.strip()]
        structured["negative_prompt"] = items
        negative_prompt = items
        changed = True
    if isinstance(negative_prompt, list):
        filtered = filter_generic_negative_prompt(negative_prompt)
        if filtered != negative_prompt:
            structured["negative_prompt"] = filtered
            changed = True
    return changed


def prune_absent_values(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    changed = False
    for key in list(value.keys()):
        item = value[key]
        if is_absent_value(item):
            value.pop(key, None)
            changed = True
            continue
        if isinstance(item, list):
            filtered = [entry for entry in item if not is_absent_value(entry)]
            if filtered != item:
                changed = True
                if filtered:
                    value[key] = filtered
                else:
                    value.pop(key, None)
            continue
        if isinstance(item, dict):
            nested_changed = prune_absent_values(item)
            if nested_changed:
                changed = True
            if not item:
                value.pop(key, None)
                changed = True
    return changed


def is_absent_value(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    normalized = value.strip().strip("。.!！ ")
    return bool(ABSENT_VALUE_RE.fullmatch(normalized))


def filter_generic_negative_prompt(values: list[Any]) -> list[str]:
    filtered: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip().strip("。.!！ ")
        if not text:
            continue
        lower = text.lower()
        if not any(marker.lower() in lower for marker in GENERIC_NEGATIVE_MARKERS):
            continue
        if lower in seen:
            continue
        seen.add(lower)
        filtered.append(text)
    return filtered[:10]


def extract_json_object(text: str) -> dict[str, Any] | None:
    stripped = re.sub(r"^```(?:json)?|```$", "", str(text or "").strip(), flags=re.IGNORECASE | re.MULTILINE).strip()
    candidates = [stripped]
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        candidates.append(stripped[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except Exception:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def extract_labeled_section(text: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        patterns = [
            rf"(?:\*\*)?{re.escape(label)}(?:\*\*)?\s*[:：]\s*(.+?)(?=\n\s*(?:\*\*)?(?:中文|英文|English|JSON|结构化|视频|Seedance)(?:[^\n]*?)(?:\*\*)?\s*(?:[:：]|\n)|$)",
            rf"(?:\*\*)?{re.escape(label)}(?:\*\*)?\s*\n+(.+?)(?=\n\s*(?:\*\*)?(?:中文|英文|English|JSON|结构化|视频|Seedance)(?:[^\n]*?)(?:\*\*)?\s*(?:[:：]|\n)|$)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
            if match:
                return cleanup_output_text(match.group(1))
    return ""


def first_section(text: str) -> str:
    text = cleanup_output_text(text)
    for label in ("中文提示词：", "中文：", "结果：", "视频脚本："):
        if label in text:
            after_label = cleanup_output_text(text.split(label, 1)[1])
            parts = [part.strip() for part in re.split(r"\n\s*\n", after_label) if part.strip()]
            if not parts:
                return ""
            title_candidate = re.sub(r"[*#\s]+", "", parts[0]).strip()
            if len(parts) > 1 and 0 < len(title_candidate) <= 24 and not re.search(r"[。！？.!?；;，,]", title_candidate):
                return cleanup_output_text("\n\n".join(parts[1:]))
            return cleanup_output_text(parts[0])
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if paragraphs and re.fullmatch(r"\*{0,2}(中文脚本|中文提示词|中文结果|视频脚本|Seedance 脚本)\*{0,2}", paragraphs[0], re.IGNORECASE):
        return paragraphs[1] if len(paragraphs) > 1 else ""
    if len(paragraphs) > 1:
        title_candidate = re.sub(r"[*#\s]+", "", paragraphs[0]).strip()
        if 0 < len(title_candidate) <= 20 and not re.search(r"[。！？.!?；;，,]", title_candidate):
            return cleanup_output_text("\n\n".join(paragraphs[1:]))
    return paragraphs[0] if paragraphs else ""


def cleanup_output_text(text: str) -> str:
    text = re.sub(r"```(?:json)?|```", "", str(text or ""), flags=re.IGNORECASE).strip()
    return text[:5000].strip()


def title_for_operation(operation: str, advanced: dict[str, Any] | None = None) -> str:
    depth = str((advanced or {}).get("depth") or "standard")
    if depth == "expert":
        return "专家 JSON"
    if depth == "advanced":
        return "高级 JSON"
    if operation == "write_video_script":
        return "故事脚本"
    if operation == "optimize_prompt":
        return "优化提示词"
    return "反推提示词"
