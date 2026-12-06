"""MiniMax-H3 specific workflow helpers.

These operate on a ComfyUI API-format workflow dict (node_id -> node) and are
safe to call for any workflow: they no-op unless an H3 conditioning node is
present.
"""

# Official structured-audio markers (verbatim from MiniMax-AI/MiniMax-H3
# reference prompt guide). ``non_diegetic_music: N/A`` disables the
# audience-only score; ``overall_soundscape: N/A`` additionally drops ambience.
_H3_AUDIO_SECTIONS = {
    "ambient_only": "non_diegetic_music: N/A",
    "silent": "overall_soundscape: N/A\nnon_diegetic_music: N/A",
}

# The official multishot pack derives a chain from roughly 10-second windows.
# Its own guidance says to keep a take to about four windows because texture
# ratcheting becomes visible on longer chains.  243 frames at 24 fps with the
# 22-frame overlap delivers 906 frames = 37.75 seconds for four windows, so
# 37.75 seconds is the safe product cap.
H3_MULTISHOT_WORKFLOW_NAMES = frozenset()
H3_MULTISHOT_MAX_TOTAL_SECONDS = 37.75
H3_MULTISHOT_MIN_TOTAL_SECONDS = 5.0
H3_MULTISHOT_SAMPLER_CLASSES = frozenset({"H3MultishotSampler", "H3MultishotMemorySampler"})
H3_ADD_GUIDE_WORKFLOW_NAMES = frozenset(
    {
        "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json",
        "mmx-h3-add-T8-fl2va-ref2va-lora-4step.json",
        "mmx-h3-add-T8-fl2va-ref2va-ess-20step.json",
        "mmx-h3-add-T8-hybrid-lora-4step.json",
        "mmx-h3-add-T8-hybrid-lora-8step.json",
        "mmx-h3-add-T8-hybrid-ess-20step.json",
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
)
# Each AddGuide continuation remains one native H3 segment. Longer deliverables
# are assembled by chaining independently sampled segments, so do not ask one
# H3 latent to exceed the documented approximately 15-second trained range.
H3_ADD_GUIDE_SEGMENT_MAX_SECONDS = 15.0
# Story paragraphs are capped at 60 seconds, but do not need to fill 60
# seconds. Five-second increments allow natural scene-sized paragraphs such
# as the 45-second opening scene.
H3_ADD_GUIDE_DURATION_PRESETS = tuple(range(5, 61, 5))
H3_ADD_GUIDE_MAX_SECONDS = float(max(H3_ADD_GUIDE_DURATION_PRESETS))
H3_ADD_GUIDE_FPS = 24
H3_ADD_GUIDE_GUIDE_FRAMES = 39
H3_ADD_GUIDE_GUIDE_SECONDS = H3_ADD_GUIDE_GUIDE_FRAMES / H3_ADD_GUIDE_FPS
# 15 seconds maps to 362 frames on H3's 17k+5 grid. Continuation stages
# spend the opening guide window on overlap, so only the remainder is new.
H3_ADD_GUIDE_NATIVE_MAX_FRAMES = 362
H3_LBH_UPSCALE_WORKFLOW_NAMES = frozenset(
    {"mmx_h3_triple_accel_ez_h3_director_ref2va.json"}
)
H3_LBH_UPSCALE_ALLOWED_SCALES = (1.5, 2.0, 2.5)
# Full-size shape smokes establish separate safe envelopes: 1.5x at the 0.4MP
# 15-second portrait shape completed as 704x1264 / 362 frames; the full 2x
# 864x480 -> 1728x960 / 124-frame run peaked near the 115G cgroup ceiling.
# Keep the stricter envelope for 2x/2.5x until those long shapes are verified.
H3_LBH_UPSCALE_MAX_PIXEL_FRAMES_BY_SCALE = {
    1.5: 330_000_000,
    2.0: 210_000_000,
    2.5: 210_000_000,
}
H3_LBH_UPSCALE_DURATION_PRESETS = (5, 10, 15)


def _h3_lbh_upscale_max_safe_seconds(
    out_width: int,
    out_height: int,
    max_pixel_frames: int,
) -> int:
    """Return the longest whole-second H3 duration inside the verified budget."""
    for seconds in range(15, 0, -1):
        if out_width * out_height * _h3_seconds_to_frames(seconds) <= max_pixel_frames:
            return seconds
    return 0


def _h3_multishot_sampler_id(wf: dict):
    for nid, node in (wf or {}).items():
        if isinstance(node, dict) and node.get("class_type") in H3_MULTISHOT_SAMPLER_CLASSES:
            return nid
    return None


def _h3_multishot_control_id(wf: dict):
    for nid, node in (wf or {}).items():
        if isinstance(node, dict) and node.get("class_type") == "H3StudioControls":
            return nid
    return None


def is_h3_multishot_workflow(wf: dict, workflow_name: str | None = None) -> bool:
    """Return whether a workflow uses the official H3 multishot sampler."""
    if str(workflow_name or "").rsplit("/", 1)[-1] in H3_MULTISHOT_WORKFLOW_NAMES:
        return True
    return _h3_multishot_sampler_id(wf) is not None


def _h3_multishot_duration(wf: dict, field_values: dict) -> float:
    raw = _h3_field_value(field_values, "take_seconds", None)
    if raw in (None, ""):
        raw = _h3_field_value(field_values, "__duration_seconds", None)
    if raw in (None, ""):
        control_id = _h3_multishot_control_id(wf)
        raw = ((wf.get(control_id) or {}).get("inputs") or {}).get("take_seconds", 30.0)
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("MiniMax-H3 Multishot 总时长必须是数字") from exc


def validate_h3_multishot_total_duration(
    wf: dict,
    field_values: dict | None = None,
    workflow_name: str | None = None,
) -> float | None:
    """Fail closed when a multishot request exceeds the official chain budget."""
    if not is_h3_multishot_workflow(wf, workflow_name):
        return None
    seconds = _h3_multishot_duration(wf, field_values or {})
    if not H3_MULTISHOT_MIN_TOTAL_SECONDS <= seconds <= H3_MULTISHOT_MAX_TOTAL_SECONDS:
        raise ValueError(
            "MiniMax-H3 Multishot 总时长必须在 "
            f"{H3_MULTISHOT_MIN_TOTAL_SECONDS:g}~{H3_MULTISHOT_MAX_TOTAL_SECONDS:g} 秒内"
        )
    return seconds

def _h3_reference_node_id(wf: dict):
    """Return the node id of either official MiniMax-H3 video conditioning node."""
    for nid, node in wf.items():
        if isinstance(node, dict) and node.get("class_type") in {
            "MiniMaxH3ReferenceToVideo",
            "MiniMaxH3ImageToVideo",
            "MiniMaxH3AudioConditioningT8",
        }:
            return nid
    return None


def _fastvideo_inference_args_node_id(wf: dict):
    """Return FastVideo's linked ``InferenceArgs`` node when present."""
    has_video_generator = any(
        isinstance(node, dict) and node.get("class_type") == "VideoGenerator"
        for node in (wf or {}).values()
    )
    if not has_video_generator:
        return None
    for nid, node in (wf or {}).items():
        if (
            isinstance(node, dict)
            and node.get("class_type") == "InferenceArgs"
            and "num_frames" in (node.get("inputs") or {})
        ):
            return nid
    for node in (wf or {}).values():
        if not isinstance(node, dict) or node.get("class_type") != "VideoGenerator":
            continue
        link = (node.get("inputs") or {}).get("inference_args")
        if isinstance(link, (list, tuple)) and link:
            target = (wf or {}).get(str(link[0]))
            if isinstance(target, dict) and target.get("class_type") == "InferenceArgs":
                return str(link[0])
    return None


def _h3_field_value(field_values: dict, field_name: str, default=""):
    """Read an H3 control by suffix, independent of the workflow node id.

    Older H3 cards use node 20 for custom controls while the triple-accel
    card uses node 136. These values are workflow controls, so their node
    prefix must not decide whether the runtime mutator sees them.
    """
    values = field_values or {}
    if field_name in values:
        return values.get(field_name, default)
    suffix = "::" + field_name
    for key, value in values.items():
        if str(key).endswith(suffix):
            return value
    return default


def apply_h3_latent_upscale_scale(
    wf: dict,
    field_values: dict,
    workflow_name: str | None = None,
) -> float | None:
    """Apply the product scale selector to LBH's learned 3D latent upscaler.

    The UI uses a synthetic ``__`` field so the generic workflow injector does
    not pass a string such as ``2x`` into ComfyUI's FLOAT input.  Keep this
    fail-closed: the shipped checkpoint is only exposed at the three scales we
    have deliberately productized and tested.
    """
    basename = str(workflow_name or "").rsplit("/", 1)[-1]
    upscaler = next(
        (
            node
            for node in (wf or {}).values()
            if isinstance(node, dict)
            and node.get("class_type") == "MinimaxH3LatentUpscaler3D"
        ),
        None,
    )
    if upscaler is None and basename not in H3_LBH_UPSCALE_WORKFLOW_NAMES:
        return None
    if upscaler is None:
        raise ValueError("MiniMax-H3 LBH latent upscaler 节点缺失")

    inputs = upscaler.setdefault("inputs", {})
    raw = _h3_field_value(
        field_values or {},
        "__h3_upscale_scale",
        inputs.get("mode.scale", 2.0),
    )
    if isinstance(raw, str):
        raw = raw.strip().lower()
        if raw.endswith("x"):
            raw = raw[:-1].strip()
    try:
        scale = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("H3 latent 放大倍率必须是 1.5x、2x 或 2.5x") from exc
    if scale not in H3_LBH_UPSCALE_ALLOWED_SCALES:
        raise ValueError("H3 latent 放大倍率必须是 1.5x、2x 或 2.5x")

    inputs["mode"] = "scale by multiplier"
    inputs["mode.scale"] = scale

    width_raw = _h3_field_value(field_values or {}, "width", None)
    height_raw = _h3_field_value(field_values or {}, "height", None)
    seconds_raw = _h3_field_value(field_values or {}, "__duration_seconds", None)
    try:
        width = int(float(width_raw))
        height = int(float(height_raw))
        seconds = float(seconds_raw)
    except (TypeError, ValueError):
        width = height = 0
        seconds = 0.0
    if width > 0 and height > 0 and seconds > 0:
        out_width = max(32, int(round((width * scale) / 32.0)) * 32)
        out_height = max(32, int(round((height * scale) / 32.0)) * 32)
        pixel_frames = out_width * out_height * _h3_seconds_to_frames(seconds)
        max_pixel_frames = H3_LBH_UPSCALE_MAX_PIXEL_FRAMES_BY_SCALE[scale]
        if pixel_frames > max_pixel_frames:
            max_seconds = _h3_lbh_upscale_max_safe_seconds(
                out_width,
                out_height,
                max_pixel_frames,
            )
            safe_preset = max(
                (value for value in H3_LBH_UPSCALE_DURATION_PRESETS if value <= max_seconds),
                default=None,
            )
            if safe_preset is not None:
                duration_guidance = (
                    f"请选择 {safe_preset} 秒预设，或自定义不超过 {max_seconds} 秒"
                )
            elif max_seconds > 0:
                duration_guidance = f"请使用自定义时长且不超过 {max_seconds} 秒"
            else:
                duration_guidance = "请降低基础画质或放大倍率"
            raise ValueError(
                "当前 H3 latent 放大组合超过 DGX 稳定显存预算："
                f"预计 {out_width}x{out_height} / {_h3_seconds_to_frames(seconds)} 帧。"
                f"当前为 {scale:g}x / {seconds:g} 秒，此尺寸最多约 {max_seconds} 秒；"
                f"{duration_guidance}。如需保持当前时长，请使用无放大版本"
            )
    return scale


def _h3_seconds_to_frames(seconds: float) -> int:
    """Official MiniMax-H3 conversion: 24 fps, snapped up to the 17k+5 grid.

    Mirrors the ComfyMathExpression in Comfy-Org/workflow_templates:
        max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17
    """
    base = max(5, round(float(seconds) * 24))
    return int(base + (5 - (base % 17)) % 17)


def h3_addguide_segment_frame_plan(total_seconds: float) -> list[int]:
    """Return exact output-frame contributions for one long-video request."""
    try:
        total = float(total_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("MiniMax-H3 AddGuide 总时长必须是5到60秒之间的5秒整数档位") from exc
    matched = next(
        (float(value) for value in H3_ADD_GUIDE_DURATION_PRESETS if abs(total - value) < 1e-6),
        None,
    )
    if matched is None:
        raise ValueError("MiniMax-H3 AddGuide 总时长必须是5到60秒之间的5秒整数档位")
    remaining = round(matched * H3_ADD_GUIDE_FPS)
    segments: list[int] = []
    first_capacity = round(H3_ADD_GUIDE_SEGMENT_MAX_SECONDS * H3_ADD_GUIDE_FPS)
    continuation_capacity = H3_ADD_GUIDE_NATIVE_MAX_FRAMES - H3_ADD_GUIDE_GUIDE_FRAMES
    first = min(first_capacity, remaining)
    segments.append(first)
    remaining -= first
    while remaining > 0:
        segment = min(continuation_capacity, remaining)
        segments.append(segment)
        remaining -= segment
    return segments


def h3_addguide_segment_plan(total_seconds: float) -> list[float]:
    """Return each segment's new timeline contribution in seconds."""
    return [
        frames / H3_ADD_GUIDE_FPS
        for frames in h3_addguide_segment_frame_plan(total_seconds)
    ]


def apply_h3_duration_to_frames(
    wf: dict,
    field_values: dict,
    workflow_name: str | None = None,
) -> None:
    """Convert the selected duration into the active H3 node's frame count."""
    if is_h3_multishot_workflow(wf):
        seconds = validate_h3_multishot_total_duration(wf, field_values)
        control_id = _h3_multishot_control_id(wf)
        if control_id and seconds is not None:
            wf[control_id].setdefault("inputs", {})["take_seconds"] = seconds
            field_values["__duration_seconds"] = seconds
        return
    basename = str(workflow_name or "").rsplit("/", 1)[-1]
    if basename in H3_ADD_GUIDE_WORKFLOW_NAMES and any(
        isinstance(node, dict)
        and isinstance(node.get("_meta"), dict)
        and node["_meta"].get("h3_addguide_chain_stage")
        for node in (wf or {}).values()
    ):
        # The AddGuide mutator has already assigned each native segment its
        # own 17k+5-aligned frame count. Applying the total duration to the
        # first H3 node here would silently turn a 60-second chain into one
        # unsupported 60-second latent.
        return
    fastvideo_nid = _fastvideo_inference_args_node_id(wf)
    if fastvideo_nid:
        raw = _h3_field_value(field_values, "__duration_seconds")
        if raw in (None, "", "custom"):
            return
        try:
            seconds = max(1.0, min(15.0, float(raw)))
        except (TypeError, ValueError):
            return
        frames = _h3_seconds_to_frames(seconds)
        wf[fastvideo_nid].setdefault("inputs", {})["num_frames"] = frames
        for key in list((field_values or {}).keys()):
            if str(key).endswith("::num_frames"):
                field_values[key] = frames
        return
    nid = _h3_reference_node_id(wf)
    if not nid:
        return
    raw = _h3_field_value(field_values, "__duration_seconds")
    if raw in (None, "", "custom"):
        return
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return
    max_seconds = (
        H3_ADD_GUIDE_MAX_SECONDS
        if basename in H3_ADD_GUIDE_WORKFLOW_NAMES
        else 15.0
    )
    seconds = max(1.0, min(max_seconds, seconds))
    inputs = wf[nid].setdefault("inputs", {})
    length_input = inputs.get("length")
    # The triple-accel template keeps the official 17k+5 expression in the
    # graph: H3 length -> ComfyMathExpression -> PrimitiveFloat(seconds).
    # Update its source value so the graph remains self-consistent instead of
    # replacing the link with a stale literal and leaving dead timing nodes.
    if isinstance(length_input, (list, tuple)) and length_input:
        expression = wf.get(str(length_input[0]))
        expression_inputs = expression.get("inputs", {}) if isinstance(expression, dict) else {}
        duration_link = expression_inputs.get("values.a")
        if isinstance(duration_link, (list, tuple)) and duration_link:
            duration_node = wf.get(str(duration_link[0]))
            if isinstance(duration_node, dict) and duration_node.get("class_type") in {
                "PrimitiveFloat",
                "PrimitiveInt",
            }:
                duration_node.setdefault("inputs", {})["value"] = seconds
                return
    # Older H3 templates expose length as a literal input.
    inputs["length"] = _h3_seconds_to_frames(seconds)


def apply_h3_audio_mode(wf: dict, field_values: dict) -> None:
    """Inject the official structured audio marker into the prompt when the user
    selects a non-native audio mode. Native mode leaves the prompt untouched."""
    mode = str(_h3_field_value(field_values, "__audio_mode") or "").strip().lower()
    multimodal_directors = [
        node
        for node in (wf or {}).values()
        if isinstance(node, dict)
        and node.get("class_type") == "EZ_H3_MultimodalPromptDirector"
    ]
    if multimodal_directors:
        resolved_mode = mode if mode in _H3_AUDIO_SECTIONS else "native"
        for director in multimodal_directors:
            director.setdefault("inputs", {})["audio_mode"] = resolved_mode
        return
    fastvideo_nodes = [
        node
        for node in (wf or {}).values()
        if isinstance(node, dict)
        and node.get("class_type") == "VideoGenerator"
        and "prompt" in (node.get("inputs") or {})
    ]
    if fastvideo_nodes:
        section = _H3_AUDIO_SECTIONS.get(mode)
        if not section:
            return
        marker = section.split("\n", 1)[0]
        for node in fastvideo_nodes:
            inputs = node.setdefault("inputs", {})
            prompt_input = inputs.get("prompt", "")
            prompt_node = None
            prompt_field = "value"
            if isinstance(prompt_input, (list, tuple)) and prompt_input:
                prompt_node = (wf or {}).get(str(prompt_input[0]))
                prompt_inputs = (prompt_node or {}).get("inputs", {})
                for candidate in ("value", "prompt", "text"):
                    if candidate in prompt_inputs:
                        prompt_field = candidate
                        break
                prompt = prompt_inputs.get(prompt_field, "")
            else:
                prompt = prompt_input
            if not isinstance(prompt, str) or marker in prompt:
                continue
            if prompt and not prompt.endswith("\n"):
                prompt += "\n"
            updated_prompt = prompt + section
            if isinstance(prompt_node, dict):
                prompt_node.setdefault("inputs", {})[prompt_field] = updated_prompt
            else:
                inputs["prompt"] = updated_prompt
        return
    if not mode or mode == "native":
        director_id = next(
            (
                nid
                for nid, node in (wf or {}).items()
                if isinstance(node, dict) and node.get("class_type") == "EZ_H3_MultishotPromptDirector"
            ),
            None,
        )
        if director_id:
            wf[director_id].setdefault("inputs", {})["audio_mode"] = "native"
        return
    section = _H3_AUDIO_SECTIONS.get(mode)
    if not section:
        return
    director_id = next(
        (
            nid
            for nid, node in (wf or {}).items()
            if isinstance(node, dict) and node.get("class_type") == "EZ_H3_MultishotPromptDirector"
        ),
        None,
    )
    if director_id:
        wf[director_id].setdefault("inputs", {})["audio_mode"] = mode
        return
    t8_nodes = [
        node
        for node in (wf or {}).values()
        if isinstance(node, dict)
        and node.get("class_type") == "MiniMaxH3AudioConditioningT8"
    ]
    if len(t8_nodes) > 1:
        for node in t8_nodes:
            inputs = node.setdefault("inputs", {})
            prompt = inputs.get("prompt", "")
            if not isinstance(prompt, str):
                continue
            if section.split("\n", 1)[0] in prompt:
                continue
            if prompt and not prompt.endswith("\n"):
                prompt += "\n"
            inputs["prompt"] = prompt + section
        return
    nid = _h3_reference_node_id(wf)
    if not nid:
        return
    prompt_input = wf[nid]["inputs"].get("prompt", "")
    prompt_node = None
    prompt_field = "value"
    if isinstance(prompt_input, (list, tuple)) and prompt_input:
        prompt_node = wf.get(str(prompt_input[0]))
        prompt_inputs = (prompt_node or {}).get("inputs", {})
        for candidate in ("value", "prompt", "text"):
            if candidate in prompt_inputs:
                prompt_field = candidate
                break
        prompt = prompt_inputs.get(prompt_field, "")
    else:
        prompt = prompt_input
    prompt = prompt if isinstance(prompt, str) else ""
    # Idempotent: never double-inject the same marker.
    if section.split("\n", 1)[0] in prompt:
        return
    if prompt and not prompt.endswith("\n"):
        prompt += "\n"
    updated_prompt = prompt + section
    if isinstance(prompt_node, dict):
        prompt_node.setdefault("inputs", {})[prompt_field] = updated_prompt
    else:
        wf[nid]["inputs"]["prompt"] = updated_prompt
