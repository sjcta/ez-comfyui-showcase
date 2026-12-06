from __future__ import annotations

import gc
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np
import torch
from PIL import Image

try:
    import folder_paths
except ImportError:
    folder_paths = None

from .third_party.rfmsr.infer_rfmsr import RFMSRInferencer


_FALLBACK_MODEL_ROOT = Path(
    "/home/sjcta/software/ComfyUI-Project/ComfyUI/models/RFMSR"
)
_MODEL_CACHE: dict[tuple[str, str], RFMSRInferencer] = {}
_MODEL_LOCK = threading.RLock()


def _model_roots() -> list[Path]:
    roots: list[Path] = []
    configured = str(os.environ.get("EZ_RFMSR_MODEL_ROOT") or "").strip()
    if configured:
        roots.append(Path(configured))
    if folder_paths is not None:
        try:
            roots.extend(Path(path) for path in folder_paths.get_folder_paths("RFMSR"))
        except Exception:
            pass
        try:
            roots.append(Path(folder_paths.models_dir) / "RFMSR")
        except Exception:
            pass
    roots.append(_FALLBACK_MODEL_ROOT)

    result: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        normalized = str(root.expanduser())
        if normalized not in seen:
            seen.add(normalized)
            result.append(Path(normalized))
    return result


def _active_model_root() -> Path:
    for root in _model_roots():
        if root.exists():
            return root
    return _model_roots()[0]


def _checkpoint_names() -> list[str]:
    names: set[str] = set()
    for root in _model_roots():
        for folder in (root, root / "ckpts"):
            if folder.exists():
                names.update(path.name for path in folder.glob("*.safetensors"))
    return sorted(names) or [
        "rfmsr.safetensors",
        "rfmsr_os.safetensors",
        "rfmsr_consistency.safetensors",
    ]


def _resolve_checkpoint(root: Path, checkpoint: str) -> Path:
    safe_name = Path(str(checkpoint or "")).name
    for candidate in (root / "ckpts" / safe_name, root / safe_name):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f'RFMSR checkpoint "{safe_name}" not found under "{root}"'
    )


def _runtime_paths(spec: dict[str, Any]) -> tuple[Path, Path, Path, Path]:
    root = Path(str(spec["model_root"]))
    checkpoint = _resolve_checkpoint(root, str(spec["checkpoint"]))
    vae_root = root / "ckpts" / "stable-diffusion-2-1-base"
    vae_config = vae_root / "vae" / "config.json"
    vae_weights = vae_root / "vae" / "diffusion_pytorch_model.safetensors"
    if not vae_config.is_file() or not vae_weights.is_file():
        raise FileNotFoundError(
            f'SD2.1 VAE files are incomplete under "{vae_root / "vae"}"'
        )
    torch_cache = root / "ckpts" / "torch_cache"
    dino_weights = torch_cache / "checkpoints" / "dinov2_vitb14_pretrain.pth"
    dino_source = torch_cache / "facebookresearch_dinov2_main"
    if not dino_weights.is_file() or not dino_source.is_dir():
        raise FileNotFoundError(
            f'DINOv2 cache is incomplete under "{torch_cache}"'
        )
    model_config = (
        Path(__file__).resolve().parent
        / "third_party"
        / "rfmsr"
        / "configs"
        / "rfmsr.yaml"
    )
    return checkpoint, vae_root, torch_cache, model_config


def _load_inferencer(spec: dict[str, Any]) -> RFMSRInferencer:
    checkpoint, vae_root, torch_cache, model_config = _runtime_paths(spec)
    key = (str(checkpoint), str(spec["precision"]))
    keep_loaded = spec["memory_mode"] == "keep_loaded"
    with _MODEL_LOCK:
        if keep_loaded and key in _MODEL_CACHE:
            return _MODEL_CACHE[key]

        os.environ["EZ_RFMSR_TORCH_CACHE"] = str(torch_cache)
        inferencer = RFMSRInferencer()
        inferencer.load(
            vae_path=str(vae_root),
            rfmsr_path=str(checkpoint),
            model_config=str(model_config),
            denoise_device="cuda",
            precision=str(spec["precision"]),
        )
        if keep_loaded:
            _MODEL_CACHE[key] = inferencer
        return inferencer


def _release_inferencer(inferencer: RFMSRInferencer | None) -> None:
    if inferencer is None:
        return
    try:
        if hasattr(inferencer, "rfmsr"):
            inferencer.rfmsr.to("cpu")
        if hasattr(inferencer, "ae"):
            inferencer.ae.to("cpu")
        if getattr(inferencer, "venc", None) is not None:
            inferencer.venc.to("cpu")
    except Exception:
        pass
    del inferencer
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _tensor_to_pil(frame: torch.Tensor) -> Image.Image:
    array = (
        frame.detach()
        .to(device="cpu", dtype=torch.float32)
        .clamp(0.0, 1.0)
        .mul(255.0)
        .round()
        .to(torch.uint8)
        .numpy()
    )
    if array.shape[-1] == 4:
        array = array[..., :3]
    return Image.fromarray(array, mode="RGB")


def _pil_to_tensor(image: Image.Image) -> torch.Tensor:
    array = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(array.copy())


class RH_RFMSR_ModelLoader:
    @classmethod
    def INPUT_TYPES(cls):
        checkpoints = _checkpoint_names()
        default = (
            "rfmsr.safetensors"
            if "rfmsr.safetensors" in checkpoints
            else checkpoints[0]
        )
        return {
            "required": {
                "checkpoint": (checkpoints, {"default": default}),
                "precision": (
                    ["bfloat16", "float32"],
                    {"default": "bfloat16"},
                ),
                "memory_mode": (
                    ["unload_after_run", "keep_loaded"],
                    {"default": "unload_after_run"},
                ),
            }
        }

    RETURN_TYPES = ("RFMSR_MODEL",)
    RETURN_NAMES = ("rfmsr_model",)
    FUNCTION = "load_model"
    CATEGORY = "RFMSR"

    def load_model(
        self,
        checkpoint: str,
        precision: str,
        memory_mode: str,
    ):
        return (
            {
                "checkpoint": Path(str(checkpoint)).name,
                "precision": str(precision),
                "memory_mode": str(memory_mode),
                "model_root": str(_active_model_root()),
            },
        )


class RH_RFMSR_Upscale:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "rfmsr_model": ("RFMSR_MODEL",),
                "image": ("IMAGE",),
                "scale": (
                    "INT",
                    {"default": 2, "min": 1, "max": 4, "step": 1},
                ),
                "steps": (
                    "INT",
                    {"default": 15, "min": 1, "max": 30, "step": 1},
                ),
                "flow_sigma": (
                    "FLOAT",
                    {"default": 1.0, "min": 0.0, "max": 2.0, "step": 0.05},
                ),
                "seed": (
                    "INT",
                    {
                        "default": 42,
                        "min": 0,
                        "max": 1125899906842624,
                        "step": 1,
                    },
                ),
                "color_correction": (
                    ["wavelet", "adain", "ycbcr", "none"],
                    {"default": "wavelet"},
                ),
                "tile_mode": (
                    ["auto", "enabled", "disabled"],
                    {"default": "auto"},
                ),
                "tile_size": (
                    "INT",
                    {"default": 512, "min": 128, "max": 2048, "step": 16},
                ),
                "tile_stride": (
                    "INT",
                    {"default": 256, "min": 64, "max": 2048, "step": 16},
                ),
            }
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "upscale"
    CATEGORY = "RFMSR"

    def upscale(
        self,
        rfmsr_model: dict[str, Any],
        image: torch.Tensor,
        scale: int,
        steps: int,
        flow_sigma: float,
        seed: int,
        color_correction: str,
        tile_mode: str,
        tile_size: int,
        tile_stride: int,
    ):
        if image.ndim != 4 or image.shape[-1] not in (3, 4):
            raise ValueError(
                f"RFMSR expects IMAGE in BHWC RGB/RGBA format, got {tuple(image.shape)}"
            )
        tile_size = int(tile_size)
        tile_stride = min(int(tile_stride), tile_size)
        chopping = str(tile_mode) != "disabled"
        inferencer: RFMSRInferencer | None = None
        keep_loaded = rfmsr_model.get("memory_mode") == "keep_loaded"
        outputs: list[torch.Tensor] = []
        try:
            inferencer = _load_inferencer(rfmsr_model)
            for index, frame in enumerate(image):
                source = _tensor_to_pil(frame)
                with tempfile.NamedTemporaryFile(
                    suffix=".png",
                    prefix="ez_rfmsr_",
                    delete=False,
                ) as handle:
                    input_path = Path(handle.name)
                try:
                    source.save(input_path)
                    result = inferencer.infer(
                        str(input_path),
                        scale=float(scale),
                        steps=int(steps),
                        flow_sigma=float(flow_sigma),
                        seed=int(seed) + index,
                        chopping=chopping,
                        tile_size=tile_size,
                        tile_stride=tile_stride,
                        color_correction=str(color_correction),
                    )
                    outputs.append(_pil_to_tensor(result))
                finally:
                    input_path.unlink(missing_ok=True)
        finally:
            if not keep_loaded:
                _release_inferencer(inferencer)

        if not outputs:
            raise RuntimeError("RFMSR produced no output images")
        return (torch.stack(outputs, dim=0),)


NODE_CLASS_MAPPINGS = {
    "RH_RFMSR_ModelLoader": RH_RFMSR_ModelLoader,
    "RH_RFMSR_Upscale": RH_RFMSR_Upscale,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "RH_RFMSR_ModelLoader": "RFMSR Model Loader",
    "RH_RFMSR_Upscale": "RFMSR Image Upscale",
}
