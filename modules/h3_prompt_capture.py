"""Capture the prompt that is actually connected to a MiniMax-H3 sampler.

The capture node is added at submit time.  It is deliberately an output-only
node: it observes the same prompt link as the H3 node and never changes the
conditioning or sampling path.
"""

from __future__ import annotations

import json
from typing import Any, Iterable


H3_PROMPT_CAPTURE_FIELD = "__h3_prompt_capture_ids"
H3_FINAL_PROMPT_FIELD = "__h3_final_prompt"
H3_FINAL_PROMPT_STAGES_FIELD = "__h3_final_prompt_stages"
H3_FINAL_PROMPT_CAPTURE_NODE = "EZ_H3_FinalPromptCapture"

# Keep this class list explicit.  The prompt input contract is not shared by
# H3 samplers, acceleration nodes, or decode nodes, so matching every class
# containing "H3" would capture the wrong node in some workflows.
H3_PROMPT_NODE_CLASSES = frozenset(
    {
        "MiniMaxH3ReferenceToVideo",
        "MiniMaxH3ImageToVideo",
        "MiniMaxH3AudioConditioningT8",
        "H3MultishotSampler",
        "H3MultishotMemorySampler",
    }
)


def _next_node_id(workflow: dict[str, Any]) -> str:
    numeric_ids = []
    for node_id in workflow:
        try:
            numeric_ids.append(int(str(node_id)))
        except (TypeError, ValueError):
            continue
    return str(max(numeric_ids, default=0) + 1)


def _is_h3_prompt_node(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    class_type = str(node.get("class_type") or "")
    inputs = node.get("inputs", {})
    return class_type in H3_PROMPT_NODE_CLASSES and isinstance(inputs, dict) and (
        "prompt" in inputs or "script" in inputs
    )


def attach_h3_prompt_capture(
    workflow: dict[str, Any],
    field_values: dict[str, Any] | None = None,
) -> list[str]:
    """Append capture nodes for every MiniMax-H3 prompt consumer.

    Existing capture nodes are reused so retry/validation passes remain
    idempotent.  The node IDs are persisted in hidden field values because
    the history saver may need them after the workflow has left this scope.
    """
    capture_ids: list[str] = []
    for node_id, node in list(workflow.items()):
        if not _is_h3_prompt_node(node):
            continue
        prompt_source = node.get("inputs", {}).get("prompt")
        if prompt_source in (None, ""):
            prompt_source = node.get("inputs", {}).get("script")
        if prompt_source in (None, ""):
            continue

        existing_id = ""
        for candidate_id, candidate in workflow.items():
            if not isinstance(candidate, dict):
                continue
            meta = candidate.get("_meta") if isinstance(candidate.get("_meta"), dict) else {}
            if (
                candidate.get("class_type") == H3_FINAL_PROMPT_CAPTURE_NODE
                and str(meta.get("h3_prompt_source_node") or "") == str(node_id)
            ):
                existing_id = str(candidate_id)
                break

        capture_id = existing_id or _next_node_id(workflow)
        if not existing_id:
            workflow[capture_id] = {
                "inputs": {"prompt": prompt_source},
                "class_type": H3_FINAL_PROMPT_CAPTURE_NODE,
                "_meta": {
                    "title": "MiniMax-H3 最终采样提示词",
                    "h3_prompt_capture": True,
                    "h3_prompt_source_node": str(node_id),
                },
            }
        capture_ids.append(capture_id)

    if field_values is not None and capture_ids:
        field_values[H3_PROMPT_CAPTURE_FIELD] = json.dumps(capture_ids, ensure_ascii=False)
    return capture_ids


def prompt_capture_ids(field_values: dict[str, Any] | None) -> list[str]:
    raw = (field_values or {}).get(H3_PROMPT_CAPTURE_FIELD, "")
    if isinstance(raw, (list, tuple, set)):
        return [str(value) for value in raw if str(value).strip()]
    try:
        value = json.loads(str(raw or ""))
    except (TypeError, ValueError, json.JSONDecodeError):
        value = []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if str(item).strip()]
    return []


def _text_values(value: Any) -> Iterable[str]:
    """Yield text payloads from ComfyUI UI/history/WS output variants."""
    if isinstance(value, str):
        if value.strip():
            yield value.strip()
        return
    if isinstance(value, dict):
        for key in ("text", "ui", "output", "result"):
            if key in value:
                yield from _text_values(value[key])
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _text_values(item)


def _outputs_by_id(history_or_outputs: Any) -> dict[str, Any]:
    payload = history_or_outputs
    if isinstance(payload, dict) and "outputs" not in payload:
        # /history/{prompt_id} returns {prompt_id: {outputs: ...}}.
        entries = [
            value
            for value in payload.values()
            if isinstance(value, dict) and "outputs" in value
        ]
        if len(entries) == 1:
            payload = entries[0]
    outputs = payload.get("outputs") if isinstance(payload, dict) else None
    if not isinstance(outputs, dict):
        outputs = payload if isinstance(payload, dict) else {}
    return {str(node_id): output for node_id, output in outputs.items()}


def h3_prompt_captures_complete(
    history_or_outputs: Any,
    capture_ids: Iterable[str] | None = None,
) -> bool:
    """Return whether every expected capture node has a non-empty prompt.

    A WS ``executed`` event can arrive with only the first stage even though
    the job ultimately completes.  Treating that partial payload as the final
    prompt makes the task card permanently hide later AddGuide stages, so the
    caller must fall back to /history until every capture is present.
    """
    ordered_capture_ids = [
        str(item) for item in (capture_ids or []) if str(item).strip()
    ]
    if not ordered_capture_ids:
        return True
    outputs_by_id = _outputs_by_id(history_or_outputs)
    return all(
        node_id in outputs_by_id
        and any(_text_values(outputs_by_id.get(node_id, {})))
        for node_id in ordered_capture_ids
    )


def extract_h3_final_prompt(
    history_or_outputs: Any,
    capture_ids: Iterable[str] | None = None,
) -> str:
    """Extract all captured prompts from /history or WS ``executed`` data.

    AddGuide long-video graphs have one capture node per actual H3 sampling
    stage.  Returning the first node made the task card look as if only the
    first stage existed, and hid whether a continuation prompt was correct.
    Preserve the capture-node order supplied by the submitter and join every
    stage prompt for the history/info view.
    """
    return "\n\n".join(
        extract_h3_final_prompt_stages(history_or_outputs, capture_ids)
    )


def extract_h3_final_prompt_stages(
    history_or_outputs: Any,
    capture_ids: Iterable[str] | None = None,
) -> list[str]:
    """Return one exact captured prompt per H3 sampling stage."""
    ordered_capture_ids = [
        str(item) for item in (capture_ids or []) if str(item).strip()
    ]
    allowed = set(ordered_capture_ids)
    outputs_by_id = _outputs_by_id(history_or_outputs)

    if allowed:
        ordered_node_ids = [
            node_id for node_id in ordered_capture_ids if node_id in outputs_by_id
        ]
    else:
        ordered_node_ids = list(outputs_by_id)

    captured: list[str] = []
    for node_id in ordered_node_ids:
        values = list(_text_values(outputs_by_id.get(node_id, {})))
        if values:
            captured.append("\n\n".join(values).strip())
    return [value for value in captured if value]
