#!/usr/bin/env python3
"""Install the official MiniMax-H3 pruned INT8 models for the triple lane.

This intentionally uses the Hub HTTP backend instead of Xet. The DGX Spark
network has previously cancelled long Xet streams; hf_hub_download preserves
the partial HTTP download and can resume it on the next attempt.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

from huggingface_hub import hf_hub_download


REPO_ID = "Comfy-Org/MiniMax-H3"
REVISION = "eb8a16107c595128b3a578f82d2ce2f75920c355"
BASE = Path("/home/sjcta/software/ComfyUI-Project")
MODEL_ROOT = BASE / "ComfyUI" / "models"
STAGING = BASE / ".model-staging" / f"minimax-h3-triple-{REVISION[:12]}"

FILES = {
    "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors": (
        20_970_379_616,
        "e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a",
    ),
    "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors": (
        20_970_379_616,
        "9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779",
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


def download_with_retries(filename: str, attempts: int = 8) -> Path:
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
            delay = min(60, 2**attempt)
            print(
                f"download retry {attempt}/{attempts - 1} for {filename} "
                f"after {type(error).__name__}: sleeping {delay}s",
                flush=True,
            )
            time.sleep(delay)
    raise AssertionError("unreachable")


def install_one(filename: str) -> None:
    expected_size, expected_hash = FILES[filename]
    destination = MODEL_ROOT / filename
    if valid(destination, expected_size, expected_hash):
        print(f"already valid: {filename}", flush=True)
        return
    if destination.exists() and destination.stat().st_size == 0:
        destination.unlink()

    downloaded = download_with_retries(filename)
    try:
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
        print(f"downloaded and verified: {filename}", flush=True)
    finally:
        if downloaded.is_file() and downloaded != destination:
            downloaded.unlink()


def main() -> None:
    STAGING.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        install_one(filename)
    print("verified_total_bytes=" + str(sum(size for size, _ in FILES.values())), flush=True)


if __name__ == "__main__":
    main()
