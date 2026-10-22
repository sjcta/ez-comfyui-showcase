#!/usr/bin/env python3
"""Submit one workflow through EZ ComfyUI and wait for its final job result."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import _create_token  # noqa: E402


TERMINAL_STATUSES = {"done", "error", "failed", "cancelled"}


def synchronize_seed_fields(fields: dict, seed: int) -> dict:
    """Make the requested benchmark seed reach every exposed sampler seed field."""
    synchronized = dict(fields or {})
    for key in tuple(synchronized):
        field = str(key).rsplit("::", 1)[-1].lower()
        if field in {"noise_seed", "seed"}:
            synchronized[key] = int(seed)
    return synchronized


def request_json(url: str, token: str, *, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {body[:4000]}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--fields", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--width", type=int, default=0)
    parser.add_argument("--height", type=int, default=0)
    parser.add_argument("--base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    fields = synchronize_seed_fields(
        json.loads(args.fields.read_text(encoding="utf-8")),
        args.seed,
    )
    token = _create_token("1ec621fd", "admin")
    started_at = time.time()
    submitted = request_json(
        args.base_url.rstrip("/") + "/api/generate",
        token,
        payload={
            "workflow": args.workflow,
            "fields": fields,
            "seed": args.seed,
            "width": args.width,
            "height": args.height,
            "prompt_strategy": "none",
        },
    )
    job_id = str(submitted.get("job_id") or "")
    if not job_id:
        raise RuntimeError(f"EZ submission returned no job_id: {submitted}")

    deadline = time.monotonic() + args.timeout
    last_status = ""
    job: dict = {}
    while time.monotonic() < deadline:
        job = request_json(args.base_url.rstrip("/") + f"/api/jobs/{job_id}", token)
        status = str(job.get("status") or "")
        if status != last_status:
            print(json.dumps({"job_id": job_id, "status": status, "message": job.get("message", "")}, ensure_ascii=False), flush=True)
            last_status = status
        if status in TERMINAL_STATUSES:
            break
        time.sleep(5)
    else:
        raise TimeoutError(f"EZ job {job_id} did not finish within {args.timeout:.0f}s")

    result = {
        "workflow": args.workflow,
        "seed": args.seed,
        "submitted_at": started_at,
        "elapsed_seconds": round(time.time() - started_at, 3),
        "submission": submitted,
        "job": job,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if job.get("status") != "done" or not (
        job.get("filename") or job.get("image_path") or job.get("image")
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
