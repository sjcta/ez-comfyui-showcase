"""Direct MiniMax-H3 generation through Tela.

Tela jobs never enter a ComfyUI queue. The HTTP client refuses the production
ComfyUI / FastH3 ports. Reference and keyframe files are staged onto the Tela
host, then submitted as a JSON /v1/videos body so the options array stays intact.
"""

from __future__ import annotations

import json
import math
import os
import shlex
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

WORKFLOW_FILENAME = "mmx-h3-tela-int8.json"

DEFAULT_SERVE_URL = "http://10.10.10.75:8765"
DEFAULT_FL2VA_CHECKPOINT = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
DEFAULT_REF2VA_CHECKPOINT = "minimax_h3_ref2va_int8_convrot.safetensors"
DEFAULT_SSH_TARGET = "sjcta@10.10.10.75"
DEFAULT_TELA_BIN = "/home/sjcta/tela-eval/prefix/bin/tela"
DEFAULT_TELA_MODELS = "/home/sjcta/tela-eval/models"
DEFAULT_REMOTE_STAGE_DIR = "/home/sjcta/tela-eval/ez-staging"

# Production ComfyUI and FastH3 listeners. A mis-set EZ_TELA_URL must not
# submit work to any of these.
BLOCKED_PORTS = frozenset(set(range(8188, 8202)) | {18215})

MAX_IMAGE_REFS = 9
MAX_VIDEO_REFS = 1
MAX_AUDIO_REFS = 1
MAX_SECONDS = 15.0
MIN_SECONDS = 1.0
UPLOAD_LIMIT_BYTES = 60 * 1024 * 1024

# Undistilled 25-step schedule. Do not pair this with a 6-step LCM preset.
KNOTS_25 = (
    "1.0,0.986,0.972,0.957,0.940,0.923,0.905,0.885,0.864,0.842,0.818,0.792,"
    "0.765,0.735,0.702,0.667,0.628,0.585,0.538,0.486,0.429,0.364,0.290,0.207,0.111,0.0"
)

RESOLUTION_SIZES = {
    "0.4MP": ((480, 864), (576, 736), (640, 640), (736, 576), (864, 480), (992, 416)),
    "0.7MP": ((640, 1120), (736, 960), (832, 832), (960, 736), (1120, 640), (1312, 576)),
    "1MP": ((768, 1376), (896, 1184), (1024, 1024), (1184, 896), (1376, 768), (1568, 672)),
    "2MP": ((1088, 1920), (1248, 1664), (1440, 1440), (1664, 1248), (1920, 1088), (2208, 960)),
}

_AUDIO_MARKERS = {
    "ambient_only": "non_diegetic_music: N/A",
    "silent": "overall_soundscape: N/A\nnon_diegetic_music: N/A",
}

_MODE_ALIASES = {
    "auto": "auto",
    "text": "t2v",
    "t2v": "t2v",
    "t2va": "t2v",
    "文生视频": "t2v",
    "image": "i2v",
    "i2v": "i2v",
    "i2va": "i2v",
    "first_frame": "i2v",
    "首帧": "i2v",
    "图生视频": "i2v",
    "fl2va": "first_last",
    "first-last": "first_last",
    "first_last": "first_last",
    "首尾帧": "first_last",
    "l2va": "last_frame",
    "last-frame": "last_frame",
    "last_frame": "last_frame",
    "last": "last_frame",
    "末帧": "last_frame",
    "reference": "reference",
    "ref2va": "reference",
    "r2v": "reference",
    "全能参考": "reference",
    "多参考": "reference",
}


class TelaError(RuntimeError):
    """User-visible Tela failure. Never recovered by submitting to ComfyUI."""


@dataclass
class TelaJobSpec:
    route: str
    prompt: str
    width: int
    height: int
    frames: int
    seconds: float
    seed: int
    audio: str
    model: str
    sampler: str
    options: list[str]
    images: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    audios: list[str] = field(default_factory=list)
    clamped: list[str] = field(default_factory=list)

    @property
    def uses_keyframes(self) -> bool:
        return self.route in {"fl2va_first", "fl2va_last", "fl2va_first_last"}

    def request_json(self, *, refs: list[str] | None = None, first_frame: str = "", last_frame: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {
            "prompt": self.prompt,
            "model": self.model,
            "width": self.width,
            "height": self.height,
            "frames": self.frames,
            "seed": self.seed,
            "sampler": self.sampler,
            "audio": self.audio,
            "options": list(self.options),
        }
        if refs:
            payload["refs"] = list(refs)
        if first_frame:
            payload["first_frame"] = first_frame
        if last_frame:
            payload["last_frame"] = last_frame
        return payload

    def render_args(self, *, staged: dict[str, str], output_path: str) -> list[str]:
        args = [
            "render",
            "--checkpoint",
            self.model,
            "--quant",
            "dit=int8",
            "--lora",
            "none",
            "--sampler",
            self.sampler,
            "--cfg",
            "1.0",
            "--shift",
            "6/3" if self.route.startswith("fl2va") else "12/3",
            "--knots",
            KNOTS_25,
            "--width",
            str(self.width),
            "--height",
            str(self.height),
            "--frames",
            str(self.frames),
            "--seed",
            str(self.seed),
            "--audio",
            self.audio,
            "--prompt",
            f"@{staged['prompt']}" if staged.get("prompt") else self.prompt,
            "-o",
            output_path,
        ]
        if self.route == "fl2va_first":
            args.extend(["--first-frame", staged["first"]])
        elif self.route == "fl2va_last":
            args.extend(["--last-frame", staged["last"]])
        elif self.route == "fl2va_first_last":
            args.extend(["--first-frame", staged["first"], "--last-frame", staged["last"]])
        else:
            for key in ("images", "videos", "audios"):
                for path in staged.get(key, []):
                    args.extend(["--ref", path])
        return args


def is_tela_workflow(value: str | None) -> bool:
    return os.path.basename(str(value or "")) == WORKFLOW_FILENAME


def is_tela_job(job: dict | None) -> bool:
    job = job or {}
    if str(job.get("engine") or "") == "tela":
        return True
    return is_tela_workflow(str(job.get("workflow") or ""))


def frames_for_seconds(seconds: float) -> int:
    """MiniMax-H3 24 fps grid: max(5, round(seconds * 24)) snapped to 17k+5."""
    base = max(5, round(float(seconds) * 24))
    return int(base + (5 - (base % 17)) % 17)


def assert_tela_base_url(url: str) -> str:
    raw = str(url or "").strip().rstrip("/")
    if not raw:
        raise TelaError("未配置 Tela 服务地址（EZ_TELA_URL）")
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise TelaError(f"Tela 地址无效: {raw}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port in BLOCKED_PORTS:
        raise TelaError(
            f"拒绝把 Tela 请求发到端口 {port}。该端口属于 ComfyUI/FastH3，"
            "Tela 工作流不能进入 :8188、:8193、:8201 或其他 Comfy 端口。"
        )
    return raw


def serve_url_for_route(route: str) -> str:
    if route == "ref2va":
        specific = os.environ.get("EZ_TELA_REF2VA_URL", "").strip()
        if specific:
            return assert_tela_base_url(specific)
    return assert_tela_base_url(os.environ.get("EZ_TELA_URL", DEFAULT_SERVE_URL))


def _field(field_values: dict | None, suffix: str, default: Any = "") -> Any:
    values = field_values or {}
    if suffix in values:
        return values.get(suffix, default)
    needle = "::" + suffix
    for key, value in values.items():
        if str(key) == suffix or str(key).endswith(needle):
            return value
    return default


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        text = str(value).strip()
        if not text or text == "[]":
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = [part.strip() for part in text.split(",") if part.strip()]
        items = parsed if isinstance(parsed, list) else [parsed]
    names: list[str] = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("name") or item.get("filename") or item.get("path") or ""
        name = str(item or "").strip()
        if name:
            names.append(name)
    return names


def _clamp(names: list[str], limit: int, label: str, notes: list[str]) -> list[str]:
    if len(names) <= limit:
        return names
    notes.append(f"{label}最多 {limit} 个，已保留前 {limit} 个")
    return names[:limit]


def _normalize_mode(value: Any) -> str:
    raw = str(value or "auto").strip().lower()
    return _MODE_ALIASES.get(raw, raw if raw in {"auto", "t2v", "i2v", "first_last", "last_frame", "reference"} else "auto")


def _snap_size(width: int, height: int, quality: str) -> tuple[int, int]:
    buckets = RESOLUTION_SIZES.get(quality) or RESOLUTION_SIZES["0.4MP"]
    safe_width = width if width > 0 else 864
    safe_height = height if height > 0 else 480
    ratio = safe_width / safe_height
    return min(buckets, key=lambda size: abs(math.log((size[0] / size[1]) / ratio)))


def _checkpoint(route: str) -> str:
    if route == "ref2va":
        return os.environ.get("EZ_TELA_REF2VA_CHECKPOINT", DEFAULT_REF2VA_CHECKPOINT).strip() or DEFAULT_REF2VA_CHECKPOINT
    return os.environ.get("EZ_TELA_FL2VA_CHECKPOINT", DEFAULT_FL2VA_CHECKPOINT).strip() or DEFAULT_FL2VA_CHECKPOINT


def _options(route: str) -> list[str]:
    shift = "6/3" if route.startswith("fl2va") else "12/3"
    options = [
        "lora=none",
        "sampler=euler",
        "cfg=1.0",
        f"knots={KNOTS_25}",
        f"shift={shift}",
        "quant=dit=int8",
    ]
    if os.environ.get("EZ_TELA_SPARK", "").strip().lower() in {"1", "on", "true", "yes"}:
        options.extend([
            "spark=on",
            "spark_topk=0.15",
            "spark_warmup=0.12",
            "step_cache=tea",
            "step_cache_thresh=0.30",
        ])
    extra = os.environ.get("EZ_TELA_EXTRA_OPTIONS", "").strip()
    if extra:
        options.extend(part.strip() for part in extra.split(",") if part.strip())
    forbidden = ("w4a8", "w4a4", "nvfp4", "int4")
    for option in options:
        lowered = option.lower()
        if any(token in lowered for token in forbidden):
            raise TelaError(f"Tela 配置包含禁用量化 {option}。本工作流只使用 INT8，不下载也不加载 INT4/W4A8/NVFP4。")
    return options


def build_job_spec(field_values: dict | None, seed: int) -> TelaJobSpec:
    values = dict(field_values or {})
    mode = _normalize_mode(_field(values, "__h3_mode", "auto"))
    notes: list[str] = []
    images = _clamp(_as_list(_field(values, "__multi_reference_images", [])), MAX_IMAGE_REFS, "参考图", notes)
    videos = _clamp(_as_list(_field(values, "__multi_reference_videos", [])), MAX_VIDEO_REFS, "参考视频", notes)
    audios = _clamp(_as_list(_field(values, "__multi_reference_audios", [])), MAX_AUDIO_REFS, "参考音频", notes)
    prompt = str(_field(values, "prompt", "") or _field(values, "creative_brief", "") or "").strip()
    if not prompt:
        raise TelaError("请先填写视频描述")

    has_media = bool(images or videos or audios)
    if mode == "t2v":
        if has_media:
            raise TelaError("文生视频模式不能同时上传参考素材")
        route = "fl2va_t2v"
    elif mode == "i2v":
        if len(images) != 1 or videos or audios:
            raise TelaError("单图首帧模式需要且只能使用 1 张图片")
        route = "fl2va_first"
    elif mode == "first_last":
        if len(images) != 2 or videos or audios:
            raise TelaError("首尾帧模式需要且只能使用 2 张图片，依次作为首帧和尾帧")
        route = "fl2va_first_last"
    elif mode == "last_frame":
        if len(images) != 1 or videos or audios:
            raise TelaError("末帧模式需要且只能使用 1 张图片")
        route = "fl2va_last"
    elif mode == "reference":
        if not has_media:
            raise TelaError("全能参考模式至少需要 1 个图片、视频或音频素材")
        route = "ref2va"
    elif not has_media:
        route = "fl2va_t2v"
    else:
        route = "ref2va"

    try:
        seconds = float(_field(values, "__duration_seconds", 5) or 5)
    except (TypeError, ValueError) as exc:
        raise TelaError("视频时长必须是数字") from exc
    if seconds < MIN_SECONDS or seconds > MAX_SECONDS:
        raise TelaError(f"Tela 单段时长需要在 {MIN_SECONDS:g} 到 {MAX_SECONDS:g} 秒之间")

    quality = str(_field(values, "__h3_resolution_quality", "0.4MP") or "0.4MP").upper().replace(" ", "")
    if not quality.endswith("MP"):
        quality = f"{quality}MP"
    try:
        width = int(float(_field(values, "width", 864) or 864))
        height = int(float(_field(values, "height", 480) or 480))
    except (TypeError, ValueError):
        width, height = 864, 480
    width, height = _snap_size(width, height, quality if quality in RESOLUTION_SIZES else "0.4MP")

    audio_mode = str(_field(values, "__audio_mode", "native") or "native").strip().lower()
    if audio_mode in {"silent", "none", "off"}:
        audio = "none"
    elif videos or audios:
        audio = "forced"
    else:
        audio = "generate"
    marker = _AUDIO_MARKERS.get(audio_mode)
    if marker and marker.split("\n", 1)[0] not in prompt:
        prompt = prompt.rstrip() + "\n" + marker

    try:
        seed_value = int(seed)
    except (TypeError, ValueError):
        seed_value = 0
    if seed_value < 0:
        seed_value = 0

    return TelaJobSpec(
        route=route,
        prompt=prompt,
        width=width,
        height=height,
        frames=frames_for_seconds(seconds),
        seconds=seconds,
        seed=seed_value,
        audio=audio,
        model=_checkpoint(route),
        sampler="euler",
        options=_options(route),
        images=images if route == "ref2va" else images,
        videos=videos if route == "ref2va" else [],
        audios=audios if route == "ref2va" else [],
        clamped=notes,
    )


def resolve_local_media(input_dir: str, name: str) -> str:
    normalized = str(name or "").replace("\\", "/").lstrip("/")
    if not normalized or normalized.startswith("../") or "/../" in f"/{normalized}":
        raise TelaError(f"非法参考文件路径: {name}")
    root = os.path.abspath(input_dir)
    candidate = os.path.abspath(os.path.join(root, normalized))
    if os.path.commonpath([root, candidate]) != root:
        raise TelaError(f"非法参考文件路径: {name}")
    if os.path.isfile(candidate):
        return candidate
    output_root = os.path.abspath(os.path.join(os.path.dirname(root), "outputs"))
    output_path = os.path.abspath(os.path.join(output_root, normalized))
    if os.path.commonpath([output_root, output_path]) == output_root and os.path.isfile(output_path):
        return output_path
    raise TelaError(f"找不到参考文件: {name}")


class TelaServeClient:
    def __init__(self, base_url: str, timeout: float = 120.0):
        self.base_url = assert_tela_base_url(base_url)
        self.timeout = timeout

    def _request(self, method: str, path: str, *, data: bytes | None = None, headers: dict | None = None) -> tuple[int, bytes, str]:
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers=headers or {},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.read(), response.headers.get_content_type()
        except urllib.error.HTTPError as exc:
            body = exc.read()
            message = ""
            try:
                payload = json.loads(body.decode("utf-8", errors="replace") or "{}")
                error = payload.get("error") if isinstance(payload, dict) else None
                if isinstance(error, dict):
                    message = str(error.get("message") or "")
                elif isinstance(payload, dict):
                    message = str(payload.get("message") or "")
            except json.JSONDecodeError:
                message = body.decode("utf-8", errors="replace")[:300]
            raise TelaError(message or f"Tela HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise TelaError(f"无法连接 Tela 服务 {self.base_url}: {exc.reason}") from exc

    def create_video(self, spec: TelaJobSpec, *, refs: list[str] | None = None, first_frame: str = "", last_frame: str = "") -> str:
        # JSON keeps the options array intact. tela serve's multipart parser
        # stores every scalar as a string, so knots/lora/shift would be dropped.
        # Reference files are staged on the Tela host and passed as paths.
        payload = spec.request_json(refs=refs, first_frame=first_frame, last_frame=last_frame)
        encoded = json.dumps(payload).encode("utf-8")
        if len(encoded) > UPLOAD_LIMIT_BYTES:
            raise TelaError("Tela 请求超过 64MiB 上限")
        status, raw, _content_type = self._request(
            "POST",
            "/v1/videos",
            data=encoded,
            headers={"Content-Type": "application/json"},
        )
        if status not in {200, 201, 202}:
            raise TelaError(f"Tela 提交失败: HTTP {status}")
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise TelaError("Tela 返回了无法解析的提交结果") from exc
        video_id = str((parsed or {}).get("id") or "")
        if not video_id:
            raise TelaError("Tela 没有返回视频任务 id")
        return video_id

    def get_video(self, video_id: str) -> dict:
        _status, raw, _content_type = self._request("GET", f"/v1/videos/{video_id}")
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise TelaError("Tela 返回了无法解析的任务状态") from exc
        if not isinstance(parsed, dict):
            raise TelaError("Tela 任务状态格式无效")
        return parsed

    def download(self, video_id: str, dest: str) -> str:
        _status, raw, _content_type = self._request("GET", f"/v1/videos/{video_id}/content")
        if not raw:
            raise TelaError("Tela 返回了空视频")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as handle:
            handle.write(raw)
        return dest

    def delete(self, video_id: str) -> None:
        if not video_id:
            return
        try:
            self._request("DELETE", f"/v1/videos/{video_id}")
        except TelaError:
            return


def cancel_tela_video(base_url: str, video_id: str) -> None:
    if not video_id:
        return
    try:
        TelaServeClient(base_url or serve_url_for_route("fl2va_t2v"), timeout=10).delete(video_id)
    except TelaError:
        return


def _ssh_target() -> str:
    return os.environ.get("EZ_TELA_SSH_TARGET", "").strip()


def _ssh_command(remote_command: str) -> list[str]:
    target = _ssh_target()
    if not target:
        raise TelaError(
            "首帧/尾帧或 CLI 传输需要 SSH 到 Tela 主机。请设置 EZ_TELA_SSH_TARGET，"
            "例如 sjcta@10.10.10.75，并使用密钥登录（BatchMode，不读取密码）。"
        )
    port = os.environ.get("EZ_TELA_SSH_PORT", "22").strip() or "22"
    return [
        "ssh",
        "-p",
        port,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        target,
        remote_command,
    ]


def _run_checked(command: list[str], timeout: float) -> str:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TelaError(f"Tela 远程命令失败: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:500]
        raise TelaError(detail or f"Tela 远程命令退出 {completed.returncode}")
    return completed.stdout


def stage_remote_file(local_path: str, remote_name: str) -> str:
    """Copy one file onto the Tela host and return the remote absolute path."""
    mapped = _mapped_remote_path(local_path)
    if mapped:
        return mapped
    target = _ssh_target()
    if not target:
        raise TelaError(
            "首帧/尾帧图片必须放在 Tela 主机上。请配置 EZ_TELA_SSH_TARGET 后重试，"
            "或改用「全能参考」，通过 HTTP 上传参考图。"
        )
    stage_dir = os.environ.get("EZ_TELA_REMOTE_STAGE_DIR", DEFAULT_REMOTE_STAGE_DIR).rstrip("/")
    remote_path = f"{stage_dir}/{uuid.uuid4().hex}-{os.path.basename(remote_name)}"
    _run_checked(_ssh_command(f"mkdir -p {shlex.quote(stage_dir)}"), timeout=30)
    port = os.environ.get("EZ_TELA_SSH_PORT", "22").strip() or "22"
    scp = [
        "scp",
        "-P",
        port,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        local_path,
        f"{target}:{remote_path}",
    ]
    _run_checked(scp, timeout=180)
    return remote_path


def _mapped_remote_path(local_path: str) -> str:
    remote_root = os.environ.get("EZ_TELA_REMOTE_INPUT_DIR", "").strip().rstrip("/")
    local_root = os.environ.get("EZ_TELA_LOCAL_INPUT_DIR", "").strip()
    if not remote_root or not local_root:
        return ""
    local_abs = os.path.abspath(local_path)
    root_abs = os.path.abspath(local_root)
    try:
        if os.path.commonpath([root_abs, local_abs]) != root_abs:
            return ""
    except ValueError:
        return ""
    relative = os.path.relpath(local_abs, root_abs).replace(os.sep, "/")
    return f"{remote_root}/{relative}"


def render_over_ssh(spec: TelaJobSpec, local_files: dict[str, Any], output_path: str) -> str:
    """Run `tela render` on the Spark and copy the mp4 back. No ComfyUI calls."""
    stage_dir = os.environ.get("EZ_TELA_REMOTE_STAGE_DIR", DEFAULT_REMOTE_STAGE_DIR).rstrip("/")
    work = f"{stage_dir}/{uuid.uuid4().hex}"
    _run_checked(_ssh_command(f"mkdir -p {shlex.quote(work)}"), timeout=30)
    staged: dict[str, Any] = {}
    prompt_remote = stage_remote_file(_write_prompt(spec.prompt), "prompt.txt")
    # stage_remote_file uses its own directory; move is unnecessary because render accepts any path.
    staged["prompt"] = prompt_remote
    if spec.route == "fl2va_first":
        staged["first"] = stage_remote_file(local_files["first"], "first.png")
    elif spec.route == "fl2va_last":
        staged["last"] = stage_remote_file(local_files["last"], "last.png")
    elif spec.route == "fl2va_first_last":
        staged["first"] = stage_remote_file(local_files["first"], "first.png")
        staged["last"] = stage_remote_file(local_files["last"], "last.png")
    else:
        for key in ("images", "videos", "audios"):
            staged[key] = [stage_remote_file(path, os.path.basename(path)) for path in local_files.get(key, [])]
    remote_out = f"{work}/out.mp4"
    tela_bin = os.environ.get("EZ_TELA_BIN", DEFAULT_TELA_BIN)
    models = os.environ.get("EZ_TELA_MODELS", DEFAULT_TELA_MODELS)
    rendered = spec.render_args(staged=staged, output_path=remote_out)
    remote = " ".join([
        f"TELA_MODELS={shlex.quote(models)}",
        shlex.quote(tela_bin),
        *[shlex.quote(part) for part in rendered],
    ])
    _run_checked(_ssh_command(remote), timeout=max(600, int(spec.seconds) * 180))
    port = os.environ.get("EZ_TELA_SSH_PORT", "22").strip() or "22"
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    _run_checked([
        "scp",
        "-P",
        port,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        f"{_ssh_target()}:{remote_out}",
        output_path,
    ], timeout=180)
    _run_checked(_ssh_command(f"rm -rf {shlex.quote(work)}"), timeout=30)
    return output_path


def _write_prompt(prompt: str) -> str:
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False)
    with handle:
        handle.write(prompt)
    return handle.name


def transport_name() -> str:
    value = os.environ.get("EZ_TELA_TRANSPORT", "serve").strip().lower()
    if value not in {"serve", "cli"}:
        raise TelaError("EZ_TELA_TRANSPORT 只能是 serve 或 cli")
    return value


def ffmpeg_normalize_video(source: str, frames: int) -> str:
    """Best-effort 24 fps guide. The original file is kept when ffmpeg is absent."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return source
    dest = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False).name
    command = [
        ffmpeg,
        "-y",
        "-i",
        source,
        "-r",
        "24",
        "-frames:v",
        str(max(5, frames)),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-an",
        dest,
    ]
    try:
        completed = subprocess.run(command, capture_output=True, timeout=180, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return source
    if completed.returncode != 0 or not os.path.isfile(dest) or os.path.getsize(dest) <= 0:
        return source
    return dest
