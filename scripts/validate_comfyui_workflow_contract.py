#!/usr/bin/env python3
"""Validate API workflow node and required-input contracts against ComfyUI."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request


def _options(schema) -> list | None:
    if not isinstance(schema, list) or not schema:
        return None
    if isinstance(schema[0], list):
        return schema[0]
    if len(schema) > 1 and isinstance(schema[1], dict):
        options = schema[1].get("options")
        if isinstance(options, list) and all(not isinstance(item, dict) for item in options):
            return options
    return None


def validate(workflow: dict, object_info: dict) -> list[str]:
    issues: list[str] = []
    for node_id, node in workflow.items():
        if not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type") or "")
        info = object_info.get(class_type)
        if not info:
            issues.append(f"{node_id}: missing node {class_type}")
            continue
        inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        required = info.get("input", {}).get("required", {})
        if not isinstance(required, dict):
            continue
        for field, schema in required.items():
            has_input = field in inputs or any(str(key).startswith(f"{field}.") for key in inputs)
            if not has_input:
                issues.append(f"{node_id}:{class_type} missing required input {field}")
                continue
            if field not in inputs:
                continue
            value = inputs[field]
            if isinstance(value, list) and len(value) == 2:
                continue
            runtime_file_input = (
                (class_type == "LoadImage" and field == "image")
                or (class_type in {"LoadVideo", "VHS_LoadVideo"} and field in {"file", "video"})
                or (class_type in {"LoadAudio", "VHS_LoadAudio"} and field == "audio")
            )
            if runtime_file_input:
                continue
            options = _options(schema)
            if options and value not in options:
                issues.append(f"{node_id}:{class_type}.{field} invalid option {value!r}")
    return issues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("workflows", nargs="+")
    args = parser.parse_args()

    with urllib.request.urlopen(f"{args.url.rstrip('/')}/object_info", timeout=60) as response:
        object_info = json.load(response)

    failed = False
    for path in args.workflows:
        with open(path, encoding="utf-8") as handle:
            workflow = json.load(handle)
        issues = validate(workflow, object_info)
        print(f"{os.path.basename(path)}: {'ok' if not issues else 'failed'}")
        for issue in issues:
            print(f"  - {issue}")
        failed = failed or bool(issues)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
