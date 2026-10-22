"""Download the pinned ComfyUI repack, verify it, then atomically publish it."""
import hashlib
import os
from pathlib import Path
from huggingface_hub import hf_hub_download

REPO = 'FastVideo/FastVideo-FastH3-Comfy'
REVISION = 'ec1e3aa374a91c57b0b94a1623b7e657c0498cf2'
NAME = 'fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors'
SIZE = 22128378696
SHA256 = '0922785978dc9bfe1adf27d8b291b0ca763f9f165f882e6cb297c72fbb6deda8'
root = Path('/home/sjcta/software/ComfyUI-Project/ComfyUI-fasth3-v2-runtime')
target = root / 'models/diffusion_models' / NAME
source = target if target.exists() else Path(hf_hub_download(REPO, 'diffusion_models/' + NAME, revision=REVISION, local_dir=root / 'download'))
assert source.stat().st_size == SIZE, 'size mismatch'
hash_value = hashlib.sha256()
with source.open('rb') as stream:
    for chunk in iter(lambda: stream.read(16 * 1024 * 1024), b''):
        hash_value.update(chunk)
assert hash_value.hexdigest() == SHA256, 'sha256 mismatch'
target.parent.mkdir(parents=True, exist_ok=True)
if source != target:
    os.replace(source, target)
print('VERIFIED', target, SIZE, SHA256, flush=True)
