"""ComfyUI nodes for EZ's multimodal MiniMax-H3 prompt director."""

from __future__ import annotations

import base64
from collections import OrderedDict
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import threading
import urllib.error
import urllib.request
from typing import Any

from .core import (
    MAX_AUDIOS,
    MAX_IMAGES,
    MAX_VIDEOS,
    H3ContractError,
    H3ProviderRefusalError,
    H3VisionCoverageError,
    build_manifest,
    deterministic_result,
    endpoint_for_mode,
    json_object_from_text,
    media_counts,
    normalize_user_reference_aliases,
    normalize_result,
    PROFILE_IDS,
    profile_contract,
    resolve_skill_profile,
    resolve_mode,
    system_prompt,
)


_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 16


def _as_frames(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, dict):
        for key in ("images", "frames", "video"):
            if key in value:
                return _as_frames(value[key])
    try:
        shape = tuple(int(x) for x in value.shape)
    except Exception:
        shape = ()
    if len(shape) == 4:
        return [value[index] for index in range(shape[0])]
    if len(shape) == 3:
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _first_frame(value: Any) -> Any:
    frames = _as_frames(value)
    return frames[0] if frames else None


def _to_uint8_array(value: Any):
    try:
        value = value.detach().cpu().float().numpy()
    except AttributeError:
        try:
            import numpy as np
            value = np.asarray(value)
        except Exception:
            return None
    if getattr(value, "ndim", 0) == 4:
        value = value[0]
    if getattr(value, "ndim", 0) != 3:
        return None
    if value.shape[-1] == 1:
        value = value.repeat(3, axis=-1)
    if value.shape[-1] > 4:
        value = value[..., :3]
    maximum = float(value.max()) if value.size else 1.0
    if maximum <= 1.5:
        value = value * 255.0
    return value.clip(0, 255).astype("uint8")


def _image_data_url(value: Any) -> str:
    array = _to_uint8_array(value)
    if array is None:
        raise H3ContractError("Unable to convert a ComfyUI IMAGE tensor to a vision image")
    try:
        from PIL import Image
    except ImportError as exc:
        raise H3ContractError("Pillow is required by EZ H3 PromptDirector") from exc
    image = Image.fromarray(array[..., :3], mode="RGB")
    max_side = max(512, int(os.environ.get("EZ_H3_DIRECTOR_IMAGE_MAX_SIDE", "1536") or 1536))
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=85, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _sample_video(value: Any, limit: int = 3) -> list[Any]:
    frames = _as_frames(value)
    if not frames:
        return []
    if len(frames) <= limit:
        return frames
    positions = [0, len(frames) // 2, len(frames) - 1][:limit]
    return [frames[index] for index in positions]


def _base_url() -> str:
    legacy_base, _, _ = _legacy_promptor_provider_config()
    value = str(
        os.environ.get("EZ_H3_DIRECTOR_BASE_URL")
        or os.environ.get("EZ_LLM_BASE_URL")
        or legacy_base
        or "http://127.0.0.1:18080"
    ).strip().rstrip("/")
    return value[:-3] if value.endswith("/v1") else value


def _api_url() -> str:
    return f"{_base_url()}/v1/chat/completions"


def _legacy_promptor_provider_config() -> tuple[str, str, str]:
    """Read the sibling H3 Promptor provider only as a DGX compatibility fallback.

    The new node prefers explicit EZ_H3_DIRECTOR_* / EZ_LLM_* environment
    variables.  On the dedicated H3 runtime, the existing Promptor config is
    the already-deployed secret store; reading it in memory avoids copying a
    key into a workflow, systemd unit, or repository.
    """
    candidates = []
    configured = str(os.environ.get("EZ_H3_DIRECTOR_PROMPTOR_CONFIG") or "").strip()
    if configured:
        candidates.append(Path(configured))
    candidates.append(Path(__file__).resolve().parent.parent / "ComfyUI-MiniMax-H3-Promptor" / "config.json")
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            defaults = data.get("defaults") if isinstance(data, dict) else {}
            providers = data.get("providers") if isinstance(data, dict) else {}
            defaults = defaults if isinstance(defaults, dict) else {}
            providers = providers if isinstance(providers, dict) else {}
            provider_id = defaults.get("vision_provider") or defaults.get("promptor_provider")
            provider = providers.get(provider_id, {}) if provider_id else {}
            provider = provider if isinstance(provider, dict) else {}
            base_url = str(provider.get("api_base") or "").strip()
            model = str(provider.get("model") or "").strip()
            api_key = str(provider.get("api_key") or "").strip()
            if base_url or model or api_key:
                return base_url, model, api_key
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return "", "", ""


def _provider_config() -> tuple[str, str, str, float]:
    legacy_base, legacy_model, legacy_key = _legacy_promptor_provider_config()
    model = str(os.environ.get("EZ_H3_DIRECTOR_MODEL") or os.environ.get("EZ_LLM_MODEL") or legacy_model or "qwen38").strip()
    api_key = str(os.environ.get("EZ_H3_DIRECTOR_API_KEY") or os.environ.get("EZ_LLM_API_KEY") or legacy_key or "").strip()
    try:
        timeout = float(
            os.environ.get("EZ_H3_DIRECTOR_TIMEOUT")
            or os.environ.get("EZ_PROMPT_STRATEGY_H3_LLM_TIMEOUT")
            or "300"
        )
    except (TypeError, ValueError):
        timeout = 300.0
    return _api_url(), model, api_key, max(1.0, min(timeout, 1800.0))


def _chat_json(messages: list[dict[str, Any]], *, temperature: float, max_tokens: int) -> dict[str, Any]:
    endpoint, model, api_key, timeout = _provider_config()
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens),
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {"type": "json_object"},
    }

    def request(body: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            message = raw.lower()
            if "response_format" in body and any(token in message for token in ("unsupported", "unknown", "invalid", "not permitted")):
                fallback = dict(body)
                fallback.pop("response_format", None)
                return request(fallback)
            if "chat_template_kwargs" in body and any(token in message for token in ("unsupported", "unknown", "unexpected", "not permitted")):
                fallback = dict(body)
                fallback.pop("chat_template_kwargs", None)
                return request(fallback)
            raise H3ContractError(f"H3 director provider HTTP {exc.code}: {raw[:240]}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise H3ContractError(f"H3 director provider unavailable: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise H3ContractError("H3 director provider returned invalid JSON") from exc

    response = request(payload)
    try:
        content = response["choices"][0]["message"].get("content")
    except (KeyError, IndexError, TypeError) as exc:
        raise H3ContractError("H3 director provider response has no assistant content") from exc
    if not str(content or "").strip():
        raise H3ContractError("H3 director provider returned empty content")
    content_text = str(content).strip()
    try:
        return json_object_from_text(content_text)
    except H3ContractError as exc:
        lowered = content_text.lower()
        refusal_markers = (
            "i can't help",
            "i cannot help",
            "i can't assist",
            "i cannot assist",
            "unable to assist",
            "无法协助",
            "不能协助",
            "无法帮助",
        )
        if any(marker in lowered for marker in refusal_markers):
            if any(marker in lowered for marker in ("explicit nudity", "sexual content", "裸露", "色情")):
                reason = "the reference media was classified as explicit nudity or sexual content"
                action = "Replace it with non-explicit, fully clothed reference media or revise the requested shot."
            else:
                reason = "the reference media or requested content was rejected by the provider policy"
                action = "Replace the rejected reference media or revise the request."
            raise H3ProviderRefusalError(
                f"H3 director provider refused the visual request because {reason}. {action}"
            ) from exc
        finish_reason = ""
        try:
            finish_reason = str(response["choices"][0].get("finish_reason") or "").strip()
        except (KeyError, IndexError, TypeError):
            pass
        suffix = f" (finish_reason={finish_reason})" if finish_reason else ""
        raise H3ContractError(f"H3 director provider returned non-JSON assistant content{suffix}") from exc


def _visual_reference_repair_messages(
    messages: list[dict[str, Any]],
    image_count: int,
) -> list[dict[str, Any]]:
    """Build a second, narrow multimodal pass for a missing reference array.

    The first pass is responsible for the full H3 rewrite.  Qwen3.6 can
    complete that rewrite while dropping the bookkeeping array, so the repair
    pass asks only for visual coverage.  It keeps the original image blocks and
    still fails closed if the model cannot acknowledge every image.
    """
    labels = ", ".join(f"@图{index}" for index in range(1, image_count + 1))
    system = (
        "You are repairing a MiniMax-H3 multimodal JSON response. Re-inspect every "
        "attached image. Return exactly one JSON object with one key, references. "
        f"The references array must contain exactly {image_count} objects, in order, "
        f"for {labels}. Each object must have numeric index, kind=image, label, role, "
        "retention, content, and shots. content must describe only visible pixels. "
        "Never return an empty array, prose, or a keyed object."
    )
    if not messages:
        return [{"role": "system", "content": system}]
    user_message = dict(messages[-1])
    content = user_message.get("content")
    repair_request = {
        "type": "text",
        "text": (
            f"Reference coverage repair: acknowledge every attached image as {labels}. "
            "Return only the references JSON object; do not write the video prompt."
        ),
    }
    if isinstance(content, list):
        user_message["content"] = list(content) + [repair_request]
    else:
        user_message["content"] = f"{content or ''}\n{repair_request['text']}"
    return [{"role": "system", "content": system}, user_message]


def _full_contract_repair_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reissue the complete multimodal JSON contract after malformed output.

    This is intentionally separate from the narrower reference-coverage repair:
    a provider response that is not JSON cannot be normalized or merged, so the
    model must re-emit the full Ref2VA object while retaining the original media
    blocks.
    """
    system = (
        "You are repairing a failed MiniMax-H3 multimodal JSON response. Re-inspect every "
        "attached image and sampled video frame, then return the complete JSON object required "
        "by the original request. Return JSON only, with no markdown, explanation, refusal prose, "
        "or code fence. Include mode, references, prompt_sections, final_prompt, "
        "endpoint_recommendation, and llm_notes. For every attached image emit exactly one "
        "numeric references item with kind=image, label, role, retention, content, and shots. "
        "Preserve the original user intent while following the six Ref2VA sections and stable "
        "@ reference labels."
    )
    if not messages:
        return [{"role": "system", "content": system}]
    user_message = dict(messages[-1])
    content = user_message.get("content")
    repair_request = {
        "type": "text",
        "text": (
            "The previous assistant response was not parseable JSON. Reissue the complete "
            "response now. Output only one valid JSON object and keep all attached media blocks."
        ),
    }
    if isinstance(content, list):
        user_message["content"] = list(content) + [repair_request]
    else:
        user_message["content"] = f"{content or ''}\n{repair_request['text']}"
    return [{"role": "system", "content": system}, user_message]


def _merge_visual_reference_repair(primary: dict[str, Any], repair: dict[str, Any]) -> dict[str, Any]:
    """Keep the first rewrite and replace only its provider reference array."""
    merged = dict(primary or {})
    if isinstance(repair, dict) and repair.get("references") is not None:
        merged["references"] = repair.get("references")
    for key in ("mode", "prompt_sections", "sections", "final_prompt"):
        if not merged.get(key) and isinstance(repair, dict) and repair.get(key):
            merged[key] = repair[key]
    return merged


def _normalize_with_visual_retry(
    data: dict[str, Any],
    *,
    messages: list[dict[str, Any]],
    prompt: str,
    mode: str,
    duration: float,
    counts: Any,
    audio_mode: str,
    creative_profile: str = "auto",
) -> dict[str, Any]:
    """Normalize once, then repair only missing visual coverage."""
    try:
        return normalize_result(
            data,
            prompt=prompt,
            mode=mode,
            duration=duration,
            counts=counts,
            audio_mode=audio_mode,
            creative_profile=creative_profile,
        )
    except H3VisionCoverageError as first_error:
        if not counts.images:
            raise
        try:
            repair = _chat_json(
                _visual_reference_repair_messages(messages, counts.images),
                temperature=0.0,
                max_tokens=max(512, min(1200, int(counts.images) * 220 + 260)),
            )
        except H3ProviderRefusalError:
            raise
        except H3ContractError as repair_error:
            raise H3VisionCoverageError(
                f"{first_error}; visual coverage repair failed: {repair_error}"
            ) from repair_error
        try:
            return normalize_result(
                _merge_visual_reference_repair(data, repair),
                prompt=prompt,
                mode=mode,
                duration=duration,
                counts=counts,
                audio_mode=audio_mode,
                creative_profile=creative_profile,
            )
        except H3VisionCoverageError as final_error:
            raise H3VisionCoverageError(
                f"H3 visual coverage incomplete after contract repair: {final_error}"
            ) from final_error


def _is_malformed_json_error(error: H3ContractError) -> bool:
    message = str(error)
    return "non-JSON assistant content" in message or "malformed JSON" in message


def _cache_key(
    prompt: str,
    mode: str,
    duration: float,
    audio_mode: str,
    counts: Any,
    media_digest: str,
    creative_profile: str = "h3_prompt_writing",
) -> str:
    payload = json.dumps(
        {
            "prompt": prompt,
            "mode": mode,
            "duration": duration,
            "audio_mode": audio_mode,
            "creative_profile": creative_profile,
            "counts": counts.__dict__,
            "media": media_digest,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cached(key: str) -> dict[str, Any] | None:
    with _CACHE_LOCK:
        value = _CACHE.get(key)
        if value is None:
            return None
        _CACHE.move_to_end(key)
        return json.loads(json.dumps(value, ensure_ascii=False))


def _store_cache(key: str, value: dict[str, Any]) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = json.loads(json.dumps(value, ensure_ascii=False))
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


class EZ_H3_MultimodalPromptDirector:
    """Generate an official H3 prompt from text plus up to 9/3/3 references."""

    @classmethod
    def INPUT_TYPES(cls):
        required = {
            "creative_brief": ("STRING", {"multiline": True, "default": "Describe the target video."}),
            "task_mode": (list(("Auto", "T2VA", "I2VA", "FL2VA", "L2VA", "Ref2VA")), {"default": "Auto"}),
            "duration": ("FLOAT", {"default": 5.0, "min": 1.0, "max": 15.0, "step": 0.5}),
            "audio_mode": (list(("native", "ambient_only", "silent")), {"default": "native"}),
            "temperature": ("FLOAT", {"default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05}),
            "max_tokens": ("INT", {"default": 4096, "min": 256, "max": 8192, "step": 1}),
        }
        optional: dict[str, Any] = {}
        for index in range(1, MAX_IMAGES + 1):
            optional[f"image_{index}"] = ("IMAGE",)
        for index in range(1, MAX_VIDEOS + 1):
            # VHS_LoadVideo exposes sampled frames as IMAGE. The actual video
            # tensor remains connected to MiniMaxH3ReferenceToVideo separately.
            optional[f"video_{index}"] = ("IMAGE",)
        for index in range(1, MAX_AUDIOS + 1):
            optional[f"audio_{index}"] = ("AUDIO",)
        # Optional keeps existing saved ComfyUI graphs valid while enabling the
        # upstream style-specific skills for new graphs.
        optional["creative_profile"] = (list(PROFILE_IDS), {"default": "auto"})
        return {"required": required, "optional": optional}

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("prompt_h3", "prompt_user", "vision_context", "reference_manifest", "mode", "endpoint")
    FUNCTION = "direct"
    CATEGORY = "EZ-ComfyUI/MiniMax H3"

    def direct(
        self,
        creative_brief: str,
        task_mode: str,
        duration: float,
        audio_mode: str,
        temperature: float,
        max_tokens: int,
        **kwargs: Any,
    ):
        prompt = normalize_user_reference_aliases(str(creative_brief or "").strip())
        if not prompt:
            raise H3ContractError("creative_brief is required")
        creative_profile = resolve_skill_profile(kwargs.get("creative_profile", "auto"), prompt)
        images = [kwargs.get(f"image_{index}") for index in range(1, MAX_IMAGES + 1)]
        videos = [kwargs.get(f"video_{index}") for index in range(1, MAX_VIDEOS + 1)]
        audios = [kwargs.get(f"audio_{index}") for index in range(1, MAX_AUDIOS + 1)]
        counts = media_counts(images, videos, audios)
        mode = resolve_mode(task_mode, counts)
        if audio_mode not in ("native", "ambient_only", "silent"):
            raise H3ContractError(f"Unsupported audio mode: {audio_mode}")

        video_samples: list[list[Any]] = [_sample_video(value) for value in videos if value is not None]
        video_frame_counts = [len(_as_frames(value)) for value in videos if value is not None]
        manifest = build_manifest(counts, video_frame_counts=video_frame_counts)
        image_blocks: list[dict[str, Any]] = []
        media_digest_parts: list[str] = []
        for index, image in enumerate(images, 1):
            if image is None:
                continue
            data_url = _image_data_url(_first_frame(image))
            image_blocks.extend([
                {"type": "text", "text": f"Attached reference @图{index}. Inspect this complete image before writing visual facts."},
                {"type": "image_url", "image_url": {"url": data_url}},
            ])
            media_digest_parts.append(
                f"image:{index}:{hashlib.sha256(data_url.encode('ascii')).hexdigest()}"
            )
        for video_index, samples in enumerate(video_samples, 1):
            for frame_index, frame in enumerate(samples, 1):
                data_url = _image_data_url(_first_frame(frame))
                image_blocks.extend([
                    {"type": "text", "text": f"Attached sampled frame {frame_index} from reference @视频{video_index}. Use it only as evidence of the supplied video's visual/motion context."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ])
                media_digest_parts.append(
                    f"video:{video_index}:{frame_index}:{hashlib.sha256(data_url.encode('ascii')).hexdigest()}"
                )

        user_payload = {
            "creative_brief": prompt,
            "mode": mode,
            "endpoint": endpoint_for_mode(mode),
            "duration_seconds": float(duration),
            "audio_mode": audio_mode,
            "creative_skill_profile": creative_profile,
            "creative_skill_contract": profile_contract(
                creative_profile,
                duration_seconds=float(duration),
                audio_mode=audio_mode,
                media_counts={
                    "images": counts.images,
                    "videos": counts.videos,
                    "audios": counts.audios,
                },
            ),
            "reference_manifest": manifest,
            "official_skill": "MiniMax-H3/skills/h3-prompt-writing",
            "output_contract": "Use @ labels in JSON; the node compiles them to native H3 labels after validation.",
        }
        messages = [
            {"role": "system", "content": system_prompt(
                creative_profile,
                duration_seconds=float(duration),
                audio_mode=audio_mode,
                counts=counts,
            )},
            {"role": "user", "content": [{"type": "text", "text": json.dumps(user_payload, ensure_ascii=False)}] + image_blocks},
        ]
        digest = "|".join(media_digest_parts)
        key = _cache_key(prompt, mode, float(duration), audio_mode, counts, digest, creative_profile)
        result = _cached(key)
        if result is None:
            if counts.has_visual or counts.audios:
                try:
                    data = _chat_json(messages, temperature=float(temperature), max_tokens=int(max_tokens))
                except H3ProviderRefusalError:
                    raise
                except H3ContractError as first_error:
                    if not _is_malformed_json_error(first_error):
                        raise
                    try:
                        data = _chat_json(
                            _full_contract_repair_messages(messages),
                            temperature=0.0,
                            max_tokens=max(2400, int(max_tokens)),
                        )
                    except H3ProviderRefusalError:
                        raise
                    except H3ContractError as repair_error:
                        raise H3ContractError(
                            f"{first_error}; full JSON contract repair failed: {repair_error}"
                        ) from repair_error
                result = _normalize_with_visual_retry(
                    data,
                    messages=messages,
                    prompt=prompt,
                    mode=mode,
                    duration=float(duration),
                    counts=counts,
                    audio_mode=audio_mode,
                    creative_profile=creative_profile,
                )
            else:
                try:
                    data = _chat_json(messages, temperature=float(temperature), max_tokens=int(max_tokens))
                    result = normalize_result(
                        data,
                        prompt=prompt,
                        mode=mode,
                        duration=float(duration),
                        counts=counts,
                        audio_mode=audio_mode,
                        creative_profile=creative_profile,
                    )
                except H3ContractError:
                    if os.environ.get("EZ_H3_DIRECTOR_TEXT_FALLBACK", "1").strip().lower() not in {"1", "true", "yes"}:
                        raise
                    result = deterministic_result(
                        prompt,
                        mode,
                        float(duration),
                        counts,
                        audio_mode,
                        creative_profile,
                    )
            _store_cache(key, result)

        vision_context = dict(result["vision_context"])
        vision_context["provider"] = os.environ.get("EZ_H3_DIRECTOR_MODEL") or os.environ.get("EZ_LLM_MODEL") or "qwen38"
        vision_context["sampled_video_frames"] = video_frame_counts
        return (
            result["prompt_h3"],
            result["prompt_user"],
            json.dumps(vision_context, ensure_ascii=False, indent=2),
            json.dumps(manifest, ensure_ascii=False, indent=2),
            result["mode"],
            result["endpoint"],
        )


class EZ_H3_FinalPromptCapture:
    """Expose the H3 prompt as a ComfyUI output for history inspection."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"default": "", "multiline": True, "forceInput": True}),
            }
        }

    RETURN_TYPES = ()
    FUNCTION = "capture"
    OUTPUT_NODE = True
    CATEGORY = "EZ-ComfyUI/MiniMax H3"

    def capture(self, prompt: str):
        return {"ui": {"text": [str(prompt or "")]}}


NODE_CLASS_MAPPINGS = {
    "EZ_H3_MultimodalPromptDirector": EZ_H3_MultimodalPromptDirector,
    "EZ_H3_FinalPromptCapture": EZ_H3_FinalPromptCapture,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "EZ_H3_MultimodalPromptDirector": "EZ H3 Multimodal Prompt Director (9/3/3)",
    "EZ_H3_FinalPromptCapture": "EZ H3 Final Prompt Capture",
}
