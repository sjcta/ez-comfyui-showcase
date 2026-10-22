#!/usr/bin/env python3
"""Run deterministic MiniMax-H3 workflow benchmarks against ComfyUI."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.h3_benchmark import (  # noqa: E402
    PROFILE_CATALOG,
    SUITES,
    prepare_comfyui_workflow,
    render_report,
    run_profile,
)


def _read_prompt(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        payload = json.loads(text)
        return str(payload.get("prompt") or "").strip()
    return text.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://10.10.10.75:8193")
    parser.add_argument("--suite", choices=sorted(SUITES), default="matched")
    parser.add_argument("--profile", action="append", choices=sorted(PROFILE_CATALOG))
    parser.add_argument("--prompt-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--width", type=int, default=832)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--frames", type=int, default=124)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--steps", type=int, help="override profile steps for smoke tests")
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.width % 32 or args.height % 32:
        parser.error("width and height must be multiples of 32")
    if args.frames < 5 or (args.frames - 5) % 17:
        parser.error("frames must follow the MiniMax-H3 17k+5 contract")

    prompt = _read_prompt(args.prompt_file)
    if not prompt:
        parser.error("prompt file is empty")
    profile_names = args.profile or list(SUITES[args.suite])
    args.output_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for profile_name in profile_names:
        profile = PROFILE_CATALOG[profile_name]
        if args.steps is not None:
            if args.steps < 1:
                parser.error("steps must be positive")
            profile = replace(profile, steps=args.steps)
        workflow = prepare_comfyui_workflow(
            profile,
            prompt=prompt,
            width=args.width,
            height=args.height,
            frames=args.frames,
            seed=args.seed,
            filename_prefix=f"h3_benchmark/{profile.name}",
        )
        if args.dry_run:
            target = args.output_dir / f"{profile.name}.workflow.json"
            target.write_text(
                json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"prepared {target}")
            continue
        result = run_profile(
            args.endpoint,
            profile,
            workflow,
            timeout=args.timeout,
            output_dir=args.output_dir,
        )
        results.append(result)
        print(json.dumps(result, ensure_ascii=False))

    if results:
        report = render_report(results)
        report_path = args.output_dir / "REPORT.md"
        report_path.write_text(report, encoding="utf-8")
        print(f"wrote {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
