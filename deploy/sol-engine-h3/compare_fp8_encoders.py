#!/usr/bin/env python3
"""Compare common FP8 language-model tensors across HF shards and ComfyUI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch
from safetensors import safe_open


def _normalise(name: str) -> str:
    for prefix in (
        "model.language_model.",
        "language_model.",
        "model.",
        "text_encoder.",
    ):
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def _index(paths: list[Path]) -> tuple[dict[str, tuple[Path, str]], list[str]]:
    index: dict[str, tuple[Path, str]] = {}
    duplicates: list[str] = []
    for path in paths:
        with safe_open(path, framework="pt", device="cpu") as handle:
            for raw_key in handle.keys():
                key = _normalise(raw_key)
                if key in index:
                    duplicates.append(key)
                else:
                    index[key] = (path, raw_key)
    return index, duplicates


def _tensor(location: tuple[Path, str]) -> torch.Tensor:
    path, key = location
    with safe_open(path, framework="pt", device="cpu") as handle:
        return handle.get_tensor(key)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hf-dir", type=Path, required=True)
    parser.add_argument("--comfy-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    hf_files = sorted(args.hf_dir.glob("model-*.safetensors"))
    if not hf_files:
        parser.error("no HF model shards found")
    if not args.comfy_file.is_file():
        parser.error("ComfyUI safetensors file not found")

    hf_index, hf_duplicates = _index(hf_files)
    comfy_index, comfy_duplicates = _index([args.comfy_file])
    common = sorted(set(hf_index) & set(comfy_index))
    shape_dtype_equal = 0
    byte_equal = 0
    mismatch_examples: list[dict[str, object]] = []
    for key in common:
        hf_tensor = _tensor(hf_index[key])
        comfy_tensor = _tensor(comfy_index[key])
        same_layout = hf_tensor.shape == comfy_tensor.shape and hf_tensor.dtype == comfy_tensor.dtype
        if same_layout:
            shape_dtype_equal += 1
        same_bytes = same_layout and torch.equal(
            hf_tensor.contiguous().view(torch.uint8),
            comfy_tensor.contiguous().view(torch.uint8),
        )
        if same_bytes:
            byte_equal += 1
        elif len(mismatch_examples) < 20:
            mismatch_examples.append(
                {
                    "key": key,
                    "hf_shape": list(hf_tensor.shape),
                    "comfy_shape": list(comfy_tensor.shape),
                    "hf_dtype": str(hf_tensor.dtype),
                    "comfy_dtype": str(comfy_tensor.dtype),
                }
            )

    result = {
        "hf_files": [str(path) for path in hf_files],
        "comfy_file": str(args.comfy_file),
        "hf_tensor_count": len(hf_index),
        "comfy_tensor_count": len(comfy_index),
        "common_tensor_count": len(common),
        "shape_dtype_equal_count": shape_dtype_equal,
        "byte_equal_count": byte_equal,
        "common_byte_equal_ratio": round(byte_equal / len(common), 6) if common else 0,
        "hf_only_count": len(set(hf_index) - set(comfy_index)),
        "comfy_only_count": len(set(comfy_index) - set(hf_index)),
        "duplicate_normalized_keys": {
            "hf": hf_duplicates,
            "comfy": comfy_duplicates,
        },
        "mismatch_examples": mismatch_examples,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if common and byte_equal == len(common) else 1


if __name__ == "__main__":
    raise SystemExit(main())
