#!/usr/bin/env python3
"""Run one small, direct MiniMax-H3 stage for AddGuide continuation tests.

This is an engineering harness, not the EZ production queue.  Each stage is
an independent H3 sample.  A continuation stage receives a short tail guide
video in ComfyUI's input directory and starts from a fresh H3 AV latent.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
import sys

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.workflow_validation import validate_api_prompt


WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONTINUATION_WORKFLOWS = {
    "official8": "mmx-h3-add-ez-fl2va-ref2va-lora-8step.json",
    "native20_triple": "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json",
    "native20_baseline": "mmx_h3_add_guide_continuation_native20_baseline.json",
}
INITIAL_WORKFLOW = "i2v_minimax_h3_uncen_int8_convrot.json"


def _request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 60,
) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {body[:2000]}") from error


def _duration_to_frames(seconds: float) -> int:
    base = max(5, round(float(seconds) * 24))
    return int(base + (5 - (base % 17)) % 17)


def _load_workflow(
    stage: str,
    continuation_profile: str = "official8",
) -> tuple[dict[str, Any], str]:
    if stage not in {"initial", "continuation"}:
        raise ValueError("stage must be initial or continuation")
    # The EZ Director Ref2VA graph requires reference media, so it is not a
    # valid pure-text first stage.  Use the official Ref2VA node without any
    # reference slots for stage one; the continuation stage uses the new EZ
    # AddGuide graph.
    if continuation_profile not in CONTINUATION_WORKFLOWS:
        raise ValueError(
            "continuation_profile must be official8, native20_triple, or native20_baseline"
        )
    name = (
        INITIAL_WORKFLOW
        if stage == "initial"
        else CONTINUATION_WORKFLOWS[continuation_profile]
    )
    path = WORKFLOW_DIR / name
    workflow = json.loads(path.read_text(encoding="utf-8"))
    return workflow, name


def prepare_workflow(
    *,
    stage: str,
    duration: float,
    prompt: str,
    seed: int,
    steps: int,
    guide_name: str = "",
    guide_audio: bool = False,
    guide_image_name: str = "",
    guide_audio_name: str = "",
    width: int,
    height: int,
    filename_prefix: str,
    continuation_profile: str = "official8",
) -> tuple[dict[str, Any], str]:
    workflow, workflow_name = _load_workflow(stage, continuation_profile)
    frames = _duration_to_frames(duration)
    if stage == "initial":
        h3_inputs = workflow["20"]["inputs"]
        h3_inputs.update({"prompt": prompt, "width": int(width), "height": int(height), "length": frames})
        for key in list(h3_inputs):
            if key.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
                h3_inputs.pop(key, None)
        workflow.pop("10", None)
        workflow["33"]["inputs"]["steps"] = int(steps)
        workflow["30"]["inputs"]["noise_seed"] = int(seed)
        workflow["43"]["inputs"]["filename_prefix"] = filename_prefix
    else:
        aspect_ratio = "16:9 (Widescreen)" if width >= height else "9:16 (Portrait Widescreen)"
        workflow["115"]["inputs"].update({"megapixels": 0.4, "aspect_ratio": aspect_ratio})
        workflow["132"]["inputs"]["value"] = float(duration)
        expected_steps = 8 if continuation_profile == "official8" else 20
        if int(steps) != expected_steps:
            raise ValueError(
                f"the {continuation_profile} AddGuide workflow requires exactly {expected_steps} steps"
            )
        workflow["124"]["inputs"]["steps"] = expected_steps
        workflow["129"]["inputs"]["noise_seed"] = int(seed)
        workflow["600"]["inputs"].update({"creative_brief": prompt, "duration": float(duration), "task_mode": "T2VA"})
        workflow["146"]["inputs"]["filename_prefix"] = filename_prefix
        if guide_image_name or guide_audio_name:
            if not guide_image_name:
                raise ValueError("--guide-audio-name requires --guide-image-name")
            workflow["210"] = {
                "class_type": "LoadImage",
                "inputs": {"image": guide_image_name},
                "_meta": {"title": "H3 AddGuide experiment guide image"},
            }
            workflow["137"]["inputs"].update({
                "image": ["210", 0],
                "frame_idx": 0,
            })
            if guide_audio_name:
                workflow["212"] = {
                    "class_type": "LoadAudio",
                    "inputs": {"audio": guide_audio_name},
                    "_meta": {"title": "H3 AddGuide experiment guide audio"},
                }
                workflow["137"]["inputs"]["audio"] = ["212", 0]
            else:
                workflow["137"]["inputs"].pop("audio", None)
        else:
            if not guide_name:
                raise ValueError("continuation stage requires --guide-name or --guide-image-name")
            workflow["210"] = {
                "class_type": "LoadVideo",
                "inputs": {"file": guide_name},
                "_meta": {"title": "H3 AddGuide experiment guide video"},
            }
            workflow["211"] = {
                "class_type": "GetVideoComponents",
                "inputs": {"video": ["210", 0]},
                "_meta": {"title": "H3 AddGuide experiment guide components"},
            }
            workflow["137"]["inputs"].update({
                "image": ["211", 0],
                "frame_idx": 0,
            })
            if guide_audio:
                workflow["137"]["inputs"]["audio"] = ["211", 1]
            else:
                workflow["137"]["inputs"].pop("audio", None)

    issues = validate_api_prompt(workflow)
    if issues:
        raise ValueError(f"invalid API workflow: {issues}")
    return workflow, workflow_name


def _output_descriptors(history: dict[str, Any]) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for node_output in (history.get("outputs") or {}).values():
        if not isinstance(node_output, dict):
            continue
        for values in node_output.values():
            if not isinstance(values, list):
                continue
            for item in values:
                if isinstance(item, dict) and item.get("filename"):
                    refs.append({
                        "filename": str(item["filename"]),
                        "subfolder": str(item.get("subfolder") or ""),
                        "type": str(item.get("type") or "output"),
                    })
    return refs


def _wait_for_history(endpoint: str, prompt_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    history_url = endpoint.rstrip("/") + "/history/" + urllib.parse.quote(prompt_id, safe="")
    while time.monotonic() < deadline:
        try:
            payload = _request_json(history_url, timeout=30)
        except (OSError, json.JSONDecodeError):
            time.sleep(5)
            continue
        record = payload.get(prompt_id)
        if isinstance(record, dict):
            status = record.get("status") or {}
            messages = status.get("messages") or []
            if status.get("completed") or status.get("status_str") in {"success", "error"}:
                return record
            if any(message and message[0] == "execution_error" for message in messages):
                return record
        time.sleep(5)
    raise TimeoutError(f"prompt {prompt_id} did not finish within {timeout:.0f}s")


def run_stage(
    endpoint: str,
    workflow: dict[str, Any],
    workflow_name: str,
    *,
    output_dir: Path,
    timeout: float,
    stage: str,
    duration: float,
    prompt: str,
    seed: int,
    steps: int,
) -> dict[str, Any]:
    endpoint = endpoint.rstrip("/")
    queue = _request_json(endpoint + "/queue", timeout=15)
    if queue.get("queue_running") or queue.get("queue_pending"):
        raise RuntimeError("ComfyUI queue is busy; refusing to submit the experiment")
    object_info = _request_json(endpoint + "/object_info", timeout=60)
    required = {
        str(node.get("class_type") or "")
        for node in workflow.values()
        if isinstance(node, dict) and node.get("class_type")
    }
    missing = sorted(required - set(object_info))
    if missing:
        raise RuntimeError(f"missing ComfyUI node types: {', '.join(missing)}")

    started_at = time.time()
    response = _request_json(
        endpoint + "/prompt",
        method="POST",
        payload={
            "prompt": workflow,
            "client_id": "h3-addguide-experiment-" + uuid.uuid4().hex[:12],
        },
        timeout=60,
    )
    prompt_id = str(response.get("prompt_id") or "")
    if not prompt_id:
        raise RuntimeError(f"prompt rejected: {response}")
    history = _wait_for_history(endpoint, prompt_id, timeout)
    elapsed = time.time() - started_at
    status = history.get("status") or {}
    if status.get("status_str") == "error" or any(
        message and message[0] == "execution_error"
        for message in (status.get("messages") or [])
    ):
        raise RuntimeError(json.dumps(status, ensure_ascii=False)[:5000])

    descriptors = _output_descriptors(history)
    if not descriptors:
        raise RuntimeError("completed prompt has no output descriptors")
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for index, item in enumerate(descriptors, start=1):
        query = urllib.parse.urlencode(item)
        target = output_dir / f"{stage}_{index:02d}{Path(item['filename']).suffix or '.bin'}"
        urllib.request.urlretrieve(endpoint + "/view?" + query, target)
        saved.append(str(target))

    record = {
        "stage": stage,
        "workflow": workflow_name,
        "duration_seconds": duration,
        "frames": _duration_to_frames(duration),
        "steps": steps,
        "seed": seed,
        "prompt": prompt,
        "prompt_id": prompt_id,
        "status": status.get("status_str") or "success",
        "elapsed_seconds": round(elapsed, 3),
        "outputs": saved,
        "remote_outputs": descriptors,
    }
    (output_dir / f"{stage}_run.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / f"{stage}_workflow.json").write_text(
        json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://10.10.10.75:8193")
    parser.add_argument("--stage", choices=("initial", "continuation"), required=True)
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument(
        "--continuation-profile",
        choices=tuple(CONTINUATION_WORKFLOWS),
        default="official8",
    )
    parser.add_argument("--width", type=int, default=480)
    parser.add_argument("--height", type=int, default=864)
    parser.add_argument("--guide-name", default="")
    parser.add_argument("--guide-image-name", default="")
    parser.add_argument("--guide-audio-name", default="")
    parser.add_argument(
        "--guide-audio",
        action="store_true",
        help="also pass the guide video's audio into MiniMaxH3AddGuide",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--filename-prefix", required=True)
    parser.add_argument("--timeout", type=float, default=3600)
    args = parser.parse_args()
    if args.duration <= 0 or args.duration > 15:
        parser.error("each stage must be between 0 and 15 seconds")
    expected_steps = 8 if args.continuation_profile == "official8" else 20
    if args.stage == "continuation" and args.steps != expected_steps:
        parser.error(
            f"the {args.continuation_profile} AddGuide workflow requires --steps {expected_steps}"
        )
    if args.steps < 1:
        parser.error("steps must be positive")
    workflow, workflow_name = prepare_workflow(
        stage=args.stage,
        duration=args.duration,
        prompt=args.prompt,
        seed=args.seed,
        steps=args.steps,
        guide_name=args.guide_name,
        guide_audio=args.guide_audio,
        guide_image_name=args.guide_image_name,
        guide_audio_name=args.guide_audio_name,
        width=args.width,
        height=args.height,
        filename_prefix=args.filename_prefix,
        continuation_profile=args.continuation_profile,
    )
    run_stage(
        args.endpoint,
        workflow,
        workflow_name,
        output_dir=args.output_dir,
        timeout=args.timeout,
        stage=args.stage,
        duration=args.duration,
        prompt=args.prompt,
        seed=args.seed,
        steps=args.steps,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
