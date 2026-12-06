"""
modules/job_runner.py — 出图流程编排。

Ez ComfyUI v4.0 重构。
串联 instance_picker → instance_manager → step_calculator → ws_tracker，
管理实例信号量、vLLM 启停、图片下载和历史记录。

依赖: instance_picker, instance_manager, step_calculator, ws_tracker
不依赖 app.py 的任何内容（所有外部引用通过构造参数注入）。
"""

import asyncio
import glob
import json
import os
import random
import re
import shutil
import time
import urllib.request
import uuid
from datetime import datetime
from typing import Awaitable, Callable

from modules.instance_manager import InstanceManager
from modules.instance_picker import pick_best_instance, strict_preferred_instance_name
from modules.prompt_labels import infer_generation_label
from modules.media_outputs import collect_preferred_history_outputs, output_media_type, output_ref_rel_path, is_image_output
from modules.video_output_validation import VideoOutputValidationError, validate_video_output
from modules.audio_postprocess import postprocess_music3_audio_files
from modules.multi_reference_workflow import (
    apply_multi_reference_image_mode_to_workflow,
    finalize_minimax_h3_ez_director,
    finalize_minimax_h3_multishot,
    finalize_minimax_h3_promptor_all_in_one,
)
from modules.remote_prompt_status import (
    REMOTE_PROMPT_MISSING_GRACE_SECONDS,
    RemotePromptObservation,
    inspect_remote_prompt,
)
from modules.step_calculator import StepCalculator
from modules.comfyui_upload import (
    apply_qwen_frame_roll_to_workflow,
    ensure_workflow_images_available,
    prepare_h3_reference_videos,
    prepare_h3_t8_keyframes,
)
from modules.bernini_workflow import apply_bernini_mixed_mode_to_workflow
from modules.scail2_workflow import (
    apply_scail2_audio_mux_to_workflow,
    apply_scail2_model_variant_to_workflow,
)
from modules.minimax_h3_workflow import (
    H3_ADD_GUIDE_MAX_SECONDS,
    H3_ADD_GUIDE_WORKFLOW_NAMES,
    apply_h3_audio_mode,
    apply_h3_duration_to_frames,
    apply_h3_latent_upscale_scale,
    validate_h3_multishot_total_duration,
)
from modules.workflow_validation import describe_api_prompt_issues, validate_api_prompt
from modules.ws_tracker import WSTracker, TrackResult, PromptStartTimeout, PromptSubmitError
from modules.h3_prompt_capture import (
    H3_FINAL_PROMPT_FIELD,
    H3_FINAL_PROMPT_STAGES_FIELD,
    attach_h3_prompt_capture,
    extract_h3_final_prompt_stages,
    h3_prompt_captures_complete,
    prompt_capture_ids,
)
from modules.minimax_music3_local import (
    check_comfy_runtime_object_info as check_minimax_music3_runtime,
    is_music3_workflow,
    prepare_comfy_workflow as prepare_minimax_music3_comfy_workflow,
)
from modules.tela_client import (
    TelaError,
    TelaServeClient,
    build_job_spec,
    cancel_tela_video,
    ffmpeg_normalize_video,
    is_tela_job,
    is_tela_workflow,
    render_over_ssh,
    resolve_local_media,
    serve_url_for_route,
    stage_remote_file,
    transport_name,
)


# ComfyUI's standard sampler seed inputs are validated as unsigned 32-bit
# integers.  Keep this contract in the runner so queued and resumed jobs use
# the same bound as newly submitted jobs.
COMFYUI_SEED_MAX = 2**32 - 1


def normalize_comfy_seed(value) -> int:
    """Return a seed accepted by ComfyUI's standard sampler nodes."""
    try:
        seed = int(value)
    except (TypeError, ValueError):
        seed = 0
    return seed % (COMFYUI_SEED_MAX + 1)


def _is_image_output(filename: str) -> bool:
    return is_image_output(filename)


def _friendly_generation_error(err: Exception) -> str:
    text = str(err)
    if "TTS service request failed" in text:
        return f"TTS 运行服务不可用：{text.split('TTS service request failed:', 1)[-1].strip()[:140]}"
    if "Connection refused" in text or "Errno 61" in text or "Errno 111" in text:
        return "ComfyUI 连接被拒绝，请检查出图实例是否仍在运行"
    if "timed out" in text or "TimeoutError" in text:
        return "ComfyUI 响应超时，请稍后重试"
    return text[:200]


def _is_h3_video_workflow(workflow_path: str) -> bool:
    name = os.path.basename(str(workflow_path or "")).lower()
    return "h3" in name and (
        "video" in name or name.startswith(("i2v_", "mmx_h3", "mmx-h3"))
    )


def _h3_video_requires_audio(field_values: dict) -> bool:
    mode = "native"
    for key, value in (field_values or {}).items():
        if str(key) == "__audio_mode" or str(key).endswith("::__audio_mode"):
            mode = str(value or "native").strip().lower()
            break
    return mode not in {"silent", "none", "off"}


def _is_transient_comfyui_error(err: Exception) -> bool:
    text = str(err)
    markers = (
        "Connection refused",
        "Errno 61",
        "Errno 111",
        "timed out",
        "Temporary failure",
        "Connection reset",
        "Remote end closed connection",
        "HTTP Error 502",
        "HTTP Error 503",
        "HTTP Error 504",
        "Bad Gateway",
        "Service Unavailable",
        "Gateway Timeout",
    )
    return any(marker in text for marker in markers)


def _filter_retry_instances(instances: list[dict], workflow_name: str, failed_instances: set[str]) -> list[dict]:
    if not failed_instances or len(failed_instances) >= len(instances):
        return instances
    strict_preferred = strict_preferred_instance_name(workflow_name)
    if strict_preferred:
        return [
            inst for inst in instances
            if inst.get("name") == strict_preferred or inst.get("name") not in failed_instances
        ]
    return [inst for inst in instances if inst.get("name") not in failed_instances]


def _seed_limits_for_field(class_type: str, field: str) -> tuple[int, int] | None:
    if class_type == "T8QwenImage21FunAccPDD4Step" and field == "seed":
        return 0, COMFYUI_SEED_MAX
    if class_type in ("KSampler", "KSamplerAdvanced") and field in ("seed", "noise_seed"):
        return (0, COMFYUI_SEED_MAX)
    if class_type in ("RandomNoise", "SamplerCustom") and field == "noise_seed":
        return (0, COMFYUI_SEED_MAX)
    if class_type == "SeedVR2VideoUpscaler" and field == "seed":
        return (0, 4294967295)
    if class_type in ("FlashVSRNode", "FlashVSRNodeAdv") and field == "seed":
        return (0, 1125899906842624)
    return None


def _normalize_seed_value_for_field(class_type: str, field: str, value):
    limits = _seed_limits_for_field(class_type, field)
    if not limits:
        return value
    try:
        seed = int(value)
    except (TypeError, ValueError):
        return value
    mn, mx = limits
    if seed < mn:
        return mn
    if seed > mx:
        span = mx - mn + 1
        return mn + ((seed - mn) % span)
    return seed


DEFAULT_TRACK_TIMEOUT = 900
VIDEO_TRACK_TIMEOUT = 3600
# MiniMax-H3 is a large, exclusive video runtime.  Its observed 1MP work can
# exceed one hour, so a generic video timeout turns a healthy remote render
# into a false local failure.  The calculation below remains bounded for
# observability but remote queue/history stay authoritative after the estimate.
H3_TRACK_TIMEOUT_MIN = 90 * 60
H3_TRACK_TIMEOUT_MAX = 6 * 60 * 60
H3_FRAME_TIMEOUT_SECONDS = {
    "0.4MP": 25,
    "0.7MP": 30,
    "1MP": 35,
    "2MP": 55,
}
REMOTE_PROMPT_POLL_INTERVAL = 5
RUNNING_GENERATION_STATUSES = {"starting_comfyui", "preparing", "submitting", "generating", "downloading"}
INSTANCE_SELECTION_TIMEOUT = 300
INSTANCE_SELECTION_POLL_SECONDS = 2
INSTANCE_SELECTION_NOTICE_SECONDS = 5
H3_CUSTOM_NODE_PREFIXES = (
    "MiniMaxH3",
    "TESpeedMiniMaxH3",
    "SpectrumMiniMaxH3",
    "EZ_H3_",
)
H3_AUXILIARY_NODE_TYPES = ("FrameInterpolationModelLoader", "FrameInterpolate")
FASTVIDEO_CUSTOM_NODE_TYPES = (
    "VideoGenerator",
    "InferenceArgs",
    "VAEConfig",
    "TextEncoderConfig",
    "DITConfig",
)


class _SubmitStallRetry(Exception):
    """Internal signal to retry prompt submission without recursive run() calls."""


def _timestamp(value) -> float:
    try:
        timestamp = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return timestamp if timestamp > 0 else 0.0


def _duration_between(start, end) -> float:
    start_ts = _timestamp(start)
    end_ts = _timestamp(end)
    if not start_ts or not end_ts or end_ts < start_ts:
        return 0.0
    return round(end_ts - start_ts, 3)


def _build_generation_performance(job: dict, completed_at: float, execution_elapsed: float) -> dict:
    """Build stable stage timings without changing legacy duration_sec semantics."""
    job = job or {}
    completed_ts = _timestamp(completed_at) or time.time()
    created_ts = _timestamp(job.get("created_at_ts")) or completed_ts
    semaphore_ts = _timestamp(job.get("semaphore_acquired_at"))
    instance_start_ts = _timestamp(job.get("instance_starting_at"))
    instance_ready_ts = _timestamp(job.get("instance_ready_at"))
    submitted_ts = _timestamp(job.get("submitted_at"))
    download_started_ts = _timestamp(job.get("download_started_at"))
    was_running = job.get("instance_was_running")
    cold_start = None if was_running is None else not bool(was_running)

    queue_sec = _duration_between(created_ts, semaphore_ts)
    resource_prepare_sec = _duration_between(semaphore_ts, instance_start_ts)
    startup_sec = _duration_between(instance_start_ts, instance_ready_ts)
    prepare_sec = _duration_between(instance_ready_ts, submitted_ts)
    execution_sec = round(max(0.0, float(execution_elapsed or 0)), 3)
    download_sec = _duration_between(download_started_ts, completed_ts)
    total_sec = _duration_between(created_ts, completed_ts)
    measured_sec = sum((queue_sec, resource_prepare_sec, startup_sec, prepare_sec, execution_sec, download_sec))

    timestamp_keys = (
        "created_at_ts",
        "dispatching_at",
        "semaphore_acquired_at",
        "instance_probe_started_at",
        "instance_starting_at",
        "instance_ready_at",
        "submitted_at",
        "generating_at",
        "remote_done_at",
        "download_started_at",
    )
    timestamps = {
        key: _timestamp(job.get(key))
        for key in timestamp_keys
        if _timestamp(job.get(key))
    }
    timestamps["completed_at"] = completed_ts

    return {
        "version": 1,
        "cold_start": cold_start,
        "instance_was_running": was_running if isinstance(was_running, bool) else None,
        "durations": {
            "total_sec": total_sec,
            "queue_sec": queue_sec,
            "resource_prepare_sec": resource_prepare_sec,
            "startup_sec": startup_sec,
            "cold_start_sec": startup_sec if cold_start else 0.0,
            "prepare_sec": prepare_sec,
            "execution_sec": execution_sec,
            "download_sec": download_sec,
            "unaccounted_sec": round(max(0.0, total_sec - measured_sec), 3),
        },
        "timestamps": timestamps,
    }


def _workflow_field_value(fields: dict, field_name: str, default=""):
    if field_name in fields:
        return fields.get(field_name, default)
    suffix = f"::{field_name}"
    for key, value in fields.items():
        if str(key).endswith(suffix):
            return value
    return default


def _is_minimax_h3_workflow(workflow_path: str, job: dict) -> bool:
    name = os.path.basename(str(workflow_path or "")).lower()
    if ("minimax" in name or "mmx_h3" in name or "mmx-h3" in name) and "h3" in name:
        return True
    fields = (job or {}).get("fields") or {}
    if not isinstance(fields, dict):
        return False
    return any(
        str(key).endswith(("::__h3_resolution_quality", "::__duration_seconds"))
        for key in fields
    )


def _workflow_required_h3_nodes(workflow_path: str) -> tuple[str, ...]:
    """Return H3 custom nodes that must be loaded before submission."""
    if is_music3_workflow(workflow_path):
        return (
            "MiniMaxMusic3TextEncode",
            "EmptyMiniMaxMusic3LatentAudio",
            "VAEDecodeAudio",
            "VAEDecodeAudioTiled",
            "SaveAudioAdvanced",
        )
    if not _is_minimax_h3_workflow(workflow_path, {}):
        return ()
    try:
        with open(workflow_path, "r", encoding="utf-8") as handle:
            workflow = json.load(handle)
    except (OSError, TypeError, ValueError):
        return ("MiniMaxH3ReferenceToVideo",)
    workflow_types = {
        str(node.get("class_type"))
        for node in workflow.values()
        if isinstance(node, dict)
    }
    if "VideoGenerator" in workflow_types:
        # FastVideo's official ComfyUI node suite and VHS are separate from
        # Comfy-Org's native MiniMax H3 nodes. Probe the exact nodes used by
        # this workflow so a generic H3 instance cannot fail later at submit.
        required = {
            node_type
            for node_type in workflow_types
            if node_type in FASTVIDEO_CUSTOM_NODE_TYPES
            or node_type in {"VHS_LoadVideoPath", "VHS_VideoCombine"}
        }
        return tuple(sorted(required or {"VideoGenerator"}))
    node_types = sorted({
        str(node.get("class_type"))
        for node in workflow.values()
        if isinstance(node, dict)
        and (
            any(
                str(node.get("class_type", "")).startswith(prefix)
                for prefix in H3_CUSTOM_NODE_PREFIXES
            )
            or str(node.get("class_type", "")) in H3_AUXILIARY_NODE_TYPES
        )
    })
    return tuple(node_types) or ("MiniMaxH3ReferenceToVideo",)


def _apply_fastvideo_output_path(workflow: dict, instance: dict) -> None:
    """Use the output directory belonging to the selected FastVideo runtime."""
    output_path = str((instance or {}).get("fastvideo_output_dir") or "").strip()
    if not output_path:
        return
    for node in (workflow or {}).values():
        if not isinstance(node, dict) or node.get("class_type") != "VideoGenerator":
            continue
        node.setdefault("inputs", {})["output_path"] = output_path


def _h3_frame_count(fields: dict, workflow_name: str | None = None) -> int:
    raw_seconds = _workflow_field_value(fields, "__duration_seconds", "")
    try:
        seconds = float(raw_seconds)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds > 0:
        basename = os.path.basename(str(workflow_name or ""))
        max_seconds = H3_ADD_GUIDE_MAX_SECONDS if basename in H3_ADD_GUIDE_WORKFLOW_NAMES else 15.0
        seconds = max(1.0, min(max_seconds, seconds))
        base = max(5, round(seconds * 24))
        return int(base + (5 - (base % 17)) % 17)
    try:
        frames = int(float(_workflow_field_value(fields, "length", 0)))
    except (TypeError, ValueError):
        frames = 0
    return max(0, frames)


def _minimax_h3_track_timeout(job: dict) -> int:
    fields = (job or {}).get("fields") or {}
    fields = fields if isinstance(fields, dict) else {}
    quality = str(_workflow_field_value(fields, "__h3_resolution_quality", "")).upper().replace(" ", "")
    if quality not in H3_FRAME_TIMEOUT_SECONDS:
        pixels = int(job.get("width") or 0) * int(job.get("height") or 0)
        quality = (
            "2MP" if pixels >= 1_700_000
            else "1MP" if pixels >= 850_000
            else "0.7MP" if pixels >= 550_000
            else "0.4MP"
        )
    frames = _h3_frame_count(fields, job.get("workflow")) or 124
    estimate = 15 * 60 + frames * H3_FRAME_TIMEOUT_SECONDS[quality]
    return int(max(H3_TRACK_TIMEOUT_MIN, min(H3_TRACK_TIMEOUT_MAX, estimate)))


def _workflow_track_timeout(job: dict | None, workflow_path: str) -> int:
    job = job or {}
    if _is_minimax_h3_workflow(workflow_path, job):
        return _minimax_h3_track_timeout(job)
    fields = job.get("fields") or {}
    if isinstance(fields, dict):
        bernini_mode = str(fields.get("1::__bernini_mode") or fields.get("50::__bernini_mode") or fields.get("__bernini_mode") or "").lower()
        if bernini_mode in {"t2v", "v2v", "i2v", "r2v", "rv2v"}:
            return VIDEO_TRACK_TIMEOUT
    workflow_type = str(job.get("workflow_type") or "")
    workflow_name = os.path.basename(str(workflow_path or "")).lower()
    if "视频" in workflow_type or any(
        token in workflow_name for token in ("i2v", "t2v", "video", "ltx", "sulphur", "longcat", "avatar")
    ):
        return VIDEO_TRACK_TIMEOUT
    return DEFAULT_TRACK_TIMEOUT


def _workflow_prompt_start_timeout(workflow: dict) -> float:
    for node in (workflow or {}).values():
        if not isinstance(node, dict):
            continue
        if node.get("class_type") in {"ZEngineerCLIPLoader", "ZEngineerCLIPLoaderGGUF"}:
            return 600.0
        # MiniMax-H3 首次加载大模型（含原生音频模型）常超 45s，
        # 给足启动窗口，避免误判「提交后无响应」而重提/重启实例（进度回退到 0）。
        if node.get("class_type") in {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}:
            return 600.0
    return WSTracker.PROMPT_START_TIMEOUT


class JobRunner:
    """出图全流程编排器。

    从队列拿到 job 后，串行调用所有下层模块完成一次出图。
    通过依赖注入获取所有 app.py 级别的外部函数（broadcast/save_jobs/vllm 等）。

    生命周期: 由 _queue_worker 协程创建并运行。
    每个 job_id 对应一次 run() 调用。
    """

    def __init__(
        self,
        inst_mgr: InstanceManager,
        jobs: dict,
        history: list,
        # ── App 级别外部函数注入 ─────────────────────────────────────
        broadcast_fn: Callable[[dict], Awaitable[None]],
        add_log_fn: Callable[[str, str, str, str], None],  # level, phase, msg, job_id
        save_jobs_fn: Callable[[], None],
        save_history_fn: Callable[[], None],
        make_thumbnail_fn: Callable[[str], str | None],
        get_image_size_fn: Callable[[str], tuple[int, int]],
        # ── ComfyUI 通信函数 ─────────────────────────────────────────
        comfyui_up_fn: Callable[[str], bool],                         # url -> bool
        comfyui_get_fn: Callable[[str, str], dict | list],            # path, url -> json
        download_images_fn: Callable[[str, str, str, str], list],     # sync: job_id, pid, url, dir -> files
        # ── vLLM 管理函数 ────────────────────────────────────────────
        vllm_running_fn: Callable[[], bool],
        stop_vllm_fn: Callable[[], None],
        start_vllm_fn: Callable[[], None],
        # ── 实例操作函数 ─────────────────────────────────────────────
        get_node_by_id_fn: Callable[[str], dict | None],
        run_instance_action_fn: Callable[[dict, dict, str], bool],    # node, inst, action -> bool
        # ── 实例状态容器 ─────────────────────────────────────────────
        instance_semas: dict[str, asyncio.Semaphore],
        instance_group: dict[str, str],
        instance_last_active: dict[str, float],
        # ── 路径常量 ─────────────────────────────────────────────────
        output_dir: str = "",
        history_dir: str = "",
        input_dir: str = "",
        # ── 实例列表 ─────────────────────────────────────────────────
        get_enabled_instances_fn: Callable[[], list[dict]] | None = None,
        insert_gen_fn: Callable | None = None,
        protection_check_fn: Callable[[str, list[dict], float], None] | None = None,
        prepare_workflow_resource_fn: Callable[[str, dict], Awaitable[None]] | None = None,
        comfyui_post_fn: Callable[[str, dict, str], dict] | None = None,
        prepare_instance_memory_fn: Callable[[str, dict], Awaitable[None]] | None = None,
    ) -> None:
        """初始化 JobRunner。

        Args:
            inst_mgr: InstanceManager 实例。
            jobs: 共享的 jobs 字典引用。
            history: 共享的 history 列表引用。
            broadcast_fn: WebSocket 广播函数。
            add_log_fn: 日志记录函数。
            save_jobs_fn: 保存活跃 job 的函数。
            save_history_fn: 保存历史记录的函数。
            make_thumbnail_fn: 生成缩略图的函数。
            get_image_size_fn: 获取图片尺寸的函数。
            comfyui_up_fn: 检查 ComfyUI 是否在线的函数。
            comfyui_get_fn: 向 ComfyUI 发送 GET 请求的函数。
            download_images_fn: 下载远程 ComfyUI 输出图片的函数。
            comfyui_post_fn: 向 ComfyUI 发送 POST 请求的函数，用于模型组切换前释放缓存。
            vllm_running_fn: 检查 vLLM 是否在运行的函数。
            stop_vllm_fn: 停止 vLLM 的函数。
            start_vllm_fn: 启动 vLLM 的函数。
            get_node_by_id_fn: 按 ID 查找节点的函数。
            run_instance_action_fn: 执行实例 action 的函数。
            instance_semas: 实例级别的信号量字典。
            instance_group: 实例模型组字典。
            instance_last_active: 实例最后活跃时间字典。
            output_dir: ComfyUI 输出目录。
            history_dir: 历史图片目录。
            input_dir: 本地上传参考图目录。
            get_enabled_instances_fn: 获取已启用实例列表的函数。
            prepare_instance_memory_fn: 在启动目标实例前按需释放其他模型缓存的函数。
        """
        self._inst_mgr = inst_mgr
        self._jobs = jobs
        self._history = history
        self._broadcast = broadcast_fn
        self._add_log = add_log_fn
        self._save_jobs = save_jobs_fn
        self._save_history = save_history_fn
        self._insert_gen = insert_gen_fn or (lambda r, e: None)
        self._protection_check = protection_check_fn
        self._make_thumbnail = make_thumbnail_fn
        self._get_image_size = get_image_size_fn
        self._comfyui_up = comfyui_up_fn
        self._comfyui_get = comfyui_get_fn
        self._comfyui_post = comfyui_post_fn
        self._download_images = download_images_fn
        self._vllm_running = vllm_running_fn
        self._stop_vllm = stop_vllm_fn
        self._start_vllm = start_vllm_fn
        self._get_node_by_id = get_node_by_id_fn
        self._run_instance_action = run_instance_action_fn
        self._instance_semas = instance_semas
        self._instance_group = instance_group
        self._instance_last_active = instance_last_active
        self._output_dir = output_dir
        self._history_dir = history_dir
        self._input_dir = input_dir
        self._get_enabled_instances = get_enabled_instances_fn
        self._prepare_workflow_resource = prepare_workflow_resource_fn
        self._prepare_instance_memory = prepare_instance_memory_fn

        # ── 运行态 ──────────────────────────────────────────────────
        self._running_jobs: dict[str, asyncio.Task] = {}
        self._step_calculator = StepCalculator()
        self._submit_retry_limit = 3

    # ── Tela（不经过 ComfyUI）──────────────────────────────────────────

    async def _run_tela_job(
        self,
        job_id: str,
        workflow_path: str,
        field_values: dict,
        seed: int,
        img_width: int = 0,
        img_height: int = 0,
        user_id: str = "",
    ) -> None:
        """Render one Tela video. This method must not call ComfyUI."""
        job = self._jobs.get(job_id)
        if not job:
            return
        started = time.time()
        temp_files: list[str] = []
        client: TelaServeClient | None = None
        video_id = str(job.get("tela_video_id") or "")
        resume_only = bool(video_id)
        output_path = ""
        try:
            spec = build_job_spec(field_values, seed)
            os.environ.setdefault("EZ_TELA_LOCAL_INPUT_DIR", self._input_dir)
            base_url = str(job.get("tela_base_url") or "") or serve_url_for_route(spec.route)
            job["engine"] = "tela"
            job["instance"] = "Tela"
            job["workflow"] = os.path.basename(workflow_path)
            job["tela_route"] = spec.route
            job["tela_base_url"] = base_url
            job["width"] = spec.width
            job["height"] = spec.height
            job["prompt_id"] = ""
            job["status"] = "preparing"
            job["message"] = "准备 Tela 请求..."
            if spec.clamped:
                job["message"] = "；".join(spec.clamped)
            job["last_update"] = time.time()
            self._save_jobs()
            await self._broadcast({"type": "job_update", "job": job})
            if job.get("cancelled"):
                return

            if transport_name() == "cli":
                if resume_only:
                    raise TelaError("Tela CLI 渲染在重启后无法续接，请重新提交")
                local_files = self._tela_local_files(spec)
                output_path = self._tela_temp_output(job_id)
                temp_files.append(output_path)
                job["status"] = "generating"
                job["message"] = "Tela CLI 渲染中..."
                job["generating_at"] = time.time()
                job["last_update"] = time.time()
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": job})
                await asyncio.to_thread(render_over_ssh, spec, local_files, output_path)
            else:
                client = TelaServeClient(base_url, timeout=120)
                if not resume_only:
                    refs, first_frame, last_frame = await self._tela_serve_inputs(spec)
                    video_id = await asyncio.to_thread(
                        client.create_video,
                        spec,
                        refs=refs,
                        first_frame=first_frame,
                        last_frame=last_frame,
                    )
                    job["tela_video_id"] = video_id
                    self._save_jobs()
                output_path = await self._poll_tela(job_id, client, video_id)
                temp_files.append(output_path)

            if job_id not in self._jobs or self._jobs[job_id].get("cancelled"):
                return
            elapsed = max(0.0, time.time() - started)
            await self._save_output(
                job_id=job_id,
                prompt_id="",
                instance={"name": "Tela", "url": "", "_node_id": ""},
                workflow_path=workflow_path,
                field_values=field_values,
                seed=seed,
                elapsed=elapsed,
                img_width=spec.width or img_width,
                img_height=spec.height or img_height,
                user_id=user_id,
                local_media=[output_path],
            )
        except asyncio.CancelledError:
            if client and video_id:
                await asyncio.to_thread(client.delete, video_id)
            current = self._jobs.get(job_id)
            if current is not None and current.get("status") not in {"done", "cancelled"}:
                current["cancelled"] = True
                current["status"] = "cancelled"
                current["message"] = "任务已取消"
                current["last_update"] = time.time()
            raise
        except Exception as exc:
            if client and video_id:
                await asyncio.to_thread(client.delete, video_id)
            current = self._jobs.get(job_id)
            if current is not None and current.get("status") not in {"done", "cancelled"}:
                import traceback
                current["status"] = "error"
                current["message"] = str(exc)[:500] or "Tela 渲染失败"
                current["trace"] = traceback.format_exc()[:500]
                current["last_update"] = time.time()
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": current})
        finally:
            for path in temp_files:
                try:
                    if path and os.path.isfile(path):
                        os.remove(path)
                except OSError:
                    pass
            self._save_jobs()

    def _tela_temp_output(self, job_id: str) -> str:
        directory = os.path.join(self._output_dir, ".tela-tmp")
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, f"{job_id}.mp4")

    def _tela_local_files(self, spec) -> dict:
        files: dict = {"images": [], "videos": [], "audios": []}
        if spec.route == "fl2va_t2v":
            return files
        if spec.route == "fl2va_first":
            files["first"] = resolve_local_media(self._input_dir, spec.images[0])
        elif spec.route == "fl2va_last":
            files["last"] = resolve_local_media(self._input_dir, spec.images[0])
        elif spec.route == "fl2va_first_last":
            files["first"] = resolve_local_media(self._input_dir, spec.images[0])
            files["last"] = resolve_local_media(self._input_dir, spec.images[1])
        else:
            files["images"] = [resolve_local_media(self._input_dir, name) for name in spec.images]
            files["videos"] = [resolve_local_media(self._input_dir, name) for name in spec.videos]
            files["audios"] = [resolve_local_media(self._input_dir, name) for name in spec.audios]
        return files

    async def _tela_serve_inputs(self, spec) -> tuple[list[str], str, str]:
        local_files = self._tela_local_files(spec)
        if spec.uses_keyframes:
            first = ""
            last = ""
            if "first" in local_files:
                first = await asyncio.to_thread(stage_remote_file, local_files["first"], "first.png")
            if "last" in local_files:
                last = await asyncio.to_thread(stage_remote_file, local_files["last"], "last.png")
            return [], first, last
        videos = list(local_files.get("videos") or [])
        normalized = ""
        if videos:
            normalized = await asyncio.to_thread(ffmpeg_normalize_video, videos[0], spec.frames)
            if normalized != videos[0]:
                videos = [normalized]
            else:
                normalized = ""
        refs = []
        try:
            for path in list(local_files.get("images") or []) + videos + list(local_files.get("audios") or []):
                refs.append(await asyncio.to_thread(stage_remote_file, path, os.path.basename(path)))
        finally:
            if normalized and os.path.isfile(normalized):
                try:
                    os.remove(normalized)
                except OSError:
                    pass
        return refs, "", ""

    async def _poll_tela(self, job_id: str, client: TelaServeClient, video_id: str) -> str:
        job = self._jobs.get(job_id) or {}
        deadline = time.time() + _minimax_h3_track_timeout(job)
        dest = self._tela_temp_output(job_id)
        while True:
            current = self._jobs.get(job_id)
            if not current or current.get("cancelled"):
                await asyncio.to_thread(client.delete, video_id)
                raise TelaError("任务已取消")
            if time.time() > deadline:
                await asyncio.to_thread(client.delete, video_id)
                raise TelaError("Tela 渲染超时")
            status = await asyncio.to_thread(client.get_video, video_id)
            state = str(status.get("status") or "")
            try:
                pct = int(status.get("progress") or 0)
            except (TypeError, ValueError):
                pct = 0
            current["status"] = "generating"
            current["progress"] = {"pct": max(0, min(99, pct))}
            current["message"] = f"Tela {state or 'rendering'} {pct}%"
            current["generating_at"] = current.get("generating_at") or time.time()
            current["last_update"] = time.time()
            self._save_jobs()
            await self._broadcast({"type": "job_update", "job": current})
            if state == "completed":
                current["status"] = "downloading"
                current["message"] = "正在保存 Tela 视频..."
                current["download_started_at"] = time.time()
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": current})
                await asyncio.to_thread(client.download, video_id, dest)
                await asyncio.to_thread(client.delete, video_id)
                return dest
            if state == "failed":
                error = status.get("error") or {}
                message = error.get("message") if isinstance(error, dict) else str(error or "")
                raise TelaError(message or "Tela 渲染失败")
            await asyncio.sleep(2)

    def _probe_remote_prompt(self, instance: dict, prompt_id: str) -> RemotePromptObservation:
        """Fetch queue/history independently; a failed request is not a failed job."""
        history = None
        queue = None
        history_available = False
        queue_available = False
        inst_url = str((instance or {}).get("url") or "")
        try:
            history = self._comfyui_get(f"/history/{prompt_id}", inst_url)
            history_available = isinstance(history, dict)
        except Exception:
            pass
        try:
            queue = self._comfyui_get("/queue", inst_url)
            queue_available = isinstance(queue, dict)
        except Exception:
            pass
        return inspect_remote_prompt(
            prompt_id,
            history=history,
            queue=queue,
            history_available=history_available,
            queue_available=queue_available,
        )

    def _instance_has_required_nodes(
        self,
        instance: dict,
        required_node_types: tuple[str, ...],
    ) -> bool:
        """Check workflow-specific custom nodes, not only ComfyUI's port."""
        if not required_node_types:
            return True
        try:
            object_info = self._comfyui_get("/object_info", instance.get("url", ""))
        except Exception:
            return False
        if not isinstance(object_info, dict):
            return False
        return all(bool(object_info.get(node_type)) for node_type in required_node_types)

    async def _record_remote_prompt_observation(
        self,
        job_id: str,
        instance: dict,
        prompt_id: str,
        observation: RemotePromptObservation,
    ) -> dict:
        """Persist the latest remote proof so restart recovery can continue safely."""
        job = self._jobs.get(job_id)
        if not job:
            return {}
        now = time.time()
        previous = job.get("remote_tracking") or {}
        tracking = dict(previous) if isinstance(previous, dict) else {}
        previous_state = str(tracking.get("state") or "")
        tracking.update({
            "prompt_id": prompt_id,
            "instance": str((instance or {}).get("name") or ""),
            "state": observation.state,
            "detail": observation.detail,
            "checked_at": now,
            # queue/history prove lifecycle only; they cannot provide a
            # current sampler percentage after WebSocket progress is lost.
            "progress_source": "remote_status",
            "progress_known": False,
        })
        if observation.state in {"running", "pending", "completed", "failed"}:
            tracking["last_seen_at"] = now
            tracking.pop("missing_since", None)
        elif observation.state == "missing":
            tracking.setdefault("missing_since", now)

        messages = {
            "running": "任务执行中",
            "pending": "任务排队中",
            "unavailable": "正在确认任务状态",
            "missing": "正在确认任务状态",
        }
        if observation.state in messages:
            job["status"] = "generating"
            job["message"] = messages[observation.state]
        job["remote_tracking"] = tracking
        job["last_update"] = now
        self._save_jobs()

        last_announced = float(tracking.get("announced_at") or 0)
        should_announce = previous_state != observation.state or now - last_announced >= 30
        if should_announce:
            tracking["announced_at"] = now
            self._save_jobs()
            await self._broadcast({"type": "job_update", "job": job})
        if previous_state != observation.state:
            self._add_log(
                "info" if observation.state not in {"missing", "unavailable"} else "warn",
                "queue",
                f"远端任务状态：{observation.state}",
                job_id,
            )
        return tracking

    async def _await_remote_prompt_outcome(
        self,
        job_id: str,
        instance: dict,
        prompt_id: str,
        tracking_timeout: int,
    ) -> None:
        """Keep observing a submitted prompt until remote state proves an outcome.

        The timeout is an estimate for messaging only.  If ComfyUI still shows
        the prompt as pending/running (or cannot be reached), this loop keeps
        the local job recoverable instead of converting a live render to error.
        """
        started_at = time.monotonic()
        timeout_notified = False
        while True:
            job = self._jobs.get(job_id)
            if not job or job.get("cancelled"):
                raise RuntimeError("任务已取消")
            observation = self._probe_remote_prompt(instance, prompt_id)
            tracking = await self._record_remote_prompt_observation(
                job_id, instance, prompt_id, observation
            )
            if observation.completed:
                return
            if observation.failed:
                detail = f"：{observation.detail}" if observation.detail else ""
                raise RuntimeError(f"ComfyUI 执行出错{detail}")
            if observation.state == "missing":
                try:
                    missing_since = float(tracking.get("missing_since") or time.time())
                except (TypeError, ValueError):
                    missing_since = time.time()
                if time.time() - missing_since >= REMOTE_PROMPT_MISSING_GRACE_SECONDS:
                    raise RuntimeError("远端任务已确认丢失（queue 与 history 均无该 prompt_id）")
            if not timeout_notified and time.monotonic() - started_at >= tracking_timeout:
                timeout_notified = True
                job["message"] = "已超过预计时长，远端仍在运行，继续追踪结果"
                job["last_update"] = time.time()
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": job})
                self._add_log("warn", "queue", "超过预计时长，继续按 prompt_id 追踪", job_id)
            await asyncio.sleep(REMOTE_PROMPT_POLL_INTERVAL)

    def _running_generation_blockers(self, job_id: str) -> list[tuple[str, str]]:
        blockers: list[tuple[str, str]] = []
        for other_id, job in self._jobs.items():
            if other_id == job_id:
                continue
            status = str(job.get("status") or "")
            if status in RUNNING_GENERATION_STATUSES:
                blockers.append((other_id, str(job.get("instance") or "")))
        return blockers

    async def _wait_for_generation_turn(self, job_id: str, instance_name: str) -> bool:
        last_notice = 0.0
        while job_id in self._jobs:
            blockers = self._running_generation_blockers(job_id)
            if not blockers:
                return True
            now = time.time()
            if now - last_notice >= 5:
                blocker_instance = next((name for _jid, name in blockers if name), "")
                wait_for = blocker_instance or instance_name
                self._jobs[job_id]["status"] = "queued"
                self._jobs[job_id]["last_update"] = now
                self._jobs[job_id]["message"] = (
                    f"排队等待 {wait_for} 当前任务完成..."
                    if wait_for else "排队等待当前任务完成..."
                )
                self._jobs[job_id]["progress"] = {"pct": 0}
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                last_notice = now
            await asyncio.sleep(2)
        return False

    async def _release_model_cache_before_switch(
        self,
        job_id: str,
        instance: dict,
        workflow_name: str,
    ) -> None:
        """Release ComfyUI model memory before changing model groups.

        GB10 uses unified memory. Loading a second large model group before the
        previous group has been explicitly released can push the host into
        swap, even when the ComfyUI process itself is still healthy. Only do
        this when the tracked group actually changes; workflows in the same
        group keep the warm cache.
        """
        if not callable(self._comfyui_post):
            return

        instance_name = str(instance.get("name") or "")
        previous_group = str(self._instance_group.get(instance_name) or "")
        from modules.config import ModelGroup

        target_group = ModelGroup.extract_model_group(workflow_name)
        if not previous_group or previous_group == target_group:
            return

        self._jobs[job_id]["message"] = (
            f"切换模型组 {previous_group} → {target_group}，释放 ComfyUI 模型缓存..."
        )
        self._jobs[job_id]["progress"] = {"pct": 0}
        self._jobs[job_id]["last_update"] = time.time()
        self._save_jobs()
        await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

        try:
            await asyncio.to_thread(
                self._comfyui_post,
                "/free",
                {"unload_models": True, "free_memory": True},
                str(instance.get("url") or ""),
            )
        except Exception as exc:
            self._add_log(
                "error",
                "prepare",
                f"模型组切换前释放 ComfyUI 缓存失败: {exc}",
                job_id,
            )
            raise RuntimeError("模型组切换前释放 ComfyUI 模型缓存失败，已停止本次任务") from exc

        # Do not advertise the target group until its workflow has actually
        # reached the ComfyUI submission path below.
        self._instance_group[instance_name] = ""

    async def run(
        self,
        job_id: str,
        workflow_path: str,
        field_values: dict,
        seed: int,
        vllm_was_running: bool,
        img_width: int = 0,
        img_height: int = 0,
        user_id: str = "",
        preferred_instance: str = "",
        preferred_node_id: str = "",
    ) -> None:
        if is_tela_workflow(workflow_path):
            await self._run_tela_job(
                job_id=job_id,
                workflow_path=workflow_path,
                field_values=field_values,
                seed=seed,
                img_width=img_width,
                img_height=img_height,
                user_id=user_id,
            )
            return
        seed = normalize_comfy_seed(seed)
        while True:
            try:
                await self._run_attempt(
                    job_id=job_id,
                    workflow_path=workflow_path,
                    field_values=field_values,
                    seed=seed,
                    vllm_was_running=vllm_was_running,
                    img_width=img_width,
                    img_height=img_height,
                    user_id=user_id,
                    preferred_instance=preferred_instance,
                    preferred_node_id=preferred_node_id,
                )
                return
            except _SubmitStallRetry:
                preferred_instance = ""

    async def _run_attempt(
        self,
        job_id: str,
        workflow_path: str,
        field_values: dict,
        seed: int,
        vllm_was_running: bool,
        img_width: int = 0,
        img_height: int = 0,
        user_id: str = "",
        preferred_instance: str = "",
        preferred_node_id: str = "",
    ) -> None:
        """执行一次完整的出图流程。

        编排步骤:
        1. 选择最佳实例
        2. 如需则停止 vLLM
        3. 实例冷启动
        4. 获取实例信号量
        5. StepCalculator 计算进度信息
        6. WSTracker 追踪出图
        7. 下载输出图片
        8. 释放实例信号量
        9. 标记实例活跃
        10. 恢复 vLLM

        Args:
            job_id: 任务 ID。
            workflow_path: 工作流 JSON 文件路径。
            field_values: 字段值映射（nid::field → value）。
            seed: 随机种子。
            vllm_was_running: vLLM 是否正在运行（之后需恢复）。
            img_width: 图片宽度提示。
            img_height: 图片高度提示。
            user_id: 用户 ID（用于权限）。
        """
        sem: asyncio.Semaphore | None = None
        inst_held = False
        instance: dict | None = None
        inst_sem_key: str = ""
        prompt_id = ""
        restart_vllm_on_exit = True

        if is_tela_workflow(workflow_path):
            raise RuntimeError("Tela 工作流不能进入 ComfyUI 出图路径")

        try:
            workflow_name = os.path.basename(workflow_path)
            self._jobs[job_id]["dispatching_at"] = time.time()
            self._jobs[job_id]["status"] = "dispatching"
            self._jobs[job_id]["last_update"] = time.time()
            self._jobs[job_id]["message"] = "排队等待..."
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            # ── Phase 1: 选择最佳实例 ──────────────────────────────
            strict_preferred = strict_preferred_instance_name(workflow_name)
            required_instance_name = strict_preferred or preferred_instance
            required_node_types = _workflow_required_h3_nodes(workflow_path)
            selection_deadline = time.time() + INSTANCE_SELECTION_TIMEOUT
            selection_notice_at = 0.0
            while True:
                instances = self._get_enabled_instances() if self._get_enabled_instances else []
                failed_instances = set(self._jobs[job_id].get("failed_instances", []))
                instances = _filter_retry_instances(instances, workflow_name, failed_instances)
                if preferred_node_id:
                    instances = [inst for inst in instances if inst.get("_node_id") == preferred_node_id]

                if required_instance_name:
                    instance = next(
                        (inst for inst in instances if inst.get("name") == required_instance_name),
                        None,
                    )
                    if instance:
                        break
                elif instances:
                    instance = None
                    break

                if job_id not in self._jobs or self._jobs[job_id].get("cancelled"):
                    return
                now = time.time()
                if now >= selection_deadline:
                    target = required_instance_name or "可用实例"
                    raise TimeoutError(f"实例 {target} 在 {INSTANCE_SELECTION_TIMEOUT}s 内未上线")
                if now - selection_notice_at >= INSTANCE_SELECTION_NOTICE_SECONDS:
                    target = required_instance_name or "可用实例"
                    self._jobs[job_id]["status"] = "dispatching"
                    self._jobs[job_id]["last_update"] = now
                    self._jobs[job_id]["message"] = f"等待实例 {target} 上线..."
                    self._save_jobs()
                    await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                    selection_notice_at = now
                await asyncio.sleep(INSTANCE_SELECTION_POLL_SECONDS)

            def _affinity_getter(wf_name: str) -> str:
                return ""

            def _health_check(inst: dict) -> bool:
                # A stopped instance is still a valid candidate: the next phase
                # is responsible for cold-starting it and reporting real startup
                # failures. Filtering here would skip cold start entirely.
                return True

            def _queue_size(inst: dict) -> int:
                try:
                    q = self._comfyui_get("/queue", inst.get("url", ""))
                    if isinstance(q, dict):
                        running = len(q.get("queue_running", []))
                        pending = len(q.get("queue_pending", []))
                        return running + pending
                    return 999
                except Exception:
                    return 999

            def _local_queue_size(inst: dict) -> int:
                name = inst.get("name", "")
                if not name:
                    return 0
                active_status = {"dispatching", "queued", "starting_comfyui", "preparing", "submitting", "generating", "downloading"}
                return sum(
                    1
                    for jid, job in self._jobs.items()
                    if jid != job_id
                    and job.get("instance") == name
                    and job.get("status") in active_status
                )

            def _combined_queue_size(inst: dict) -> int:
                remote = _queue_size(inst)
                if remote >= 999:
                    return remote
                return remote + _local_queue_size(inst)

            def _group_getter(inst_name: str) -> str:
                return self._instance_group.get(inst_name, "")

            if instance is None:
                instance = await pick_best_instance(
                    instances=instances,
                    workflow_name=workflow_name,
                    affinity_getter=_affinity_getter,
                    health_check=_health_check,
                    queue_size_getter=_combined_queue_size,
                    group_getter=_group_getter,
                )

            if not instance:
                raise RuntimeError("没有可用实例")

            self._jobs[job_id]["instance"] = instance["name"]
            self._jobs[job_id]["target_node_id"] = instance.get("_node_id", "")
            self._jobs[job_id]["target_url"] = instance.get("url", "")

            # ── 获取实例信号量 ─────────────────────────────────────
            inst_sem_key = instance.get("name") or instance.get("id", "")
            sem = self._instance_semas.get(
                inst_sem_key,
                self._instance_semas.get(instance.get("id", ""), asyncio.Semaphore(1)),
            )

            self._jobs[job_id]["message"] = f"匹配实例 {instance['name']}..."
            self._jobs[job_id]["progress"] = {"pct": 0}
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            if not await self._wait_for_generation_turn(job_id, instance["name"]):
                return

            # ── Phase 2: 等待实例信号量 ────────────────────────────
            self._jobs[job_id]["status"] = "queued"
            self._jobs[job_id]["last_update"] = time.time()
            self._jobs[job_id]["message"] = f"排队等待 {instance['name']}..."
            self._jobs[job_id]["progress"] = {"pct": 0}
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            await sem.acquire()
            inst_held = True
            self._jobs[job_id]["sem_acquired"] = True
            self._jobs[job_id]["semaphore_key"] = inst_sem_key
            self._jobs[job_id]["semaphore_acquired_at"] = time.time()
            if self._jobs[job_id].get("cancelled"):
                return

            self._jobs[job_id]["instance_probe_started_at"] = time.time()
            health_fn = getattr(self._inst_mgr, "health", None)
            if callable(health_fn):
                try:
                    self._jobs[job_id]["instance_was_running"] = bool(
                        await health_fn(instance, force=True)
                    )
                except TypeError:
                    self._jobs[job_id]["instance_was_running"] = bool(await health_fn(instance))
                except Exception:
                    self._jobs[job_id]["instance_was_running"] = None
            else:
                self._jobs[job_id]["instance_was_running"] = None

            # ── Phase 3: 停止 vLLM（如需） ─────────────────────────
            if vllm_was_running:
                self._jobs[job_id]["message"] = "停止 vLLM 释放显存..."
                self._jobs[job_id]["progress"] = {"pct": 0}
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                self._stop_vllm()
                await asyncio.sleep(2)

            if self._prepare_instance_memory:
                await self._prepare_instance_memory(workflow_name, instance)

            # ── Phase 4: 实例冷启动 ────────────────────────────────
            self._jobs[job_id]["instance_starting_at"] = time.time()
            self._jobs[job_id]["status"] = "starting_comfyui"
            self._jobs[job_id]["message"] = f"启动 ComfyUI #{instance['name']}..."
            self._jobs[job_id]["progress"] = {"pct": 0}
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            try:
                if required_node_types:
                    await self._inst_mgr.ensure_running(
                        instance,
                        timeout=300,
                        ready_check=lambda candidate: self._instance_has_required_nodes(
                            candidate,
                            required_node_types,
                        ),
                    )
                else:
                    await self._inst_mgr.ensure_running(instance, timeout=300)
            except Exception as e:
                self._add_log("warn", "coldstart", f"冷启动失败: {e}", job_id)
                self._jobs[job_id]["message"] = (
                    f"实例 {instance['name']} 未 ready，已尝试 stop → start：{e}"
                )
                self._jobs[job_id]["progress"] = {"pct": 0}
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                raise

            await self._release_model_cache_before_switch(job_id, instance, workflow_name)

            self._jobs[job_id]["instance_ready_at"] = time.time()
            self._jobs[job_id]["status"] = "preparing"
            self._jobs[job_id]["message"] = f"实例 {instance['name']} 就绪，开始出图"
            self._jobs[job_id]["instance"] = instance["name"]
            self._jobs[job_id]["progress"] = {"pct": 0}
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            # ── Phase 5: 加载并准备 workflow ───────────────────────
            self._jobs[job_id]["status"] = "preparing"
            self._jobs[job_id]["message"] = "准备 workflow..."
            self._jobs[job_id]["progress"] = {"pct": 0}
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            if self._prepare_workflow_resource:
                self._jobs[job_id]["message"] = "准备 workflow 运行服务..."
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                await self._prepare_workflow_resource(workflow_name, instance)

            with open(workflow_path, "r") as f:
                wf = json.load(f)

            if is_music3_workflow(workflow_path):
                prepare_minimax_music3_comfy_workflow(wf, field_values, seed)

            # 注入字段值
            for key, val in field_values.items():
                if "::" not in key:
                    continue
                nid, field = key.split("::", 1)
                if field.startswith("__"):
                    continue
                if nid in wf and "inputs" in wf[nid]:
                    if is_music3_workflow(workflow_path) and field not in wf[nid]["inputs"]:
                        continue
                    class_type = str(wf[nid].get("class_type") or "")
                    title = str((wf[nid].get("_meta") or {}).get("title") or "")
                    if field == "value" and "seed" in title.lower():
                        val = normalize_comfy_seed(val)
                    else:
                        val = _normalize_seed_value_for_field(class_type, field, val)
                    field_values[key] = val
                    wf[nid]["inputs"][field] = val

            # 注入种子：所有 _seed_limits_for_field 识别的节点（KSampler / SeedVR2 / FlashVSR / RandomNoise 等）
            for nid, v in wf.items():
                if not isinstance(v, dict):
                    continue
                class_type = str(v.get("class_type") or "")
                inputs = v.get("inputs") or {}
                for field_name in ("seed", "noise_seed"):
                    if field_name not in inputs:
                        continue
                    if _seed_limits_for_field(class_type, field_name) is not None:
                        inputs[field_name] = seed

            _apply_fastvideo_output_path(wf, instance)

            apply_multi_reference_image_mode_to_workflow(wf, field_values, workflow_name)
            validate_h3_multishot_total_duration(wf, field_values, workflow_name)
            apply_qwen_frame_roll_to_workflow(wf, field_values, self._input_dir)
            apply_bernini_mixed_mode_to_workflow(wf, field_values, workflow_name)
            apply_scail2_model_variant_to_workflow(wf, field_values)
            apply_scail2_audio_mux_to_workflow(wf, field_values, workflow_name)
            apply_h3_duration_to_frames(wf, field_values, workflow_name)
            apply_h3_audio_mode(wf, field_values)
            apply_h3_latent_upscale_scale(wf, field_values, workflow_name)
            finalize_minimax_h3_promptor_all_in_one(wf, field_values, workflow_name)
            finalize_minimax_h3_ez_director(wf, field_values, workflow_name)
            finalize_minimax_h3_multishot(wf, field_values, workflow_name)
            attach_h3_prompt_capture(wf, field_values)
            fitted_h3_keyframes = prepare_h3_t8_keyframes(
                wf,
                self._input_dir,
                img_width,
                img_height,
            )
            for item in fitted_h3_keyframes:
                self._add_log(
                    "info",
                    "prepare",
                    "H3 T8 关键帧已等比适配到 "
                    f"{item['width']}x{item['height']}（居中裁切，不拉伸主体）",
                    job_id,
                )
            normalized_h3_videos = prepare_h3_reference_videos(wf, self._input_dir)
            for item in normalized_h3_videos:
                self._add_log(
                    "info",
                    "prepare",
                    "H3 参考视频已规范化为 "
                    f"24fps / {item['width']}x{item['height']} / {item['frames']} 帧",
                    job_id,
                )

            issues = validate_api_prompt(wf)
            if issues:
                raise RuntimeError(describe_api_prompt_issues(issues))

            ensure_workflow_images_available(
                wf,
                self._input_dir,
                instance["url"],
                required=os.path.basename(str(workflow_path or ""))
                == "mmx-h3-te-reverse-te-speed-ref2va-int8.json",
            )
            if is_music3_workflow(workflow_path):
                check_minimax_music3_runtime(
                    self._comfyui_get("/object_info", instance["url"])
                )

            # ── 记录实例模型组 ─────────────────────────────────────
            from modules.config import ModelGroup
            self._instance_group[instance["name"]] = ModelGroup.extract_model_group(workflow_name)

            # ── Step 5: 计算进度信息 ───────────────────────────────
            step_info = self._step_calculator.calculate(wf)

            # ── 构建 node_types ────────────────────────────────────
            node_types: dict[str, str] = {}
            for nid, v in wf.items():
                if isinstance(v, dict) and "class_type" in v:
                    node_types[str(nid)] = v["class_type"]

            # ── Phase 6: WS 追踪出图 ───────────────────────────────
            self._add_log("info", "generate", "Starting generation", job_id)
            self._jobs[job_id]["status"] = "submitting"
            self._jobs[job_id]["message"] = "提交工作流..."
            self._jobs[job_id]["progress"] = {"pct": 0}
            self._jobs[job_id]["submitted_at"] = time.time()
            self._jobs[job_id]["last_update"] = time.time()
            client_id = str(self._jobs[job_id].get("client_id") or f"ez-{uuid.uuid4().hex[:12]}")
            self._jobs[job_id]["client_id"] = client_id
            self._save_jobs()
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            ws_ok = False
            elapsed_start = time.time()

            # 创建 progress callback
            async def _progress_callback(progress: dict) -> None:
                if job_id not in self._jobs:
                    return
                pct = progress.get("pct", 0)
                msg = progress.get("message", "")
                pid = progress.get("prompt_id", "")
                progress_source = str(progress.get("progress_source") or "")
                progress_state = {"pct": int(pct)}
                for key in ("current_node", "sampler_cur", "sampler_total"):
                    if key in progress:
                        progress_state[key] = progress.get(key)
                self._jobs[job_id]["message"] = msg
                self._jobs[job_id]["progress"] = progress_state
                self._jobs[job_id]["last_update"] = time.time()
                if self._jobs[job_id].get("status") == "submitting" and msg not in (
                    "提交工作流...",
                    "等待实例开始执行...",
                ):
                    self._jobs[job_id]["status"] = "generating"
                    self._jobs[job_id]["generating_at"] = time.time()
                if pid:
                    self._jobs[job_id]["prompt_id"] = pid
                    tracking = self._jobs[job_id].get("remote_tracking") or {}
                    tracking = dict(tracking) if isinstance(tracking, dict) else {}
                    tracking.update({
                        "prompt_id": pid,
                        "instance": str(instance.get("name") or ""),
                        "state": "submitted",
                        "submitted_at": tracking.get("submitted_at") or time.time(),
                    })
                    has_live_progress = (
                        progress_source != "remote_status"
                        and (
                            bool(str(progress.get("current_node") or "").strip())
                            or int(progress.get("sampler_cur") or 0) > 0
                            or int(progress.get("sampler_total") or 0) > 0
                            or int(pct or 0) > 0
                        )
                    )
                    if progress_source == "remote_status":
                        tracking.update({
                            "progress_source": "remote_status",
                            "progress_known": False,
                        })
                    elif has_live_progress:
                        tracking.update({
                            "progress_source": "websocket",
                            "progress_known": True,
                            "progress_updated_at": time.time(),
                        })
                    self._jobs[job_id]["remote_tracking"] = tracking
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            tracker = WSTracker(
                job_id=job_id,
                workflow=wf,
                step_info=step_info,
                instance_url=instance["url"],
                node_types=node_types,
                progress_callback=_progress_callback,
                log_callback=self._add_log,
                client_id=client_id,
                prompt_start_timeout=_workflow_prompt_start_timeout(wf),
            )
            track_timeout = _workflow_track_timeout(self._jobs.get(job_id), workflow_path)
            self._jobs[job_id]["remote_tracking_timeout_sec"] = track_timeout
            self._save_jobs()

            try:
                result: TrackResult = await tracker.track(
                    timeout=track_timeout
                )
                ws_ok = result.ok
                prompt_id = result.prompt_id
                if prompt_id:
                    self._jobs[job_id]["prompt_id"] = prompt_id
            except PromptStartTimeout as stalled:
                prompt_id = stalled.prompt_id
                attempt_count = int(self._jobs[job_id].get("submit_retry_count", 0)) + 1
                self._jobs[job_id]["submit_retry_count"] = attempt_count
                failed = list(dict.fromkeys(
                    list(self._jobs[job_id].get("failed_instances", [])) +
                    [instance["name"]]
                ))
                self._jobs[job_id]["failed_instances"] = failed
                self._jobs[job_id]["ws_error"] = str(stalled)[:300]
                self._jobs[job_id]["message"] = (
                    f"实例 {instance['name']} 提交后无响应，自动纠错 {attempt_count}/{self._submit_retry_limit}..."
                )
                self._jobs[job_id]["progress"] = {"pct": 0}
                self._save_jobs()
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                await self._recover_submit_stall(job_id, instance, prompt_id)
                if inst_held and sem:
                    self._jobs[job_id]["sem_acquired"] = False
                    sem.release()
                    inst_held = False
                if attempt_count < self._submit_retry_limit:
                    restart_vllm_on_exit = False
                    raise _SubmitStallRetry()
                raise TimeoutError("提交工作流多次无响应，实例容器或设备可能异常")
            except PromptSubmitError as submit_err:
                self._add_log("error", "wstrack", f"Prompt submit rejected: {submit_err}", job_id)
                self._jobs[job_id]["ws_error"] = str(submit_err)[:500]
                raise RuntimeError(_friendly_generation_error(submit_err))
            except Exception as _ws_err:
                self._add_log("error", "wstrack", f"WS error: {_ws_err}", job_id)
                self._jobs[job_id]["ws_error"] = str(_ws_err)[:300]
                prompt_id = str(self._jobs[job_id].get("prompt_id") or prompt_id or "")

            # ── WS 失败时按 prompt_id 持续核对远端 queue/history ─────
            if not ws_ok and prompt_id:
                await self._await_remote_prompt_outcome(
                    job_id, instance, prompt_id, track_timeout
                )
                ws_ok = True

            elapsed = time.time() - elapsed_start
            self._jobs[job_id]["remote_done_at"] = time.time()

            # ── Phase 7: 保存输出结果（由 _save_output 负责下载/入库） ─────
            if prompt_id:
                self._jobs[job_id]["download_started_at"] = time.time()
                self._jobs[job_id]["status"] = "downloading"
                self._jobs[job_id]["message"] = "正在保存结果..."
                self._jobs[job_id]["progress"] = {"pct": 100}
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

            if job_id not in self._jobs:
                return

            if not ws_ok:
                extra = self._jobs[job_id].get("ws_error", "")
                raise TimeoutError(
                    f"出图失败{' (' + extra[:100] + ')' if extra else ''}"
                )

            # ── Phase 8: 保存历史记录（带 120s 超时） ────────────────
            try:
                await asyncio.wait_for(
                    self._save_output(
                        job_id=job_id,
                        prompt_id=prompt_id,
                        instance=instance,
                        workflow_path=workflow_path,
                        field_values=field_values,
                        executed_outputs=getattr(tracker, "executed_outputs", None),
                        seed=seed,
                        elapsed=elapsed,
                        img_width=img_width,
                        img_height=img_height,
                        user_id=user_id,
                    ),
                    timeout=120,
                )
            except asyncio.TimeoutError:
                raise TimeoutError("保存历史超时")

        except _SubmitStallRetry:
            raise
        except Exception as e:
            import traceback
            if job_id in self._jobs and self._jobs[job_id].get("status") not in ("done", "cancelled"):
                self._jobs[job_id]["status"] = "error"
                self._jobs[job_id]["trace"] = traceback.format_exc()[:500]
                if isinstance(e, TimeoutError):
                    self._jobs[job_id]["message"] = "出图失败"
                else:
                    self._jobs[job_id]["message"] = _friendly_generation_error(e)
                await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})
                self._save_jobs()

        finally:
            if inst_held and sem:
                if job_id in self._jobs:
                    self._jobs[job_id]["sem_acquired"] = False
                sem.release()
            if instance:
                self._instance_last_active[instance["name"]] = time.time()
            self._save_jobs()
            if vllm_was_running and restart_vllm_on_exit:
                self._start_vllm()

    async def _recover_submit_stall(self, job_id: str, instance: dict, prompt_id: str) -> None:
        """Try to clean up a prompt that was accepted but never began execution."""
        inst_name = instance.get("name", "")
        inst_url = instance.get("url", "").rstrip("/")
        self._add_log(
            "warn", "stuck",
            f"实例 {inst_name} 提交后无执行事件，正在自动纠错",
            job_id,
        )

        def _post(path: str, payload: dict) -> None:
            if not inst_url:
                return
            req = urllib.request.Request(
                f"{inst_url}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass

        if prompt_id:
            try:
                await asyncio.to_thread(_post, "/queue", {"delete": [prompt_id]})
            except Exception as e:
                self._add_log("warn", "stuck", f"清理队列失败: {e}", job_id)

        try:
            await asyncio.to_thread(_post, "/interrupt", {})
        except Exception:
            pass

        node = self._get_node_by_id(instance.get("_node_id", ""))
        if node:
            try:
                restarted = await asyncio.to_thread(
                    self._run_instance_action, node, instance, "restart"
                )
                if restarted:
                    self._add_log("warn", "stuck", f"已重启实例 {inst_name}", job_id)
                    for _ in range(60):
                        await asyncio.sleep(2)
                        try:
                            if self._comfyui_up(instance["url"]):
                                return
                        except Exception:
                            pass
                else:
                    self._add_log("warn", "stuck", f"实例 {inst_name} 重启命令失败", job_id)
            except Exception as e:
                self._add_log("warn", "stuck", f"实例 {inst_name} 重启异常: {e}", job_id)

    # ── 取消 ────────────────────────────────────────────────────────────

    async def cancel(self, job_id: str) -> bool:
        """取消指定 job。

        流程:
        1. POST /interrupt 通知 ComfyUI
        2. 取消运行中的 task
        3. 释放信号量
        4. 删除 jobs 条目

        Args:
            job_id: 要取消的 job ID。

        Returns:
            True 表示取消成功。
        """
        if job_id not in self._jobs:
            return False

        job = self._jobs[job_id]
        if is_tela_job(job):
            cancel_tela_video(str(job.get("tela_base_url") or ""), str(job.get("tela_video_id") or ""))
            job["cancelled"] = True
            job["status"] = "cancelled"
            job["message"] = "任务已取消"
            job["last_update"] = time.time()
            job["sem_acquired"] = False
            self._save_jobs()
            await self._broadcast({"type": "job_cancelled", "job_id": job_id})
            return True
        active_status = {
            "dispatching",
            "queued",
            "starting_comfyui",
            "preparing",
            "submitting",
            "generating",
            "downloading",
            "checking",
        }
        if job.get("status") == "generating":
            # 获取实例 URL 发送 interrupt
            inst_name = job.get("instance", "")
            if inst_name:
                instances = self._get_enabled_instances() if self._get_enabled_instances else []
                for inst in instances:
                    if inst["name"] == inst_name:
                        try:
                            import urllib.request, urllib.error
                            req = urllib.request.Request(
                                f"{inst['url'].rstrip('/')}/interrupt",
                                data=b"{}",
                                headers={"Content-Type": "application/json"},
                            )
                            urllib.request.urlopen(req, timeout=5)
                        except Exception:
                            pass
                        break

        if job.get("status") in active_status:
            job["cancelled"] = True
            job["status"] = "cancelled"
            job["message"] = "任务已取消"
            job["last_update"] = time.time()
        else:
            del self._jobs[job_id]
        self._save_jobs()
        await self._broadcast({"type": "job_cancelled", "job_id": job_id})
        return True

    # ── 重试 ────────────────────────────────────────────────────────────

    def retry(self, job_id: str) -> str | None:
        """重试失败 job。

        继承原 job 的参数，生成新 seed 和新 job_id。

        Args:
            job_id: 要重试的 job ID。

        Returns:
            新 job_id，或 None（原 job 不存在/状态不是 error）。
        """
        if job_id not in self._jobs:
            return None
        old = self._jobs[job_id]
        if old["status"] not in ("error",):
            return None

        wf = old.get("workflow", "")
        fields = old.get("fields", {})
        new_seed = random.randint(0, COMFYUI_SEED_MAX)
        width = old.get("width", 0)
        height = old.get("height", 0)

        new_id = f"job_{int(time.time() * 1000)}_{random.randint(1000, 9999)}"

        prompt_preview = infer_generation_label(wf, fields)[:200]

        old["status"] = "retrying"
        old["message"] = "已重新排队，等待新任务完成..."
        old["retried_by"] = new_id
        old["last_update"] = time.time()

        self._jobs[new_id] = {
            "id": new_id,
            "status": "queued",
            "message": "排队中...",
            "workflow": wf,
            "seed": str(new_seed),
            "prompt_preview": prompt_preview,
            "width": width,
            "height": height,
            "fields": fields,
            "retry_of": job_id,
            "queued_at": datetime.now().strftime("%H:%M:%S"),
            "created_at_ts": time.time(),
        }
        for key in ("estimated_duration_sec", "estimated_duration_label"):
            if key in old:
                self._jobs[new_id][key] = old[key]
        return new_id

    # ── 输出保存 ────────────────────────────────────────────────────────

    async def _save_output(
        self,
        job_id: str,
        prompt_id: str,
        instance: dict,
        workflow_path: str,
        field_values: dict,
        seed: int,
        elapsed: float,
        img_width: int,
        img_height: int,
        user_id: str,
        executed_outputs: dict | None = None,
        local_media: list[str] | None = None,
    ) -> None:
        """保存出图输出到历史记录。

        Args:
            job_id: 任务 ID。
            prompt_id: ComfyUI prompt_id。
            instance: 实例字典。
            workflow_path: 工作流文件路径。
            field_values: 字段值映射。
            seed: 种子。
            elapsed: 耗时秒数。
            img_width: 图片宽度。
            img_height: 图片高度。
            user_id: 用户 ID。
        """
        inst_url = instance["url"]

        if not prompt_id and job_id in self._jobs:
            prompt_id = self._jobs[job_id].get("prompt_id", "") or ""
        if job_id in self._jobs:
            self._jobs[job_id].setdefault("download_started_at", time.time())

        capture_ids = prompt_capture_ids(field_values)
        # The output-only capture node returns the exact string connected to
        # the H3 sampler.  WS can expose only the first completed stage, so do
        # not persist it as final until every capture node is present; use
        # /history as the authoritative fallback for the complete job.
        final_prompt = ""
        final_prompt_stages = []
        if capture_ids:
            if h3_prompt_captures_complete(executed_outputs or {}, capture_ids):
                final_prompt_stages = extract_h3_final_prompt_stages(
                    executed_outputs or {}, capture_ids
                )
                final_prompt = "\n\n".join(final_prompt_stages)
        else:
            final_prompt_stages = extract_h3_final_prompt_stages(executed_outputs or {}, [])
            final_prompt = "\n\n".join(final_prompt_stages)
        if capture_ids and not final_prompt:
            try:
                history_payload = await asyncio.to_thread(
                    self._comfyui_get, f"/history/{prompt_id}", inst_url
                )
                if h3_prompt_captures_complete(history_payload, capture_ids):
                    final_prompt_stages = extract_h3_final_prompt_stages(
                        history_payload, capture_ids
                    )
                    final_prompt = "\n\n".join(final_prompt_stages)
            except Exception:
                final_prompt = ""
        if final_prompt:
            field_values[H3_FINAL_PROMPT_FIELD] = final_prompt
        if final_prompt_stages:
            field_values[H3_FINAL_PROMPT_STAGES_FIELD] = json.dumps(
                final_prompt_stages,
                ensure_ascii=False,
            )
        # Keep the live /api/jobs representation in sync with the values
        # that are persisted into generation history.  The browser may
        # promote a completed job before the next history refresh.
        if final_prompt and job_id in self._jobs:
            self._jobs[job_id]["final_prompt"] = final_prompt
            self._jobs[job_id]["fields"] = field_values

        sources: list[tuple[str, str, str]] = []

        if local_media is not None:
            for path in local_media:
                if path and os.path.isfile(path):
                    sources.append((path, os.path.basename(path), output_media_type(path)))
            downloaded = []
        else:
            downloaded = await asyncio.to_thread(
                self._download_images,
                job_id,
                prompt_id,
                inst_url,
                self._output_dir,
            )
        if is_music3_workflow(workflow_path) and downloaded:
            downloaded = await asyncio.to_thread(
                postprocess_music3_audio_files,
                downloaded,
                field_values,
            )
        if downloaded:
            for path in downloaded:
                if path and os.path.isfile(path):
                    sources.append((path, os.path.basename(path), output_media_type(path)))

        if local_media is None and not sources:
            last_history_error = None
            for _wait in range(30):
                try:
                    hist = self._comfyui_get(f"/history/{prompt_id}", inst_url)
                    if isinstance(hist, dict) and prompt_id in hist:
                        found: list[tuple[str, str, str]] = []
                        for ref in collect_preferred_history_outputs(hist[prompt_id]):
                            filename = ref.get("filename", "")
                            rel_path = output_ref_rel_path(ref)
                            if not filename or not rel_path:
                                continue
                            src_path = os.path.join(self._output_dir, rel_path)
                            if os.path.isfile(src_path):
                                found.append((src_path, filename, output_media_type(filename)))
                        if found:
                            sources = found
                            break
                except Exception as e:
                    last_history_error = e
                import time as _t
                _t.sleep(1)

            if not sources and last_history_error:
                raise RuntimeError(_friendly_generation_error(last_history_error))

        deduped: list[tuple[str, str, str]] = []
        seen_paths: set[str] = set()
        for src_path, original_name, media_type in sources:
            real_path = os.path.abspath(src_path)
            if real_path in seen_paths or not os.path.isfile(src_path):
                continue
            seen_paths.add(real_path)
            deduped.append((src_path, original_name or os.path.basename(src_path), media_type or output_media_type(src_path)))
        sources = deduped

        if not sources:
            raise RuntimeError(f"未找到输出媒体 (prompt={prompt_id[:12]})")

        if _is_h3_video_workflow(workflow_path):
            for src_path, _original_name, media_type in sources:
                if media_type != "video":
                    continue
                try:
                    validate_video_output(
                        src_path,
                        require_audio=_h3_video_requires_audio(field_values),
                    )
                except VideoOutputValidationError as exc:
                    self._add_log("error", "output", f"H3 视频媒体验收失败: {exc}", job_id)
                    raise RuntimeError(f"H3 输出无效，任务未标记完成: {exc}") from exc
                self._add_log("info", "output", "H3 视频媒体验收通过", job_id)

        date_str = datetime.now().strftime("%Y-%m-%d")
        owner = user_id or "anonymous"
        subdir = f"{owner}/{date_str}"
        wf_basename = os.path.basename(workflow_path).replace(".json", "")
        existing = glob.glob(os.path.join(self._output_dir, subdir, f"{wf_basename}_*.*"))
        seq = 1
        for p in existing:
            m = re.search(rf"{re.escape(wf_basename)}_(\d+)\.[^.]+$", os.path.basename(p))
            if m:
                seq = max(seq, int(m.group(1)) + 1)

        prompt_text = infer_generation_label(
            os.path.basename(workflow_path),
            field_values,
        )

        batch_count = len(sources)
        job_created_at = _timestamp(self._jobs.get(job_id, {}).get("created_at_ts"))
        created_at = datetime.fromtimestamp(job_created_at or time.time()).strftime("%Y-%m-%d %H:%M:%S")
        node = self._get_node_by_id(instance.get("_node_id", "")) or {}
        device_name = str(node.get("name") or instance.get("_node_id") or "")
        records: list[dict] = []
        for idx, (src, original_name, media_type) in enumerate(sources):
            ext = os.path.splitext(original_name or src)[1].lower() or ".png"
            hist_name = f"{wf_basename}_{seq + idx:04d}{ext}"
            rel_path = f"{subdir}/{hist_name}"
            dst = os.path.join(self._output_dir, rel_path)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

            thumb_rel = ""
            if media_type in {"image", "video"}:
                thumb_rel = self._make_thumbnail(rel_path) or ""
            actual_w, actual_h = self._get_image_size(rel_path) if media_type == "image" else (0, 0)
            if media_type == "video" and thumb_rel:
                actual_w, actual_h = self._get_image_size(thumb_rel)
            record_id = job_id if idx == 0 else f"{job_id}_{idx + 1:02d}"
            records.append({
                "id": record_id,
                "filename": rel_path,
                "media_type": media_type,
                "original": original_name,
                "workflow": os.path.basename(workflow_path),
                "prompt": prompt_text,
                "final_prompt": final_prompt,
                "seed": str(seed),
                "width": actual_w or img_width,
                "height": actual_h or img_height,
                "elapsed": round(elapsed, 1),
                "time": created_at,
                "thumb": thumb_rel,
                "field_values": field_values,
                "user_id": user_id or "",
                "is_public": False,
                "protection_status": "pending",
                "batch_id": job_id if batch_count > 1 else "",
                "batch_index": idx,
                "batch_count": batch_count,
            })

        completed_at_ts = time.time()
        completed_at = datetime.fromtimestamp(completed_at_ts).strftime("%Y-%m-%d %H:%M:%S")
        performance = _build_generation_performance(
            self._jobs.get(job_id, {}),
            completed_at=completed_at_ts,
            execution_elapsed=elapsed,
        )
        for record in records:
            record.update({
                "workflow_name": wf_basename,
                "device": device_name,
                "instance": str(instance.get("name") or ""),
                "status": "done",
                "completed_at": completed_at,
                "performance": performance,
            })

        for record in reversed(records):
            self._history.insert(0, record)
        self._save_history()
        # 同步写入 SQLite
        for record in reversed(records):
            try:
                self._insert_gen(record, round(elapsed, 1), user_id=user_id or "")
            except Exception:
                pass

        if job_id in self._jobs:
            cover = records[0]
            done_payload = {
                "image": cover.get("filename", ""),
                "media_type": cover.get("media_type", "image") or "image",
                "thumb": cover.get("thumb", ""),
                "images": [record.get("filename", "") for record in records],
                "media_types": [record.get("media_type", "image") or "image" for record in records],
                "thumbs": [record.get("thumb", "") for record in records],
                "batch_id": job_id if batch_count > 1 else "",
                "batch_count": batch_count,
                "batch_items": records,
                "final_prompt": final_prompt,
                "elapsed": round(elapsed, 1),
                "total_elapsed": performance["durations"]["total_sec"],
                "performance": performance,
                "completed_at": completed_at,
                "instance": str(instance.get("name") or ""),
                "device": device_name,
                "progress": {"pct": 100},
            }
            if self._protection_check:
                self._jobs[job_id].update(
                    status="checking",
                    message="内容校验中",
                    protection_status="pending",
                    pending_image=cover.get("filename", ""),
                    pending_media_type=cover.get("media_type", "image") or "image",
                    pending_thumb=cover.get("thumb", ""),
                    **{k: v for k, v in done_payload.items() if k not in ("image", "thumb")},
                )
                self._save_jobs()
                self._protection_check(job_id, records, round(elapsed, 1))
            else:
                self._jobs[job_id].update(
                    status="done",
                    message=f"完成 ({elapsed:.1f}s)",
                    **done_payload,
                )
                self._cleanup_retry_source_jobs(job_id)
            await self._broadcast({"type": "job_update", "job": self._jobs[job_id]})

    def _cleanup_retry_source_jobs(self, completed_job_id: str) -> list[str]:
        removed: list[str] = []
        for old_id, old in list(self._jobs.items()):
            if old_id == completed_job_id:
                continue
            if old.get("retried_by") == completed_job_id and old.get("status") == "retrying":
                self._jobs.pop(old_id, None)
                removed.append(old_id)
        return removed
