"""MiniMax-H3 benchmark helpers for direct ComfyUI API runs.

The benchmark intentionally bypasses the EZ job queue.  It is an isolated
engineering harness for comparing existing API workflows against Sol Engine
with an explicit prompt, seed, canvas, frame count, and step count.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from modules.multi_reference_workflow import (
    MULTI_REFERENCE_IMAGES_FIELD,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"


@dataclass(frozen=True)
class BenchmarkProfile:
    name: str
    workflow: str
    steps: int
    category: str
    unet_name: str | None = None
    clip_name: str | None = None


FP8_DIT = "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"
FP8_CLIP = "qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors"


PROFILE_CATALOG = {
    "fp8_native_20": BenchmarkProfile(
        "fp8_native_20",
        "i2v_minimax_h3_uncen_int8_convrot.json",
        20,
        "matched",
        FP8_DIT,
        FP8_CLIP,
    ),
    "fp8_te_speed_20": BenchmarkProfile(
        "fp8_te_speed_20",
        "i2v_minimax_h3_uncen_te_speed_int8_convrot.json",
        20,
        "matched",
        FP8_DIT,
        FP8_CLIP,
    ),
    "fp8_triple_20": BenchmarkProfile(
        "fp8_triple_20",
        "mmx_h3_triple_accel_tir2v.json",
        20,
        "matched",
        FP8_DIT,
        FP8_CLIP,
    ),
    "native_20": BenchmarkProfile(
        "native_20", "i2v_minimax_h3_uncen_int8_convrot.json", 20, "product"
    ),
    "te_speed_20": BenchmarkProfile(
        "te_speed_20", "i2v_minimax_h3_uncen_te_speed_int8_convrot.json", 20, "product"
    ),
    "triple_20": BenchmarkProfile(
        "triple_20", "mmx_h3_triple_accel_tir2v.json", 20, "product"
    ),
    "te_speed_30": BenchmarkProfile(
        "te_speed_30", "i2v_minimax_h3_uncen_te_speed_int8_convrot.json", 30, "product"
    ),
    "turbo_4": BenchmarkProfile(
        "turbo_4", "i2v_minimax_h3_turbo_4step_dual_clock_int8.json", 4, "product"
    ),
}

SUITES = {
    "matched": ("fp8_native_20", "fp8_te_speed_20", "fp8_triple_20"),
    "product": ("native_20", "te_speed_30", "triple_20", "turbo_4"),
}


def _find_nodes(workflow: dict[str, Any], class_types: set[str]) -> list[tuple[str, dict]]:
    return [
        (str(node_id), node)
        for node_id, node in workflow.items()
        if isinstance(node, dict) and str(node.get("class_type") or "") in class_types
    ]


def prepare_comfyui_workflow(
    profile: BenchmarkProfile,
    *,
    prompt: str,
    width: int,
    height: int,
    frames: int,
    seed: int,
    filename_prefix: str,
) -> dict[str, Any]:
    """Materialize one existing H3 workflow as a text-to-video API prompt."""
    workflow_path = WORKFLOW_DIR / profile.workflow
    if not workflow_path.is_file():
        raise FileNotFoundError(workflow_path)
    workflow = json.loads(workflow_path.read_text(encoding="utf-8"))

    h3_nodes = _find_nodes(
        workflow, {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}
    )
    if len(h3_nodes) != 1:
        raise ValueError(f"{profile.workflow}: expected one H3 conditioning node")
    h3_id = h3_nodes[0][0]
    fields = {
        f"{h3_id}::{MULTI_REFERENCE_IMAGES_FIELD}": "[]",
        f"{h3_id}::__h3_mode": "t2v",
        f"{h3_id}::prompt": prompt,
    }
    apply_multi_reference_image_mode_to_workflow(workflow, fields, profile.workflow)

    if profile.unet_name:
        unet_nodes = _find_nodes(workflow, {"UNETLoader"})
        if len(unet_nodes) != 1:
            raise ValueError(f"{profile.workflow}: expected one UNETLoader node")
        unet_nodes[0][1].setdefault("inputs", {})["unet_name"] = profile.unet_name
    if profile.clip_name:
        clip_nodes = _find_nodes(workflow, {"CLIPLoader"})
        if len(clip_nodes) != 1:
            raise ValueError(f"{profile.workflow}: expected one CLIPLoader node")
        clip_nodes[0][1].setdefault("inputs", {})["clip_name"] = profile.clip_name

    h3_nodes = _find_nodes(
        workflow, {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}
    )
    if len(h3_nodes) != 1:
        raise ValueError(f"{profile.workflow}: text-only materialization lost H3 node")
    h3_inputs = h3_nodes[0][1].setdefault("inputs", {})
    h3_inputs.update(
        {
            "prompt": prompt,
            "width": int(width),
            "height": int(height),
            "length": int(frames),
        }
    )
    for key in list(h3_inputs):
        if key.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
            h3_inputs.pop(key, None)
    for key in ("first_frame", "last_frame", "ref_image_size", "audio_vae"):
        h3_inputs.pop(key, None)

    noise_nodes = _find_nodes(workflow, {"RandomNoise"})
    if len(noise_nodes) != 1:
        raise ValueError(f"{profile.workflow}: expected one RandomNoise node")
    noise_nodes[0][1].setdefault("inputs", {})["noise_seed"] = int(seed)

    scheduler_nodes = _find_nodes(workflow, {"BasicScheduler"})
    if len(scheduler_nodes) != 1:
        raise ValueError(f"{profile.workflow}: expected one BasicScheduler node")
    scheduler_nodes[0][1].setdefault("inputs", {})["steps"] = int(profile.steps)

    save_nodes = _find_nodes(workflow, {"SaveVideo"})
    if len(save_nodes) != 1:
        raise ValueError(f"{profile.workflow}: expected one SaveVideo node")
    save_nodes[0][1].setdefault("inputs", {})["filename_prefix"] = filename_prefix

    issues = validate_api_prompt(workflow)
    if issues:
        raise ValueError(f"{profile.workflow}: invalid API prompt: {issues}")
    return workflow


def request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 30,
) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def ensure_queue_idle(endpoint: str) -> None:
    queue = request_json(endpoint.rstrip("/") + "/queue", timeout=10)
    if queue.get("queue_running") or queue.get("queue_pending"):
        raise RuntimeError("ComfyUI queue is busy; benchmark submission was not started")


def missing_node_types(endpoint: str, workflow: dict[str, Any]) -> list[str]:
    object_info = request_json(endpoint.rstrip("/") + "/object_info", timeout=60)
    required = {
        str(node.get("class_type") or "")
        for node in workflow.values()
        if isinstance(node, dict) and node.get("class_type")
    }
    return sorted(required - set(object_info))


def _terminal_history(record: dict[str, Any]) -> bool:
    status = record.get("status") or {}
    if status.get("completed"):
        return True
    if status.get("status_str") in {"success", "error"}:
        return True
    messages = status.get("messages") or []
    return any(message and message[0] == "execution_error" for message in messages)


def wait_for_history(
    endpoint: str,
    prompt_id: str,
    *,
    timeout: float,
    poll_interval: float = 5,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    history_url = endpoint.rstrip("/") + "/history/" + urllib.parse.quote(prompt_id, safe="")
    while time.monotonic() < deadline:
        try:
            payload = request_json(history_url, timeout=30)
        except (OSError, json.JSONDecodeError):
            # A unified-memory H3 run can briefly starve the HTTP thread while
            # decoding.  The prompt remains alive in ComfyUI, so a transient
            # polling failure must not turn into a second submission.
            time.sleep(poll_interval)
            continue
        record = payload.get(prompt_id)
        if isinstance(record, dict) and _terminal_history(record):
            return record
        time.sleep(poll_interval)
    raise TimeoutError(f"prompt {prompt_id} did not finish within {timeout:.0f}s")


def output_descriptors(history: dict[str, Any]) -> list[dict[str, str]]:
    descriptors: list[dict[str, str]] = []
    for node_output in (history.get("outputs") or {}).values():
        if not isinstance(node_output, dict):
            continue
        for items in node_output.values():
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict) and item.get("filename"):
                    descriptors.append(
                        {
                            "filename": str(item["filename"]),
                            "subfolder": str(item.get("subfolder") or ""),
                            "type": str(item.get("type") or "output"),
                        }
                    )
    return descriptors


def download_outputs(
    endpoint: str,
    descriptors: list[dict[str, str]],
    destination: Path,
) -> list[str]:
    destination.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for index, item in enumerate(descriptors, start=1):
        query = urllib.parse.urlencode(item)
        suffix = Path(item["filename"]).suffix or ".bin"
        target = destination / f"output_{index:02d}{suffix}"
        urllib.request.urlretrieve(endpoint.rstrip("/") + "/view?" + query, target)
        saved.append(str(target))
    return saved


def run_profile(
    endpoint: str,
    profile: BenchmarkProfile,
    workflow: dict[str, Any],
    *,
    timeout: float,
    output_dir: Path,
) -> dict[str, Any]:
    ensure_queue_idle(endpoint)
    missing = missing_node_types(endpoint, workflow)
    if missing:
        raise RuntimeError(f"{profile.name}: missing ComfyUI node types: {', '.join(missing)}")

    client_id = "h3-bench-" + uuid.uuid4().hex[:12]
    started_at = time.time()
    response = request_json(
        endpoint.rstrip("/") + "/prompt",
        method="POST",
        payload={"prompt": workflow, "client_id": client_id},
        timeout=60,
    )
    prompt_id = str(response.get("prompt_id") or "")
    if not prompt_id:
        raise RuntimeError(f"{profile.name}: prompt rejected: {response}")
    history = wait_for_history(endpoint, prompt_id, timeout=timeout)
    finished_at = time.time()

    run_dir = output_dir / profile.name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "workflow.json").write_text(
        json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (run_dir / "history.json").write_text(
        json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    descriptors = output_descriptors(history)
    saved = download_outputs(endpoint, descriptors, run_dir)
    status = history.get("status") or {}
    result = {
        "engine": "comfyui",
        "profile": profile.name,
        "workflow": profile.workflow,
        "steps": profile.steps,
        "prompt_id": prompt_id,
        "status": status.get("status_str") or ("success" if status.get("completed") else "unknown"),
        "wall_seconds": round(finished_at - started_at, 3),
        "outputs": saved,
        "remote_outputs": descriptors,
        "started_at": started_at,
        "finished_at": finished_at,
    }
    (run_dir / "benchmark.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def render_report(results: list[dict[str, Any]]) -> str:
    lines = [
        "# MiniMax-H3 ComfyUI benchmark",
        "",
        "| Profile | Workflow | Steps | Status | Wall time |",
        "|---|---|---:|---|---:|",
    ]
    for result in results:
        lines.append(
            f"| {result['profile']} | `{result['workflow']}` | {result['steps']} | "
            f"{result['status']} | {result['wall_seconds']:.3f}s |"
        )
    lines.extend(
        [
            "",
            "Wall time is measured from `/prompt` acceptance until terminal `/history` state.",
            "It excludes instance cold-start because this harness requires an already-ready, idle lane.",
        ]
    )
    return "\n".join(lines) + "\n"
