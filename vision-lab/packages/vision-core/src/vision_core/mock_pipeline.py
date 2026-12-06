from __future__ import annotations

from uuid import uuid4

from .contracts import OperationRequest, ResultCard, RunResult


SANTORINI_PROMPT = (
    "日落时分的圣托里尼，白色建筑依山而建，蓝顶教堂面向地中海，"
    "温暖金色光线洒在海面与屋顶，天空被染成橙红色，远处岛屿轮廓朦胧，"
    "画面宁静、电影感、唯美。"
)

VIDEO_SCRIPT = (
    "0-3秒：夕阳贴近海平线，镜头从白色屋顶缓慢推向蓝顶教堂；"
    "3-6秒：海面反射金色光线，人物或建筑轮廓保持稳定；"
    "6-10秒：镜头轻微上扬，露出远处岛屿剪影，整体保持宁静电影感。"
)


def run_operation(request: OperationRequest) -> RunResult:
    operation = request.operation or "reverse_image"
    if operation == "write_video_script":
        title = "故事脚本"
        base = request.text.strip()
        content = VIDEO_SCRIPT if not base else f"{VIDEO_SCRIPT}\n优化依据：{base}"
        card_type = "video_script"
    elif operation == "optimize_prompt":
        title = "优化提示词"
        base = request.text.strip() or SANTORINI_PROMPT
        content = f"{base}，构图清晰，光影自然，主体明确，适合高质量生成。"
        card_type = "prompt"
    else:
        title = "中文提示词"
        content = SANTORINI_PROMPT
        card_type = "prompt"

    return RunResult(
        ok=True,
        run_id=f"run_{uuid4().hex[:10]}",
        operation=operation,
        cards=[ResultCard(type=card_type, title=title, content=content)],
        quality={
            "score": 92,
            "warnings": ["这是本地 mock 结果，用于验证交互和接口合同。"],
        },
        metadata={
            "provider": "vision-lab-mock",
            "version": "v1",
        },
    )
