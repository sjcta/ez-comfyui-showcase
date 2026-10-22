from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class OperationRequest:
    operation: str
    text: str = ""
    image_id: str | None = None
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ResultCard:
    type: str
    title: str
    content: str
    actions: list[str] = field(default_factory=lambda: ["copy", "save", "refine"])


@dataclass(slots=True)
class RunResult:
    ok: bool
    run_id: str
    operation: str
    cards: list[ResultCard]
    metadata: dict[str, Any] = field(default_factory=dict)
    quality: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "run_id": self.run_id,
            "operation": self.operation,
            "cards": [
                {
                    "type": card.type,
                    "title": card.title,
                    "content": card.content,
                    "actions": card.actions,
                }
                for card in self.cards
            ],
            "metadata": self.metadata,
            "quality": self.quality,
        }
