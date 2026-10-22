#!/usr/bin/env python3
"""Download and verify the uncensored MiniMax-H3 text-encoder contract.

The official Comfy-Org MiniMax-H3 diffusion model, video VAE, and audio VAE are
installed by ``download_minimax_h3.py`` and are NOT re-downloaded here. This
script only adds the Ultra Heretic H3 conditioning encoder that replaces
``qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`` in the ``uncen`` workflows.

Default variant is INT8 ConvRot (24.55 GiB). BF16 (47.97 GiB) and the optional
generation tails used by the H3 prompt enhancer can be requested explicitly:

    python download_minimax_h3_uncen_te.py                 # int8 encoder only
    python download_minimax_h3_uncen_te.py --variant bf16  # bf16 encoder only
    python download_minimax_h3_uncen_te.py --with-tail     # encoder + tail
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Mirrors download_minimax_h3.py: Xet high-performance mode repeatedly stalled
# on DGX Spark while buffering tens of GiB. The Hub HTTP backend supports
# byte-range resume; callers can still override the setting explicitly.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

from huggingface_hub import hf_hub_download


REPO_ID = "ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot"
REVISION = "7ebbe3dcf9bc1cc2c1d08c344bd4390a6c7d261c"
BASE = Path("/home/sjcta/software/ComfyUI-Project")
MODEL_ROOT = BASE / "ComfyUI" / "models"
STAGING = BASE / ".model-staging" / f"minimax-h3-uncen-{REVISION[:12]}"

# repo filename -> (bytes, sha256)
ENCODERS = {
    "int8": (
        "qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors",
        26_363_476_151,
        "d84547412144b7c50a6ec77437a889b869d3ace88da77ef1775d3d2a4901c192",
    ),
    "bf16": (
        "qwen3vl_32b_h3_ultra_uncensored_heretic_bf16.safetensors",
        51_506_295_440,
        "bbcd92a732e911cfafd86960e0e26aacc6efe949e02f16a9641f201c62984860",
    ),
}

TAILS = {
    "int8": (
        "qwen3vl_32b_h3_generation_tail_50_63_int8_convrot.safetensors",
        7_609_128_707,
        "b5bb9bb8dc87cf11cbee241a2d95d6d42fe52cf695ed26c093ac321f31160b20",
    ),
    "bf16": (
        "qwen3vl_32b_h3_ultra_uncensored_heretic_generation_tail_50_63_bf16.safetensors",
        15_208_606_776,
        "dac2060bfe1c3a8919878d5a316ca6511e8e6f77db6cd134491ab87b1b39ab83",
    ),
}

# EZ keeps text encoders flat, matching the existing MiniMax-H3 contract and the
# CLIPLoader options already validated on the H3 lane.
DEST_SUBDIR = "text_encoders"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(16 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def valid(path: Path, expected_size: int, expected_hash: str) -> bool:
    return path.is_file() and path.stat().st_size == expected_size and sha256(path) == expected_hash


def download_with_retries(filename: str, attempts: int = 6) -> Path:
    for attempt in range(1, attempts + 1):
        try:
            return Path(
                hf_hub_download(
                    repo_id=REPO_ID,
                    filename=filename,
                    revision=REVISION,
                    local_dir=STAGING,
                )
            )
        except Exception as error:
            if attempt == attempts:
                raise
            delay = min(30, 2**attempt)
            print(
                f"download retry {attempt}/{attempts - 1} for {filename} "
                f"after {type(error).__name__}: sleeping {delay}s",
                flush=True,
            )
            time.sleep(delay)
    raise AssertionError("unreachable")


def install_one(entry: tuple[str, int, str]) -> tuple[str, str]:
    filename, expected_size, expected_hash = entry
    destination = MODEL_ROOT / DEST_SUBDIR / filename
    if valid(destination, expected_size, expected_hash):
        return filename, "already valid"

    downloaded = download_with_retries(filename)
    actual_size = downloaded.stat().st_size
    actual_hash = sha256(downloaded)
    if actual_size != expected_size or actual_hash != expected_hash:
        raise RuntimeError(
            f"checksum mismatch for {filename}: size={actual_size}, sha256={actual_hash}"
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".installing")
    shutil.copyfile(downloaded, temporary)
    os.replace(temporary, destination)
    if not valid(destination, expected_size, expected_hash):
        raise RuntimeError(f"post-install verification failed for {filename}")
    return filename, "downloaded and verified"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--variant",
        choices=sorted(ENCODERS),
        default="int8",
        help="conditioning-encoder precision to install (default: int8)",
    )
    parser.add_argument(
        "--with-tail",
        action="store_true",
        help="also install the matching generation tail for the H3 prompt enhancer",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    targets = [ENCODERS[args.variant]]
    if args.with_tail:
        targets.append(TAILS[args.variant])

    STAGING.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {pool.submit(install_one, entry): entry[0] for entry in targets}
        for future in as_completed(futures):
            filename, status = future.result()
            print(f"{status}: {filename}", flush=True)

    total = sum(size for _, size, _ in targets)
    print(f"verified_total_bytes={total}", flush=True)
    print(f"verified_total_gib={total / 1024**3:.2f}", flush=True)


if __name__ == "__main__":
    main()
