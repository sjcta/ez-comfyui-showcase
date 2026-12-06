"""EZ prompt optimization for the official MiniMax-H3 multishot sampler."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from .core import (
    H3ContractError,
    PROFILE_IDS,
    build_manifest,
    json_object_from_text,
    media_counts,
    native_labels,
    normalize_user_reference_aliases,
    profile_contract,
    profile_generation_clause,
    profile_guidance,
    resolve_skill_profile,
)
from .nodes import _chat_json, _first_frame, _image_data_url, _sample_video


MAX_TOTAL_SECONDS = 37.75
MAX_SHOTS = 4
FPS = 24


MULTISHOT_SYSTEM_PROMPT = """
You are the EZ-ComfyUI prompt director for the official MiniMax-H3 Multishot
Seamless Chain workflow. Convert the user's creative brief into one continuous
multi-shot H3 take. Return JSON only: {"prompts": ["shot 1", "shot 2", ...]}.

Follow these official H3 multishot rules:
- One prompt is one chain window. Use no more than four prompts for a take.
- Later shots open in the exact closing arrangement of the previous shot. Begin
  each later shot with about two seconds of quiet, natural micro-motion such as
  breathing or a weight shift before the new action or dialogue starts.
- Every shot must change something physical, while holds retain micro-motion and
  never read as a frozen still frame.
- End every shot settled, with dialogue complete and about two seconds of spare
  visual air before the next join.
- Fit dialogue plus the required quiet air inside the shot. Keep spoken lines
  short: about 15 words for a ~10-second window and about 27 words for a
  ~15-second window.
- Repeat character appearance, environment, lighting, camera, and wardrobe
  descriptions verbatim in every shot. Keep labels and names stable.
- Use positive observable actions and camera descriptions. Do not use negation,
  "do not", "don't", "no movement", or frozen/still-image instructions.
- Keep 24 fps timing in mind. Do not add a separate timestamp to shot 1; later
  prompts may use strictly increasing timestamps only when it improves clarity.
- If visual references are attached, inspect every image and sampled video
  frame. Preserve the supplied appearance and composition facts. Use @图N and
  @视频N labels consistently; use @音频N only as an audio reference role.
  Never claim to understand an audio waveform semantically.
- Preserve user dialogue, lyrics, and visible text verbatim, including their
  language. Do not invent brands, slogans, prices, or named characters.
- Respect the requested audio mode: ambient_only means environmental and
  physical sounds without non-diegetic music; silent means no generated
  dialogue, ambience, or music. Native audio may contain synchronized speech,
  ambience, and music only when the brief calls for them.

Return exactly the JSON object and no markdown fence.
""".strip()


def _split_prompts(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json_object_from_text(text)
        except H3ContractError:
            parsed = None
        if isinstance(parsed, dict):
            return _split_prompts(parsed.get("prompts") or parsed.get("shots") or parsed.get("script"))
    return [part.strip() for part in re.split(r"(?m)^---\s*$", text) if part.strip()]


def _expected_shots(total_duration: float, frames_per_shot: int) -> int:
    window_seconds = max(1.0, float(frames_per_shot) / FPS)
    return max(1, min(MAX_SHOTS, int(math.ceil(float(total_duration) / window_seconds))))


def _fallback_prompts(
    brief: str,
    count: int,
    audio_mode: str,
    creative_profile: str = "h3_prompt_writing",
) -> list[str]:
    sound = "Synchronized environmental and physical action sounds continue naturally across the shot."
    if audio_mode == "ambient_only":
        sound += " Use environmental sound only; no non-diegetic music."
    elif audio_mode == "silent":
        sound = "The finished shot is silent."
    profile_clause = profile_generation_clause(creative_profile)
    prompts = []
    for index in range(count):
        if index == 0:
            prompt = (
                "Cinematic live-action coverage of the requested scene: "
                f"{brief}. Establish the subjects, environment, lighting, and camera, "
                f"then perform the requested physical action. {sound} End settled with "
                "the action complete and roughly two seconds of visual air."
            )
            prompts.append(f"{prompt} {profile_clause}".strip())
        else:
            prompt = (
                "Open in the exact closing arrangement of the previous shot, with the "
                "same subjects, environment, lighting, camera, and wardrobe. For about "
                "two seconds, preserve the composition with breathing or a small weight "
                "shift, then continue the requested action with one physical change. "
                f"{brief}. {sound} End settled with roughly two seconds of visual air."
            )
            prompts.append(f"{prompt} {profile_clause}".strip())
    return prompts


def _compile_prompts(
    raw_prompts: list[str],
    *,
    brief: str,
    count: int,
    audio_mode: str,
    creative_profile: str = "h3_prompt_writing",
) -> list[str]:
    prompts = [str(item).strip() for item in raw_prompts if str(item).strip()]
    if not prompts:
        prompts = _fallback_prompts(brief, count, audio_mode, creative_profile)
    if len(prompts) > count:
        prompts = prompts[:count]
    while len(prompts) < count:
        prompts.append(prompts[-1])

    compiled: list[str] = []
    for index, prompt in enumerate(prompts):
        prompt = normalize_user_reference_aliases(prompt)
        if index > 0:
            prefix = (
                "Open in the exact closing arrangement of the previous shot. For about "
                "two seconds, use only natural micro-motion such as breathing or a "
                "weight shift before the new action begins. "
            )
            if not prompt.lower().startswith("open in the exact closing arrangement"):
                prompt = prefix + prompt
        if "roughly two seconds of visual air" not in prompt.lower():
            prompt = prompt.rstrip() + " End settled with the dialogue complete and roughly two seconds of visual air before the join."
        if audio_mode == "ambient_only" and "non-diegetic music" not in prompt.lower():
            prompt = prompt.rstrip() + " Use environmental and physical sounds only; no non-diegetic music."
        elif audio_mode == "silent" and "soundscape is silent" not in prompt.lower():
            prompt = prompt.rstrip() + " The soundscape is silent: no generated dialogue, ambience, or music."
        profile_clause = profile_generation_clause(creative_profile)
        if profile_clause and profile_clause.casefold() not in prompt.casefold():
            prompt = f"{prompt.rstrip()} {profile_clause}"
        compiled.append(prompt[:9000].rstrip())
    return compiled


class EZ_H3_MultishotPromptDirector:
    """Turn a brief and real visual references into an H3 chain script."""

    @classmethod
    def INPUT_TYPES(cls):
        required = {
            "creative_brief": ("STRING", {"multiline": True, "default": "Describe the continuous scene."}),
            "total_duration": ("FLOAT", {"default": 30.0, "min": 5.0, "max": MAX_TOTAL_SECONDS, "step": 1.0}),
            "frames_per_shot": ("INT", {"default": 243, "min": 5, "max": 481, "step": 17}),
            "shot_count": ("INT", {"default": 0, "min": 0, "max": MAX_SHOTS}),
            "audio_mode": (["native", "ambient_only", "silent"], {"default": "native"}),
            "temperature": ("FLOAT", {"default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05}),
            "max_tokens": ("INT", {"default": 4096, "min": 512, "max": 12000, "step": 1}),
        }
        optional: dict[str, Any] = {}
        for index in range(1, 10):
            optional[f"image_{index}"] = ("IMAGE",)
        for index in range(1, 4):
            optional[f"video_{index}"] = ("IMAGE",)
        for index in range(1, 4):
            optional[f"audio_{index}"] = ("AUDIO",)
        optional["creative_profile"] = (list(PROFILE_IDS), {"default": "auto"})
        return {"required": required, "optional": optional}

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("script", "prompt_user", "vision_context", "reference_manifest")
    FUNCTION = "direct"
    CATEGORY = "EZ-ComfyUI/MiniMax H3"

    def direct(
        self,
        creative_brief: str,
        total_duration: float,
        frames_per_shot: int,
        shot_count: int,
        audio_mode: str,
        temperature: float,
        max_tokens: int,
        **kwargs: Any,
    ):
        brief = normalize_user_reference_aliases(str(creative_brief or "").strip())
        if not brief:
            raise H3ContractError("creative_brief is required")
        creative_profile = resolve_skill_profile(kwargs.get("creative_profile", "auto"), brief)
        duration = float(total_duration)
        if not 5.0 <= duration <= MAX_TOTAL_SECONDS:
            raise H3ContractError("MiniMax-H3 Multishot total_duration must be between 5 and 37.75 seconds")
        if audio_mode not in {"native", "ambient_only", "silent"}:
            raise H3ContractError(f"Unsupported audio mode: {audio_mode}")
        images = [kwargs.get(f"image_{index}") for index in range(1, 10)]
        videos = [kwargs.get(f"video_{index}") for index in range(1, 4)]
        audios = [kwargs.get(f"audio_{index}") for index in range(1, 4)]
        counts = media_counts(images, videos, audios)
        expected = int(shot_count or 0) or _expected_shots(duration, int(frames_per_shot))
        expected = max(1, min(MAX_SHOTS, expected))

        image_blocks: list[dict[str, Any]] = []
        media_digest: list[str] = []
        for index, image in enumerate(images, 1):
            if image is None:
                continue
            data_url = _image_data_url(_first_frame(image))
            image_blocks.extend([
                {"type": "text", "text": f"Attached reference @图{index}. Inspect the complete image before writing visual facts."},
                {"type": "image_url", "image_url": {"url": data_url}},
            ])
            media_digest.append(f"image:{index}:{len(data_url)}")
        for video_index, video in enumerate(videos, 1):
            if video is None:
                continue
            for frame_index, frame in enumerate(_sample_video(video), 1):
                data_url = _image_data_url(_first_frame(frame))
                image_blocks.extend([
                    {"type": "text", "text": f"Attached sampled frame {frame_index} from @视频{video_index}. Use it as visual and motion evidence."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ])
                media_digest.append(f"video:{video_index}:{frame_index}:{len(data_url)}")

        manifest = build_manifest(
            counts,
            video_frame_counts=[len(video) if hasattr(video, "__len__") else 0 for video in videos if video is not None],
        )
        payload = {
            "creative_brief": brief,
            "total_duration_seconds": duration,
            "frames_per_shot": int(frames_per_shot),
            "requested_shot_count": expected,
            "audio_mode": audio_mode,
            "creative_skill_profile": creative_profile,
            "creative_skill_contract": profile_contract(
                creative_profile,
                duration_seconds=duration,
                audio_mode=audio_mode,
                media_counts={
                    "images": counts.images,
                    "videos": counts.videos,
                    "audios": counts.audios,
                },
            ),
            "reference_manifest": manifest,
            "official_source": "joeygambino/MiniMax-H3-Multishot-Workflow v2.6.1",
            "output_contract": "JSON object with prompts; one prompt per shot; no more than four prompts.",
        }
        messages = [
            {
                "role": "system",
                "content": (
                    f"{MULTISHOT_SYSTEM_PROMPT}\n\n"
                    f"{profile_guidance(creative_profile, duration_seconds=duration, audio_mode=audio_mode, media_counts={'images': counts.images, 'videos': counts.videos, 'audios': counts.audios})}"
                ),
            },
            {"role": "user", "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}] + image_blocks},
        ]
        try:
            data = _chat_json(messages, temperature=float(temperature), max_tokens=int(max_tokens))
            raw_prompts = _split_prompts(data.get("prompts") or data.get("shots") or data.get("script"))
        except H3ContractError:
            if counts.has_visual or counts.audios or str(__import__("os").environ.get("EZ_H3_DIRECTOR_TEXT_FALLBACK", "1")).lower() not in {"1", "true", "yes"}:
                raise
            raw_prompts = []

        prompts = _compile_prompts(
            raw_prompts,
            brief=brief,
            count=expected,
            audio_mode=audio_mode,
            creative_profile=creative_profile,
        )
        prompt_user = "\n---\n".join(prompts)
        prompt_h3 = json.dumps({"prompts": prompts}, ensure_ascii=False)
        vision_context = {
            "provider": "EZ_H3_DIRECTOR",
            "workflow": "MiniMax-H3 Multishot Seamless Chain",
            "creative_skill_profile": creative_profile,
            "creative_skill_contract": profile_contract(
                creative_profile,
                duration_seconds=duration,
                audio_mode=audio_mode,
                media_counts={
                    "images": counts.images,
                    "videos": counts.videos,
                    "audios": counts.audios,
                },
            ),
            "total_duration_seconds": duration,
            "frames_per_shot": int(frames_per_shot),
            "shot_count": len(prompts),
            "references_read": bool(counts.images or counts.videos),
            "audio_reference_roles": counts.audios,
            "official_rules": [
                "exact previous closing arrangement",
                "two-second micro-motion airlock",
                "physical change per shot",
                "settled ending with dialogue and visual air",
                "stable repeated appearance and environment descriptions",
                "four-window / 37.75-second hard cap",
            ],
            "media_digest": media_digest,
        }
        return (
            native_labels(prompt_h3),
            prompt_user,
            json.dumps(vision_context, ensure_ascii=False, indent=2),
            json.dumps(manifest, ensure_ascii=False, indent=2),
        )


NODE_CLASS_MAPPINGS = {"EZ_H3_MultishotPromptDirector": EZ_H3_MultishotPromptDirector}
NODE_DISPLAY_NAME_MAPPINGS = {"EZ_H3_MultishotPromptDirector": "EZ H3 Multishot Prompt Director"}
