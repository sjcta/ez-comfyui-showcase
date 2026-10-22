#!/usr/bin/env python3
"""Submit one ComfyUI API workflow and wait for a real output."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid


def _request_json(url: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {body[:2000]}") from error


def _set_override(workflow: dict, expression: str) -> None:
    target, raw_value = expression.split("=", 1)
    node_id, field = target.split(".", 1)
    workflow[node_id].setdefault("inputs", {})[field] = json.loads(raw_value)


def _output_refs(history: dict) -> list[dict]:
    refs: list[dict] = []
    for output in (history.get("outputs") or {}).values():
        if not isinstance(output, dict):
            continue
        for value in output.values():
            if not isinstance(value, list):
                continue
            refs.extend(item for item in value if isinstance(item, dict) and item.get("filename"))
    return refs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("workflow")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--set", action="append", default=[])
    parser.add_argument("--delete", action="append", default=[])
    parser.add_argument("--filename-prefix", default="")
    args = parser.parse_args()

    with open(args.workflow, encoding="utf-8") as handle:
        workflow = json.load(handle)
    for expression in args.set:
        _set_override(workflow, expression)
    for target in args.delete:
        node_id, field = target.split(".", 1)
        workflow[node_id].setdefault("inputs", {}).pop(field, None)
    if args.filename_prefix:
        for node in workflow.values():
            if isinstance(node, dict) and node.get("class_type") in {"SaveImage", "SaveVideo", "SaveAudio"}:
                node.setdefault("inputs", {})["filename_prefix"] = args.filename_prefix

    base_url = args.url.rstrip("/")
    started_at = time.time()
    response = _request_json(
        f"{base_url}/prompt",
        {"prompt": workflow, "client_id": f"v027-smoke-{uuid.uuid4().hex[:12]}"},
    )
    prompt_id = str(response.get("prompt_id") or "")
    if not prompt_id:
        raise RuntimeError(f"missing prompt_id: {response}")
    print(f"prompt_id={prompt_id}", flush=True)

    deadline = started_at + args.timeout
    while time.time() < deadline:
        history_response = _request_json(f"{base_url}/history/{prompt_id}")
        history = history_response.get(prompt_id) if isinstance(history_response, dict) else None
        if isinstance(history, dict):
            status = history.get("status") or {}
            status_text = str(status.get("status_str") or "")
            if status_text == "error":
                raise RuntimeError(json.dumps(status, ensure_ascii=False)[:4000])
            if status.get("completed"):
                refs = _output_refs(history)
                if not refs:
                    raise RuntimeError("prompt completed without output files")
                print(json.dumps({
                    "workflow": os.path.basename(args.workflow),
                    "prompt_id": prompt_id,
                    "elapsed_sec": round(time.time() - started_at, 3),
                    "outputs": refs,
                }, ensure_ascii=False, indent=2))
                return 0
        time.sleep(2)

    try:
        _request_json(f"{base_url}/interrupt", {})
        _request_json(f"{base_url}/queue", {"delete": [prompt_id]})
    except Exception:
        pass
    raise TimeoutError(f"prompt {prompt_id} timed out after {args.timeout}s")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"smoke failed: {error}", file=sys.stderr)
        sys.exit(1)
