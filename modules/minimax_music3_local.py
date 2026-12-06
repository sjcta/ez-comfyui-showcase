"""MiniMax Music3 workflow contract.

The card is submitted to ComfyUI using the official Music3 node graph.  The
legacy audio.cpp helpers remain in this module for rollback compatibility, but
new requests must go through :func:`prepare_comfy_workflow`.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from typing import Any


WORKFLOW_FILENAME = "minimax_music3_local.json"
MODEL_ID = "minimax-music3-bf16"
DEFAULT_PORT = 18215
MIN_DURATION_SECONDS = 10.0
MAX_DURATION_SECONDS = 300.0
DEFAULT_DURATION_SECONDS = 60.0
REQUEST_TIMEOUT_SECONDS = 2 * 60 * 60
INSTRUMENTAL_TAG_SECONDS = 1.75
OUTPUT_FORMATS = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
}

# These are the filenames used by Comfy-Org's official workflow template.  The
# template deliberately uses the ComfyUI-native fp16/INT8/DAV artifacts rather
# than the audio.cpp GGUF package.
COMFY_UNET_NAME = "minimax_music3_dit_fp16.safetensors"
COMFY_CLIP_NAME = "minimax_music3_text_encoder_pruned_int8_convrot.safetensors"
COMFY_VAE_NAME = "minimax_music3_dav.safetensors"
COMFY_INTERMEDIATE_FORMATS = {
    "mp3": {"format": "mp3", "format.quality": "320k"},
    "flac": {"format": "flac"},
}
COMFY_NODE_IDS = {
    "unet": "6",
    "text_encoder": "3",
    "vae": "7",
    "encode": "13",
    "negative": "10",
    "latent": "15",
    "sampler": "9",
    "decode": "12",
    "decode_tiled": "42",
    "switch": "43",
    "save": "35",
}


def is_music3_workflow(value: str) -> bool:
    return str(value or "").replace("\\", "/").rsplit("/", 1)[-1] == WORKFLOW_FILENAME


def field_value(fields: dict[str, Any] | None, suffix: str, default: Any = "") -> Any:
    wanted = "::" + str(suffix or "").lstrip(":")
    for key, value in (fields or {}).items():
        if str(key).endswith(wanted):
            return value
    return default


def instrumental_lyrics(duration_seconds: float) -> str:
    """Build enough instrumental sections for Music3's AR stage to continue.

    ``duration_sec`` is only an upper frame budget in audio.cpp.  Music3 also
    stops when its lyrics/section stream ends, so one ``[instrumental]`` tag
    routinely produces a short track.  Repeating the tag gives the model a
    section stream sized to the requested duration while keeping it lyric-free.
    """
    count = max(6, int(math.ceil(float(duration_seconds) / INSTRUMENTAL_TAG_SECONDS)))
    return "\n".join("[instrumental]" for _ in range(count))


def normalize_request(fields: dict[str, Any] | None, seed: int) -> dict[str, Any]:
    fields = fields or {}
    description = str(field_value(fields, "music_description", fields.get("__user_prompt", "")) or "").strip()
    vocal_mode = str(field_value(fields, "vocal_mode", "vocal") or "vocal").strip().lower()
    if vocal_mode not in {"vocal", "instrumental"}:
        raise ValueError("作品类型必须是有人声或纯音乐")
    lyrics = str(field_value(fields, "lyrics", "") or "").strip()
    if not description:
        raise ValueError("请填写音乐描述")
    rights_value = field_value(fields, "rights_confirmed", False)
    rights_confirmed = rights_value is True or str(rights_value).strip().lower() in {"1", "true", "yes", "on"}
    if not rights_confirmed:
        raise ValueError("请确认拥有歌词、声音身份和相关素材的合法使用权")
    try:
        duration = float(field_value(fields, "duration_seconds", DEFAULT_DURATION_SECONDS))
    except (TypeError, ValueError):
        duration = DEFAULT_DURATION_SECONDS
    duration = max(MIN_DURATION_SECONDS, min(MAX_DURATION_SECONDS, duration))
    if vocal_mode == "instrumental":
        lyrics = instrumental_lyrics(duration)
        description = (
            "Instrumental only. No vocals, no singing, no spoken words, no choir, "
            "no vocal chops.\n"
            f"{description}\n"
            f"Create a complete instrumental arrangement for approximately {duration:g} seconds "
            "and sustain the music until the requested duration."
        )
    elif not lyrics:
        raise ValueError("有人声模式请填写歌词")
    output_format = str(field_value(fields, "output_format", "mp3") or "mp3").strip().lower()
    if output_format not in OUTPUT_FORMATS:
        raise ValueError("输出格式仅支持 WAV、MP3 或 OGG")
    return {
        "model": MODEL_ID,
        "input": lyrics,
        "instructions": description,
        "response_format": output_format,
        "seed": int(seed) % (2**32),
        "audio_duration": round(duration, 3),
        "vocal_mode": vocal_mode,
        "rights_confirmed": True,
        "stream": False,
    }


def normalize_comfy_request(fields: dict[str, Any] | None, seed: int) -> dict[str, Any]:
    """Normalize the card fields into the official ComfyUI node contract."""
    payload = normalize_request(fields, seed)
    output_format = str(payload["response_format"]).lower()
    # SaveAudioAdvanced in the official graph supports FLAC/MP3/Opus.  WAV and
    # OGG are exported by the app-side postprocessor from the lossless FLAC
    # intermediate, so the user's selected format is still honoured exactly.
    intermediate = COMFY_INTERMEDIATE_FORMATS.get(output_format, {"format": "flac"})
    return {
        "caption": payload["instructions"],
        "lyrics": payload["input"],
        "max_duration": payload["audio_duration"],
        "seed": payload["seed"],
        "output_format": output_format,
        "save_format": dict(intermediate),
        "vocal_mode": payload["vocal_mode"],
        "rights_confirmed": True,
    }


def prepare_comfy_workflow(
    workflow: dict[str, Any], fields: dict[str, Any] | None, seed: int
) -> dict[str, Any]:
    """Apply Music3 card fields to an API-format official ComfyUI graph.

    This function mutates ``workflow`` in place and returns the normalized
    values for logging/tests.  Keeping the mapping here prevents the generic
    ``nid::field`` injector from silently dropping the card's semantic fields.
    """
    if not isinstance(workflow, dict):
        raise ValueError("MiniMax-Music3 workflow 必须是 API 格式 JSON")
    payload = normalize_comfy_request(fields, seed)
    ids = COMFY_NODE_IDS

    def inputs(node_id: str) -> dict[str, Any]:
        node = workflow.get(node_id)
        if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
            raise ValueError(f"MiniMax-Music3 workflow 缺少节点 {node_id}")
        return node["inputs"]

    inputs(ids["unet"])["unet_name"] = COMFY_UNET_NAME
    inputs(ids["unet"])["weight_dtype"] = "default"
    inputs(ids["text_encoder"])["clip_name"] = COMFY_CLIP_NAME
    inputs(ids["text_encoder"])["type"] = "minimax"
    inputs(ids["text_encoder"])["device"] = "default"
    inputs(ids["vae"])["vae_name"] = COMFY_VAE_NAME
    encode = inputs(ids["encode"])
    encode.update(
        {
            "caption": payload["caption"],
            "lyrics": payload["lyrics"],
            "seed": payload["seed"],
            "max_duration": payload["max_duration"],
            "cfg_scale": 1.7,
            "top_k": 50,
        }
    )
    sampler = inputs(ids["sampler"])
    sampler.update(
        {
            "seed": payload["seed"],
            "steps": 30,
            "cfg": 1.7,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1.0,
        }
    )
    inputs(ids["latent"]).update({"batch_size": 1})
    inputs(ids["decode_tiled"]).update({"tile_size": 1536, "overlap": 64})
    # The official graph exposes tiled decode as an optional switch.  Keep the
    # normal decoder as the default for short tracks and predictable latency.
    inputs(ids["switch"])["switch"] = False
    save = inputs(ids["save"])
    save["filename_prefix"] = "audio/audio_minimax_music3"
    save.pop("format.quality", None)
    save.update(payload["save_format"])
    return payload


def check_comfy_runtime_object_info(object_info: dict[str, Any] | None) -> None:
    """Fail closed when the selected ComfyUI instance cannot run Music3."""
    info = object_info if isinstance(object_info, dict) else {}
    required_nodes = {
        "MiniMaxMusic3TextEncode",
        "EmptyMiniMaxMusic3LatentAudio",
        "VAEDecodeAudio",
        "SaveAudioAdvanced",
    }
    missing_nodes = sorted(node for node in required_nodes if node not in info)
    if missing_nodes:
        raise RuntimeError(
            "当前 ComfyUI 未安装 MiniMax-Music3 节点（缺少 "
            + ", ".join(missing_nodes)
            + "），请使用 ComfyUI v0.33.3+ 并安装官方模型包"
        )
    model_checks = {
        "UNETLoader": COMFY_UNET_NAME,
        "CLIPLoader": COMFY_CLIP_NAME,
        "VAELoader": COMFY_VAE_NAME,
    }
    missing_models: list[str] = []
    for node_name, expected in model_checks.items():
        node_info = info.get(node_name) or {}
        required = ((node_info.get("input") or {}).get("required") or {}) if isinstance(node_info, dict) else {}
        options: list[Any] = []
        for value in required.values():
            if isinstance(value, list) and value and isinstance(value[0], list):
                options.extend(value[0])
        if options and expected not in options:
            missing_models.append(expected)
    if missing_models:
        raise RuntimeError("当前 ComfyUI 缺少 MiniMax-Music3 模型文件：" + ", ".join(missing_models))


def validate_audio(content: bytes, output_format: str) -> None:
    output_format = str(output_format or "").lower()
    valid = False
    if output_format == "wav":
        valid = len(content or b"") >= 44 and content[:4] == b"RIFF" and content[8:12] == b"WAVE"
    elif output_format == "mp3":
        valid = len(content or b"") >= 4 and (
            content[:3] == b"ID3" or (content[0] == 0xFF and (content[1] & 0xE0) == 0xE0)
        )
    elif output_format == "ogg":
        valid = len(content or b"") >= 4 and content[:4] == b"OggS"
    if not valid:
        detail = bytes(content or b"")[:300].decode("utf-8", "replace").strip()
        raise RuntimeError(
            f"Music3 本地服务没有返回有效 {output_format.upper() or '音频'}"
            f"{': ' + detail if detail else ''}"
        )


def validate_wav(content: bytes) -> None:
    validate_audio(content, "wav")


def generate_audio(url: str, payload: dict[str, Any], timeout: float = REQUEST_TIMEOUT_SECONDS) -> bytes:
    request = urllib.request.Request(
        url.rstrip("/") + "/v1/audio/speech",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace").strip()
        raise RuntimeError(f"Music3 本地服务返回 HTTP {exc.code}: {detail[:500]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接 Music3 本地服务: {exc.reason}") from exc
    validate_audio(content, str(payload.get("response_format") or "wav"))
    return content


generate_wav = generate_audio
