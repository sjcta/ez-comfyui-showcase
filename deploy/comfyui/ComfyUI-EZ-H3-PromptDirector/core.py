"""Standalone MiniMax-H3 prompt contract used by the EZ custom node.

This module deliberately has no ComfyUI or application-server imports.  It is
the small, portable part of EZ's H3 video-script strategy: resolve the task
mode, keep media labels stable, normalize the official section order, and
fail closed when visual reference coverage is incomplete.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .skill_profiles import (
    PROFILE_IDS,
    profile_contract,
    profile_generation_clause,
    profile_guidance,
    resolve_skill_profile,
)


MAX_IMAGES = 9
MAX_VIDEOS = 3
MAX_AUDIOS = 3
MAX_PROMPT_CHARS = 7000
SUPPORTED_MODES = ("Auto", "T2VA", "I2VA", "FL2VA", "L2VA", "Ref2VA")
SUPPORTED_AUDIO_MODES = ("native", "ambient_only", "silent")


class H3ContractError(ValueError):
    """The request or model output cannot satisfy the H3 contract."""


class H3VisionCoverageError(H3ContractError):
    """The model did not acknowledge every supplied visual reference."""


class H3ProviderRefusalError(H3ContractError):
    """The configured provider declined to process the supplied request."""


@dataclass(frozen=True)
class MediaCounts:
    images: int = 0
    videos: int = 0
    audios: int = 0

    @property
    def has_visual(self) -> bool:
        return bool(self.images or self.videos)

    @property
    def has_any(self) -> bool:
        return bool(self.images or self.videos or self.audios)


def media_counts(images: list[Any], videos: list[Any], audios: list[Any]) -> MediaCounts:
    return MediaCounts(
        images=sum(value is not None for value in images),
        videos=sum(value is not None for value in videos),
        audios=sum(value is not None for value in audios),
    )


def resolve_mode(requested: str, counts: MediaCounts) -> str:
    raw = str(requested or "Auto").strip().lower()
    aliases = {
        "auto": "Auto",
        "t2v": "T2VA",
        "t2va": "T2VA",
        "text": "T2VA",
        "i2v": "I2VA",
        "i2va": "I2VA",
        "image": "I2VA",
        "first_last": "FL2VA",
        "first-last": "FL2VA",
        "fl2v": "FL2VA",
        "fl2va": "FL2VA",
        "l2v": "L2VA",
        "l2va": "L2VA",
        "reference": "Ref2VA",
        "ref2v": "Ref2VA",
        "ref2va": "Ref2VA",
        "r2v": "Ref2VA",
    }
    mode = aliases.get(raw, str(requested or "Auto").strip())
    if mode == "Auto":
        # EZ deliberately does not turn two images into FL2VA implicitly.
        # Keyframe semantics are too important to infer from upload count.
        if not counts.has_any:
            mode = "T2VA"
        elif counts.images == 1 and not counts.videos and not counts.audios:
            mode = "I2VA"
        else:
            mode = "Ref2VA"

    if mode not in SUPPORTED_MODES[1:]:
        raise H3ContractError(f"Unsupported MiniMax-H3 mode: {requested}")
    if mode == "T2VA" and counts.has_any:
        raise H3ContractError("T2VA cannot include reference media")
    if mode in {"I2VA", "L2VA"}:
        if counts.images != 1 or counts.videos or counts.audios:
            raise H3ContractError(f"{mode} requires exactly one image and no video/audio reference")
    if mode == "FL2VA":
        if counts.images != 2 or counts.videos or counts.audios:
            raise H3ContractError("FL2VA requires exactly two images and no video/audio reference")
    if mode == "Ref2VA" and not counts.has_visual:
        raise H3ContractError("Ref2VA requires at least one image or video; audio cannot be the only reference")
    return mode


def endpoint_for_mode(mode: str) -> str:
    if mode == "T2VA":
        return "text-to-video"
    if mode in {"I2VA", "FL2VA", "L2VA"}:
        return "image-to-video"
    return "reference-to-video"


def _clean_text(value: Any, limit: int = 12000) -> str:
    text = re.sub(r"\s+", " ", str(value or "").strip())
    return text[:limit].strip()


def _section_text(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(_clean_text(item, 2400) for item in value if _clean_text(item, 2400))
    return _clean_text(value, 12000)


def _replace_reference_labels(text: str, *, native: bool) -> str:
    value = str(text or "")
    if native:
        value = re.sub(r"@(?:图片|图)\s*(\d+)", r"<Picture \1>", value, flags=re.IGNORECASE)
        value = re.sub(r"@视频\s*(\d+)", r"<Video \1>", value, flags=re.IGNORECASE)
        value = re.sub(r"@音频\s*(\d+)", r"<Audio \1>", value, flags=re.IGNORECASE)
    else:
        value = re.sub(r"<Picture\s+(\d+)>", r"@图\1", value, flags=re.IGNORECASE)
        value = re.sub(r"<Video\s+(\d+)>", r"@视频\1", value, flags=re.IGNORECASE)
        value = re.sub(r"<Audio\s+(\d+)>", r"@音频\1", value, flags=re.IGNORECASE)
    return value.strip()


def normalize_user_reference_aliases(text: str) -> str:
    """Accept the UI-friendly @图片N alias and keep @图N canonical internally."""
    return re.sub(r"@图片\s*(\d+)", r"@图\1", str(text or ""), flags=re.IGNORECASE).strip()


def user_labels(text: str) -> str:
    return _replace_reference_labels(text, native=False)


def native_labels(text: str) -> str:
    return _replace_reference_labels(text, native=True)


def _normalise_first_shot(text: str) -> str:
    return re.sub(
        r"(\[\s*Shot\s+1\s*\])\s*(?:At\s+00:00(?:\.000)?\s*[:,.-]?\s*)?",
        r"\1 ",
        str(text or "").strip(),
        flags=re.IGNORECASE,
    ).strip()


_SHOT_MARKER_RE = re.compile(r"\[\s*Shot\s+(\d+)\s*\]", flags=re.IGNORECASE)
_SHOT_PREFIX_RE = re.compile(
    r"(?i)\[\s*Shot\s+\d+\s*\]"
    r"(?:\s*At\s+\d{1,2}:\d{2}(?:\.\d+)?\s*[,;:]?)?"
    r"(?:\s*(?:from\s+)?\d+(?:\.\d+)?\s*(?:-?to-?|[-–—])\s*"
    r"\d+(?:\.\d+)?\s*(?:seconds?|s|秒)?\s*[,;:]?)?"
)
_CUT_TIME_RE = re.compile(
    r"^\s*At\s+(\d{1,2}):(\d{2}(?:\.\d+)?)",
    flags=re.IGNORECASE,
)
_INLINE_SHOT_RANGE_RE = re.compile(
    r"(?i)(?:Shot|镜头)\s*(\d+)\s*[（(]\s*"
    r"(\d+(?:\.\d+)?)\s*(?:s|秒)?\s*[-–—]\s*"
    r"(\d+(?:\.\d+)?)\s*(?:s|秒)?\s*[)）]\s*[:：]?"
)


def _format_cut_time(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000.0)))
    minutes, remainder = divmod(total_ms, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{whole_seconds:02d}.{millis:03d}"


def _promote_inline_shot_ranges(text: str) -> str:
    """Promote ``Shot 2 (3-7s)`` prose into official bracketed markers.

    Some providers nest a complete second-based storyboard inside one outer
    ``[Shot 1]``. It looks correct to a reader but H3 still sees one official
    shot. Convert only a contiguous, ordered range list and leave ordinary
    prose untouched.
    """
    body = str(text or "").strip()
    matches = list(_INLINE_SHOT_RANGE_RE.finditer(body))
    if len(matches) < 2:
        return body
    ranges: list[tuple[int, float, float]] = []
    for match in matches:
        number = int(match.group(1))
        start = float(match.group(2))
        end = float(match.group(3))
        ranges.append((number, start, end))
    if ranges[0][0] != 1 or abs(ranges[0][1]) > 0.01:
        return body
    for index, (number, start, end) in enumerate(ranges):
        if number != index + 1 or end <= start:
            return body
        if index and abs(ranges[index - 1][2] - start) > 0.05:
            return body
    prefix = body[: matches[0].start()].strip()
    prefix = re.sub(r"(?i)^\[\s*Shot\s+1\s*\]\s*", "", prefix).strip()
    promoted: list[str] = []
    for index, match in enumerate(matches):
        number, start, _end = ranges[index]
        next_start = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        shot_body = body[match.end() : next_start].strip()
        if index == 0 and prefix:
            shot_body = f"{prefix} {shot_body}".strip()
        if number == 1:
            promoted.append(f"[Shot 1] {shot_body}".strip())
        else:
            promoted.append(
                f"[Shot {number}] At {_format_cut_time(start)}, {shot_body}".strip()
            )
    return " ".join(promoted).strip()


def _provider_shot_starts(text: str, markers: list[re.Match[str]]) -> list[float] | None:
    starts = [0.0]
    for marker in markers[1:]:
        match = _CUT_TIME_RE.match(str(text)[marker.end() : marker.end() + 80])
        if not match:
            return None
        starts.append(float(match.group(1)) * 60.0 + float(match.group(2)))
    return starts


def _prompt_shot_starts(prompt: str, shot_count: int) -> list[float] | None:
    ranges: list[tuple[float, float]] = []
    for match in _TIMELINE_BLOCK_RE.finditer(str(prompt or "")):
        try:
            start = match.group("bracket_start") or match.group("plain_start")
            end = match.group("bracket_end") or match.group("plain_end")
            ranges.append((float(start), float(end)))
        except (TypeError, ValueError):
            continue
    if len(ranges) != shot_count:
        return None
    if not ranges or abs(ranges[0][0]) > 0.01:
        return None
    for index in range(1, len(ranges)):
        if abs(ranges[index - 1][1] - ranges[index][0]) > 0.05:
            return None
    return [start for start, _end in ranges]


def _valid_shot_starts(starts: list[float] | None, duration: float, shot_count: int) -> bool:
    if not starts or len(starts) != shot_count or abs(starts[0]) > 0.01:
        return False
    return all(
        0.0 < starts[index] < float(duration)
        and starts[index] > starts[index - 1]
        for index in range(1, len(starts))
    )


def _ensure_second_storyboard(text: str, duration: float, prompt: str = "") -> str:
    """Compile every official H3 shot into one contiguous second interval.

    The upstream syntax intentionally omits ``At 00:00`` on Shot 1. EZ keeps
    that rule while making the interval visible to users and deterministic for
    every creative profile. Provider cut times win; an explicit user timeline
    is the next source; malformed/missing cut times are repaired evenly.
    """
    body = str(text or "").strip()
    total = max(0.01, float(duration))
    markers = list(_SHOT_MARKER_RE.finditer(body))
    if not markers:
        body = f"[Shot 1] {body}".strip()
        markers = list(_SHOT_MARKER_RE.finditer(body))
    shot_count = len(markers)
    starts = _provider_shot_starts(body, markers)
    if not _valid_shot_starts(starts, total, shot_count):
        starts = _prompt_shot_starts(prompt, shot_count)
    if not _valid_shot_starts(starts, total, shot_count):
        starts = [total * index / shot_count for index in range(shot_count)]
    ends = starts[1:] + [total]
    index = 0

    def replacement(_match: re.Match[str]) -> str:
        nonlocal index
        start = starts[index]
        end = ends[index]
        shot_number = index + 1
        index += 1
        if shot_number == 1:
            return f"[Shot 1] From {start:.2f} to {end:.2f} seconds,"
        return (
            f"[Shot {shot_number}] At {_format_cut_time(start)}, "
            f"from {start:.2f} to {end:.2f} seconds,"
        )

    return _SHOT_PREFIX_RE.sub(replacement, body).strip()


_TIMELINE_BLOCK_RE = re.compile(
    # Accept both the documented bracket form and the plain inline form
    # commonly produced by Chinese briefs, such as ``1-8秒: action``.
    r"(?ms)^[ \t]*(?:\[\s*"
    r"(?P<bracket_start>\d+(?:\.\d+)?)\s*[–—-]\s*"
    r"(?P<bracket_end>\d+(?:\.\d+)?)\s*(?:秒|s)\b"
    r"(?P<label>[^\]\r\n]*)\]|"
    r"(?P<plain_start>\d+(?:\.\d+)?)\s*[–—-]\s*"
    r"(?P<plain_end>\d+(?:\.\d+)?)\s*(?:seconds?|sec|s|秒)\b)"
    r"[ \t]*(?:[:：,，。.]?[ \t]*)?(?:\r?\n)?(?P<body>.*?)(?=^[ \t]*(?:\[\s*"
    r"\d+(?:\.\d+)?\s*[–—-]\s*\d+(?:\.\d+)?\s*(?:秒|s)\b[^\]\r\n]*\]|"
    r"\d+(?:\.\d+)?\s*[–—-]\s*\d+(?:\.\d+)?\s*(?:seconds?|sec|s|秒)\b)[ \t]*(?:[:：,，。.]?[ \t]*)?(?:\r?\n)?|\Z)"
)
_DIALOGUE_QUOTE_RE = re.compile(r"[「『“\"]\s*(?P<text>[^」』”\"]+?)\s*[」』”\"]")
_DIALOGUE_TAG_RE = re.compile(
    r"(?is)<d>\s*(?:\[(?P<language>[^\]]+)\])?\s*(?P<text>.*?)\s*</d>"
)


def _voice_speaker(context: str) -> tuple[str, str]:
    value = str(context or "")
    speaker_match = re.search(r"(?<![A-Za-z0-9])(S\d+)(?![A-Za-z0-9])", value, flags=re.IGNORECASE)
    speaker = speaker_match.group(1).upper() if speaker_match else "S1"
    voice_type = "voice-over" if any(token in value.casefold() for token in ("旁白", "画外", "voice-over", "voiceover")) else "spoken dialogue"
    return speaker, voice_type


def _voice_language(text: str, explicit: str = "") -> str:
    language = str(explicit or "").strip()
    if language:
        return language
    return "Chinese" if re.search(r"[\u3400-\u9fff]", str(text or "")) else "English"


def _verbatim_voice_cues(prompt: str) -> list[dict[str, Any]]:
    """Extract H3 dialogue tags and spoken quotes without trusting the VLM."""
    cues: list[dict[str, Any]] = []
    seen: set[str] = set()
    source = str(prompt or "")
    timeline_blocks = list(_TIMELINE_BLOCK_RE.finditer(source))

    def add_cue(text: str, language: str, context: str, start: float | None, end: float | None) -> None:
        literal = str(text or "").strip()
        if not literal or literal in seen:
            return
        seen.add(literal)
        speaker, voice_type = _voice_speaker(context)
        cues.append(
            {
                "start": start,
                "end": end,
                "speaker": speaker,
                "voice_type": voice_type,
                "language": _voice_language(literal, language),
                "text": literal,
            }
        )

    for tag in _DIALOGUE_TAG_RE.finditer(source):
        start = end = None
        context = source[max(0, tag.start() - 180) : tag.start()]
        for block in timeline_blocks:
            if block.start() <= tag.start() < block.end():
                try:
                    start_text = block.group("bracket_start") or block.group("plain_start")
                    end_text = block.group("bracket_end") or block.group("plain_end")
                    start = float(start_text)
                    end = float(end_text)
                except (TypeError, ValueError):
                    start = end = None
                context = f"{block.group('label')} {block.group('body')[:max(0, tag.start() - block.start())]}"
                break
        add_cue(tag.group("text"), tag.group("language") or "", context, start, end)

    for match in timeline_blocks:
        try:
            start_text = match.group("bracket_start") or match.group("plain_start")
            end_text = match.group("bracket_end") or match.group("plain_end")
            start = float(start_text)
            end = float(end_text)
        except (TypeError, ValueError):
            continue
        body = str(match.group("body") or "").strip()
        role_text = f"{match.group('label')} {body}"
        if not any(token in role_text for token in ("旁白", "对白", "开口", "逐字说出", "声音")):
            continue
        for quote in _DIALOGUE_QUOTE_RE.finditer(body):
            add_cue(quote.group("text"), "", role_text, start, end)

    for quote in _DIALOGUE_QUOTE_RE.finditer(source):
        context = source[max(0, quote.start() - 180) : quote.start()]
        if not any(
            token in context.casefold()
            for token in ("说", "对白", "旁白", "开口", "逐字", "says", "say ", "speaks", "dialogue", "voice-over", "voiceover")
        ):
            continue
        add_cue(quote.group("text"), "", context, None, None)
    return cues


def _verbatim_voice_contract(cues: list[dict[str, Any]]) -> str:
    if not cues:
        return ""
    lines = ["verbatim_voice_timing:"]
    for cue in cues:
        timing = ""
        if cue.get("start") is not None and cue.get("end") is not None:
            timing = f"{cue['start']:g}-{cue['end']:g}s: "
        lines.append(
            f"{timing}{cue['speaker']} {cue['voice_type']}; {cue['speaker']} is the visible speaking subject "
            f"and says exactly once in a natural {cue['language']} voice: "
            f"<d>[{cue['language']}]{cue['text']}</d>."
        )
    return "\n".join(lines)


def _strip_voiceover_placeholders(text: str) -> str:
    """Remove empty dialogue slots and translated paraphrases from LLM prose."""
    value = str(text or "")
    # A director sometimes emits `Voiceover (S1): "" (English paraphrase)`.
    # The paraphrase is not a permitted spoken cue and must not reach H3.
    value = re.sub(
        r"(?is)\b(?:voice[- ]?over|spoken\s+dialogue|dialogue|旁白|对白)"
        r"\s*(?:\([^\n)]*\))?\s*:\s*"
        r"(?:\"\"|“”|「」)\s*"
        r"(?:\([^\n)]*\))?"
        r"(?:\s+(?:followed\s+by|then|and)\s*(?:\"\"|“”|「」)\s*(?:\([^\n)]*\))?)*",
        "",
        value,
    )
    return value.strip()


_H3_NO_MUSIC_VALUES = {
    "",
    "none",
    "null",
    "nil",
    "na",
    "n/a",
    "no music",
    "no background music",
    "without music",
    "without background music",
    "无",
    "无音乐",
    "无背景音乐",
    "没有音乐",
    "没有背景音乐",
}


def _normalise_audio_section_value(value: str, *, music: bool = False) -> str:
    """Convert null-like model prose to the official H3 audio sentinel."""
    text = str(value or "").strip()
    normalized = re.sub(r"[\s\.,;:!?。；：，！？]+$", "", text).strip().casefold()
    if normalized in _H3_NO_MUSIC_VALUES:
        return "N/A" if music else ""
    if music and re.fullmatch(
        r"(?:no|without)\s+(?:any\s+)?(?:background\s+)?(?:music|score)",
        normalized,
    ):
        return "N/A"
    return text


def _strip_malformed_audio_prose(text: str) -> str:
    """Remove invalid voice placeholders that can become accidental speech."""
    value = str(text or "")

    # A malformed line such as ``Audio: ... Male voice: <d>ZH] </d>`` mixes
    # an audio summary with invalid speech tags.  The sound belongs in the
    # dedicated audio sections and the dialogue contract is rebuilt below.
    value = re.sub(
        r"(?im)(?P<prefix>[^\n]*?)\bAudio\s*:[^\n]*(?:<d>.*?</d>|\b(?:male|female)\s+voice\s*:)[^\n]*$",
        lambda match: match.group("prefix").rstrip(),
        value,
    )

    def valid_dialogue_tag(match: re.Match[str]) -> str:
        payload = match.group(1).strip()
        if re.fullmatch(r"\[[^\]]+\]\s*.+", payload, flags=re.DOTALL):
            return match.group(0)
        return ""

    value = re.sub(r"(?is)<d>(.*?)</d>", valid_dialogue_tag, value)
    value = re.sub(
        r"(?i)\b(?:male|female|man|woman)\s+voice\s*:\s*",
        "",
        value,
    )
    value = re.sub(r"(?i)\b(?:Audio|Soundscape)\s*:\s*", "", value)
    value = re.sub(r"[ \t]{2,}", " ", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _character_identity_contract(prompt: str) -> str:
    """Keep a protagonist reference from becoming the identity of every extra."""
    source = str(prompt or "")
    # This contract belongs to the multi-character high-school story workflow.
    # A generic presenter may also be called S1; injecting the school-boy
    # wardrobe into every S1 prompt conflicts with the attached reference.
    has_protagonist = any(token in source for token in ("S1", "男主", "男主角"))
    has_school_cast = any(token in source for token in ("S3", "学弟", "同学", "高中", "操场", "校服"))
    if not (has_protagonist and has_school_cast):
        return ""
    return (
        "character_identity_contract:\n"
        "S1 is the sole protagonist identity and the only character allowed to match <Picture 1>; "
        "preserve S1 as a 17-19-year-old Chinese mainland high-school student with the same face, "
        "black tousled hair, slim build, beige T-shirt, and indigo jeans. "
        "S3 is a separate 17-19-year-old Chinese mainland high-school male classmate with a clearly "
        "different face, hair, body proportions, and white school shirt with a striped tie; never "
        "transfer S1's face, hair, clothing, or identity to S3, and do not make S3 look university-age. "
        "Background classmates are a same-age Chinese high-school ensemble with varied appearances and "
        "indistinct faces, kept distant, back-facing, or softly out of focus rather than matching <Picture 1>. "
        "S3 exits before the 30-second global mark; from 30 to 45 seconds S1 is the only identifiable person."
    )


def _inject_verbatim_voice_contract(
    sections: dict[str, str],
    prompt: str,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Make exact, timecoded dialogue a deterministic part of final_prompt."""
    cues = _verbatim_voice_cues(prompt)
    if not cues:
        return sections, cues
    cleaned = dict(sections)
    for key in (
        "alignment_instruction",
        "integrated_multimodal_description",
        "subject_definitions",
        "summary",
        "retention_analysis",
        "detailed_description",
        "overall_soundscape",
        "non_diegetic_music",
    ):
        value = str(cleaned.get(key) or "")
        for cue in cues:
            value = value.replace(str(cue["text"]), "")
        value = _strip_voiceover_placeholders(value)
        value = _strip_malformed_audio_prose(value)
        cleaned[key] = re.sub(r"[ \t]{2,}", " ", value).strip()
    detailed = cleaned.get("detailed_description", "").rstrip()
    contract = _verbatim_voice_contract(cues)
    cleaned["detailed_description"] = f"{detailed}\n{contract}".strip()
    return cleaned, cues


def _camera_capture_contracts(prompt: str) -> list[dict[str, str]]:
    """Extract complete camera profiles compiled by the quick-form picker."""
    text = str(prompt or "").replace("\u2063", "")
    pattern = re.compile(
        r"#设备(?P<label>[A-Z]+)\s*[（(]\s*"
        r"设备\s*[:：]\s*(?P<device>.*?)\s*[；;]\s*"
        r"镜头\s*[:：]\s*(?P<lens>.*?)\s*[；;]\s*"
        r"光圈\s*[:：]\s*(?P<aperture>.*?)\s*[）)]",
        flags=re.IGNORECASE | re.DOTALL,
    )
    contracts: list[dict[str, str]] = []
    for match in pattern.finditer(text):
        device = _clean_text(match.group("device"), 800)
        lens = _clean_text(match.group("lens"), 800)
        aperture = _clean_text(match.group("aperture"), 800)
        if not device or not lens or not aperture:
            continue
        contracts.append(
            {
                "label": f"#设备{match.group('label').upper()}",
                "device": device,
                "lens": lens,
                "aperture": aperture,
            }
        )
    return contracts


def _preserve_camera_capture_contracts(section: str, prompt: str) -> str:
    """Keep exact camera-picker values inside the official visual section."""
    body = str(section or "").strip()
    normalized_body = re.sub(r"\s+", " ", body).casefold()
    lines: list[str] = []
    for contract in _camera_capture_contracts(prompt):
        exact_values = [contract["device"], contract["lens"], contract["aperture"]]
        if all(re.sub(r"\s+", " ", value).casefold() in normalized_body for value in exact_values):
            continue
        lines.append(
            "Camera capture contract "
            f"{contract['label']} (verbatim, mandatory): "
            f"device: {contract['device']}; "
            f"lens: {contract['lens']}; "
            f"aperture: {contract['aperture']}."
        )
    if not lines:
        return body
    prefix = "\n".join(lines)
    return f"{prefix}\n{body}".strip()


def _alignment(mode: str, duration: float) -> str:
    seconds = f"{float(duration):.2f}"
    if mode == "I2VA":
        return "For the target video, at 0.00 seconds into the target video, @图1 (from [Shot 1]) is fully referenced."
    if mode == "FL2VA":
        return (
            "How the reference pictures align with the target video — "
            f"Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; "
            f"Picture 2 (from Shot 1) aligns with the {seconds}-second mark of the target video."
        )
    if mode == "L2VA":
        return (
            "How the reference pictures align with the target video — "
            f"@图1 (from [Shot 1]) aligns with the {seconds}-second mark of the target video."
        )
    return ""


def _normalise_references(value: Any) -> list[dict[str, Any]]:
    # Qwen3.6 may emit either the documented array or a keyed object when
    # JSON mode is enabled. Keep the accepted shapes narrow and deterministic
    # so malformed output still fails closed instead of becoming text-only.
    if isinstance(value, dict):
        for key in ("items", "entries", "images", "pictures", "references"):
            candidate = value.get(key)
            if isinstance(candidate, list):
                value = candidate
                break
        else:
            mapped: list[dict[str, Any]] = []
            for key, raw in value.items():
                if isinstance(raw, dict):
                    item = dict(raw)
                    item.setdefault("label", key)
                    mapped.append(item)
                elif isinstance(raw, str):
                    mapped.append({"label": key, "content": raw})
            value = mapped
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        label = _clean_text(raw.get("label") or raw.get("name") or raw.get("reference") or "")
        kind = _clean_text(raw.get("kind") or raw.get("type") or raw.get("media_type") or "").lower()
        index_value = raw.get("index")
        if index_value in (None, ""):
            index_value = raw.get("image_index") or raw.get("picture_index") or raw.get("reference_index")
        match = re.search(r"(?:Picture|图片?|Video|Audio|图|视频|音频)\s*(\d+)", label, re.I)
        if match:
            try:
                int(index_value)
            except (TypeError, ValueError):
                index_value = match.group(1)
        try:
            index = int(index_value)
        except (TypeError, ValueError):
            continue
        if kind in {"picture", "image", "图"}:
            kind = "image"
        elif kind in {"video", "视频"}:
            kind = "video"
        elif kind in {"audio", "音频"}:
            kind = "audio"
        elif match:
            token = match.group(0).lower()
            kind = "video" if "video" in token or "视频" in token else "audio" if "audio" in token or "音频" in token else "image"
        else:
            kind = "image"
        result.append(
            {
                "kind": kind,
                "index": index,
                "label": label,
                "role": _clean_text(raw.get("role") or raw.get("reference_role") or "scene_environment"),
                "retention": _clean_text(raw.get("retention") or raw.get("preservation") or raw.get("relationship") or "weak_reference"),
                "content": _clean_text(
                    raw.get("content")
                    or raw.get("description")
                    or raw.get("visual_description")
                    or raw.get("analysis")
                    or raw.get("details")
                    or "the supplied reference content"
                ),
                "shots": raw.get("shots") if isinstance(raw.get("shots"), list) else [],
            }
        )
    return result


def _expected_labels(counts: MediaCounts) -> list[str]:
    return (
        [f"@图{i}" for i in range(1, counts.images + 1)]
        + [f"@视频{i}" for i in range(1, counts.videos + 1)]
        + [f"@音频{i}" for i in range(1, counts.audios + 1)]
    )


def _append_missing_media_mentions(
    text: str,
    counts: MediaCounts,
    *,
    references: list[dict[str, Any]],
) -> str:
    body = str(text or "").strip()
    present = body + " " + " ".join(
        _clean_text(item.get("content")) for item in references if isinstance(item, dict)
    )
    missing: list[str] = []
    for label in _expected_labels(counts):
        native = {
            "@图": "<Picture ",
            "@视频": "<Video ",
            "@音频": "<Audio ",
        }
        native_label = label
        for prefix, replacement in native.items():
            if label.startswith(prefix):
                native_label = replacement + label[len(prefix):] + ">"
                break
        if label not in present and native_label not in present:
            if label.startswith("@图"):
                detail = "the visible image content as a visual reference"
            elif label.startswith("@视频"):
                detail = "the supplied video's motion, camera rhythm, and temporal structure"
            else:
                detail = "the supplied audio's timbre, rhythm, or sound texture"
            missing.append(f"{label} provides {detail}.")
    if missing:
        body = (body + "\n" if body else "") + " ".join(missing)
    return body.strip()


def _fallback_sections(
    prompt: str,
    mode: str,
    duration: float,
    counts: MediaCounts,
    audio_mode: str,
    *,
    references: list[dict[str, Any]] | None = None,
    creative_profile: str = "auto",
) -> dict[str, str]:
    action = _clean_text(prompt, 1800) or "the requested audiovisual action"
    profile_clause = profile_generation_clause(resolve_skill_profile(creative_profile, prompt))
    requested_ranges = list(_TIMELINE_BLOCK_RE.finditer(str(prompt or "")))
    requested_markers = list(_SHOT_MARKER_RE.finditer(str(prompt or "")))
    explicit_multishot = bool(
        re.search(
            r"(?i)(?:多镜头|分镜|快切|混剪|蒙太奇|切换镜头|镜头切换|切镜|"
            r"multi[- ]?shot|multiple shots?|shot list|quick cuts?|montage|cuts? between)",
            str(prompt or ""),
        )
    )
    if len(requested_ranges) >= 2:
        shot_count = min(len(requested_ranges), 12)
    elif len(requested_markers) >= 2:
        shot_count = min(len(requested_markers), 12)
    elif explicit_multishot:
        shot_count = 3 if float(duration) >= 4.0 else 2
    else:
        shot_count = 1

    visual_parts = [
        f"[Shot 1] Cinematic, establish the subjects, environment, and opening state of the requested action: {action}."
    ]
    for shot_number in range(2, shot_count):
        visual_parts.append(
            f"[Shot {shot_number}] Advance the primary action through the next meaningful observable state change while "
            "preserving identity, screen direction, spatial continuity, and synchronized physical sound."
        )
    if shot_count > 1:
        visual_parts.append(
            f"[Shot {shot_count}] Resolve the action on a readable final state with natural residual motion and a stable landing composition."
        )
    else:
        visual_parts[0] += (
            " Let the action and camera develop continuously in this single take, preserving spatial continuity through the final frame."
        )
    visual = " ".join(visual_parts)
    if profile_clause:
        visual = f"{visual} {profile_clause}"
    visual = _append_missing_media_mentions(visual, counts, references=[])
    sound = "Synchronized environmental and physical action sounds continue across the target video."
    music = "N/A"
    if audio_mode == "silent":
        sound = "N/A"
    if audio_mode in {"silent", "ambient_only"}:
        music = "N/A"
    if mode == "Ref2VA":
        subjects = []
        retentions = []
        references = references or []
        for label in _expected_labels(counts):
            if label.startswith("@图"):
                index = int(re.search(r"\d+", label).group(0))
                reference = next(
                    (item for item in references if item.get("kind") == "image" and int(item.get("index", 0)) == index),
                    {},
                )
                role = _clean_text(reference.get("role") or "scene_environment").replace("_", " ")
                content = _clean_text(reference.get("content") or "the visible image content")
                retention = _clean_text(reference.get("retention") or "fully_preserved")
                subjects.append(
                    f"<Subject {index}> is the {role} content from {label}: {content}; preserve its requested visual role."
                )
                retentions.append(f"<Subject {index}>: {retention} - retain the supplied visual identity and scene facts.")
            elif label.startswith("@视频"):
                subjects.append(f"{label} provides source-video motion, camera rhythm, and temporal structure.")
                retentions.append(f"{label}: reference - reuse its declared motion or editing role.")
            else:
                subjects.append(f"{label} provides the independent audio reference role.")
                retentions.append(f"{label}: reference - follow its declared timbre or rhythm role.")
        return {
            "subject_definitions": "\n".join(subjects) or "No external reference asset is defined.",
            "summary": "[reference generation] The target video follows the requested action while preserving each declared reference role.",
            "retention_analysis": "\n".join(retentions) or "No external reference asset is defined.",
            "detailed_description": visual,
            "overall_soundscape": sound,
            "non_diegetic_music": music,
        }
    return {
        "alignment_instruction": _alignment(mode, duration),
        "integrated_multimodal_description": visual,
        "overall_soundscape": sound,
        "non_diegetic_music": music,
    }


def _clip_main_section(text: str, limit: int) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[: max(80, limit - 1)].rstrip() + "…"


def normalize_result(
    data: dict[str, Any],
    *,
    prompt: str,
    mode: str,
    duration: float,
    counts: MediaCounts,
    audio_mode: str,
    creative_profile: str = "auto",
) -> dict[str, Any]:
    """Normalize an LLM JSON response into EZ's official H3 contract."""
    if not isinstance(data, dict):
        raise H3ContractError("H3 director returned a non-object response")
    resolved_profile = resolve_skill_profile(creative_profile, prompt)
    profile_clause = profile_generation_clause(resolved_profile)
    raw_mode = str(data.get("mode") or mode).strip().upper()
    if raw_mode == "REF2VA":
        raw_mode = "Ref2VA"
    mode = raw_mode if raw_mode in SUPPORTED_MODES[1:] else mode
    sections = data.get("prompt_sections") or data.get("sections") or {}
    if not isinstance(sections, dict):
        sections = {}
    references = _normalise_references(data.get("references"))

    image_indexes = sorted(
        {int(item.get("index")) for item in references if item.get("kind", "image") == "image" and int(item.get("index", 0)) > 0}
    )
    if counts.images and image_indexes != list(range(1, counts.images + 1)):
        response_keys = ",".join(sorted(str(key) for key in data.keys())) or "none"
        reference_type = type(data.get("references")).__name__
        raise H3VisionCoverageError(
            f"H3 visual coverage incomplete: expected image indexes 1..{counts.images}, received {image_indexes or 'none'}; "
            f"references_type={reference_type}, response_keys={response_keys}"
        )

    alignment = _section_text(sections.get("alignment_instruction"))
    integrated = _normalise_first_shot(_section_text(sections.get("integrated_multimodal_description")))
    detailed = _normalise_first_shot(_section_text(sections.get("detailed_description")))
    sound = _section_text(sections.get("overall_soundscape"))
    music = _section_text(sections.get("non_diegetic_music"))
    subject_defs = _section_text(sections.get("subject_definitions"))
    summary = _section_text(sections.get("summary"))
    retention = _section_text(sections.get("retention_analysis"))
    returned = _section_text(data.get("final_prompt"))

    if mode == "Ref2VA":
        detailed = detailed or returned
        fallback = _fallback_sections(
            prompt,
            mode,
            duration,
            counts,
            audio_mode,
            references=references,
            creative_profile=resolved_profile,
        )
        subject_defs = subject_defs or fallback["subject_definitions"]
        summary = summary or fallback["summary"]
        retention = retention or fallback["retention_analysis"]
        detailed = detailed or fallback["detailed_description"]
        detailed = _promote_inline_shot_ranges(detailed)
        detailed = _ensure_second_storyboard(detailed, duration, prompt)
        detailed = _append_missing_media_mentions(detailed, counts, references=references)
        detailed = _preserve_camera_capture_contracts(detailed, prompt)
    else:
        integrated = integrated or returned
        fallback = _fallback_sections(
            prompt,
            mode,
            duration,
            counts,
            audio_mode,
            references=references,
            creative_profile=resolved_profile,
        )
        integrated = integrated or fallback["integrated_multimodal_description"]
        integrated = _promote_inline_shot_ranges(integrated)
        integrated = _ensure_second_storyboard(integrated, duration, prompt)
        integrated = _append_missing_media_mentions(integrated, counts, references=references)
        integrated = _preserve_camera_capture_contracts(integrated, prompt)
        alignment = alignment or fallback["alignment_instruction"]

    sound = _normalise_audio_section_value(sound)
    sound = sound or _fallback_sections(
        prompt, mode, duration, counts, audio_mode, references=references
    )["overall_soundscape"]
    music = _normalise_audio_section_value(music, music=True) or "N/A"
    if audio_mode == "ambient_only":
        music = "N/A"
    elif audio_mode == "silent":
        sound = "N/A"
        music = "N/A"

    voice_sections, _ = _inject_verbatim_voice_contract(
        {
            "alignment_instruction": alignment,
            "integrated_multimodal_description": integrated,
            "subject_definitions": subject_defs,
            "summary": summary,
            "retention_analysis": retention,
            "detailed_description": detailed,
            "overall_soundscape": sound,
            "non_diegetic_music": music,
        },
        prompt,
    )
    alignment = voice_sections["alignment_instruction"]
    integrated = voice_sections["integrated_multimodal_description"]
    subject_defs = voice_sections["subject_definitions"]
    summary = voice_sections["summary"]
    retention = voice_sections["retention_analysis"]
    detailed = voice_sections["detailed_description"]
    sound = voice_sections["overall_soundscape"]
    music = voice_sections["non_diegetic_music"]

    identity_contract = _character_identity_contract(prompt)
    if identity_contract and mode == "Ref2VA":
        subject_defs = "\n".join(
            part for part in (identity_contract, subject_defs) if str(part or "").strip()
        ).strip()

    # A profile is an executable generation contract, not only UI metadata.
    # Keep its concise clause in the visual section when the VLM forgets it;
    # this also makes the deterministic path honor the selected upstream skill.
    if profile_clause:
        target_section = detailed if mode == "Ref2VA" else integrated
        if profile_clause.casefold() not in target_section.casefold():
            target_section = f"{target_section.rstrip()} {profile_clause}".strip()
        if mode == "Ref2VA":
            detailed = target_section
        else:
            integrated = target_section

    # The node is also used once per AddGuide stage.  Calling a stage's end
    # the "target video's" final frame makes a 15-second opening stage look
    # like the final length of a 20-second assembled video in task history.
    # Keep the hard timing contract, but scope it to the H3 sampling stage.
    duration_sentence = f"The final frame of this H3 sampling stage occurs at {float(duration):.2f} seconds."
    if mode == "Ref2VA":
        if duration_sentence.lower() not in detailed.lower():
            detailed = f"{detailed.rstrip()} {duration_sentence}".strip()
        parts = [
            f"subject_definitions:\n{subject_defs}",
            f"summary:\n{summary}",
            f"retention_analysis:\n{retention}",
            f"detailed_description:\n{detailed}",
            f"overall_soundscape:\n{sound}",
            f"non_diegetic_music:\n{music}",
        ]
    else:
        if duration_sentence.lower() not in integrated.lower():
            integrated = f"{integrated.rstrip()} {duration_sentence}".strip()
        parts = [
            alignment,
            f"integrated_multimodal_description: {integrated}",
            f"overall_soundscape: {sound}",
            f"non_diegetic_music: {music}",
        ]
    user_prompt = "\n\n".join(part for part in parts if part).strip()
    if not user_prompt:
        raise H3ContractError("H3 director produced an empty prompt")
    if len(user_prompt) > MAX_PROMPT_CHARS:
        overflow = len(user_prompt) - MAX_PROMPT_CHARS
        if mode == "Ref2VA":
            detailed = _clip_main_section(detailed, max(80, len(detailed) - overflow - 1))
            user_prompt = "\n\n".join([
                f"subject_definitions:\n{subject_defs}", f"summary:\n{summary}",
                f"retention_analysis:\n{retention}", f"detailed_description:\n{detailed}",
                f"overall_soundscape:\n{sound}", f"non_diegetic_music:\n{music}",
            ]).strip()
        else:
            integrated = _clip_main_section(integrated, max(80, len(integrated) - overflow - 1))
            user_prompt = "\n\n".join(part for part in [
                alignment,
                f"integrated_multimodal_description: {integrated}",
                f"overall_soundscape: {sound}",
                f"non_diegetic_music: {music}",
            ] if part).strip()

    native_prompt = native_labels(user_prompt)
    vision_context = {
        "mode": mode,
        "creative_skill_profile": resolved_profile,
        "creative_skill_contract": profile_contract(
            resolved_profile,
            duration_seconds=float(duration),
            audio_mode=audio_mode,
            media_counts={
                "images": counts.images,
                "videos": counts.videos,
                "audios": counts.audios,
            },
        ),
        "reference_counts": {"images": counts.images, "videos": counts.videos, "audios": counts.audios},
        "vision_used": bool(counts.images or counts.videos),
        "references": references,
        "sections": {
            "alignment_instruction": alignment,
            "integrated_multimodal_description": integrated,
            "subject_definitions": subject_defs,
            "summary": summary,
            "retention_analysis": retention,
            "detailed_description": detailed,
            "overall_soundscape": sound,
            "non_diegetic_music": music,
        },
    }
    return {
        "prompt_user": user_prompt,
        "prompt_h3": native_prompt,
        "mode": mode,
        "endpoint": endpoint_for_mode(mode),
        "creative_skill_profile": resolved_profile,
        "references": references,
        "vision_context": vision_context,
    }


def deterministic_result(
    prompt: str,
    mode: str,
    duration: float,
    counts: MediaCounts,
    audio_mode: str,
    creative_profile: str = "auto",
) -> dict[str, Any]:
    resolved_profile = resolve_skill_profile(creative_profile, prompt)
    sections = _fallback_sections(
        prompt,
        mode,
        duration,
        counts,
        audio_mode,
        creative_profile=resolved_profile,
    )
    return normalize_result(
        {"mode": mode, "prompt_sections": sections, "references": []},
        prompt=prompt,
        mode=mode,
        duration=duration,
        counts=counts,
        audio_mode=audio_mode,
        creative_profile=resolved_profile,
    )


def build_manifest(counts: MediaCounts, *, video_frame_counts: list[int] | None = None) -> dict[str, Any]:
    frame_counts = video_frame_counts or []
    refs: list[dict[str, Any]] = []
    for index in range(1, counts.images + 1):
        refs.append({"kind": "image", "index": index, "label": f"@图{index}", "native_label": f"<Picture {index}>", "analysis": "full image tensor"})
    for index in range(1, counts.videos + 1):
        refs.append({"kind": "video", "index": index, "label": f"@视频{index}", "native_label": f"<Video {index}>", "analysis": "sampled frames", "frame_count": frame_counts[index - 1] if index <= len(frame_counts) else 0})
    for index in range(1, counts.audios + 1):
        refs.append({"kind": "audio", "index": index, "label": f"@音频{index}", "native_label": f"<Audio {index}>", "analysis": "reference role only; audio waveform is not claimed to be understood by the VLM"})
    return {"limits": {"images": MAX_IMAGES, "videos": MAX_VIDEOS, "audios": MAX_AUDIOS}, "counts": {"images": counts.images, "videos": counts.videos, "audios": counts.audios}, "references": refs}


def json_object_from_text(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            raise H3ContractError("H3 director returned malformed JSON")
        try:
            value = json.loads(raw[start : end + 1])
        except json.JSONDecodeError as exc:
            raise H3ContractError("H3 director returned malformed JSON") from exc
    if not isinstance(value, dict):
        raise H3ContractError("H3 director JSON root must be an object")
    return value


def system_prompt(
    creative_profile: str = "auto",
    *,
    duration_seconds: float | None = None,
    audio_mode: str = "native",
    counts: MediaCounts | None = None,
) -> str:
    base = (
        "You are the EZ-ComfyUI MiniMax-H3 prompt director. Follow the official H3 prompt-writing skill. "
        "First classify the request as T2VA, I2VA, FL2VA, L2VA, or full-reference Ref2VA. "
        "Write rewrite sections in English when useful, but preserve user dialogue, lyrics, and visible scene text "
        "verbatim in the original language and script. For a timecoded brief, treat the current time window as "
        "the complete stage: carry every spoken line in that window into the final prompt exactly once, with its "
        "speaker, voice-over or spoken status, and timing. Never summarize, translate, drop, or duplicate a line. "
        "Every spoken line and voice-over must use the native H3 form <d>[Language] literal text</d>. Only text inside "
        "those dialogue tags after an explicit speaker cue is audible speech; all other English or Chinese words are "
        "production instructions and must not be spoken. Never translate or paraphrase text inside a dialogue tag. "
        "Use concise affirmative visual and audio directions; do not add a negative prompt unless the user asks for one. "
        "Do not invent brands, prices, slogans, named characters, or visible text. Inspect every attached image "
        "and every sampled reference-video frame before stating visual facts. The user brief controls action; "
        "the attached pixels control appearance, composition, lighting, and scene facts. Audio inputs are reference "
        "roles and must not be described as semantically heard unless the provider actually supports audio understanding. "
        "Use @图N, @视频N, and @音频N in the JSON output; the node compiles them to native <Picture N>, <Video N>, "
        "and <Audio N> labels for the H3 generation node. Keep labels stable across all sections and include every "
        "available label. For base modes use the exact order: integrated_multimodal_description, overall_soundscape, "
        "non_diegetic_music. For I2VA/FL2VA/L2VA put the exact alignment sentence first. For Ref2VA use the exact "
        "six-section order: subject_definitions, summary, retention_analysis, detailed_description, overall_soundscape, "
        "non_diegetic_music. The first shot is [Shot 1] without an At 00:00 timestamp; later cuts have strictly "
        "increasing timestamps. Write the visual body as a second-based storyboard: Shot 1 states its explicit "
        "0.00-to-end interval without At 00:00; every later shot states both its At MM:SS.mmm cut time and explicit "
        "start-to-end interval. Decide whether a cut is needed from the content and the user's explicit intent; never "
        "create extra shots merely because the duration is long. A single continuous shot is valid in every task mode "
        "when no cut adds useful subject, space, state, viewpoint, or time information, and it must show one interval "
        "covering the full duration. When multiple shots are warranted, their intervals must be contiguous and cover "
        "the complete duration, with boundaries at meaningful action beats rather than mechanical one-second buckets. "
        "Use exact bracketed [Shot N] markers; "
        "never nest prose labels such as Shot 2 (3-7s) inside one outer shot. The final shot must land exactly at "
        "the requested duration. Return one JSON object with "
        "mode, references, prompt_sections, final_prompt, endpoint_recommendation, and llm_notes. "
        "When the creative brief contains a #设备N camera profile, preserve its exact device, lens, and aperture "
        "phrases verbatim inside the visual-description section; never summarize, translate, or omit those controls. "
        "The JSON shape is mandatory: for every attached image emit exactly one item in the references array before "
        "writing prompt_sections. Each item must use a numeric index and this shape: "
        "{\"kind\":\"image\",\"index\":1,\"label\":\"@图1\",\"role\":\"identity_appearance\","
        "\"retention\":\"fully_preserved\",\"content\":\"one sentence describing visible pixels\","
        "\"shots\":[\"Shot 1\"]}. Do not replace references with a string, object map, prose, or an empty array "
        "when images are attached. Do not omit an image merely because the requested action is unrelated to its appearance."
    )
    resolved_profile = resolve_skill_profile(creative_profile)
    count_payload = None
    if counts is not None:
        count_payload = {
            "images": counts.images,
            "videos": counts.videos,
            "audios": counts.audios,
        }
    return (
        f"{base}\n\n"
        f"{profile_guidance(resolved_profile, duration_seconds=duration_seconds, audio_mode=audio_mode, media_counts=count_payload)}"
    )
