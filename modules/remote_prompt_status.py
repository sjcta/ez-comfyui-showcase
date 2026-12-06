"""Classify a ComfyUI prompt from its queue and history responses.

WebSocket progress is intentionally not considered authoritative here.  A
submitted ``prompt_id`` remains the stable remote identity across browser,
proxy, and application restarts; queue and history are queried independently
to recover its state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


REMOTE_PROMPT_MISSING_GRACE_SECONDS = 15 * 60


@dataclass(frozen=True)
class RemotePromptObservation:
    """The current authoritative observation for one remote ComfyUI prompt."""

    state: str
    detail: str = ""
    history_entry: dict[str, Any] | None = None

    @property
    def completed(self) -> bool:
        return self.state == "completed"

    @property
    def failed(self) -> bool:
        return self.state == "failed"


def _queue_prompt_id(item: Any) -> str:
    if isinstance(item, list) and len(item) > 1:
        return str(item[1] or "")
    if isinstance(item, dict):
        return str(item.get("prompt_id") or item.get("id") or "")
    return ""


def _status_error_detail(status: dict[str, Any]) -> str:
    messages = status.get("messages") or status.get("message") or ""
    if isinstance(messages, (list, tuple)):
        messages = " ".join(str(item) for item in messages if item)
    detail = str(messages or "").strip()
    return detail[:300]


def inspect_remote_prompt(
    prompt_id: str,
    *,
    history: Any = None,
    queue: Any = None,
    history_available: bool = False,
    queue_available: bool = False,
) -> RemotePromptObservation:
    """Return a conservative prompt state from independently fetched payloads.

    ``missing`` is returned only when *both* endpoints answered successfully
    and neither has the prompt.  A transport failure therefore remains
    ``unavailable`` and can never turn a running remote render into an error.
    """

    prompt_id = str(prompt_id or "").strip()
    if not prompt_id:
        return RemotePromptObservation("missing", "缺少远端 prompt_id")

    history_entry = None
    if isinstance(history, dict):
        candidate = history.get(prompt_id)
        if isinstance(candidate, dict):
            history_entry = candidate
            status = candidate.get("status") or {}
            if not isinstance(status, dict):
                status = {}
            if bool(status.get("completed")):
                return RemotePromptObservation("completed", history_entry=history_entry)
            if str(status.get("status_str") or "").lower() == "error":
                return RemotePromptObservation(
                    "failed",
                    _status_error_detail(status),
                    history_entry=history_entry,
                )
            # Some ComfyUI versions expose an early history record before the
            # final completion marker.  It is evidence that the prompt exists.
            return RemotePromptObservation("running", history_entry=history_entry)

    if isinstance(queue, dict):
        running = {_queue_prompt_id(item) for item in (queue.get("queue_running") or [])}
        pending = {_queue_prompt_id(item) for item in (queue.get("queue_pending") or [])}
        if prompt_id in running:
            return RemotePromptObservation("running")
        if prompt_id in pending:
            return RemotePromptObservation("pending")

    if history_available and queue_available:
        return RemotePromptObservation("missing")
    return RemotePromptObservation("unavailable")
