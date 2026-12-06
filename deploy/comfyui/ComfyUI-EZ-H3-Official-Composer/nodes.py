"""Deterministic Ref2VA contract composer for EZ-ComfyUI's H3 Hybrid lane.

The node deliberately performs no model/API call.  The upstream H3 Vision
Analyzer has already inspected the reference pixels and H3 Promptor has already
written the creative shot plan.  This node preserves those two outputs while
making reference identity/scene retention explicit in the official H3 Ref2VA
section order.
"""

from __future__ import annotations

import json
import re
from typing import Any


_PICTURE_KEY_RE = re.compile(r"^<Picture\s+(\d+)>$", re.IGNORECASE)
_ERROR_PREFIXES = ("[h3-promptor error]", "error:")


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def _vision_entries(vision_context: str, reference_images: int) -> list[tuple[int, str]]:
    """Return per-picture facts from the analyzer without inventing visual data."""
    try:
        parsed = json.loads(str(vision_context or ""))
    except (TypeError, ValueError, json.JSONDecodeError):
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}

    entries: list[tuple[int, str]] = []
    for key, value in parsed.items():
        match = _PICTURE_KEY_RE.match(str(key or "").strip())
        description = _clean_text(value)
        if match and description:
            entries.append((int(match.group(1)), description))
    entries.sort(key=lambda item: item[0])

    # A strict Ref2VA request cannot silently claim an image was understood
    # when the vision analyzer failed to enumerate it.
    expected = max(0, int(reference_images or 0))
    if expected and [index for index, _ in entries] != list(range(1, expected + 1)):
        raise ValueError(
            f"H3 official Ref2VA composer expected {expected} analyzed reference images, "
            f"received {[index for index, _ in entries] or 'none'}"
        )
    return entries


def _split_promptor_audio(draft_prompt: str) -> tuple[str, str, str]:
    """Keep Promptor's creative wording but place its audio in official fields."""
    visual_lines: list[str] = []
    sound_lines: list[str] = []
    music_lines: list[str] = []
    for line in str(draft_prompt or "").splitlines():
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("audio:"):
            sound_lines.append(stripped.split(":", 1)[1].strip())
        elif lower.startswith("music:"):
            music_lines.append(stripped.split(":", 1)[1].strip())
        else:
            visual_lines.append(line.rstrip())
    visual = "\n".join(line for line in visual_lines if line.strip()).strip()
    sound = " ".join(value for value in sound_lines if value).strip()
    music = " ".join(value for value in music_lines if value).strip()
    return visual, sound, music


def _final_shot_number(text: str) -> int:
    values = re.findall(r"\[\s*Shot\s+(\d+)\s*\]", str(text or ""), re.IGNORECASE)
    return max((int(value) for value in values), default=1)


class EZ_H3_OfficialRef2VAComposer:
    """Wrap an analyzed Promptor draft in the official Ref2VA contract."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "draft_prompt": ("STRING", {"forceInput": True, "multiline": True}),
                "vision_context": ("STRING", {"forceInput": True, "multiline": True}),
                "duration": ("FLOAT", {"default": 5.0, "min": 4.0, "max": 15.0, "step": 0.5}),
                "reference_images": ("INT", {"default": 2, "min": 1, "max": 9, "step": 1}),
            },
            "optional": {
                "reference_videos": ("INT", {"default": 0, "min": 0, "max": 3, "step": 1}),
                "reference_audios": ("INT", {"default": 0, "min": 0, "max": 3, "step": 1}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("official_ref2va_prompt",)
    FUNCTION = "compose"
    CATEGORY = "EZ-ComfyUI/MiniMax H3"

    def compose(
        self,
        draft_prompt: str,
        vision_context: str,
        duration: float,
        reference_images: int,
        reference_videos: int = 0,
        reference_audios: int = 0,
    ):
        draft = str(draft_prompt or "").strip()
        if not draft or draft.lower().startswith(_ERROR_PREFIXES):
            raise ValueError("H3 Promptor did not produce a usable draft; refusing an ungrounded Ref2VA prompt")

        entries = _vision_entries(vision_context, reference_images)
        visual_draft, soundscape, music = _split_promptor_audio(draft)
        if not visual_draft:
            raise ValueError("H3 Promptor draft contains no shot description")

        subject_lines = [
            f"<Subject {index}> is the primary visible content from <Picture {index}>: {description}"
            for index, description in entries
        ]
        summary_subjects = ", ".join(f"<Subject {index}>" for index, _ in entries)
        task_types = ["reference generation"]
        if int(reference_audios or 0):
            task_types.append("audio reference")
        summary = (
            f"[{ ' + '.join(dict.fromkeys(task_types)) }] The target video uses "
            f"{summary_subjects} as separate reference-grounded visual sources and follows "
            "the shot plan below without treating any reference image as an implicit first or last frame."
        )
        retention_lines = [
            f"<Subject {index}> (appears throughout the generated shot plan): fully_preserved - "
            f"retain the visible identity, environment, wardrobe, props, lighting, and composition facts from <Picture {index}>."
            for index, _ in entries
        ]
        final_shot = _final_shot_number(visual_draft)
        duration_note = (
            f"\nThe final frame of this H3 sampling stage occurs at {float(duration):.2f} seconds."
        )
        if not soundscape:
            soundscape = "Use restrained scene-appropriate room tone and physical action sounds described in the shot plan."
        if not music:
            music = "N/A"

        result = "\n\n".join(
            (
                "subject_definitions:\n" + "\n".join(subject_lines),
                "summary:\n" + summary,
                "retention_analysis:\n" + "\n".join(retention_lines),
                "detailed_description:\n" + visual_draft + duration_note,
                "overall_soundscape:\n" + soundscape,
                "non_diegetic_music:\n" + music,
            )
        )
        if "[Shot 1]" not in result:
            raise ValueError("H3 Promptor draft must contain [Shot 1] before composing Ref2VA output")
        if f"[Shot {final_shot}]" not in result:
            raise ValueError("H3 Promptor draft has no valid final shot")
        return (result,)


NODE_CLASS_MAPPINGS = {
    "EZ_H3_OfficialRef2VAComposer": EZ_H3_OfficialRef2VAComposer,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "EZ_H3_OfficialRef2VAComposer": "EZ H3 Official Ref2VA Composer",
}
