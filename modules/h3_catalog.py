"""Active MiniMax-H3 catalog.

Exactly three H3 generation workflows stay enabled: direct Tela INT8, the
strongest ComfyUI INT8 AddGuide workflow, and FastH3 V2 with an optional
first frame. LTX upscale and Music3 are not H3 generation entries.
"""

from __future__ import annotations

import os
import re

H3_KEEP_WORKFLOWS = (
    "mmx-h3-tela-int8.json",
    "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json",
    "mmx-h3-fasth3-v2-i2v-8step.json",
)

H3_KEEP_DISPLAY_NAMES = {
    "mmx-h3-tela-int8.json": "MMX-H3 Tela INT8 · 文生 / 参考",
    "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json": "MMX-H3 全能 · Comfy INT8 20步",
    "mmx-h3-fasth3-v2-i2v-8step.json": "MMX-H3 FastH3 V2 8步 · 文生/首帧图生",
}

_H3_NAME = re.compile(r"(?:minimax|mmx)[_\-\s.]*h3|fasth3", re.IGNORECASE)


def workflow_basename(filename: str) -> str:
    return os.path.basename(str(filename or ""))


def is_h3_generation_workflow(filename: str) -> bool:
    base = workflow_basename(filename)
    lowered = base.lower()
    if "ltx" in lowered or "music3" in lowered:
        return False
    return _H3_NAME.search(base) is not None


def catalog_update(filename: str, enabled: int, name: str) -> tuple[int, str] | None:
    """Return the enabled flag and display name to persist, when a row drifts."""
    base = workflow_basename(filename)
    if base in H3_KEEP_DISPLAY_NAMES:
        desired_name = H3_KEEP_DISPLAY_NAMES[base]
        desired_enabled = 1
    elif is_h3_generation_workflow(base):
        desired_name = name
        desired_enabled = 0
    else:
        return None
    if int(enabled or 0) == desired_enabled and str(name or "") == desired_name:
        return None
    return desired_enabled, desired_name
