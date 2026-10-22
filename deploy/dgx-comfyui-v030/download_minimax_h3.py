#!/usr/bin/env python3
"""Download and verify the exact MiniMax-H3 ComfyUI model contract."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Xet high-performance mode repeatedly stalled on DGX Spark while buffering
# tens of GiB. The Hub HTTP backend supports byte-range resume and keeps this
# deployment bounded; callers can still override the setting explicitly.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

from huggingface_hub import hf_hub_download


REPO_ID = "Comfy-Org/MiniMax-H3"
REVISION = "0543966fbdce5ba05709a8f2031c94bdba629b4a"
BASE = Path("/home/sjcta/software/ComfyUI-Project")
MODEL_ROOT = BASE / "ComfyUI" / "models"
STAGING = BASE / ".model-staging" / f"minimax-h3-{REVISION[:12]}"

FILES = {
    "diffusion_models/minimax_h3_ref2va_int8_convrot.safetensors": (
        34_038_894_550,
        "9eef934046a0671bc8a5daf87100705e1478419c574cfde70c50fbe6885f76a9",
    ),
    "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors": (
        15_687_142_551,
        "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6",
    ),
    "vae/minimax_h3_video_vae_fp16.safetensors": (
        5_207_808_496,
        "7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522",
    ),
    "vae/minimax_h3_audio_vae_fp32.safetensors": (
        605_254_808,
        "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
    ),
}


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


def install_one(filename: str) -> tuple[str, str]:
    expected_size, expected_hash = FILES[filename]
    destination = MODEL_ROOT / filename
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


def main() -> None:
    STAGING.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(install_one, name): name for name in FILES}
        for future in as_completed(futures):
            filename, status = future.result()
            print(f"{status}: {filename}", flush=True)

    total = sum(size for size, _ in FILES.values())
    print(f"verified_total_bytes={total}", flush=True)
    print(f"verified_total_gib={total / 1024**3:.2f}", flush=True)


if __name__ == "__main__":
    main()
