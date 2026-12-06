from __future__ import annotations

import base64
import binascii
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[4]
ASSET_ROOT = ROOT / ".local" / "assets" / "images"
MAX_IMAGE_BYTES = 16 * 1024 * 1024
MODEL_NATIVE_MIMES = {"image/jpeg", "image/png"}

MIME_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}


def _data_url(mime: str, data: bytes) -> str:
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _parse_data_url(data_url: str) -> tuple[str, bytes]:
    if not data_url.startswith("data:image/") or ";base64," not in data_url:
        raise ValueError("invalid_data_url")
    header, payload = data_url.split(",", 1)
    mime = header.removeprefix("data:").split(";", 1)[0]
    if mime not in MIME_EXTENSIONS:
        raise ValueError("unsupported_image_type")
    try:
        data = base64.b64decode(payload, validate=True)
    except binascii.Error as exc:
        raise ValueError("invalid_image_payload") from exc
    if not data:
        raise ValueError("empty_image")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image_too_large")
    return mime, data


def save_image_payload(payload: dict) -> dict:
    data_url = str(payload.get("data_url") or "")
    mime, data = _parse_data_url(data_url)
    image_id = f"img_{uuid4().hex[:16]}"
    extension = MIME_EXTENSIONS[mime]
    ASSET_ROOT.mkdir(parents=True, exist_ok=True)

    image_path = ASSET_ROOT / f"{image_id}.{extension}"
    meta_path = ASSET_ROOT / f"{image_id}.json"
    image_path.write_bytes(data)
    meta = {
        "image_id": image_id,
        "filename": str(payload.get("filename") or image_path.name),
        "mime": mime,
        "size": len(data),
        "path": image_path.name,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "image_id": image_id,
        "filename": meta["filename"],
        "mime": mime,
        "size": len(data),
        "preview_url": "",
    }


def load_image_data_url(image_id: str | None) -> str | None:
    if not image_id:
        return None
    meta_path = ASSET_ROOT / f"{image_id}.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    image_path = ASSET_ROOT / str(meta["path"])
    if not image_path.exists():
        return None
    mime = str(meta["mime"])
    data = image_path.read_bytes()
    model_mime, model_data = _model_compatible_image(image_path, mime, data)
    return _data_url(model_mime, model_data)


def _model_compatible_image(image_path: Path, mime: str, data: bytes) -> tuple[str, bytes]:
    if mime in MODEL_NATIVE_MIMES:
        return mime, data
    sips_path = shutil.which("sips")
    if not sips_path:
        return mime, data
    try:
        with tempfile.TemporaryDirectory(prefix="visionlab-vlm-image-") as temp_dir:
            output_path = Path(temp_dir) / "model_input.png"
            subprocess.run(
                [sips_path, "-s", "format", "png", str(image_path), "--out", str(output_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            )
            converted = output_path.read_bytes()
    except (OSError, subprocess.SubprocessError):
        return mime, data
    if not converted:
        return mime, data
    return "image/png", converted


def load_image_asset(image_id: str | None) -> dict | None:
    if not image_id:
        return None
    meta_path = ASSET_ROOT / f"{image_id}.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    image_path = ASSET_ROOT / str(meta["path"])
    if not image_path.exists():
        return None
    return {
        "image_id": image_id,
        "filename": str(meta.get("filename") or image_path.name),
        "mime": str(meta.get("mime") or "application/octet-stream"),
        "data": image_path.read_bytes(),
        "path": str(image_path),
    }
