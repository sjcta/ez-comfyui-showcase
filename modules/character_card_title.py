"""LLM-assisted titles for character-card outputs."""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from modules.llm_client import chat_text


DEFAULT_CHARACTER_CARD_TITLE = "CHARACTER DESIGN SHEET"
AUTO_TITLE_VALUES = {
    "",
    "auto",
    "auto title",
    "自动",
    "自动生成",
    "自动生成标题",
    DEFAULT_CHARACTER_CARD_TITLE.lower(),
    "character sheet",
    "角色设定卡",
}


def is_auto_character_card_title(value: Any) -> bool:
    """Return whether a title means that the system should generate one."""
    normalized = re.sub(r"\s+", " ", str(value or "").strip()).lower()
    return normalized in AUTO_TITLE_VALUES


def _extract_title_text(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except Exception:
            parsed = None
        if isinstance(parsed, dict):
            text = str(parsed.get("title") or parsed.get("name") or "").strip()
    text = re.sub(r"^```(?:text|json)?\s*|```$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"^(?:title|name|标题|名称)\s*[:：]\s*", "", text, flags=re.IGNORECASE)
    text = text.strip("\"'“”‘’《》[]()（）")
    text = re.split(r"[\r\n。！？!?]", text, maxsplit=1)[0]
    text = re.sub(r"\s+", " ", text).strip(" -–—:：,，。；;·")
    return text[:32].strip()


def normalize_character_card_title(raw: Any, fallback: str = DEFAULT_CHARACTER_CARD_TITLE) -> str:
    return _extract_title_text(raw) or str(fallback or DEFAULT_CHARACTER_CARD_TITLE).strip()


def build_character_card_title_messages(prompt: str, style: str = "") -> list[dict[str, str]]:
    style_text = str(style or "").strip()
    context = f"\nVisual style: {style_text}" if style_text else ""
    return [
        {
            "role": "system",
            "content": (
                "You create concise titles for character design sheets. Return only one title, with no quotes, "
                "prefix, explanation, punctuation, or line break. Use the main language of the user prompt. "
                "Summarize the character's identity, role, era, outfit, or distinctive visual motif. "
                "Prefer 4-16 Chinese characters or 2-8 English words. Do not return a generic document label."
            ),
        },
        {
            "role": "user",
            "content": f"Character prompt:\n{str(prompt or '').strip()}{context}",
        },
    ]


def generate_character_card_title(
    prompt: str,
    *,
    style: str = "",
    chat_fn: Callable[..., str] = chat_text,
    model: str | None = None,
    timeout: float = 45,
) -> str:
    """Generate a short title; callers decide how to handle transport failures."""
    source = str(prompt or "").strip()
    if not source:
        return DEFAULT_CHARACTER_CARD_TITLE
    kwargs: dict[str, Any] = {
        "temperature": 0.2,
        "max_tokens": 48,
        "timeout": timeout,
    }
    if model:
        kwargs["model"] = model
    response = chat_fn(build_character_card_title_messages(source, style), **kwargs)
    return normalize_character_card_title(response)

