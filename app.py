#!/usr/bin/env python3
"""
ComfyUI Web v3 — 三段式布局，GPU 监控，服务管理。
节点管理支持从 config/nodes.json 动态读取。
"""
import asyncio, hashlib, hmac, json, os, glob, random, shutil, subprocess, time, uuid, re, sqlite3, secrets, threading, zipfile, math, shlex, importlib.util
# Ensure D-Bus session is available for systemctl --user calls in nohup context
os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
import websockets.client
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from contextlib import asynccontextmanager
from io import BytesIO
from typing import Any, Optional


_H3_SKILL_PROFILE_PATH = (
    Path(__file__).resolve().parent
    / "deploy/comfyui/ComfyUI-EZ-H3-PromptDirector/skill_profiles.py"
)
try:
    _h3_skill_spec = importlib.util.spec_from_file_location(
        "ez_h3_skill_profiles", _H3_SKILL_PROFILE_PATH
    )
    _H3_SKILL_PROFILES = importlib.util.module_from_spec(_h3_skill_spec) if _h3_skill_spec else None
    if _h3_skill_spec and _h3_skill_spec.loader and _H3_SKILL_PROFILES:
        _h3_skill_spec.loader.exec_module(_H3_SKILL_PROFILES)
except Exception:
    # The web app can still boot from an older checkout while the standalone
    # custom node is being deployed. H3 then keeps its base prompt contract.
    _H3_SKILL_PROFILES = None


def _resolve_h3_skill_profile(requested: Any, brief: str = "", workflow_name: str = "") -> str:
    if _H3_SKILL_PROFILES is None:
        return "h3_prompt_writing"
    return _H3_SKILL_PROFILES.resolve_skill_profile(requested, brief, workflow_name)


def _h3_skill_profile_contract(
    profile_id: Any,
    *,
    duration_seconds: float | None = None,
    audio_mode: str = "native",
    media_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    if _H3_SKILL_PROFILES is None:
        return {"id": "h3_prompt_writing"}
    return _H3_SKILL_PROFILES.profile_contract(
        profile_id,
        duration_seconds=duration_seconds,
        audio_mode=audio_mode,
        media_counts=media_counts,
    )


def _h3_skill_profile_guidance(
    profile_id: Any,
    *,
    duration_seconds: float | None = None,
    audio_mode: str = "native",
    media_counts: dict[str, int] | None = None,
) -> str:
    if _H3_SKILL_PROFILES is None:
        return ""
    return _H3_SKILL_PROFILES.profile_guidance(
        profile_id,
        duration_seconds=duration_seconds,
        audio_mode=audio_mode,
        media_counts=media_counts,
    )


def _h3_skill_profile_generation_clause(profile_id: Any) -> str:
    if _H3_SKILL_PROFILES is None:
        return ""
    return _H3_SKILL_PROFILES.profile_generation_clause(profile_id)

from fastapi import (
    FastAPI, HTTPException, BackgroundTasks, WebSocket,
    WebSocketDisconnect, UploadFile, File, Form, Request, Depends, Response
)
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn, urllib.request, urllib.error, urllib.parse
from jose import jwt, JWTError
import bcrypt

# ── V4 refactored module imports (keep inline implementations for backward compat) ──
from modules.config import NODE_STATUS_MAP
from modules.bernini_workflow import (
    apply_bernini_mixed_mode_to_workflow,
    normalize_bernini_field_values,
)
from modules.comfyui_upload import (
    apply_qwen_frame_roll_to_workflow,
    ensure_workflow_images_available,
    prepare_h3_reference_videos,
    prepare_h3_t8_keyframes,
)
from modules.image_protection import (
    ImageProtectionResult,
    ImageProtectionWorker,
    configure_image_protection,
    get_image_protection_settings as get_image_protection_settings,
    prompt_has_nsfw_risk,
    prompt_needs_protection,
)
from modules.instance_manager import InstanceManager
import modules.instance_picker as mod_picker
from modules.job_runner import (
    COMFYUI_SEED_MAX,
    JobRunner,
    _workflow_track_timeout,
    normalize_comfy_seed,
)
from modules.media_outputs import collect_preferred_history_outputs, output_media_type, output_ref_rel_path, is_audio_output, is_image_output
from modules.audio_postprocess import postprocess_music3_audio_files
from modules.llm_client import LLMClientError, LLMVisionUnsupportedError, chat_completion, chat_text, configure_llm_client, image_to_data_url, llm_activity_snapshot, llm_provider_name
from modules.multi_reference_workflow import (
    apply_multi_reference_image_mode_to_workflow,
    finalize_minimax_h3_ez_director,
    finalize_minimax_h3_multishot,
    finalize_minimax_h3_promptor_all_in_one,
)
from modules.h3_prompt_capture import (
    H3_FINAL_PROMPT_FIELD,
    H3_FINAL_PROMPT_STAGES_FIELD,
    attach_h3_prompt_capture,
    extract_h3_final_prompt_stages,
    h3_prompt_captures_complete,
    prompt_capture_ids,
)
from modules.minimax_h3_workflow import (
    H3_ADD_GUIDE_MAX_SECONDS,
    H3_ADD_GUIDE_WORKFLOW_NAMES,
    apply_h3_audio_mode,
    apply_h3_duration_to_frames,
    apply_h3_latent_upscale_scale,
    validate_h3_multishot_total_duration,
)
from modules.h3_catalog import catalog_update
from modules.minimax_music3_local import (
    DEFAULT_PORT as MINIMAX_MUSIC3_PORT,
    WORKFLOW_FILENAME as MINIMAX_MUSIC3_WORKFLOW,
    generate_audio as generate_minimax_music3_audio,
    is_music3_workflow,
    normalize_request as normalize_minimax_music3_request,
    prepare_comfy_workflow as prepare_minimax_music3_comfy_workflow,
    check_comfy_runtime_object_info as check_minimax_music3_runtime,
)
from modules.tela_client import (
    TelaError,
    build_job_spec,
    cancel_tela_video,
    is_tela_job,
    is_tela_workflow,
)
from modules.prompt_interrogator import (
    prepare_interrogate_image,
    run_llm_expert_image_interrogator,
    run_llm_image_interrogator,
)
from modules.prompt_labels import infer_generation_label, text_prompt_from_fields
from modules.prompt_optimizer import (
    run_llm_prompt_language_switcher,
    run_llm_prompt_optimizer,
)
from modules.qwen_image_21_prompt_skill import (
    SKILL_VERSION as QWEN_IMAGE_21_PROMPT_SKILL_VERSION,
    compile_prompt as compile_qwen_image_21_prompt,
    is_qwen_image_21_workflow,
    mode_for_workflow as qwen_image_21_mode_for_workflow,
    normalize_prompt_text as normalize_qwen_image_21_prompt_text,
)
from modules.character_card_title import (
    generate_character_card_title,
    is_auto_character_card_title,
)
from modules.apns_push import (
    DEFAULT_BUNDLE_ID as APNS_BUNDLE_ID,
    apns_configured,
    disable_device as disable_push_device,
    dispatch_due_notifications,
    enqueue_broadcast_notification,
    enqueue_user_notification,
    ensure_push_tables,
    list_user_devices,
    register_device as register_push_device,
)
from modules.remote_prompt_status import (
    REMOTE_PROMPT_MISSING_GRACE_SECONDS,
    RemotePromptObservation,
    inspect_remote_prompt,
)
from modules.scail2_workflow import (
    apply_scail2_audio_mux_to_workflow,
    apply_scail2_model_variant_to_workflow,
)
from modules.step_calculator import StepCalculator
from modules.workflow_validation import describe_api_prompt_issues, validate_api_prompt
from modules.ws_tracker import WSTracker
from modules.provider_hub import (
    MINIMAX_API_BASE,
    MINIMAX_MODELS,
    MiniMaxAdapter,
    ProviderError,
    asset_to_data_url,
    create_id as create_provider_id,
    decrypt_provider_key,
    encrypt_secret,
    ensure_provider_tables,
    configured_provider_key_modes,
    minimax_key_kind,
    minimax_card_spec,
    minimax_manifest,
    normalize_minimax_music_model,
    select_minimax_auth_mode,
)

APP_ROOT = Path(__file__).resolve().parent
VERSION_FILE = APP_ROOT / "VERSION"


def _read_app_version() -> str:
    override = os.environ.get("EZ_COMFYUI_VERSION", "").strip()
    if override:
        return override
    try:
        version = VERSION_FILE.read_text("utf-8").strip()
    except Exception:
        version = ""
    return version or "v0.0.0"


APP_VERSION = _read_app_version()

# ── Auth config
AUTH_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "auth.db")
JWT_SECRET_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "jwt_secret.key")


def _load_jwt_secret() -> str:
    env_secret = os.environ.get("JWT_SECRET_KEY", "").strip()
    if env_secret:
        return env_secret
    try:
        if os.path.exists(JWT_SECRET_FILE):
            stored = Path(JWT_SECRET_FILE).read_text("utf-8").strip()
            if stored:
                return stored
        os.makedirs(os.path.dirname(JWT_SECRET_FILE), exist_ok=True)
        generated = secrets.token_urlsafe(48)
        Path(JWT_SECRET_FILE).write_text(generated, encoding="utf-8")
        try:
            os.chmod(JWT_SECRET_FILE, 0o600)
        except Exception:
            pass
        print("[auth] JWT_SECRET_KEY is not set; generated a per-install secret in data/jwt_secret.key.")
        return generated
    except Exception as e:
        print(f"[auth] JWT_SECRET_KEY is not set and data/jwt_secret.key is unavailable: {e}; using an ephemeral secret.")
        return secrets.token_urlsafe(48)


SECRET_KEY = _load_jwt_secret()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 31
AUTH_COOKIE_NAME = "ez_comfyui_token"
CSRF_COOKIE_NAME = "ez_comfyui_csrf"
_CSRF_HEADER_NAME = "X-CSRF-Token"
_UNSAFE_HTTP_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_AUTH_RATE_LIMIT_WINDOW_SEC = 300
_AUTH_RATE_LIMIT_MAX_ATTEMPTS = 8
_auth_rate_attempts: dict[str, list[float]] = {}

# Agent API credentials are separate from browser JWTs.  Only the hash is
# persisted; the raw value is returned once when a key is created or rotated.
API_KEY_PREFIX = "ezk_live_"
AGENT_KEY_PREFIX = "ezk_agent_"
AGENT_BOOTSTRAP_PREFIX = "ezb_"
AGENT_BOOTSTRAP_TTL_SECONDS = 10 * 60
API_KEY_DEFAULT_SCOPES = (
    "workflow:read",
    "workflow:run",
    "asset:upload",
    "job:read",
    "result:read",
)
API_KEY_SCOPE_DESCRIPTIONS = {
    "workflow:read": "列出工作流并读取字段契约",
    "workflow:run": "提交工作流生成任务",
    "asset:upload": "上传图片、视频或音频素材",
    "job:read": "读取任务列表和任务状态",
    "job:control": "暂停、恢复、取消或重试任务",
    "result:read": "读取历史记录和生成结果",
    "system:read": "读取实例、队列和 GPU 状态",
}
API_KEY_ALLOWED_SCOPES = frozenset(API_KEY_SCOPE_DESCRIPTIONS)
try:
    _API_KEY_RATE_LIMIT_WINDOW_SEC = max(1, int(os.environ.get("EZ_API_KEY_RATE_LIMIT_WINDOW_SEC", "60")))
except (TypeError, ValueError):
    _API_KEY_RATE_LIMIT_WINDOW_SEC = 60
try:
    _API_KEY_GENERATE_RATE_LIMIT = max(1, int(os.environ.get("EZ_API_KEY_GENERATE_RATE_LIMIT", "10")))
except (TypeError, ValueError):
    _API_KEY_GENERATE_RATE_LIMIT = 10
try:
    _API_KEY_UPLOAD_RATE_LIMIT = max(1, int(os.environ.get("EZ_API_KEY_UPLOAD_RATE_LIMIT", "30")))
except (TypeError, ValueError):
    _API_KEY_UPLOAD_RATE_LIMIT = 30
_api_key_rate_attempts: dict[str, list[float]] = {}
_api_key_last_used: dict[str, float] = {}
_api_key_state_lock = threading.Lock()

# ── Logging ──
_log_buffer: list[dict] = []
_MAX_LOG = 2000
_LOG_RETENTION_SEC = 3600
_LOG_FILE = os.environ.get(
    "EZ_COMFYUI_LOG_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "logs", "recent.jsonl"),
)

def _log_job_for_id(job_id: str) -> dict | None:
    if not job_id:
        return None
    job_id = str(job_id)
    job_map = globals().get("jobs") or {}
    if job_id in job_map:
        return job_map[job_id]
    suffix = job_id[-12:]
    for jid, job in job_map.items():
        if str(jid).endswith(suffix):
            return job
    return None


def _log_workflow_type(workflow: str) -> str:
    if not workflow:
        return ""
    classifier = globals().get("_workflow_primary_type")
    if callable(classifier):
        try:
            return classifier(workflow) or ""
        except Exception:
            pass
    return ""


def _trim_log_buffer(now: float | None = None) -> None:
    now = now or time.time()
    cutoff = now - _LOG_RETENTION_SEC
    _log_buffer[:] = [entry for entry in _log_buffer if float(entry.get("ts") or 0) >= cutoff]
    if len(_log_buffer) > _MAX_LOG:
        del _log_buffer[:len(_log_buffer) - _MAX_LOG]


def _persist_log_buffer() -> None:
    try:
        os.makedirs(os.path.dirname(_LOG_FILE), exist_ok=True)
        with open(_LOG_FILE, "w", encoding="utf-8") as fh:
            for entry in _log_buffer:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _append_persistent_log(entry: dict) -> None:
    try:
        os.makedirs(os.path.dirname(_LOG_FILE), exist_ok=True)
        with open(_LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _is_non_actionable_thumbnail_log(entry: dict) -> bool:
    """Return True for legacy thumbnail noise from invalid temp/test files."""
    if str(entry.get("phase") or "") != "thumbnail":
        return False
    msg = str(entry.get("msg") or "")
    if msg.startswith("pillow thumbnail failed: cannot identify image file"):
        return True
    if msg == "project ffmpeg not configured; thumbnail skipped":
        rel = str(entry.get("job_id") or "").lower()
        return os.path.splitext(rel)[1] in THUMB_IMAGE_EXTS
    if msg.startswith("thumbnail failed"):
        rel = str(entry.get("job_id") or "").lower()
        return is_audio_output(rel)
    return False


def _load_recent_logs() -> None:
    if not os.path.isfile(_LOG_FILE):
        return
    now = time.time()
    cutoff = now - _LOG_RETENTION_SEC
    loaded: list[dict] = []
    try:
        with open(_LOG_FILE, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                if _is_non_actionable_thumbnail_log(entry):
                    continue
                if float(entry.get("ts") or 0) >= cutoff:
                    loaded.append(entry)
        _log_buffer[:] = loaded[-_MAX_LOG:]
        _persist_log_buffer()
    except Exception:
        pass


def add_log(level: str, phase: str, msg: str, job_id: str = "", details: str = ""):
    phase = str(phase or "")
    raw_msg = str(msg or "")
    raw_details = str(details or "")
    if phase == "stop" or raw_msg.strip().lower() == "stop":
        return
    msg_map = {
        "Starting generation": "开始生成",
        "Workflow finished": "工作流完成",
        "Workflow execution started": "工作流开始执行",
    }
    phase_map = {
        "generate": "生成",
        "complete": "完成",
        "node": "节点",
        "sampler": "采样",
        "step": "步进",
        "start": "开始",
        "done": "完成",
        "error": "错误",
        "wstrack": "进度追踪",
        "coldstart": "冷启动",
        "instance": "实例",
        "queue": "队列",
        "wf_meta": "工作流元数据",
        "wf_config": "工作流配置",
        "db": "数据库",
        "idle": "空闲回收",
        "dead": "实例恢复",
        "stuck": "任务卡住",
        "ws": "通信",
    }
    msg = msg_map.get(raw_msg, raw_msg)
    if msg.startswith("Sampling "):
        msg = "采样 " + msg[len("Sampling "):]
    elif msg.startswith("WS error:"):
        msg = "进度追踪错误:" + msg[len("WS error:"):]
    elif msg.startswith("ComfyUI execution error:"):
        msg = "ComfyUI 执行错误:" + msg[len("ComfyUI execution error:"):]
    elif msg.startswith("Prompt 已提交:"):
        msg = "任务已提交:" + msg[len("Prompt 已提交:"):]
    elif msg.endswith(" started"):
        msg = msg[:-len(" started")] + " 已启动"
    elif msg.endswith(" stopped"):
        msg = msg[:-len(" stopped")] + " 已停止"
    elif msg.endswith(" restarted"):
        msg = msg[:-len(" restarted")] + " 已重启"
    elif msg.endswith(" start FAILED"):
        msg = msg[:-len(" start FAILED")] + " 启动失败"
    elif msg.endswith(" stop FAILED"):
        msg = msg[:-len(" stop FAILED")] + " 停止失败"
    elif msg.endswith(" restart FAILED"):
        msg = msg[:-len(" restart FAILED")] + " 重启失败"
    phase = phase_map.get(phase, phase)
    details = msg_map.get(raw_details, raw_details)
    job = _log_job_for_id(job_id)
    workflow = str((job or {}).get("workflow") or "")
    workflow_type = str((job or {}).get("workflow_type") or _log_workflow_type(workflow))
    entry = {"ts": time.time(), "level": level, "phase": phase,
             "msg": str(msg)[:200], "job_id": job_id[-12:], "details": str(details)[:500]}
    user_id = str((job or {}).get("user_id") or "")
    if user_id:
        entry["user_id"] = user_id
    if workflow:
        entry["workflow"] = workflow
    if workflow_type:
        entry["workflow_type"] = workflow_type
    _log_buffer.append(entry)
    _trim_log_buffer()
    _append_persistent_log(entry)
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(broadcast({"type": "log", "entry": entry}))
    except Exception:
        pass

NODES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "nodes.json")


def _friendly_generation_error(err: Exception) -> str:
    text = str(err).replace("出图失败", "任务失败").replace("出图中", "任务执行中").replace("结束出图", "任务成功")
    if "Connection refused" in text or "Errno 61" in text or "Errno 111" in text:
        return "ComfyUI 连接被拒绝，请检查出图实例是否仍在运行"
    if "timed out" in text or "TimeoutError" in text:
        return "ComfyUI 响应超时，请稍后重试"
    return text[:200]

# ── Runtime connection state ──
_connected_nodes: dict[str, bool] = {}  # node_id -> connected (default True if missing)
ACTIVE_JOB_STATUSES = {
    "dispatching",
    "queued",
    "starting_comfyui",
    "preparing",
    "submitting",
    "generating",
    "downloading",
}
IMAGE_PROTECTION_PENDING = "pending"
IMAGE_PROTECTION_SAFE = "safe"
IMAGE_PROTECTION_PROTECTED = "protected"
IMAGE_PROTECTION_ERROR = "error"
JOB_STAGE_TIMEOUTS = {
    "dispatching": 120,
    "starting_comfyui": 360,
    "preparing": 180,
    "submitting": 90,
    "generating": 1200,
    "downloading": 240,
}
NON_EXPIRING_JOB_STATUSES = {"queued", "paused"}
JOB_STAGE_TIMEOUT_MESSAGES = {
    "dispatching": "任务调度超时",
    "queued": "排队超时",
    "starting_comfyui": "实例启动超时",
    "preparing": "准备阶段超时",
    "submitting": "提交阶段超时",
    "generating": "生成阶段超时（长时间无进度）",
    "downloading": "保存结果超时",
}
VIDEO_GENERATING_TIMEOUT = 3600
INSTANCE_DOWN_ACTIVE_JOB_GRACE_SEC = 30
GPU_STALL_SECONDS = 60
FASTH3_PREVIEW_GPU_STALL_SECONDS = 900
GPU_STALL_SAMPLE_INTERVAL = 10
GPU_STALL_RETRY_LIMIT = 3
GPU_STALL_JOB_STATUSES = {"starting_comfyui", "preparing", "submitting", "generating", "downloading"}

def _is_node_connected(nid: str) -> bool:
    return _connected_nodes.get(nid, True)

def _job_is_active_for_instance(job: dict, instance_name: str) -> bool:
    return job.get("instance") == instance_name and job.get("status") in ACTIVE_JOB_STATUSES


def _has_active_instance_job(instance_name: str) -> bool:
    return any(_job_is_active_for_instance(job, instance_name) for job in jobs.values())


def _instance_within_start_grace(instance_name: str, now: float | None = None) -> bool:
    grace_ts = _instance_start_grace.get(instance_name, 0)
    if not grace_ts:
        return False
    now = now or time.time()
    return now - grace_ts < START_GRACE_PERIOD


def _job_waiting_for_instance_start(job: dict, now: float | None = None) -> bool:
    """Keep a cold-start job alive while its dedicated service is booting."""
    if not isinstance(job, dict) or job.get("status") != "starting_comfyui":
        return False
    if job.get("instance_was_running") is not False:
        return False
    try:
        started_at = float(job.get("instance_starting_at") or 0)
    except (TypeError, ValueError):
        started_at = 0.0
    if started_at <= 0:
        return False
    now = now or time.time()
    timeout = float(JOB_STAGE_TIMEOUTS.get("starting_comfyui", 360))
    return 0 <= now - started_at < timeout


def _current_job_for_instance(instance_name: str) -> dict | None:
    active_jobs = [
        job
        for job in jobs.values()
        if _job_is_active_for_instance(job, instance_name)
    ]
    if not active_jobs:
        return None
    status_rank = {
        "downloading": 6,
        "generating": 5,
        "submitting": 4,
        "preparing": 3,
        "starting_comfyui": 2,
        "queued": 1,
        "dispatching": 0,
    }
    return max(
        active_jobs,
        key=lambda job: (
            status_rank.get(job.get("status"), 0),
            _job_last_activity_ts(job),
        ),
    )


def _status_jobs_for_instance(instance_name: str, instance_up: bool) -> list[dict]:
    out = []
    in_start_grace = _instance_within_start_grace(instance_name)
    for job in jobs.values():
        if not _job_is_active_for_instance(job, instance_name):
            continue
        if instance_up or job.get("prompt_id") or in_start_grace or _job_waiting_for_instance_start(job):
            out.append(job)
    return out


def _current_status_job_for_instance(instance_name: str, instance_up: bool) -> dict | None:
    active_jobs = _status_jobs_for_instance(instance_name, instance_up)
    if not active_jobs:
        return None
    status_rank = {
        "downloading": 6,
        "generating": 5,
        "submitting": 4,
        "preparing": 3,
        "starting_comfyui": 2,
        "queued": 1,
        "dispatching": 0,
    }
    return max(
        active_jobs,
        key=lambda job: (
            status_rank.get(job.get("status"), 0),
            _job_last_activity_ts(job),
        ),
    )


def _job_has_live_progress(job: dict | None) -> bool:
    if not job:
        return False
    tracking = job.get("remote_tracking") or {}
    if not isinstance(tracking, dict):
        return True
    if str(tracking.get("progress_source") or "") == "websocket":
        return True
    return not (
        tracking.get("progress_known") is False
        or tracking.get("progress_source") == "remote_status"
        or tracking.get("state") in {"running", "pending", "unavailable", "missing"}
    )


def _job_progress_pct(job: dict | None) -> int:
    if not job:
        return 0
    if not _job_has_live_progress(job):
        return 0
    prog = job.get("progress", {}) or {}
    pct = prog.get("pct", 0) if isinstance(prog, dict) else 0
    try:
        return max(0, min(100, int(pct)))
    except (TypeError, ValueError):
        return 0


def _job_last_activity_ts(job: dict) -> float:
    for key in ("last_update", "submitted_at", "generating_at", "created_at_ts"):
        try:
            ts = float(job.get(key) or 0)
        except (TypeError, ValueError):
            ts = 0
        if ts > 0:
            return ts
    return 0


def _is_video_job(job: dict) -> bool:
    workflow_type = str(job.get("workflow_type") or "")
    workflow = os.path.basename(str(job.get("workflow") or "")).lower()
    return "视频" in workflow_type or any(
        token in workflow for token in ("i2v", "t2v", "video", "ltx", "sulphur", "longcat", "avatar")
    )


def _job_stage_timeout(job: dict, status: str) -> int | None:
    if status in NON_EXPIRING_JOB_STATUSES:
        return None
    timeout = JOB_STAGE_TIMEOUTS.get(status, 600)
    if status == "generating" and _is_video_job(job):
        return max(timeout, VIDEO_GENERATING_TIMEOUT)
    return timeout


def _job_stuck_state(job: dict, now: float | None = None) -> tuple[bool, float, int | None]:
    status = str(job.get("status") or "")
    timeout = _job_stage_timeout(job, status)
    last = _job_last_activity_ts(job)
    if not last or status in ("done", "error", "cancelled"):
        return False, 0.0, timeout
    now = now or time.time()
    age = max(0.0, now - last)
    if timeout is None:
        return False, age, None
    return age > timeout, age, timeout


def _finalize_stuck_job(job_id: str, job: dict, now: float | None = None) -> None:
    now = now or time.time()
    status = str(job.get("status") or "")
    _stuck, age, timeout = _job_stuck_state(job, now=now)
    message = JOB_STAGE_TIMEOUT_MESSAGES.get(status, "任务超时")
    job["status"] = "error"
    job["message"] = f"{message}（{int(age)}秒无状态变化，阈值{int(timeout)}秒）"
    job["last_update"] = now
    task = _job_tasks.pop(job_id, None)
    if task and not task.done():
        task.cancel()


def _finalize_instance_jobs(instance_name: str, message: str = "实例已停止") -> list[str]:
    now = time.time()
    affected: list[str] = []
    for job_id, job in list(jobs.items()):
        if job.get("instance") != instance_name or job.get("status") not in ACTIVE_JOB_STATUSES:
            continue
        job["status"] = "error"
        job["message"] = message
        job["last_update"] = now
        task = _job_tasks.pop(job_id, None)
        if task and not task.done():
            task.cancel()
        affected.append(job_id)
    if affected:
        save_jobs()
    return affected


def _finalize_interrupted_instance_jobs(
    instance_name: str,
    is_active: bool,
    now: float | None = None,
    remote_queue: dict | None = None,
) -> list[str]:
    """Fail only pre-submit jobs when a ComfyUI instance disappears.

    A job with a ComfyUI prompt_id may still be running remotely while
    /system_stats is temporarily unreachable under load. Those jobs are kept
    alive so WS resume plus /queue and /history polling can recover them.
    """
    if is_active:
        return []
    now = now or time.time()
    if _instance_within_start_grace(instance_name, now=now):
        return []
    affected: list[str] = []
    interrupted_statuses = {"starting_comfyui", "submitting", "generating", "downloading"}
    for job_id, job in list(jobs.items()):
        if job.get("instance") != instance_name or job.get("status") not in interrupted_statuses:
            continue
        last = _job_last_activity_ts(job)
        if last and now - last < INSTANCE_DOWN_ACTIVE_JOB_GRACE_SEC:
            continue
        if _job_waiting_for_instance_start(job, now=now):
            continue
        if str(job.get("prompt_id") or ""):
            continue
        job["status"] = "error"
        job["message"] = "实例已停止，任务已中断"
        job["last_update"] = now
        task = _job_tasks.pop(job_id, None)
        if task and not task.done():
            task.cancel()
        affected.append(job_id)
    if affected:
        save_jobs()
        add_log("warn", "queue", f"实例 {instance_name} 已停止，已结束 {len(affected)} 个残留任务")
    return affected


def _job_gpu_sample(stats: dict | None) -> tuple[int, int, int] | None:
    if not isinstance(stats, dict):
        return None
    try:
        total = int(float(stats.get("vram_total_mb") or 0))
        used = int(round(float(stats.get("vram_used_mb") or 0)))
        util = int(round(float(stats.get("util_pct") or 0)))
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    return used, util, total


def _job_progress_monitor_fields(job: dict) -> dict:
    progress = job.get("progress") if isinstance(job.get("progress"), dict) else {}
    return {
        "progress_pct": _job_progress_pct(job),
        "current_node": str(progress.get("current_node") or ""),
        "sampler_cur": progress.get("sampler_cur"),
        "sampler_total": progress.get("sampler_total"),
    }


def _gpu_activity_sample_signature(sample: dict) -> tuple:
    return (
        sample.get("status"),
        sample.get("progress_pct"),
        sample.get("current_node"),
        sample.get("sampler_cur"),
        sample.get("sampler_total"),
        sample.get("vram_used_mb"),
    )


def _gpu_stall_seconds_for_job(job: dict) -> int:
    workflow = os.path.basename(str((job or {}).get("workflow") or "")).lower()
    if workflow == "mmx-h3-fasth3-preview-v1.json":
        return FASTH3_PREVIEW_GPU_STALL_SECONDS
    return GPU_STALL_SECONDS


def _gpu_activity_history_with_current(
    previous: dict | None,
    current: dict,
    now: float,
    stall_seconds: int = GPU_STALL_SECONDS,
) -> list[dict]:
    raw_samples = []
    if isinstance(previous, dict):
        samples = previous.get("samples")
        if isinstance(samples, list):
            raw_samples = [s for s in samples if isinstance(s, dict)]
        elif previous.get("sampled_at") is not None:
            raw_samples = [previous]

    cutoff = now - stall_seconds
    older = [s for s in raw_samples if float(s.get("sampled_at") or 0) < cutoff]
    recent = [s for s in raw_samples if float(s.get("sampled_at") or 0) >= cutoff]
    history = older[-1:] + recent + [current]
    return history[-20:]


def _gpu_activity_idle_since(history: list[dict], now: float) -> float:
    if not history:
        return 0.0
    current = history[-1]
    if int(current.get("util_pct") or 0) > 0:
        return 0.0
    current_signature = _gpu_activity_sample_signature(current)
    stable_since = float(current.get("sampled_at") or now)
    for sample in reversed(history):
        if int(sample.get("util_pct") or 0) > 0:
            break
        if _gpu_activity_sample_signature(sample) != current_signature:
            break
        stable_since = float(sample.get("sampled_at") or stable_since)
    return stable_since


def _job_gpu_activity_stalled(job_id: str, job: dict, stats: dict | None, now: float | None = None) -> bool:
    status = str(job.get("status") or "")
    if status not in GPU_STALL_JOB_STATUSES:
        _job_gpu_activity_watch.pop(job_id, None)
        return False
    progress_fields = _job_progress_monitor_fields(job)
    current_node = str(progress_fields.get("current_node") or "")
    if current_node in {"ZEngineerCLIPLoader", "ZEngineerCLIPLoaderGGUF", "ZEngineerEnhance"}:
        _job_gpu_activity_watch.pop(job_id, None)
        return False
    sample = _job_gpu_sample(stats)
    if sample is None:
        _job_gpu_activity_watch.pop(job_id, None)
        return False
    vram_used, util, total = sample
    now = now or time.time()
    stall_seconds = _gpu_stall_seconds_for_job(job)
    previous = _job_gpu_activity_watch.get(job_id)
    previous_sample = None
    if isinstance(previous, dict):
        previous_samples = previous.get("samples")
        if isinstance(previous_samples, list) and previous_samples:
            previous_sample = previous_samples[-1]
        else:
            previous_sample = previous
    stage_or_progress_changed = (
        not previous_sample
        or previous_sample.get("status") != status
        or previous_sample.get("progress_pct") != progress_fields["progress_pct"]
        or previous_sample.get("current_node") != progress_fields["current_node"]
        or previous_sample.get("sampler_cur") != progress_fields["sampler_cur"]
        or previous_sample.get("sampler_total") != progress_fields["sampler_total"]
    )
    vram_changed = bool(previous_sample) and previous_sample.get("vram_used_mb") != vram_used
    gpu_working = util > 0
    last_gpu_active_at = now if gpu_working else float((previous or {}).get("last_gpu_active_at") or 0)

    current_sample = {
        "status": status,
        **progress_fields,
        "vram_used_mb": vram_used,
        "vram_total_mb": total,
        "util_pct": util,
        "sampled_at": now,
    }
    history = _gpu_activity_history_with_current(
        previous,
        current_sample,
        now,
        stall_seconds=stall_seconds,
    )
    idle_since = _gpu_activity_idle_since(history, now)

    monitor = {
        **current_sample,
        "vram_changed": vram_changed,
        "stage_or_progress_changed": stage_or_progress_changed,
        "samples": history,
        "idle_since": idle_since,
        "last_gpu_active_at": last_gpu_active_at,
    }
    _job_gpu_activity_watch[job_id] = monitor
    job["runtime_monitor"] = dict(monitor)
    if idle_since <= 0:
        return False
    return now - idle_since >= stall_seconds


def _clear_job_runtime_fields(job: dict) -> None:
    for key in (
        "prompt_id",
        "client_id",
        "submitted_at",
        "generating_at",
        "ws_error",
        "trace",
        "sem_acquired",
    ):
        job.pop(key, None)


async def _restart_gpu_stalled_job(job_id: str, job: dict, instance: dict, now: float | None = None) -> bool:
    if is_tela_job(job):
        return False
    now = now or time.time()
    stall_seconds = _gpu_stall_seconds_for_job(job)
    retry_count = int(job.get("gpu_stall_retry_count") or 0) + 1
    if retry_count > GPU_STALL_RETRY_LIMIT:
        job["status"] = "error"
        job["message"] = f"GPU 连续无工作，已重试 {GPU_STALL_RETRY_LIMIT} 次仍失败"
        job["last_update"] = now
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        return False

    prompt_id = str(job.get("prompt_id") or "")
    inst_url = str(instance.get("url") or "")
    if prompt_id and inst_url:
        try:
            comfyui_post("/queue", {"delete": [prompt_id]}, base_url=inst_url)
        except Exception:
            pass
    if inst_url:
        try:
            comfyui_post("/interrupt", {}, base_url=inst_url)
        except Exception:
            pass

    node = _get_node_by_id(instance.get("_node_id", ""))
    if node:
        _managed_instance_action(node, instance, "restart", reason="gpu-stall")

    task = _job_tasks.pop(job_id, None)
    if task and not task.done():
        task.cancel()

    path = _resolve_workflow(str(job.get("workflow") or ""))
    if not path:
        job["status"] = "error"
        job["message"] = "GPU 静止后重启任务失败：工作流文件不存在"
        job["last_update"] = now
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        return False

    _clear_job_runtime_fields(job)
    job["status"] = "queued"
    job["message"] = f"检测到 GPU {stall_seconds} 秒窗口无波动，正在重启任务..."
    job["progress"] = {"pct": 0}
    job["last_update"] = now
    job["gpu_stall_retry_count"] = retry_count
    _job_gpu_activity_watch.pop(job_id, None)
    save_jobs()
    await broadcast({"type": "job_update", "job": job})

    if job_id not in _queued_dispatch_job_ids():
        _job_queue.put_nowait((
            job_id,
            path,
            job.get("fields") or {},
            _job_seed_value(job),
            False,
            int(job.get("width") or 0),
            int(job.get("height") or 0),
            str(job.get("user_id") or ""),
            str(job.get("preferred_instance") or ""),
            str(job.get("preferred_node_id") or ""),
        ))
    add_log("warn", "stuck", f"任务 GPU {stall_seconds}s 窗口无波动，已重启任务 {retry_count}/{GPU_STALL_RETRY_LIMIT}", job_id)
    return True

def _resolve_secret_value(value: str) -> str:
    """Resolve config secrets. Use env:NAME in JSON to avoid storing cleartext."""
    if isinstance(value, str) and value.startswith("env:"):
        return os.environ.get(value[4:], "")
    return value

def _resolve_ssh_config(ssh_config: dict) -> dict:
    ssh = dict(ssh_config or {})
    if "password" in ssh:
        ssh["password"] = _resolve_secret_value(ssh.get("password", ""))
    if "key_path" in ssh:
        ssh["key_path"] = os.path.expanduser(_resolve_secret_value(ssh.get("key_path", "")))
    return ssh

# ── Node & Instance Loading ──
_nodes_cache: list[dict] = []
_nodes_cache_ts: float = 0
_nodes_cache_max_age = 5  # seconds

def _load_nodes(force=False) -> list[dict]:
    """Load nodes from JSON file with caching. Use force=True to bypass cache."""
    global _nodes_cache, _nodes_cache_ts
    now = time.time()
    if not force and _nodes_cache and now - _nodes_cache_ts < _nodes_cache_max_age:
        return _nodes_cache
    if not os.path.isfile(NODES_FILE):
        _nodes_cache = []
        _nodes_cache_ts = now
        return _nodes_cache
    try:
        with open(NODES_FILE) as f:
            data = json.load(f)
        if isinstance(data, list):
            _nodes_cache = [_normalize_node(n) for n in data]
            _nodes_cache_ts = now
            return _nodes_cache
    except Exception as e:
        print(f"[nodes] Error loading nodes: {e}")
    _nodes_cache = []
    _nodes_cache_ts = now
    return _nodes_cache

def _save_nodes(nodes: list[dict]):
    """Save nodes to JSON file and invalidate cache."""
    global _nodes_cache_ts
    os.makedirs(os.path.dirname(NODES_FILE), exist_ok=True)
    with open(NODES_FILE, "w") as f:
        json.dump([_normalize_node(n) for n in nodes], f, ensure_ascii=False, indent=2)
    _nodes_cache_ts = 0  # invalidate cache

def _instance_api_url(node: dict, inst: dict) -> str:
    """Return the ComfyUI API base URL for an instance."""
    instance_url = str(inst.get("api_url") or "").strip()
    if instance_url:
        try:
            return instance_url.format(
                host=node.get("host", ""),
                port=inst.get("port", ""),
            ).rstrip("/")
        except Exception:
            pass
    port = inst.get("port", "")
    access = node.get("access") or {}
    template = str(access.get("url") or "").strip()
    if access.get("type") == "proxy" and template:
        try:
            return template.format(port=port).rstrip("/")
        except Exception:
            pass
    return f"http://{node['host']}:{port}"

def _get_enabled_instances() -> list[dict]:
    """Return flat list of all enabled instances across all enabled nodes."""
    instances = []
    for node in _load_nodes():
        if not node.get("enabled", True):
            continue
        if not _is_node_connected(node["id"]):
            continue
        for inst in node.get("instances", []):
            if not inst.get("enabled", True):
                continue
            full = dict(inst)
            full["_node_id"] = node["id"]
            full["_node_name"] = node["name"]
            full["_node_host"] = node["host"]
            full["_node_connection"] = node.get("connection", "local")
            full["_node_ssh"] = _resolve_ssh_config(node.get("ssh_config", {}))
            full["url"] = _instance_api_url(node, inst)
            instances.append(full)
    return instances


def _get_generation_instances(instances: list[dict] | None = None) -> list[dict]:
    """Return instances that may accept image-generation jobs."""
    return _get_enabled_instances() if instances is None else list(instances or [])


def _can_view_instance(inst: dict, current_user: dict | None = None) -> bool:
    return True


def _get_enabled_instances_for_user(current_user: dict | None = None) -> list[dict]:
    """Return enabled instances visible to the current user."""
    instances = []
    for node in _load_nodes():
        if not node.get("enabled", True):
            continue
        if not _is_node_connected(node["id"]):
            continue
        normalized = _normalize_node(node)
        if current_user is None:
            if not normalized.get("shared"):
                continue
        elif not _can_view_node(normalized, current_user):
            continue
        for inst in normalized.get("instances", []):
            if not inst.get("enabled", True):
                continue
            if not _can_view_instance(inst, current_user):
                continue
            full = dict(inst)
            full["_node_id"] = normalized["id"]
            full["_node_name"] = normalized["name"]
            full["_node_host"] = normalized["host"]
            full["_node_connection"] = normalized.get("connection", "local")
            full["_node_ssh"] = _resolve_ssh_config(normalized.get("ssh_config", {}))
            full["url"] = _instance_api_url(normalized, inst)
            instances.append(full)
    return instances


def _instance_display_rank(inst: dict) -> tuple:
    name = str(inst.get("name") or inst.get("id") or "").strip()
    upper = name.upper()
    if upper == "A":
        return (0, 0)
    if upper == "B":
        return (0, 1)
    if len(upper) == 1 and "A" <= upper <= "Z":
        return (0, ord(upper) - ord("A"))
    match = re.search(r"\d+", name)
    if match:
        return (1, int(match.group(0)), name.lower())
    return (2, name.lower())


def _sort_instances_for_status(instances: list[dict]) -> list[dict]:
    node_order: dict[str, int] = {}
    original_order: dict[int, int] = {}
    for idx, inst in enumerate(instances or []):
        node_key = str(inst.get("_node_id") or inst.get("node_id") or inst.get("_node_name") or inst.get("node_name") or "default")
        if node_key not in node_order:
            node_order[node_key] = len(node_order)
        original_order[id(inst)] = idx
    return sorted(
        list(instances or []),
        key=lambda inst: (
            node_order.get(str(inst.get("_node_id") or inst.get("node_id") or inst.get("_node_name") or inst.get("node_name") or "default"), 0),
            _instance_display_rank(inst),
            original_order.get(id(inst), 0),
        ),
    )


def _get_node_by_id(nid: str) -> Optional[dict]:
    for node in _load_nodes():
        if node["id"] == nid:
            return node
    return None

def _get_instance_by_id(iid: str) -> Optional[dict]:
    for node in _load_nodes():
        for inst in node.get("instances", []):
            if inst["id"] == iid:
                return inst, node
    return None, None

def _run_instance_action(node: dict, instance: dict, action: str) -> bool:
    """Start/stop/restart/force-restart ComfyUI instance."""
    svc = instance.get("service", f"comfyui-{instance['name'].lower()}")
    conn = node.get("connection", "local")
    node_name = node.get("name", node.get("host", "?"))
    inst_name = instance.get("name", svc)
    ok = False

    # Build systemctl commands
    def _run_cmd(cmd_list: list[str]) -> bool:
        try:
            if conn == "local":
                r = subprocess.run(cmd_list, capture_output=True, timeout=30,
                    env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
                         "XDG_RUNTIME_DIR": "/run/user/1000"})
                return r.returncode == 0
            elif conn == "remote-ssh":
                ssh = _resolve_ssh_config(node.get("ssh_config", {}))
                prefix = []
                if ssh.get("auth") == "password" and ssh.get("password"):
                    prefix = ["sshpass", "-p", ssh["password"], "ssh",
                              "-p", str(ssh.get("port", 22)),
                              f"{ssh.get('user', 'root')}@{node['host']}"]
                else:
                    prefix = ["ssh", "-p", str(ssh.get("port", 22)),
                              f"{ssh.get('user', 'root')}@{node['host']}"]
                # SSH needs D-Bus env for systemctl --user
                dbus_cmd = ["DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
                            "XDG_RUNTIME_DIR=/run/user/1000"] + cmd_list
                r = subprocess.run(prefix + dbus_cmd, capture_output=True, timeout=30)
                return r.returncode == 0
        except Exception:
            return False

    if action == "force-restart":
        # Kill -9 then start fresh
        add_log("warn", "instance", f"[{node_name}] {inst_name} force-restarting (kill + start)")
        _run_cmd(["systemctl", "--user", "kill", "-s", "KILL", svc])
        import time as _time
        _time.sleep(2)
        ok = _run_cmd(["systemctl", "--user", "start", svc])
    else:
        ok = _run_cmd(["systemctl", "--user", action, svc])

    if ok:
        action_text = {"stop": "stopped"}.get(action, f"{action}ed")
        add_log("info", "instance", f"[{node_name}] {inst_name} {action_text}", details=action)
        if action in ("start", "restart", "force-restart"):
            _instance_start_grace[inst_name] = time.time()
        elif action == "stop":
            _instance_last_active[inst_name] = 0
            _instance_group[inst_name] = ""
            _instance_start_grace.pop(inst_name, None)
    else:
        add_log("warn", "instance", f"[{node_name}] {inst_name} {action} FAILED", details=action)
    return ok


def _managed_instance_action(node: dict | None, instance: dict, action: str, reason: str = "") -> bool:
    """Route lifecycle actions through InstanceManager when it is available."""
    if _inst_mgr is not None:
        return _inst_mgr.run_action(instance, action, node=node, reason=reason)
    if not node:
        node = _get_node_by_id(instance.get("_node_id", ""))
    if not node:
        return False
    return _run_instance_action(node, instance, action)


# ── 任务队列：single global generation dispatcher ──
_job_queue: asyncio.Queue = asyncio.Queue()
_inst_mgr: InstanceManager | None = None
_job_runner: JobRunner | None = None
_app_loop: asyncio.AbstractEventLoop | None = None
_job_gpu_activity_watch: dict[str, dict] = {}
_generation_dispatch_lock: asyncio.Lock | None = None
_generation_dispatch_lock_loop: asyncio.AbstractEventLoop | None = None

def _generation_queue_worker_count() -> int:
    """Only one generation dispatcher is allowed so A/B never run concurrently."""
    return 1

def _start_queue_workers() -> list[asyncio.Task]:
    return [asyncio.create_task(_queue_worker()) for _ in range(_generation_queue_worker_count())]

def _get_generation_dispatch_lock() -> asyncio.Lock:
    global _generation_dispatch_lock, _generation_dispatch_lock_loop
    loop = asyncio.get_running_loop()
    if _generation_dispatch_lock is None or _generation_dispatch_lock_loop is not loop:
        _generation_dispatch_lock = asyncio.Lock()
        _generation_dispatch_lock_loop = loop
    return _generation_dispatch_lock


def _job_pause_epoch(job: dict | None) -> int:
    try:
        return int((job or {}).get("pause_epoch") or 0)
    except (TypeError, ValueError):
        return 0


def _job_dispatch_stale_or_paused(job_id: str, pause_epoch: int) -> bool:
    job = jobs.get(job_id)
    if not job:
        return True
    return job.get("status") == "paused" or _job_pause_epoch(job) != pause_epoch

async def _queue_worker():
    """Global generation dispatcher.

    All generation jobs are serialized globally. Per-instance semaphores remain
    as a local safety net, but the dispatch lock prevents A/B from generating
    at the same time.
    """
    while True:
        try:
            job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h, user_id, preferred_instance, preferred_node_id = await _job_queue.get()
            if job_id not in jobs:
                _job_queue.task_done()
                continue
            pause_epoch = _job_pause_epoch(jobs.get(job_id))
            if _job_dispatch_stale_or_paused(job_id, pause_epoch):
                _job_queue.task_done()
                continue
            async with _get_generation_dispatch_lock():
                if job_id not in jobs:
                    _job_queue.task_done()
                    continue
                if _job_dispatch_stale_or_paused(job_id, pause_epoch):
                    _job_queue.task_done()
                    continue
                if _job_runner:
                    task = asyncio.create_task(_run_job_v4(job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h, user_id, preferred_instance, preferred_node_id))
                else:
                    task = asyncio.create_task(_dispatch_and_run(job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h, preferred_instance, preferred_node_id))
                _job_tasks[job_id] = task
                try:
                    await task
                except asyncio.CancelledError:
                    if asyncio.current_task() and asyncio.current_task().cancelling():
                        raise
                except Exception as e:
                    print(f"[queue_worker] Job {job_id} failed: {e}")
                finally:
                    _job_tasks.pop(job_id, None)
        except Exception as e:
            print(f"[queue_worker] Error in dispatch loop: {e}")
            await asyncio.sleep(1)


async def _run_job_v4(job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h, user_id, preferred_instance="", preferred_node_id=""):
    try:
        await _job_runner.run(
            job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h,
            user_id=user_id,
            preferred_instance=preferred_instance,
            preferred_node_id=preferred_node_id,
        )
    finally:
        _job_queue.task_done()


def _minimax_music3_target(preferred_node_id: str = "") -> tuple[dict, dict]:
    instances = _get_generation_instances()
    if preferred_node_id:
        instances = [item for item in instances if item.get("_node_id") == preferred_node_id]
    instance = next(
        (item for item in instances if str(item.get("_node_id") or "")),
        None,
    )
    if not instance:
        raise RuntimeError("没有可用于 MiniMax-Music3 的 DGX 节点")
    node = _get_node_by_id(str(instance.get("_node_id") or ""))
    if not node:
        raise RuntimeError("MiniMax-Music3 目标 DGX 节点不存在")
    return node, instance


def _prepare_minimax_music3_resources_sync(node: dict) -> None:
    """Release idle ComfyUI caches only after every queue on the target node is empty."""
    related = [
        item for item in _get_generation_instances()
        if str(item.get("_node_id") or "") == str(node.get("id") or "")
    ]
    queues: list[tuple[dict, dict]] = []
    seen_urls: set[str] = set()
    for instance in related:
        url = str(instance.get("url") or "").rstrip("/")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        counts = _get_instance_queue_counts(url)
        if int(counts.get("total", 999) or 0) >= 999:
            service_state = _instance_service_state_sync(node, instance)
            if service_state in {"inactive", "failed", "dead"}:
                add_log(
                    "info",
                    "minimax-music3",
                    f"跳过已停止的 {instance.get('name') or url} 实例 ({service_state})",
                )
                continue
            raise RuntimeError(f"无法确认 {instance.get('name') or url} 队列状态，未释放模型")
        if counts.get("running") or counts.get("pending"):
            raise RuntimeError(f"{instance.get('name') or 'DGX'} 仍有生成任务，Music3 将继续等待")
        queues.append((instance, counts))
    for instance, _counts in queues:
        comfyui_post(
            "/free",
            {"unload_models": True, "free_memory": True},
            str(instance.get("url") or ""),
        )
        name = str(instance.get("name") or "")
        if name:
            _instance_group[name] = ""


def _instance_service_state_sync(node: dict, instance: dict) -> str:
    """Return a confirmed systemd state; transport errors remain unknown."""
    service = str(instance.get("service") or f"comfyui-{str(instance.get('name') or '').lower()}").strip()
    if not service:
        return ""
    try:
        result = _run_node_command_with_retry(
            node,
            ["systemctl", "--user", "is-active", service],
            timeout=10,
        )
    except Exception:
        return ""
    state = str(result.stdout or "").strip().lower().splitlines()
    return state[-1] if state else ""


def _minimax_music3_service_url(node: dict) -> str:
    host = str(node.get("host") or "127.0.0.1").strip()
    if node.get("connection", "local") == "local":
        host = "127.0.0.1"
    return f"http://{host}:{MINIMAX_MUSIC3_PORT}"


async def _run_minimax_music3_job(
    job_id: str,
    workflow_path: str,
    field_values: dict,
    seed: int,
    user_id: str,
    preferred_node_id: str = "",
) -> None:
    started = time.time()
    try:
        node, instance = _minimax_music3_target(preferred_node_id)
        job = jobs[job_id]
        job.update({
            "status": "preparing",
            "message": "确认 DGX 队列并释放空闲模型缓存...",
            "instance": "MiniMax-Music3",
            "target_node_id": node.get("id", ""),
            "last_update": time.time(),
            "progress": {"pct": 2},
        })
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        await asyncio.to_thread(_prepare_minimax_music3_resources_sync, node)

        job.update({
            "message": "启动 MiniMax-Music3 本地服务...",
            "progress": {"pct": 5},
            "last_update": time.time(),
        })
        await broadcast({"type": "job_update", "job": job})
        await asyncio.to_thread(
            _start_tts_workflow_service_sync,
            MINIMAX_MUSIC3_WORKFLOW,
            {**instance, "_node_id": node.get("id", instance.get("_node_id", ""))},
        )

        payload = normalize_minimax_music3_request(field_values, seed)
        job.update({
            "status": "generating",
            "message": "MiniMax-Music3 BF16 正在生成音频（首次加载会更久）...",
            "progress": {"pct": 10},
            "last_update": time.time(),
        })
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        audio = await asyncio.to_thread(
            generate_minimax_music3_audio,
            _minimax_music3_service_url(node),
            payload,
        )

        safe_user = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(user_id or "anonymous")) or "anonymous"
        date_str = datetime.now().strftime("%Y-%m-%d")
        output_subdir = os.path.join(OUTPUT_DIR, safe_user, date_str)
        os.makedirs(output_subdir, exist_ok=True)
        output_format = str(payload.get("response_format") or "wav").lower()
        filename = f"minimax_music3_local_{job_id[-12:]}.{output_format}"
        rel_path = f"{safe_user}/{date_str}/{filename}"
        output_path = os.path.join(output_subdir, filename)
        with open(output_path, "wb") as handle:
            handle.write(audio)

        elapsed = round(time.time() - started, 1)
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        description = str(payload.get("instructions") or "")
        record = {
            "id": job_id,
            "filename": rel_path,
            "media_type": "audio",
            "original": filename,
            "workflow": os.path.basename(workflow_path),
            "workflow_name": "MiniMax-Music3 本地音乐生成",
            "device": str(node.get("name") or node.get("host") or "DGX Spark"),
            "instance": "MiniMax-Music3",
            "status": "done",
            "prompt": description,
            "seed": str(payload.get("seed", seed)),
            "width": 0,
            "height": 0,
            "elapsed": elapsed,
            "time": created_at,
            "thumb": "",
            "field_values": field_values,
            "user_id": user_id,
            "protection_status": IMAGE_PROTECTION_SAFE,
        }
        history.insert(0, record)
        save_history()
        _insert_generation(record, elapsed, user_id=user_id)
        job.update(_job_done_payload_from_records(job_id, [record], elapsed))
        job["last_update"] = time.time()
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        add_log("info", "minimax-music3", f"本地音乐生成完成 ({elapsed}s)", job_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        if job_id in jobs and jobs[job_id].get("status") not in {"cancelled", "done"}:
            jobs[job_id].update({
                "status": "error",
                "message": str(exc)[:500],
                "last_update": time.time(),
            })
            save_jobs()
            await broadcast({"type": "job_update", "job": jobs[job_id]})
        add_log("error", "minimax-music3", str(exc)[:500], job_id)
    finally:
        _job_queue.task_done()

async def _dispatch_and_run(job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h, preferred_instance="", preferred_node_id=""):
    """Dispatch a job and serialize only per selected ComfyUI instance."""
    sem = None
    inst_held = False
    inst = None
    try:
        workflow_name = os.path.basename(workflow_path)
        jobs[job_id]["status"] = "dispatching"
        jobs[job_id]["last_update"] = time.time()
        jobs[job_id]["message"] = "排队等待..."
        await broadcast({"type": "job_update", "job": jobs[job_id]})

        # Phase 1: find the best instance
        candidate_instances = _get_generation_instances()
        if preferred_node_id:
            candidate_instances = [item for item in candidate_instances if item.get("_node_id") == preferred_node_id]
        if not candidate_instances:
            raise RuntimeError("No enabled instances available")
        inst = None
        # Keep the legacy dispatcher consistent with JobRunner: standard
        # t2i/i2i jobs have a hard A/B lane and a request-level preference must
        # not silently move them to the other GPU. Dedicated model lanes (H3,
        # LTX25, Bernini) are handled by the same fixed policy.
        required_instance = mod_picker.strict_preferred_instance_name(workflow_name)
        requested_instance = required_instance or preferred_instance
        if requested_instance:
            inst = next((item for item in candidate_instances if item.get("name") == requested_instance), None)
            if not inst:
                raise RuntimeError(f"Required instance {requested_instance} is unavailable")
        if not inst:
            inst = await mod_picker.pick_best_instance(
                instances=candidate_instances,
                workflow_name=workflow_name,
                affinity_getter=lambda wf: (pick_affinity_instance(wf) or {}).get("name", ""),
                health_check=lambda _inst: True,
                queue_size_getter=lambda item: _get_instance_queue_size(item["url"]) + sum(
                    1
                    for jid, job in jobs.items()
                    if jid != job_id
                    and job.get("instance") == item.get("name")
                    and job.get("status") in ACTIVE_JOB_STATUSES
                ),
                group_getter=lambda name: _instance_group.get(name, ""),
            )
        sem = _instance_semas.get(inst["name"]) or _instance_semas.get(inst["id"]) or asyncio.Semaphore(1)
        jobs[job_id]["instance"] = inst["name"]
        jobs[job_id]["target_node_id"] = inst.get("_node_id", "")
        jobs[job_id]["target_url"] = inst.get("url", "")
        jobs[job_id]["message"] = f"匹配实例 {inst['name']}..."
        await broadcast({"type": "job_update", "job": jobs[job_id]})

        # Phase 2: wait for instance semaphore
        jobs[job_id]["status"] = "queued"
        jobs[job_id]["last_update"] = time.time()
        jobs[job_id]["message"] = f"排队等待 {inst['name']}..."
        await broadcast({"type": "job_update", "job": jobs[job_id]})
        await sem.acquire()
        inst_held = True
        jobs[job_id]["sem_acquired"] = True

        jobs[job_id]["status"] = "preparing"
        jobs[job_id]["message"] = f"实例 {inst['name']} 就绪，开始出图"
        await broadcast({"type": "job_update", "job": jobs[job_id]})

        await generate_task(job_id, workflow_path, field_values, seed, vllm_was, img_w, img_h, instance=inst)
        _instance_last_active[inst["name"]] = time.time()
    except Exception as e:
        import traceback
        traceback.print_exc()
        if job_id in jobs and jobs[job_id].get("status") not in ("done", "error"):
            jobs[job_id]["status"] = "error"
            jobs[job_id]["message"] = str(e)[:200]
            await broadcast({"type": "job_update", "job": jobs[job_id]})
            save_jobs()
    finally:
        if inst_held:
            if job_id in jobs:
                jobs[job_id]["sem_acquired"] = False
            sem.release()
        _job_queue.task_done()

# ── Remote Workflow Sync ────────────────────────────────────────────────

def sync_remote_workflows():
    """Sync workflows from all enabled remote devices via SSH."""
    results = {"synced": 0, "errors": 0, "total": 0, "details": [], "timestamp": datetime.now().isoformat()}
    meta = _load_wf_meta()
    changed = False
    for node in _load_nodes():
        if not node.get("enabled", True):
            continue
        conn = node.get("connection", "local")
        if conn == "local":
            continue  # local is already handled by normal file scanning

        # Collect workflow_dirs from node level or instances
        wf_dirs = node.get("workflow_dirs", [])
        if not wf_dirs:
            for inst in node.get("instances", []):
                for wd in inst.get("workflow_dirs", []):
                    if wd not in wf_dirs:
                        wf_dirs.append(wd)

        if not wf_dirs:
            results["details"].append(f"[{node['name']}] 未配置 workflow_dirs，跳过")
            continue

        if conn == "remote-ssh":
            node_result = _sync_ssh_workflows(node, wf_dirs, meta)
            results["synced"] += node_result["synced"]
            results["errors"] += node_result["errors"]
            results["total"] += node_result["total"]
            for detail in node_result["details"]:
                results["details"].append(detail)
            if node_result["synced"] > 0:
                changed = True
        elif conn == "remote-http":
            results["details"].append(f"[{node['name']}] HTTP 同步暂不支持（Phase 1 简化）")

    if changed:
        _save_wf_meta(meta)
        # Also add the local cache dir to wf_dirs if not already present
        wf_dirs_list = _load_wf_dirs()
        if WORKFLOW_DIR not in wf_dirs_list:
            wf_dirs_list.append(WORKFLOW_DIR)
            _save_wf_dirs(wf_dirs_list)

    return results


def _sync_ssh_workflows(node: dict, wf_dirs: list[str], meta: dict) -> dict:
    """Sync workflows from a remote SSH node."""
    result = {"synced": 0, "errors": 0, "total": 0, "details": []}
    ssh = _resolve_ssh_config(node.get("ssh_config", {}))
    host = node["host"]
    user = ssh.get("user", "root")
    port = str(ssh.get("port", 22))
    password = ssh.get("password", "")

    for wf_dir in wf_dirs:
        result["details"].append(f"[{node['name']}] 扫描 {wf_dir}...")
        try:
            # SSH find to list .json files
            find_cmd = []
            if password:
                find_cmd = ["sshpass", "-p", password, "ssh",
                            "-o", "StrictHostKeyChecking=no",
                            "-p", port,
                            f"{user}@{host}",
                            f'find "{wf_dir}" -name "*.json" -maxdepth 2']
            else:
                find_cmd = ["ssh",
                            "-o", "StrictHostKeyChecking=no",
                            "-p", port,
                            f"{user}@{host}",
                            f'find "{wf_dir}" -name "*.json" -maxdepth 2']

            r = subprocess.run(find_cmd, capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                result["errors"] += 1
                result["details"].append(f"[{node['name']}] find 失败: {r.stderr.strip()[:200]}")
                continue

            file_paths = [p.strip() for p in r.stdout.splitlines() if p.strip()]
            if not file_paths:
                result["details"].append(f"[{node['name']}] {wf_dir} 无 .json 文件")
                continue

            result["total"] += len(file_paths)

            for remote_path in file_paths:
                try:
                    # SSH cat to read file content
                    cat_cmd = []
                    if password:
                        cat_cmd = ["sshpass", "-p", password, "ssh",
                                   "-o", "StrictHostKeyChecking=no",
                                   "-p", port,
                                   f"{user}@{host}",
                                   f'cat "{remote_path}"']
                    else:
                        cat_cmd = ["ssh",
                                   "-o", "StrictHostKeyChecking=no",
                                   "-p", port,
                                   f"{user}@{host}",
                                   f'cat "{remote_path}"']

                    r2 = subprocess.run(cat_cmd, capture_output=True, text=True, timeout=30)
                    if r2.returncode != 0:
                        result["errors"] += 1
                        result["details"].append(f"[{node['name']}] 读取失败: {os.path.basename(remote_path)}: {r2.stderr.strip()[:100]}")
                        continue

                    content = r2.stdout
                    try:
                        wf_json = json.loads(content)
                    except json.JSONDecodeError as e:
                        result["errors"] += 1
                        result["details"].append(f"[{node['name']}] JSON 解析失败: {os.path.basename(remote_path)}: {e}")
                        continue

                    # Write to local data/workflows/{device_name}/
                    local_name = os.path.basename(remote_path)
                    device_dir = os.path.join(WORKFLOW_DIR, node['name'])
                    local_path = os.path.join(device_dir, local_name)
                    os.makedirs(device_dir, exist_ok=True)
                    with open(local_path, "w", encoding="utf-8") as out_f:
                        json.dump(wf_json, out_f, ensure_ascii=False, indent=2)

                    # Auto-detect tags
                    tags = _auto_detect_tags(local_path)
                    tags.append(node.get("name", "remote").replace(" ", ""))

                    # Update meta
                    if local_name not in meta:
                        meta[local_name] = _mark_workflow_new({
                            "name": local_name.replace(".json", ""),
                            "tags": tags,
                            "source": node["name"],
                            "source_path": local_path,
                            "sort_order": _workflow_front_sort_order(meta),
                        })
                        result["synced"] += 1
                        result["details"].append(f"[{node['name']}] + {local_name}")
                    else:
                        # Update source and source_path
                        existing = meta[local_name]
                        changed = False
                        if "source" not in existing or existing["source"] != node["name"]:
                            existing["source"] = node["name"]
                            changed = True
                        if "source_path" not in existing or existing["source_path"] != local_path:
                            existing["source_path"] = local_path
                            changed = True
                        if changed:
                            result["synced"] += 1
                            result["details"].append(f"[{node['name']}] ~ {local_name} (元数据更新)")

                except subprocess.TimeoutExpired:
                    result["errors"] += 1
                    result["details"].append(f"[{node['name']}] 超时: {os.path.basename(remote_path)}")
                except Exception as e:
                    result["errors"] += 1
                    result["details"].append(f"[{node['name']}] 错误: {os.path.basename(remote_path)}: {str(e)[:100]}")

        except subprocess.TimeoutExpired:
            result["errors"] += 1
            result["details"].append(f"[{node['name']}] SSH find 超时: {wf_dir}")
        except Exception as e:
            result["errors"] += 1
            result["details"].append(f"[{node['name']}] SSH 错误: {str(e)[:200]}")

    return result


# ── Config ──────────────────────────────────────────────────────────────
import os

_BASE = os.environ.get("EZ_COMFYUI_HOME", os.path.dirname(os.path.abspath(__file__)))

COMFYUI_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8190")
WORKFLOW_DIR = os.environ.get("WORKFLOW_DIR", os.path.join(_BASE, "data", "workflows"))
OUTPUT_DIR   = os.environ.get("OUTPUT_DIR", os.path.join(_BASE, "data", "outputs"))
HISTORY_DIR  = os.environ.get("HISTORY_DIR", os.path.join(_BASE, "data", "history"))
WF_META_FILE = os.environ.get("WF_META_FILE", os.path.join(_BASE, "data", "wf_meta.json"))
WF_DIRS_FILE = os.environ.get("WF_DIRS_FILE", os.path.join(_BASE, "data", "wf_dirs.json"))
WF_CONFIG_DIR = os.environ.get("WF_CONFIG_DIR", os.path.join(_BASE, "data", "wf_configs"))
os.makedirs(WF_CONFIG_DIR, exist_ok=True)
WF_THUMB_DIR = os.environ.get("WF_THUMB_DIR", os.path.join(_BASE, "data", "thumbs", "wf"))
JOBS_FILE    = os.environ.get("JOBS_FILE", os.path.join(_BASE, "data", "jobs.json"))
CANCELLED_PROMPTS_FILE = os.environ.get("CANCELLED_PROMPTS_FILE", os.path.join(_BASE, "data", "cancelled_prompts.json"))
SYSTEM_SETTINGS_FILE = os.environ.get("SYSTEM_SETTINGS_FILE", os.path.join(_BASE, "data", "system_settings.json"))
PORT = int(os.environ.get("EZ_COMFYUI_PORT", "9091"))
MAX_HISTORY = int(os.environ.get("MAX_HISTORY", "200"))
WORKFLOW_NEW_WINDOW_SECONDS = 7 * 24 * 60 * 60


def _safe_rel_path(base_dir: str, rel_path: str) -> str:
    safe = (rel_path or "").replace("\\", "/").lstrip("/")
    root = os.path.abspath(base_dir)
    path = os.path.abspath(os.path.join(root, safe))
    if os.path.commonpath([root, path]) != root:
        raise HTTPException(400, "Invalid path")
    return path


def _read_json_file_safe(path: str, default):
    try:
        if not os.path.isfile(path):
            return default
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json_file_atomic(path: str, payload) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _workflow_thumbnail_rel(path: str) -> str:
    root = os.path.abspath(WORKFLOW_DIR)
    full = os.path.abspath(path)
    if os.path.commonpath([root, full]) != root:
        raise HTTPException(400, "Workflow thumbnail must live under workflow directory")
    return os.path.relpath(full, root).replace("\\", "/")


def _workflow_thumbnail_path(filename: str, entry: dict | None, ext: str) -> tuple[str, str]:
    workflow_path = _resolve_workflow(filename, entry)
    if not workflow_path:
        workflow_path = os.path.join(WORKFLOW_DIR, filename)
    workflow_dir = os.path.dirname(os.path.abspath(workflow_path))
    thumb_name = os.path.splitext(os.path.basename(filename))[0] + ext
    thumb_path = os.path.join(workflow_dir, thumb_name)
    return thumb_path, _workflow_thumbnail_rel(thumb_path)


def _candidate_generated_media_paths(rel_path: str) -> list[str]:
    safe = (rel_path or "").replace("\\", "/").lstrip("/")
    if not safe:
        return []
    return [_safe_rel_path(OUTPUT_DIR, safe)]


def _image_media_type(path: str, default: str = "application/octet-stream") -> str:
    ext = os.path.splitext(path)[1].lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".wav": "audio/wav",
        ".flac": "audio/flac",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
    }.get(ext, default)

# ── Generation SQLite Database ──
GEN_DB = os.path.join(_BASE, "data", "generation.db")

def _db_connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or GEN_DB)
    conn.row_factory = sqlite3.Row
    return conn

def _json_dumps_compact(value) -> str:
    return json.dumps(value, ensure_ascii=False)

def _json_loads_safe(value, default):
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _mask_secret(value: str) -> str:
    value = str(value or "")
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def _is_secret_placeholder(value: str, current_secret: str) -> bool:
    value = str(value or "")
    current_secret = str(current_secret or "")
    return bool(current_secret and value and value == _mask_secret(current_secret))


def _restore_llm_test_secret(settings: dict | None) -> dict:
    """Restore a persisted LLM key when the UI submits its redacted value.

    The settings API intentionally returns only a masked key.  The admin UI
    puts that value back into the password input so that saving unchanged
    settings preserves the secret.  The test endpoint must apply the same
    round-trip rule before making an authenticated request, but only for the
    persisted profile with the same connection details.
    """
    candidate = dict(settings) if isinstance(settings, dict) else {}
    incoming_key = str(candidate.get("api_key") or "").strip()
    if not incoming_key:
        return candidate

    submitted_base_url = str(candidate.get("base_url") or "").strip().rstrip("/")
    submitted_model = str(candidate.get("model") or "").strip()
    if not submitted_base_url or not submitted_model:
        return candidate

    current = _load_system_settings_raw()
    current_llm = current.get("llm_api") if isinstance(current.get("llm_api"), dict) else {}
    profiles = _normalize_llm_api_profiles(current.get("llm_api_profiles"), current_llm)
    stored_profiles = list(profiles)
    active_id = str(current.get("active_llm_api_profile") or "").strip()
    active_profile = _llm_profile_settings(profiles, active_id)
    if active_profile:
        stored_profiles.insert(0, active_profile)

    for profile in stored_profiles:
        stored_base_url = str(profile.get("base_url") or "").strip().rstrip("/")
        stored_model = str(profile.get("model") or "").strip()
        stored_key = str(profile.get("api_key") or "").strip()
        if (
            submitted_base_url == stored_base_url
            and submitted_model == stored_model
            and _is_secret_placeholder(incoming_key, stored_key)
        ):
            candidate["api_key"] = stored_key
            break
    return candidate


def _redact_llm_profiles(profiles: list[dict]) -> list[dict]:
    redacted = []
    for profile in profiles:
        item = dict(profile or {})
        item["api_key"] = _mask_secret(str(item.get("api_key") or ""))
        redacted.append(item)
    return redacted


def _normalize_system_settings(raw: dict | None, *, redact_secrets: bool = True) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    image_settings = raw.get("image_protection") if isinstance(raw.get("image_protection"), dict) else {}
    llm_settings = raw.get("llm_api") if isinstance(raw.get("llm_api"), dict) else {}
    llm_profiles = _normalize_llm_api_profiles(raw.get("llm_api_profiles"), llm_settings)
    active_profile = str(raw.get("active_llm_api_profile") or "").strip()
    active_profile_settings = _llm_profile_settings(llm_profiles, active_profile)
    effective_llm_settings = active_profile_settings or llm_settings
    llm_api = configure_llm_client(effective_llm_settings, include_api_key=not redact_secrets)
    return {
        "image_protection": configure_image_protection(image_settings),
        "llm_api": llm_api,
        "llm_api_profiles": _redact_llm_profiles(llm_profiles) if redact_secrets else llm_profiles,
        "active_llm_api_profile": active_profile if active_profile_settings else "",
    }


def _normalize_llm_api_profiles(value, fallback_llm: dict | None = None) -> list[dict]:
    raw_profiles = value if isinstance(value, list) else []
    profiles: list[dict] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw_profiles):
        if not isinstance(item, dict):
            continue
        profile_id = re.sub(r"[^a-zA-Z0-9_.:-]+", "-", str(item.get("id") or item.get("name") or f"llm-{idx + 1}")).strip("-")
        if not profile_id or profile_id in seen:
            continue
        seen.add(profile_id)
        caps = item.get("capabilities")
        if not isinstance(caps, list):
            caps = ["text"]
        profiles.append(
            {
                "id": profile_id,
                "name": str(item.get("name") or profile_id).strip() or profile_id,
                "enabled": item.get("enabled", True) is not False,
                "base_url": str(item.get("base_url") or "").strip().rstrip("/"),
                "model": str(item.get("model") or "").strip(),
                "api_key": str(item.get("api_key") or "").strip(),
                "timeout": int(float(item.get("timeout") or 180)),
                "capabilities": [str(cap).strip() for cap in caps if str(cap).strip()],
                "notes": str(item.get("notes") or "").strip(),
            }
        )
    if not profiles and isinstance(fallback_llm, dict) and (fallback_llm.get("base_url") or fallback_llm.get("model")):
        profiles.append(
            {
                "id": "default",
                "name": "默认 LLM API",
                "enabled": fallback_llm.get("enabled", True) is not False,
                "base_url": str(fallback_llm.get("base_url") or "").strip().rstrip("/"),
                "model": str(fallback_llm.get("model") or "").strip(),
                "api_key": str(fallback_llm.get("api_key") or "").strip(),
                "timeout": int(float(fallback_llm.get("timeout") or 180)),
                "capabilities": ["text", "vision"],
                "notes": "",
            }
        )
    return profiles


def _llm_profile_settings(profiles: list[dict], profile_id: str) -> dict | None:
    if not profile_id:
        return None
    for profile in profiles:
        if profile.get("id") == profile_id:
            return {
                "enabled": profile.get("enabled", True),
                "base_url": profile.get("base_url", ""),
                "model": profile.get("model", ""),
                "api_key": profile.get("api_key", ""),
                "timeout": profile.get("timeout", 180),
            }
    return None


def _load_system_settings_raw() -> dict:
    try:
        with open(SYSTEM_SETTINGS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def _load_system_settings() -> dict:
    return _normalize_system_settings(_load_system_settings_raw(), redact_secrets=True)


def _save_system_settings(settings: dict) -> None:
    os.makedirs(os.path.dirname(SYSTEM_SETTINGS_FILE), exist_ok=True)
    with open(SYSTEM_SETTINGS_FILE, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, ensure_ascii=False, indent=2)


def _update_system_settings(patch: dict | None) -> dict:
    current = _load_system_settings_raw()
    patch = patch if isinstance(patch, dict) else {}
    if isinstance(patch.get("image_protection"), dict):
        image_current = dict(current.get("image_protection") or {})
        image_current.update(patch["image_protection"])
        current["image_protection"] = image_current
    if isinstance(patch.get("llm_api"), dict):
        llm_current = dict(current.get("llm_api") or {})
        llm_patch = dict(patch["llm_api"])
        incoming_key = str(llm_patch.get("api_key", ""))
        if (
            llm_current.get("api_key")
            and (incoming_key == "" or _is_secret_placeholder(incoming_key, llm_current.get("api_key", "")))
        ):
            llm_patch.pop("api_key", None)
        llm_current.update(llm_patch)
        current["llm_api"] = llm_current
        if "llm_api_profiles" not in patch and "active_llm_api_profile" not in patch:
            current["active_llm_api_profile"] = ""
    if isinstance(patch.get("llm_api_profiles"), list):
        existing_profiles = {
            str(profile.get("id") or ""): profile
            for profile in _normalize_llm_api_profiles(current.get("llm_api_profiles"), current.get("llm_api"))
        }
        incoming_profiles = []
        for item in patch["llm_api_profiles"]:
            profile = dict(item) if isinstance(item, dict) else {}
            existing = existing_profiles.get(str(profile.get("id") or ""))
            incoming_key = str(profile.get("api_key", ""))
            if (
                existing
                and existing.get("api_key")
                and (incoming_key == "" or _is_secret_placeholder(incoming_key, existing.get("api_key", "")))
            ):
                profile.pop("api_key", None)
                profile["api_key"] = existing.get("api_key", "")
            incoming_profiles.append(profile)
        current["llm_api_profiles"] = incoming_profiles
    if "active_llm_api_profile" in patch:
        current["active_llm_api_profile"] = str(patch.get("active_llm_api_profile") or "").strip()
    updated = _normalize_system_settings(current, redact_secrets=False)
    _save_system_settings(updated)
    return _normalize_system_settings(updated, redact_secrets=True)


def _protection_candidate_paths(record: dict | sqlite3.Row) -> list[str]:
    """Return thumbnail and original image candidates, preserving order."""
    values: list[str] = []
    for key in ("thumb", "thumb_path", "filename", "image_path"):
        try:
            rel = record.get(key, "") if hasattr(record, "get") else record[key]
        except Exception:
            rel = ""
        rel = str(rel or "").strip()
        if rel and rel not in values:
            values.append(rel)
    paths: list[str] = []
    for rel in values:
        path = rel if os.path.isabs(rel) else os.path.join(OUTPUT_DIR, rel)
        if path not in paths:
            paths.append(path)
    return paths


def _check_image_protection_candidates(
    worker: ImageProtectionWorker,
    record: dict | sqlite3.Row,
    prompt: str,
) -> ImageProtectionResult:
    fallback: ImageProtectionResult | None = None
    for path in _protection_candidate_paths(record):
        result = worker.check(path, prompt)
        if result.status == IMAGE_PROTECTION_PROTECTED:
            return result
        if result.status == IMAGE_PROTECTION_SAFE:
            fallback = result
        elif fallback is None:
            fallback = result
    return fallback or ImageProtectionResult(IMAGE_PROTECTION_ERROR, 1.0, "missing image", "local-error")

def _workflow_meta_row_to_entry(row: sqlite3.Row | None) -> dict | None:
    if not row:
        return None
    filename = row["filename"]
    entry = {
        "name": row["name"] or filename.replace(".json", ""),
        "tags": _json_loads_safe(row["tags_json"], []),
        "owner_id": row["owner_id"] or _bootstrap_admin_user_id(),
        "shared": bool(row["shared"]),
        "enabled": bool(row["enabled"]) if "enabled" in row.keys() else True,
    }
    optional_fields = {
        "source": row["source"],
        "source_path": row["source_path"],
        "thumbnail": row["thumbnail"],
        "sort_order": row["sort_order"],
        "active_version": row["active_version"],
        "new_since": row["new_since"] if "new_since" in row.keys() else "",
    }
    for key, value in optional_fields.items():
        if value not in (None, ""):
            entry[key] = value
    versions = _json_loads_safe(row["versions_json"], {})
    if versions:
        entry["versions"] = versions
    return _normalize_wf_meta_entry(filename, entry)


def _workflow_config_row_to_entry(row: sqlite3.Row | None) -> dict | None:
    if not row:
        return None
    return _json_loads_safe(row["config_json"], None)

def _init_gen_db():
    conn = sqlite3.connect(GEN_DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS generations (
            id TEXT PRIMARY KEY,
            workflow TEXT NOT NULL,
            workflow_name TEXT DEFAULT '',
            device TEXT DEFAULT '',
            instance TEXT DEFAULT '',
            status TEXT DEFAULT 'done',
            media_type TEXT DEFAULT 'image',
            image_path TEXT DEFAULT '',
            thumb_path TEXT DEFAULT '',
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            completed_at DATETIME,
            duration_sec INTEGER DEFAULT 0,
            total_duration_sec REAL DEFAULT 0,
            queue_duration_sec REAL DEFAULT 0,
            resource_prepare_duration_sec REAL DEFAULT 0,
            startup_duration_sec REAL DEFAULT 0,
            cold_start_duration_sec REAL DEFAULT 0,
            prepare_duration_sec REAL DEFAULT 0,
            execution_duration_sec REAL DEFAULT 0,
            download_duration_sec REAL DEFAULT 0,
            cold_start INTEGER DEFAULT -1,
            performance_json TEXT DEFAULT '{}',
            params TEXT DEFAULT '{}',
            prompt TEXT DEFAULT '',
            width INTEGER DEFAULT 0,
            height INTEGER DEFAULT 0,
            seed INTEGER DEFAULT 0,
            protection_status TEXT DEFAULT 'pending',
            protection_score REAL DEFAULT 0,
            protection_reason TEXT DEFAULT '',
            protection_source TEXT DEFAULT '',
            protection_checked_at TEXT DEFAULT ''
        )
    """)
    # Add user_id column if not exists (migration for existing databases)
    try:
        conn.execute("ALTER TABLE generations ADD COLUMN user_id TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        conn.execute("ALTER TABLE generations ADD COLUMN is_public INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute("ALTER TABLE generations ADD COLUMN deleted_at TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute("ALTER TABLE generations ADD COLUMN deleted_by TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    for ddl in (
        "ALTER TABLE generations ADD COLUMN batch_id TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN batch_index INTEGER DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN batch_count INTEGER DEFAULT 1",
        "ALTER TABLE generations ADD COLUMN media_type TEXT DEFAULT 'image'",
        "ALTER TABLE generations ADD COLUMN protection_status TEXT DEFAULT 'safe'",
        "ALTER TABLE generations ADD COLUMN protection_score REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN protection_reason TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN protection_source TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN protection_checked_at TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN is_hidden INTEGER DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN hidden_at TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN hidden_by TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN workflow_name TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN device TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN instance TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN status TEXT DEFAULT 'done'",
        "ALTER TABLE generations ADD COLUMN completed_at DATETIME",
        "ALTER TABLE generations ADD COLUMN total_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN queue_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN resource_prepare_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN startup_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN cold_start_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN prepare_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN execution_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN download_duration_sec REAL DEFAULT 0",
        "ALTER TABLE generations ADD COLUMN cold_start INTEGER DEFAULT -1",
        "ALTER TABLE generations ADD COLUMN performance_json TEXT DEFAULT '{}'",
        "ALTER TABLE generations ADD COLUMN card_id TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN executor_id TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN executor_type TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN access_point_id TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN provider_type TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN provider_model TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN connection_alias TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN provider_task_id TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN estimated_cost REAL",
        "ALTER TABLE generations ADD COLUMN actual_cost REAL",
        "ALTER TABLE generations ADD COLUMN cost_currency TEXT DEFAULT ''",
        "ALTER TABLE generations ADD COLUMN usage_json TEXT DEFAULT '{}'",
        "ALTER TABLE generations ADD COLUMN remote_result_url TEXT DEFAULT ''",
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass
    _backfill_legacy_prompt_protection(conn)
    _recheck_safe_heuristic_nsfw_risk_rows(conn)
    _recheck_safe_heuristic_video_rows(conn)
    for ddl in (
        "CREATE INDEX IF NOT EXISTS idx_generations_history_created "
        "ON generations(datetime(created_at) DESC)",
        "CREATE INDEX IF NOT EXISTS idx_generations_history_user_created "
        "ON generations(user_id, datetime(created_at) DESC)",
        "CREATE INDEX IF NOT EXISTS idx_generations_history_public_created "
        "ON generations(is_public, datetime(created_at) DESC)",
        "CREATE INDEX IF NOT EXISTS idx_generations_history_workflow_created "
        "ON generations(workflow, datetime(created_at) DESC)",
        "CREATE INDEX IF NOT EXISTS idx_generations_history_user_workflow "
        "ON generations(user_id, workflow)",
    ):
        conn.execute(ddl)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS workflow_meta (
            filename TEXT PRIMARY KEY,
            name TEXT DEFAULT '',
            tags_json TEXT DEFAULT '[]',
            owner_id TEXT DEFAULT '',
            shared INTEGER DEFAULT 0,
            enabled INTEGER DEFAULT 1,
            source TEXT DEFAULT '',
            source_path TEXT DEFAULT '',
            thumbnail TEXT DEFAULT '',
            sort_order INTEGER,
            is_new INTEGER DEFAULT 0,
            new_since DATETIME DEFAULT '',
            versions_json TEXT DEFAULT '{}',
            active_version TEXT DEFAULT '',
            updated_at DATETIME DEFAULT (datetime('now','localtime'))
        )
    """)
    try:
        conn.execute("ALTER TABLE workflow_meta ADD COLUMN is_new INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute("ALTER TABLE workflow_meta ADD COLUMN new_since DATETIME DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute("ALTER TABLE workflow_meta ADD COLUMN enabled INTEGER DEFAULT 1")
    except sqlite3.OperationalError:
        pass
    conn.execute("""
        CREATE TABLE IF NOT EXISTS workflow_editor_config (
            workflow_filename TEXT NOT NULL,
            config_scope TEXT NOT NULL DEFAULT 'global',
            user_id TEXT NOT NULL DEFAULT '',
            config_json TEXT NOT NULL,
            updated_at DATETIME DEFAULT (datetime('now','localtime')),
            PRIMARY KEY (workflow_filename, config_scope, user_id)
        )
    """)
    conn.commit()
    conn.close()
    # Initialize auth DB
    _init_auth_db()
    _migrate_wf_meta_json_to_db()
    _enforce_h3_catalog_policy()
    _migrate_legacy_wf_thumbnails()
    _migrate_wf_configs_to_db()


def _init_auth_db():
    """Create auth tables if needed."""
    conn = sqlite3.connect(AUTH_DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            disabled INTEGER DEFAULT 0,
            avatar TEXT DEFAULT '',
            created_at DATETIME DEFAULT (datetime('now','localtime'))
        )
    """)
    for ddl in (
        "ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'user'",
        "ALTER TABLE users ADD COLUMN disabled INTEGER DEFAULT 0",
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass
    has_admin = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
    if not has_admin:
        first_user = conn.execute("SELECT id FROM users ORDER BY created_at ASC LIMIT 1").fetchone()
        if first_user:
            conn.execute("UPDATE users SET role='admin' WHERE id=?", (first_user[0],))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS site_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            created_by TEXT DEFAULT '',
            created_at DATETIME DEFAULT (datetime('now','localtime'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS site_notification_state (
            user_id TEXT PRIMARY KEY,
            suppressed_until_id INTEGER DEFAULT 0,
            updated_at DATETIME DEFAULT (datetime('now','localtime'))
        )
    """)
    ensure_push_tables(conn)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS api_keys (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            key_prefix TEXT NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            scopes_json TEXT NOT NULL DEFAULT '[]',
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            last_used_at DATETIME DEFAULT '',
            expires_at DATETIME DEFAULT '',
            revoked_at DATETIME DEFAULT ''
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_api_keys_key_hash ON api_keys(key_hash)")
    # Deleted keys are hard-deleted. Remove legacy soft-revoked rows from older versions.
    conn.execute("DELETE FROM api_keys WHERE COALESCE(revoked_at, '') <> ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_connections (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            api_key_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            agent_key_prefix TEXT NOT NULL DEFAULT '',
            agent_key_hash TEXT UNIQUE,
            bootstrap_hash TEXT UNIQUE,
            scopes_json TEXT NOT NULL DEFAULT '[]',
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            bootstrap_expires_at DATETIME DEFAULT '',
            bootstrap_used_at DATETIME DEFAULT '',
            last_used_at DATETIME DEFAULT '',
            revoked_at DATETIME DEFAULT ''
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_connections_user_id ON agent_connections(user_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_connections_api_key_id ON agent_connections(api_key_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_connections_key_hash ON agent_connections(agent_key_hash)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_connections_bootstrap_hash ON agent_connections(bootstrap_hash)")
    # A parent key deletion also invalidates every Agent credential derived from it.
    conn.execute(
        "DELETE FROM agent_connections WHERE api_key_id NOT IN (SELECT id FROM api_keys)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            original_sha256 TEXT NOT NULL,
            filename TEXT NOT NULL,
            display_name TEXT NOT NULL,
            media_type TEXT NOT NULL DEFAULT 'application/octet-stream',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            last_used_at DATETIME DEFAULT (datetime('now','localtime')),
            deleted_at TEXT DEFAULT '',
            UNIQUE(user_id, kind, original_sha256)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_user_created ON assets(user_id, datetime(created_at) DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_user_kind_created ON assets(user_id, kind, datetime(created_at) DESC)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS asset_aliases (
            asset_id TEXT NOT NULL,
            alias TEXT NOT NULL,
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            PRIMARY KEY(asset_id, alias)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS api_idempotency (
            user_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            job_id TEXT NOT NULL,
            response_json TEXT NOT NULL,
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            PRIMARY KEY (user_id, idempotency_key)
        )
    """)
    ensure_provider_tables(conn)
    conn.commit()
    conn.close()


def _history_prompt_preview(prompt: str, max_len: int = 320) -> str:
    text = str(prompt or "").strip()
    if len(text) <= max_len:
        return text
    return text[:max_len].rstrip() + "..."


def _gen_db_to_record(
    row: dict,
    compact: bool = False,
    workflow_meta: dict | None = None,
) -> dict:
    """Transform a SQLite generations row to the JSON record format used by the frontend."""
    if not isinstance(row, dict):
        row = dict(row)
    seed_val = str(row["seed"]) if row.get("seed") else ""
    deleted_at = row.get("deleted_at", "") or ""
    hidden_at = row.get("hidden_at", "") or ""
    params = {}
    if row.get("params"):
        try:
            params = json.loads(row["params"])
        except Exception:
            pass
    performance = _json_loads_safe(row.get("performance_json"), {})
    cold_start_raw = row.get("cold_start", -1)
    try:
        cold_start = None if int(cold_start_raw) < 0 else bool(int(cold_start_raw))
    except (TypeError, ValueError):
        cold_start = None
    workflow = row["workflow"]
    workflow_type = _workflow_primary_type(workflow, workflow_meta)
    prompt = row.get("prompt", "") or ""
    prompt_preview = infer_generation_label(
        workflow,
        params,
        workflow_type,
        _workflow_custom_display_name(workflow, workflow_meta),
    ) if params else _history_prompt_preview(prompt)
    prompt_preview = _history_prompt_preview(prompt_preview)
    final_prompt = str(params.get(H3_FINAL_PROMPT_FIELD) or "").strip()
    record = {
        "id": row["id"],
        "filename": row.get("image_path", ""),
        "media_type": row.get("media_type", "") or output_media_type(row.get("image_path", "")),
        "thumb": row.get("thumb_path", ""),
        "workflow": workflow,
        "workflow_type": workflow_type,
        "prompt": "" if compact else prompt,
        "prompt_preview": prompt_preview,
        "final_prompt": final_prompt,
        "seed": seed_val,
        "width": row.get("width", 0),
        "height": row.get("height", 0),
        "elapsed": row.get("duration_sec", 0),
        "total_elapsed": row.get("total_duration_sec", 0),
        "queue_elapsed": row.get("queue_duration_sec", 0),
        "resource_prepare_elapsed": row.get("resource_prepare_duration_sec", 0),
        "startup_elapsed": row.get("startup_duration_sec", 0),
        "cold_start_elapsed": row.get("cold_start_duration_sec", 0),
        "prepare_elapsed": row.get("prepare_duration_sec", 0),
        "execution_elapsed": row.get("execution_duration_sec", row.get("duration_sec", 0)),
        "download_elapsed": row.get("download_duration_sec", 0),
        "cold_start": cold_start,
        "performance": {} if compact else performance,
        "instance": row.get("instance", "") or "",
        "device": row.get("device", "") or "",
        "status": row.get("status", "done") or "done",
        "completed_at": row.get("completed_at", "") or "",
        "time": row.get("created_at", ""),
        "user_id": row.get("user_id", ""),
        "username": row.get("username", ""),
        "is_public": bool(row.get("is_public", 0)),
        "is_hidden": bool(row.get("is_hidden", 0)),
        "hidden_at": hidden_at,
        "hidden_by": row.get("hidden_by", "") or "",
        "is_deleted": bool(deleted_at),
        "deleted_at": deleted_at,
        "deleted_by": row.get("deleted_by", "") or "",
        "sort_index": row.get("history_rowid", 0),
        "batch_id": row.get("batch_id", "") or "",
        "batch_index": row.get("batch_index", 0) or 0,
        "batch_count": row.get("batch_count", 1) or 1,
        "protection_status": row.get("protection_status", IMAGE_PROTECTION_SAFE) or IMAGE_PROTECTION_SAFE,
        "protection_score": float(row.get("protection_score", 0) or 0),
        "protection_reason": row.get("protection_reason", "") or "",
        "protection_source": row.get("protection_source", "") or "",
        "protection_checked_at": row.get("protection_checked_at", "") or "",
        "card_id": row.get("card_id", "") or "",
        "executor_id": row.get("executor_id", "") or "",
        "executor_type": row.get("executor_type", "") or "",
        "access_point_id": row.get("access_point_id", "") or "",
        "provider_type": row.get("provider_type", "") or "",
        "provider_model": row.get("provider_model", "") or "",
        "connection_alias": row.get("connection_alias", "") or "",
        "provider_task_id": row.get("provider_task_id", "") or "",
        "estimated_cost": row.get("estimated_cost"),
        "actual_cost": row.get("actual_cost"),
        "cost_currency": row.get("cost_currency", "") or "",
        "usage": _json_loads_safe(row.get("usage_json"), {}),
    }
    if compact:
        record["__compact"] = True
    else:
        record["field_values"] = params
    return record


def _backfill_legacy_prompt_protection(conn: sqlite3.Connection | None = None) -> int:
    """Persist protection for legacy rows using the current fallback image check."""
    own_conn = conn is None
    if conn is None:
        conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, prompt, image_path, thumb_path
           FROM generations
           WHERE COALESCE(protection_status, '') IN ('', ?)
             AND COALESCE(protection_source, '') = ''
             AND COALESCE(protection_checked_at, '') = ''""",
        (IMAGE_PROTECTION_SAFE,),
    ).fetchall()
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    worker = ImageProtectionWorker(load_classifier=lambda: None, load_vision_reviewer=lambda: None)
    updates = []
    for row in rows:
        prompt = row["prompt"] or ""
        result = _check_image_protection_candidates(worker, row, prompt)
        if result.status != IMAGE_PROTECTION_PROTECTED:
            continue
        updates.append((result.status, result.score, result.reason, result.source, checked_at, row["id"]))
    if updates:
        conn.executemany(
            """UPDATE generations
               SET protection_status=?, protection_score=?, protection_reason=?, protection_source=?, protection_checked_at=?
               WHERE id=?""",
            updates,
        )
        conn.commit()
    if own_conn:
        conn.close()
    return len(updates)


def _recheck_safe_heuristic_nsfw_risk_rows(conn: sqlite3.Connection | None = None) -> int:
    """Re-check rows previously marked safe by the lightweight fallback after rule tuning."""
    own_conn = conn is None
    if conn is None:
        conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, prompt, image_path, thumb_path
           FROM generations
           WHERE COALESCE(protection_status, '') = ?
             AND COALESCE(protection_source, '') = 'heuristic'""",
        (IMAGE_PROTECTION_SAFE,),
    ).fetchall()
    worker = ImageProtectionWorker(load_classifier=lambda: None, load_vision_reviewer=lambda: None)
    updates = []
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for row in rows:
        prompt = row["prompt"] or ""
        if not (prompt_needs_protection(prompt) or prompt_has_nsfw_risk(prompt)):
            continue
        result = _check_image_protection_candidates(worker, row, prompt)
        if result.status != IMAGE_PROTECTION_PROTECTED:
            continue
        updates.append((
            result.status,
            result.score,
            result.reason,
            result.source,
            checked_at,
            row["id"],
        ))
    if updates:
        conn.executemany(
            """UPDATE generations
               SET protection_status=?, protection_score=?, protection_reason=?, protection_source=?, protection_checked_at=?
               WHERE id=?""",
            updates,
        )
        conn.commit()
    if own_conn:
        conn.close()
    return len(updates)


def _recheck_safe_heuristic_video_rows(conn: sqlite3.Connection | None = None) -> int:
    """Re-check video previews that were marked safe before visual fallback tuning."""
    own_conn = conn is None
    if conn is None:
        conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, prompt, image_path, thumb_path
           FROM generations
           WHERE COALESCE(protection_status, '') = ?
             AND COALESCE(protection_source, '') = 'heuristic'
             AND (
               COALESCE(media_type, '') = 'video'
               OR lower(COALESCE(image_path, '')) LIKE '%.mp4'
               OR lower(COALESCE(image_path, '')) LIKE '%.webm'
               OR lower(COALESCE(image_path, '')) LIKE '%.mov'
               OR lower(COALESCE(image_path, '')) LIKE '%.m4v'
             )""",
        (IMAGE_PROTECTION_SAFE,),
    ).fetchall()
    worker = ImageProtectionWorker(load_classifier=lambda: None, load_vision_reviewer=lambda: None)
    updates = []
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for row in rows:
        result = _check_image_protection_candidates(worker, row, row["prompt"] or "")
        if result.status != IMAGE_PROTECTION_PROTECTED:
            continue
        updates.append((
            result.status,
            result.score,
            result.reason,
            result.source,
            checked_at,
            row["id"],
        ))
    if updates:
        conn.executemany(
            """UPDATE generations
               SET protection_status=?, protection_score=?, protection_reason=?, protection_source=?, protection_checked_at=?
               WHERE id=?""",
            updates,
        )
        conn.commit()
    if own_conn:
        conn.close()
    return len(updates)


def _duration_percentile(durations: list[float], percentile: float) -> float:
    if not durations:
        return 0.0
    if len(durations) == 1:
        return float(durations[0])
    bounded = max(0.0, min(1.0, float(percentile)))
    pos = (len(durations) - 1) * bounded
    lower = int(pos)
    upper = min(lower + 1, len(durations) - 1)
    weight = pos - lower
    return float(durations[lower] * (1 - weight) + durations[upper] * weight)


def _read_recent_log_entries() -> list[dict]:
    entries: list[dict] = []
    try:
        entries.extend(item for item in _log_buffer if isinstance(item, dict))
    except Exception:
        pass
    try:
        with open(_LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                if isinstance(item, dict):
                    entries.append(item)
    except Exception:
        pass
    deduped: dict[tuple[str, str, float, str], dict] = {}
    for item in entries:
        try:
            key = (
                str(item.get("job_id") or ""),
                str(item.get("workflow") or ""),
                float(item.get("ts") or 0),
                str(item.get("msg") or ""),
            )
        except (TypeError, ValueError):
            continue
        deduped[key] = item
    return sorted(deduped.values(), key=lambda item: float(item.get("ts") or 0))


def _extract_log_node_class(msg: str) -> str:
    match = re.search(r"\[([^\]]+)\]", str(msg or ""))
    return match.group(1).strip() if match else ""


def _latest_logged_node_for_job(job: dict) -> str:
    job_id = str((job or {}).get("id") or "")
    if not job_id:
        return ""
    short_id = job_id[-12:]
    latest_ts = 0.0
    latest_node = ""
    for entry in _read_recent_log_entries():
        if str(entry.get("job_id") or "") != short_id:
            continue
        node = _extract_log_node_class(str(entry.get("msg") or ""))
        if not node:
            continue
        try:
            ts = float(entry.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if ts >= latest_ts:
            latest_ts = ts
            latest_node = node
    return latest_node


def _logged_progress_high_water_for_job(job: dict, cap_active: bool = True) -> int:
    job_id = str((job or {}).get("id") or "")
    if not job_id:
        return 0
    short_id = job_id[-12:]
    max_pct = 0
    for entry in _read_recent_log_entries():
        if str(entry.get("job_id") or "") != short_id:
            continue
        msg = str(entry.get("msg") or "")
        for match in re.finditer(r"\((\d+(?:\.\d+)?)%\)", msg):
            try:
                pct = int(float(match.group(1)))
            except (TypeError, ValueError):
                continue
            max_pct = max(max_pct, pct)
    max_pct = max(0, min(100, max_pct))
    if cap_active and str((job or {}).get("status") or "") in ACTIVE_JOB_STATUSES:
        return min(max_pct, 99)
    return max_pct


def _job_progress_high_water(job: dict, cap_active: bool = True) -> int:
    current = _job_progress_pct(job)
    stored = 0
    try:
        stored = int((job or {}).get("progress_high_water_pct") or 0)
    except (TypeError, ValueError):
        stored = 0
    logged = _logged_progress_high_water_for_job(job or {}, cap_active=cap_active)
    high = max(current, stored, logged)
    if cap_active and str((job or {}).get("status") or "") in ACTIVE_JOB_STATUSES:
        high = min(high, 99)
    return max(0, min(100, high))


def _set_job_progress_preserving_high_water(
    job: dict,
    progress: dict | None,
    *,
    message: str | None = None,
    allow_complete: bool = False,
) -> None:
    progress = progress if isinstance(progress, dict) else {}
    incoming = 0
    try:
        incoming = int(progress.get("pct", 0) or 0)
    except (TypeError, ValueError):
        incoming = 0
    incoming = max(0, min(100, incoming))
    if not allow_complete and str((job or {}).get("status") or "") in ACTIVE_JOB_STATUSES:
        incoming = min(incoming, 99)
    high = max(incoming, _job_progress_high_water(job, cap_active=not allow_complete))
    if allow_complete:
        high = max(high, incoming)
    else:
        high = min(high, 99)
    progress_state = dict(progress)
    progress_state["pct"] = high
    job["progress"] = progress_state
    job["progress_high_water_pct"] = high
    if message:
        job["message"] = message


def _workflow_node_calibrated_estimate_sec(workflow: str, job: dict) -> int | None:
    workflow = os.path.basename(str(workflow or ""))
    progress = (job or {}).get("progress") or {}
    current_node = str(progress.get("current_node") or "").strip() if isinstance(progress, dict) else ""
    if not current_node:
        current_node = _latest_logged_node_for_job(job or {})
    if not workflow or not current_node:
        return None

    grouped: dict[str, dict] = {}
    job_id = str((job or {}).get("id") or "")
    current_short_id = job_id[-12:] if job_id else ""
    for entry in _read_recent_log_entries():
        if os.path.basename(str(entry.get("workflow") or "")) != workflow:
            continue
        log_job_id = str(entry.get("job_id") or "")
        if not log_job_id or log_job_id == current_short_id:
            continue
        try:
            ts = float(entry.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if ts <= 0:
            continue
        group = grouped.setdefault(log_job_id, {"start": 0.0, "end": 0.0, "nodes": {}})
        phase = str(entry.get("phase") or "")
        msg = str(entry.get("msg") or "")
        if phase == "开始" or (not group["start"] and phase in {"生成", "队列"}):
            group["start"] = ts
        node = _extract_log_node_class(msg)
        if node and node not in group["nodes"]:
            group["nodes"][node] = ts
        if phase == "完成" and "工作流完成" in msg:
            group["end"] = ts

    remaining_samples: list[float] = []
    total_samples: list[float] = []
    for group in grouped.values():
        start = float(group.get("start") or 0)
        end = float(group.get("end") or 0)
        node_ts = float((group.get("nodes") or {}).get(current_node) or 0)
        if not start or not end or end <= start:
            continue
        total_samples.append(end - start)
        if node_ts and end > node_ts:
            remaining_samples.append(end - node_ts)

    if not remaining_samples:
        return None

    started_at = 0.0
    for key in ("generating_at", "submitted_at", "created_at_ts"):
        try:
            started_at = float((job or {}).get(key) or 0)
        except (TypeError, ValueError):
            started_at = 0.0
        if started_at:
            break
    elapsed = max(0.0, time.time() - started_at) if started_at else 0.0
    remaining = _duration_percentile(sorted(remaining_samples), 0.5)
    total_floor = _duration_percentile(sorted(total_samples), 0.5) if total_samples else 0.0
    return int(round(max(elapsed + remaining, total_floor)))


def _is_cold_or_model_loading_job(job: dict, workflow: str) -> bool:
    return _job_cold_start_state(job, workflow) is True


def _job_cold_start_state(job: dict | None, workflow: str = "") -> bool | None:
    """Return True/False when the active job's cold/warm state is known.

    The explicit runner signal is authoritative.  Status or loaded-model
    heuristics are intentionally not used to label a warm sample as cold;
    unknown state falls back to the mixed historical average instead.
    """
    job = job or {}
    raw = job.get("cold_start")
    if raw not in (None, "", -1, "-1"):
        try:
            return bool(int(raw))
        except (TypeError, ValueError):
            if isinstance(raw, bool):
                return raw
    was_running = job.get("instance_was_running")
    if isinstance(was_running, bool):
        return not was_running
    status = str(job.get("status") or "").strip().lower()
    if status in {"dispatching", "starting_comfyui"}:
        return True
    return None


def _estimate_sample_duration(row: dict | sqlite3.Row) -> float:
    """Return active runtime for one completed generation sample.

    New records measure total click-to-save time and queue time separately, so
    the estimate includes preparation/startup/download but excludes waiting in
    the application queue. Legacy rows fall back to execution duration.
    """
    def _positive(value) -> float:
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            return 0.0
        return number if number > 0 else 0.0

    total = _positive(row["total_duration_sec"] if "total_duration_sec" in row.keys() else 0)
    queue = _positive(row["queue_duration_sec"] if "queue_duration_sec" in row.keys() else 0)
    if total:
        active = max(0.0, total - queue)
        if active:
            return active
    execution = _positive(row["execution_duration_sec"] if "execution_duration_sec" in row.keys() else 0)
    if execution:
        return execution
    return _positive(row["duration_sec"] if "duration_sec" in row.keys() else 0)


def _duration_average(durations: list[float]) -> float:
    valid = [float(value) for value in durations if float(value) > 0]
    return sum(valid) / len(valid) if valid else 0.0


def _estimate_field_value(fields: dict | None, field_name: str, default=""):
    values = fields if isinstance(fields, dict) else {}
    if field_name in values:
        return values.get(field_name, default)
    suffix = f"::{field_name}"
    for key, value in values.items():
        if str(key).endswith(suffix):
            return value
    return default


def _is_minimax_h3_estimate_workflow(workflow: str, fields: dict | None = None) -> bool:
    name = os.path.basename(str(workflow or "")).lower()
    if ("minimax" in name or "mmx" in name) and "h3" in name:
        return True
    values = fields if isinstance(fields, dict) else {}
    return any(
        str(key).endswith(("::__h3_resolution_quality", "::__duration_seconds"))
        for key in values
    )


def _estimate_h3_quality(fields: dict | None, workflow: str = "") -> str:
    raw = str(_estimate_field_value(fields, "__h3_resolution_quality", "") or "").strip().upper().replace(" ", "")
    aliases = {
        "0.4": "0.4MP", "0.4M": "0.4MP", "0.4MP": "0.4MP",
        "0.7": "0.7MP", "0.7M": "0.7MP", "0.7MP": "0.7MP",
        "1": "1MP", "1M": "1MP", "1MP": "1MP",
        "2": "2MP", "2M": "2MP", "2MP": "2MP",
    }
    if raw in aliases:
        return aliases[raw]
    return ""


def _estimate_h3_duration(fields: dict | None, workflow: str = "") -> float:
    raw = _estimate_field_value(fields, "__duration_seconds", "")
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds <= 0:
        try:
            frames = int(float(_estimate_field_value(fields, "length", 0) or 0))
        except (TypeError, ValueError):
            frames = 0
        if frames > 0:
            seconds = (max(5, frames) - 5) / 24.0
    max_seconds = (
        H3_ADD_GUIDE_MAX_SECONDS
        if os.path.basename(str(workflow or "")) in H3_ADD_GUIDE_WORKFLOW_NAMES
        else 15.0
    )
    return round(max(1.0, min(max_seconds, seconds)), 3) if seconds > 0 else 0.0


def _estimate_task_signature(workflow: str, fields: dict | None = None) -> tuple | None:
    """Return dimensions that materially change a model's runtime."""
    if not _is_minimax_h3_estimate_workflow(workflow, fields):
        return None
    quality = _estimate_h3_quality(fields, workflow)
    duration = _estimate_h3_duration(fields, workflow)
    if not quality or not duration:
        return None
    return ("minimax-h3", quality, duration)


def _estimate_row_cold_start_state(row: sqlite3.Row) -> bool | None:
    raw_cold_start = row["cold_start"]
    try:
        return None if raw_cold_start is None or int(raw_cold_start) < 0 else bool(int(raw_cold_start))
    except (TypeError, ValueError):
        return None


def _h3_scaled_history_estimate_sec(
    matches: list[tuple[sqlite3.Row, float, tuple | None]],
    job: dict,
) -> float | None:
    """Estimate sparse H3 buckets from a normalized per-second baseline.

    The preferred baseline is the same start mode's 1MP/15s bucket. If that
    bucket is not available yet, use the same quality at any known length,
    then any H3 sample with a megapixel scaling factor.
    """
    fields = (job or {}).get("fields") or (job or {}).get("field_values") or {}
    target = _estimate_task_signature(job.get("workflow", ""), fields)
    if not target:
        return None
    _kind, target_quality, target_seconds = target
    cold_state = _job_cold_start_state(job, job.get("workflow", ""))
    candidates = matches
    if cold_state is not None:
        same_state = [item for item in matches if _estimate_row_cold_start_state(item[0]) == cold_state]
        if same_state:
            candidates = same_state

    quality_mp = {"0.4MP": 0.4, "0.7MP": 0.7, "1MP": 1.0, "2MP": 2.0}
    target_mp = quality_mp.get(target_quality, 1.0)

    def _rate(item: tuple[sqlite3.Row, float, tuple | None], quality: str, seconds: float) -> float:
        return item[1] / max(0.001, quality_mp.get(quality, 1.0) * seconds)

    # First choice requested by the product rule: 1MP/15s -> 1MP/1s.
    baseline = [
        item for item in candidates
        if item[2] == ("minimax-h3", "1MP", 15.0)
    ]
    if not baseline:
        baseline = [
            item for item in candidates
            if item[2] and item[2][0] == "minimax-h3"
            and item[2][1] == target_quality and abs(float(item[2][2]) - 15.0) < 0.001
        ]
    if baseline:
        per_mp_second = _duration_average([_rate(item, item[2][1], item[2][2]) for item in baseline])
        return per_mp_second * target_mp * target_seconds

    same_quality = [
        item for item in candidates
        if item[2] and item[2][0] == "minimax-h3" and item[2][1] == target_quality
    ]
    if same_quality:
        per_mp_second = _duration_average([_rate(item, item[2][1], item[2][2]) for item in same_quality])
        return per_mp_second * target_mp * target_seconds

    h3_samples = [item for item in candidates if item[2] and item[2][0] == "minimax-h3"]
    if h3_samples:
        per_mp_second = _duration_average([_rate(item, item[2][1], item[2][2]) for item in h3_samples])
        return per_mp_second * target_mp * target_seconds
    return None


H3_MIN_EXACT_HISTORY_SAMPLES = 3


def _historical_workflow_duration_samples(
    workflow: str,
    job: dict | None = None,
) -> tuple[list[float], dict[bool, list[float]], list[tuple], list[tuple]]:
    """Load same-model runtimes, preferring an exact H3 quality/length key."""
    workflow = os.path.basename(str(workflow or ""))
    if not workflow:
        return [], {True: [], False: []}, [], []
    try:
        conn = sqlite3.connect(GEN_DB)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT workflow, duration_sec, total_duration_sec, queue_duration_sec,
                   execution_duration_sec, cold_start, params
            FROM generations
            WHERE duration_sec > 0
              AND (status IS NULL OR status != 'deleted')
            """
        ).fetchall()
        conn.close()
    except Exception:
        return [], {True: [], False: []}, [], []

    target_group = extract_model_group(workflow)
    target_signature = _estimate_task_signature(
        workflow,
        (job or {}).get("fields") or (job or {}).get("field_values") or {},
    )
    matched = []
    exact_signature_matches = []
    for row in rows:
        sample_workflow = os.path.basename(str(row["workflow"] or ""))
        if not sample_workflow or extract_model_group(sample_workflow) != target_group:
            continue
        duration = _estimate_sample_duration(row)
        if duration > 0:
            try:
                sample_fields = _json_loads_safe(row["params"], {})
            except (KeyError, TypeError, ValueError):
                sample_fields = {}
            item = (row, duration, _estimate_task_signature(sample_workflow, sample_fields))
            matched.append(item)
            if target_signature and item[2] == target_signature:
                exact_signature_matches.append(item)

    # A classified exact match is the only source used for H3 estimates. If
    # the database has not collected that bucket yet, retain the previous
    # same-model fallback so the UI still has a useful estimate.
    selected_matches = exact_signature_matches or matched

    all_samples = [duration for _row, duration, _signature in selected_matches]
    by_start: dict[bool, list[float]] = {True: [], False: []}
    for row, duration, _signature in selected_matches:
        cold_start = _estimate_row_cold_start_state(row)
        if cold_start is not None:
            by_start[cold_start].append(duration)
    return all_samples, by_start, exact_signature_matches, matched


def _estimate_workflow_duration_sec(workflow: str, job: dict | None = None) -> int | None:
    workflow = os.path.basename(str(workflow or ""))
    if not workflow:
        return None
    durations, by_start, exact_matches, all_matches = _historical_workflow_duration_samples(workflow, job or {})
    if not durations:
        return _workflow_node_calibrated_estimate_sec(workflow, job or {})

    cold_state = _job_cold_start_state(job, workflow)
    selected = by_start.get(cold_state, []) if cold_state is not None else []
    # If this start mode has no classified history yet, keep the estimate
    # usable by falling back to the same-model mixed average.
    samples = selected or durations
    target_signature = _estimate_task_signature(
        workflow,
        (job or {}).get("fields") or (job or {}).get("field_values") or {},
    )
    exact_samples = selected if target_signature and cold_state is not None else exact_matches
    if target_signature and len(exact_samples) < H3_MIN_EXACT_HISTORY_SAMPLES:
        scaled_estimate = _h3_scaled_history_estimate_sec(all_matches, dict(job or {}, workflow=workflow))
    else:
        scaled_estimate = None
    estimate = scaled_estimate if scaled_estimate else _duration_average(samples)
    calibrated = _workflow_node_calibrated_estimate_sec(workflow, job or {})
    # Node-level remaining-time calibration is useful after execution has
    # started, but never replaces the cold/warm historical average.
    if calibrated and cold_state is None:
        estimate = max(estimate, float(calibrated))
    started_at = 0.0
    for key in ("runtime_started_at", "semaphore_acquired_at", "generating_at", "submitted_at"):
        try:
            started_at = float((job or {}).get(key) or 0)
        except (TypeError, ValueError):
            started_at = 0.0
        if started_at:
            break
    if started_at:
        estimate = max(estimate, time.time() - started_at)
    return int(round(estimate))


def _format_estimated_duration_label(seconds: int | float | None) -> str:
    try:
        raw_seconds = float(seconds or 0)
    except (TypeError, ValueError):
        return ""
    if raw_seconds <= 0:
        return ""
    half_minutes = max(1.0, int((raw_seconds / 60.0) * 2 + 0.5) / 2.0)
    if half_minutes.is_integer():
        minute_text = str(int(half_minutes))
    else:
        minute_text = f"{half_minutes:.1f}".rstrip("0").rstrip(".")
    return f"预计{minute_text}分钟"


def _job_with_time_estimate(job: dict) -> dict:
    enriched = dict(job or {})
    if not enriched.get("runtime_started_at"):
        for key in ("semaphore_acquired_at", "instance_starting_at", "generating_at", "submitted_at"):
            try:
                runtime_started_at = float(enriched.get(key) or 0)
            except (TypeError, ValueError):
                runtime_started_at = 0.0
            if runtime_started_at:
                enriched["runtime_started_at"] = runtime_started_at
                break
    estimate = _estimate_workflow_duration_sec(enriched.get("workflow", ""), enriched)
    if estimate:
        enriched["estimated_duration_sec"] = estimate
        label = _format_estimated_duration_label(estimate)
        if label:
            enriched["estimated_duration_label"] = label
    else:
        enriched.pop("estimated_duration_sec", None)
        enriched.pop("estimated_duration_label", None)
    return enriched


def _enrich_broadcast_payload(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("type") != "job_update":
        return data
    job = data.get("job")
    if not isinstance(job, dict):
        return data
    enriched = dict(data)
    enriched["job"] = _job_with_time_estimate(job)
    return enriched


def _history_username_map(user_ids: list[str]) -> dict[str, str]:
    """Look up usernames from the auth database for generation history rows."""
    ids = sorted({str(uid) for uid in user_ids if uid})
    if not ids:
        return {}
    try:
        conn = sqlite3.connect(AUTH_DB)
        conn.row_factory = sqlite3.Row
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id, username FROM users WHERE id IN ({placeholders})",
            ids,
        ).fetchall()
        conn.close()
        return {row["id"]: row["username"] for row in rows}
    except Exception as e:
        add_log("warn", "history", f"用户名查询失败：{e}", "")
        return {}


WORKFLOW_VIDEO_MMX_H3 = "视频(MMX-H3)"
WORKFLOW_VIDEO_LTX = "视频(LTX)"
WORKFLOW_VIDEO_OTHER = "视频（其他）"
WORKFLOW_VIDEO_CATEGORIES = {
    WORKFLOW_VIDEO_MMX_H3,
    WORKFLOW_VIDEO_LTX,
    WORKFLOW_VIDEO_OTHER,
}
_WORKFLOW_VIDEO_OUTPUT_MARKERS = (
    "createvideo",
    "savevideo",
    "videogenerator",
    "videocombine",
    "minimaxh3imagetovideo",
    "minimaxh3referencetovideo",
    "emptyltxvlatentvideo",
    "wanscailtovideo",
)
_WORKFLOW_VIDEO_NAME_RE = re.compile(
    r"(?:^|[-_])(t2v|i2v|r2v|v2v|rv2v|video)(?:[-_.]|$)",
    re.IGNORECASE,
)
_WORKFLOW_H3_NAME_RE = re.compile(
    r"(?:mmx[_-]?h3|minimax[_-]?h3|fasth3|fastvideo)",
    re.IGNORECASE,
)
_WORKFLOW_LTX_NAME_RE = re.compile(
    r"(?:^|[-_])ltx(?:\d|video)?(?:[-_.]|$)",
    re.IGNORECASE,
)


def _workflow_class_types(workflow_path: str = "") -> list[str]:
    if not workflow_path or not os.path.isfile(workflow_path):
        return []
    try:
        with open(workflow_path, encoding="utf-8") as handle:
            workflow = json.load(handle)
    except Exception:
        return []
    if not isinstance(workflow, dict):
        return []
    return [
        str(node.get("class_type") or "")
        for node in workflow.values()
        if isinstance(node, dict) and node.get("class_type")
    ]


def _workflow_video_category(
    filename: str,
    workflow_path: str = "",
    class_types: list[str] | None = None,
    tags: list[str] | None = None,
) -> str:
    """Return the stable video family, or an empty string for non-video workflows."""
    name = os.path.basename(str(filename or "")).lower()
    class_types = class_types if class_types is not None else _workflow_class_types(workflow_path)
    tag_text = " ".join(str(tag or "") for tag in (tags or []))
    classes_text = " ".join(class_types)
    compact_classes = [re.sub(r"[^a-z0-9]", "", item.lower()) for item in class_types]

    has_video_output = any(
        any(marker in compact for marker in _WORKFLOW_VIDEO_OUTPUT_MARKERS)
        for compact in compact_classes
    )
    is_video = bool(
        _WORKFLOW_VIDEO_NAME_RE.search(name)
        or "ltx" in name
        or _WORKFLOW_H3_NAME_RE.search(name)
        or has_video_output
    )
    if not is_video:
        return ""

    # Filename/model identity wins over incidental helper nodes.  For example,
    # an H3 workflow may use LTX AV concat nodes without becoming an LTX model.
    name_is_h3 = bool(_WORKFLOW_H3_NAME_RE.search(name))
    name_is_ltx = bool(_WORKFLOW_LTX_NAME_RE.search(name)) or "ltx" in name
    if name_is_ltx:
        return WORKFLOW_VIDEO_LTX
    if name_is_h3:
        return WORKFLOW_VIDEO_MMX_H3

    if re.search(r"ltx", tag_text, re.IGNORECASE) or any("ltx" in compact for compact in compact_classes):
        return WORKFLOW_VIDEO_LTX
    if re.search(r"(?:minimax|fastvideo|fasth3|\bh3\b)", tag_text, re.IGNORECASE):
        return WORKFLOW_VIDEO_MMX_H3
    if any(re.search(r"(?:minimaxh3|fasth3|fastvideo|h3(?:image|reference)?tovideo)", compact, re.IGNORECASE) for compact in compact_classes):
        return WORKFLOW_VIDEO_MMX_H3
    if any(compact.startswith("ltx") for compact in compact_classes):
        return WORKFLOW_VIDEO_LTX
    return WORKFLOW_VIDEO_OTHER


def _canonical_video_tags(
    filename: str,
    tags: list[str] | None,
    workflow_path: str = "",
) -> list[str]:
    """Make the video family the first tag while preserving useful secondary tags."""
    original = [str(tag).strip() for tag in (tags or []) if str(tag).strip()]
    category = _workflow_video_category(
        filename,
        workflow_path=workflow_path,
        tags=original,
    )
    if not category:
        return original
    legacy_primary = {
        "文生图",
        "图生图",
        "文生视频",
        "图生视频",
        "视频制作",
        "视频",
        "测试",
        "放大",
        "其他",
    }
    rest = original[1:] if original and original[0] in legacy_primary | WORKFLOW_VIDEO_CATEGORIES else original
    rest = [tag for tag in rest if tag not in WORKFLOW_VIDEO_CATEGORIES]
    return [category] + rest


def _workflow_primary_type(filename: str, workflow_meta: dict | None = None) -> str:
    """Return the backend workflow category even when the workflow itself is not visible."""
    name = os.path.basename(filename or "")
    try:
        meta = workflow_meta if workflow_meta is not None else _load_wf_meta()
        entry = meta.get(name, {})
        if workflow_meta is None:
            entry = _normalize_wf_meta_entry(name, entry)
        tags = entry.get("tags") or []
        category = _workflow_video_category(name, tags=tags)
        if category:
            return category
        if tags:
            return str(tags[0])
    except Exception:
        pass
    lower = name.lower()
    if is_music3_workflow(lower):
        return "音乐"
    # Cloud provider workflows do not have local workflow metadata, so keep
    # their media categories available to history filters and card badges.
    if lower == "__cloud_minimax_text_to_music__":
        return "音乐"
    if lower == "__cloud_minimax_text_to_speech__":
        return "语音TTS"
    if lower.startswith("i2v") or "-i2v" in lower or "_i2v" in lower:
        return "图生视频"
    if lower.startswith("t2v") or "-t2v" in lower or "_t2v" in lower:
        return "文生视频"
    if lower.startswith("i2i") or "-i2i" in lower or "_i2i" in lower:
        return "图生图"
    if lower.startswith("t2i") or "-t2i" in lower or "_t2i" in lower:
        return "文生图"
    return ""


def _workflow_custom_display_name(filename: str, workflow_meta: dict | None = None) -> str:
    """Return the user-facing workflow name only when metadata has a real custom label."""
    name = os.path.basename(filename or "")
    if not name:
        return ""
    default_name = name[:-5] if name.lower().endswith(".json") else name
    try:
        meta = workflow_meta if workflow_meta is not None else _load_wf_meta()
        entry = meta.get(name, {}) if isinstance(meta, dict) else {}
        if workflow_meta is None:
            entry = _normalize_wf_meta_entry(name, entry)
        display = str((entry or {}).get("name") or "").strip()
    except Exception:
        display = ""
    if display and display not in (name, default_name):
        return display
    return ""


def _insert_generation(record: dict, elapsed: float, user_id: str = ""):
    """Insert a generation record into SQLite."""
    try:
        media_type = str(record.get("media_type") or output_media_type(record.get("filename", "")))
        if media_type not in {"image", "video", "audio"}:
            media_type = output_media_type(record.get("filename", ""))
        if media_type in {"image", "video"} and not record.get("thumb") and record.get("filename"):
            record["thumb"] = make_thumbnail(record.get("filename", "")) or ""
        actual_w, actual_h = get_media_size(record.get("filename", ""), media_type, record.get("thumb", ""))
        if actual_w and actual_h:
            record["width"] = actual_w
            record["height"] = actual_h
        conn = sqlite3.connect(GEN_DB)
        protection_status = str(record.get("protection_status") or IMAGE_PROTECTION_SAFE)
        if media_type == "audio":
            protection_status = IMAGE_PROTECTION_SAFE
        if protection_status not in {IMAGE_PROTECTION_PENDING, IMAGE_PROTECTION_SAFE, IMAGE_PROTECTION_PROTECTED, IMAGE_PROTECTION_ERROR}:
            protection_status = IMAGE_PROTECTION_PENDING
        performance = record.get("performance") if isinstance(record.get("performance"), dict) else {}
        durations = performance.get("durations") if isinstance(performance.get("durations"), dict) else {}
        cold_start = performance.get("cold_start")
        cold_start_value = -1 if cold_start is None else int(bool(cold_start))
        execution_duration = float(durations.get("execution_sec", elapsed) or 0)
        conn.execute(
            """INSERT OR REPLACE INTO generations
               (id, workflow, workflow_name, device, instance, status, media_type, image_path, thumb_path, prompt, width, height, seed,
                duration_sec, total_duration_sec, queue_duration_sec, resource_prepare_duration_sec, startup_duration_sec,
                cold_start_duration_sec, prepare_duration_sec, execution_duration_sec, download_duration_sec, cold_start, performance_json,
                created_at, completed_at, params, user_id, is_public, batch_id, batch_index, batch_count,
                protection_status, protection_score, protection_reason, protection_source, protection_checked_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                record["id"],
                record.get("workflow", ""),
                record.get("workflow_name", "") or "",
                record.get("device", "") or "",
                record.get("instance", "") or "",
                record.get("status", "done") or "done",
                media_type,
                record.get("filename", ""),
                record.get("thumb", ""),
                record.get("prompt", ""),
                record.get("width", 0),
                record.get("height", 0),
                int(record.get("seed", 0) or 0),
                round(elapsed),
                float(durations.get("total_sec", record.get("total_duration_sec", 0)) or 0),
                float(durations.get("queue_sec", 0) or 0),
                float(durations.get("resource_prepare_sec", 0) or 0),
                float(durations.get("startup_sec", 0) or 0),
                float(durations.get("cold_start_sec", 0) or 0),
                float(durations.get("prepare_sec", 0) or 0),
                execution_duration,
                float(durations.get("download_sec", 0) or 0),
                cold_start_value,
                json.dumps(performance, ensure_ascii=False),
                record.get("time", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                record.get("completed_at") or None,
                json.dumps(record.get("field_values", {}), ensure_ascii=False),
                user_id,
                1 if record.get("is_public") else 0,
                record.get("batch_id", "") or "",
                int(record.get("batch_index", 0) or 0),
                int(record.get("batch_count", 1) or 1),
                protection_status,
                float(record.get("protection_score", 0) or 0),
                record.get("protection_reason", "") or "",
                record.get("protection_source", "") or "",
                record.get("protection_checked_at", "") or "",
            ),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        add_log("error", "db", f"SQLite insert failed: {e}", record.get("id", ""))


def _update_generation_protection(
    item_id: str,
    status: str,
    score: float = 0.0,
    reason: str = "",
    source: str = "",
    checked_at: str | None = None,
) -> None:
    """Persist image protection status for a generation record."""
    normalized = status if status in {IMAGE_PROTECTION_SAFE, IMAGE_PROTECTION_PROTECTED, IMAGE_PROTECTION_ERROR} else IMAGE_PROTECTION_ERROR
    checked = checked_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(GEN_DB)
    conn.execute(
        """UPDATE generations
           SET protection_status=?, protection_score=?, protection_reason=?, protection_source=?, protection_checked_at=?
           WHERE id=?""",
        (normalized, float(score or 0), reason or "", source or "", checked, item_id),
    )
    conn.commit()
    conn.close()
    for item in history:
        if str(item.get("id") or "") == str(item_id):
            item["protection_status"] = normalized
            item["protection_score"] = float(score or 0)
            item["protection_reason"] = reason or ""
            item["protection_source"] = source or ""
            item["protection_checked_at"] = checked
            break


def _update_generation_thumb(item_id: str, thumb: str) -> None:
    if not item_id or not thumb:
        return
    conn = _db_connect()
    try:
        conn.execute("UPDATE generations SET thumb_path=? WHERE id=?", (thumb, item_id))
        conn.commit()
    finally:
        conn.close()
    for item in history:
        if str(item.get("id") or "") == str(item_id):
            item["thumb"] = thumb
            break


def _scan_generation_cover_thumb(item_id: str, thumb: str, prompt: str = "") -> ImageProtectionResult:
    """Run protection review for a manually selected video-cover frame."""
    record = {
        "id": item_id,
        "thumb": thumb,
        "thumb_path": thumb,
        "filename": thumb,
        "image_path": thumb,
        "media_type": "image",
    }
    try:
        result = _check_image_protection_candidates(_image_protection_worker, record, prompt or "")
    except Exception as exc:
        result = ImageProtectionResult(IMAGE_PROTECTION_ERROR, 1.0, str(exc), "local-error")
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _update_generation_protection(
        item_id,
        status=result.status,
        score=result.score,
        reason=result.reason,
        source=result.source,
        checked_at=checked_at,
    )
    result.checked_at = checked_at
    add_log("info", "image_protection", f"{item_id}: cover {result.status} ({result.score:.3f})", item_id)
    return result


def _extract_history_video_frame(
    video_rel: str,
    item_id: str,
    time_sec: float,
    current_user: dict,
    copy_to_input: bool = False,
) -> dict:
    safe_video_rel = str(video_rel or "").replace("\\", "/").lstrip("/")
    if not safe_video_rel:
        raise HTTPException(400, "Missing video path")
    src = _safe_rel_path(OUTPUT_DIR, safe_video_rel)
    if not os.path.isfile(src):
        raise HTTPException(404, "Video file not found")
    if output_media_type(safe_video_rel) != "video":
        raise HTTPException(400, "History item is not a video")
    ffmpeg = _project_ffmpeg_bin()
    if not ffmpeg:
        raise HTTPException(500, "ffmpeg is not configured")
    try:
        requested_pos = max(0.0, min(float(time_sec or 0), 60 * 60 * 6))
    except (TypeError, ValueError):
        requested_pos = 0.0
    duration, fps = _probe_video_timing(src)
    pos = _safe_video_frame_time(requested_pos, duration, fps)
    millis = int(round(pos * 1000))
    rel_dir = os.path.dirname(safe_video_rel)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.splitext(os.path.basename(safe_video_rel))[0])[:80] or "video"
    frame_name = f"{stem}_frame_{millis:08d}.jpg"
    frame_rel = os.path.join(rel_dir, frame_name).replace("\\", "/") if rel_dir else frame_name
    frame_path = _safe_rel_path(OUTPUT_DIR, frame_rel)
    os.makedirs(os.path.dirname(frame_path), exist_ok=True)
    result = None
    frame_ok = False
    stderr = ""
    attempts = [pos]
    if duration > 0:
        fallback = _safe_video_frame_time(pos - max(0.25, 2.0 / max(fps, 1.0)), duration, fps)
        if abs(fallback - pos) > 0.001:
            attempts.append(fallback)
    for attempt_pos in attempts:
        try:
            result = _extract_video_frame_with_ffmpeg(ffmpeg, src, frame_path, attempt_pos)
        except subprocess.TimeoutExpired:
            raise HTTPException(504, "Frame extraction timed out")
        except Exception as e:
            raise HTTPException(500, f"Frame extraction failed: {e}")
        stderr = (result.stderr or b"").decode("utf-8", "ignore").strip()
        frame_ok = result.returncode == 0 and os.path.isfile(frame_path) and os.path.getsize(frame_path) > 0
        if frame_ok:
            pos = attempt_pos
            break
        try:
            if os.path.isfile(frame_path):
                os.remove(frame_path)
        except OSError:
            pass
    if not frame_ok:
        detail = "视频最后一帧截取失败，请向前移动一帧后重试" if duration > 0 else "视频帧截取失败"
        if stderr and "conversion failed" not in stderr.lower():
            detail = f"{detail}: {stderr[-240:]}"
        raise HTTPException(500, detail)
    payload = {
        "ok": True,
        "frame": frame_rel,
        "time": pos,
    }
    if copy_to_input:
        user_dir = _user_id(current_user) or "anonymous"
        date_dir = datetime.now().strftime("%Y-%m-%d")
        input_name = f"{stem}_frame_{millis:08d}_{random.randint(1000, 9999)}.jpg"
        input_rel = f"{user_dir}/{date_dir}/{input_name}"
        input_path = os.path.join(COMFYUI_INPUT, user_dir, date_dir, input_name)
        os.makedirs(os.path.dirname(input_path), exist_ok=True)
        shutil.copyfile(frame_path, input_path)
        payload["input_filename"] = input_rel
    return payload


# ── Auth Helpers ──


def _create_token(user_id: str, username: str) -> str:
    """Create a JWT token."""
    role = _get_user_role(user_id)
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "exp": datetime.utcnow() + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _get_user_role(user_id: str) -> str:
    if not user_id:
        return "user"
    try:
        conn = sqlite3.connect(AUTH_DB)
        row = conn.execute("SELECT role FROM users WHERE id=?", (user_id,)).fetchone()
        conn.close()
        return (row[0] if row else "user") or "user"
    except Exception:
        return "user"


def _authorization_bearer_from_request(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    if auth and auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    return ""


def _request_uses_api_key(request: Request) -> bool:
    credential = _authorization_bearer_from_request(request)
    return credential.startswith("ezk_")


def _is_machine_auth(current_user: dict | None) -> bool:
    return bool(current_user and current_user.get("auth_type") in {"api_key", "agent_key"})


def _api_key_hash(raw_key: str) -> str:
    pepper = os.environ.get("EZ_API_KEY_PEPPER", "").strip() or SECRET_KEY
    return hmac.new(pepper.encode("utf-8"), raw_key.encode("utf-8"), hashlib.sha256).hexdigest()


def _parse_api_key_datetime(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None


def _api_key_expired(value: str) -> bool:
    parsed = _parse_api_key_datetime(value)
    if parsed is None:
        return bool(str(value or "").strip())
    now = datetime.now(parsed.tzinfo) if parsed.tzinfo else datetime.now()
    return parsed <= now


def _touch_api_key(key_id: str) -> None:
    now = time.time()
    with _api_key_state_lock:
        previous = _api_key_last_used.get(key_id, 0.0)
        if now - previous < 60:
            return
        _api_key_last_used[key_id] = now
    try:
        conn = sqlite3.connect(AUTH_DB)
        conn.execute("UPDATE api_keys SET last_used_at=datetime('now','localtime') WHERE id=?", (key_id,))
        conn.commit()
        conn.close()
    except Exception:
        # Authentication must not fail only because telemetry could not update.
        pass


def _touch_agent_connection(connection_id: str) -> None:
    now = time.time()
    runtime_id = f"agent:{str(connection_id or '')}"
    if not connection_id:
        return
    with _api_key_state_lock:
        previous = _api_key_last_used.get(runtime_id, 0.0)
        if now - previous < 60:
            return
        _api_key_last_used[runtime_id] = now
    try:
        conn = sqlite3.connect(AUTH_DB)
        conn.execute(
            "UPDATE agent_connections SET last_used_at=datetime('now','localtime') WHERE id=?",
            (connection_id,),
        )
        conn.commit()
        conn.close()
    except Exception:
        # Authentication must not fail only because telemetry could not update.
        pass


def _forget_api_key_runtime_state(key_id: str) -> None:
    """Forget in-process telemetry and rate-limit state for a deleted key."""
    key_id = str(key_id or "")
    if not key_id:
        return
    with _api_key_state_lock:
        _api_key_last_used.pop(key_id, None)
        prefix = f"{key_id}:"
        for bucket_key in list(_api_key_rate_attempts):
            if bucket_key.startswith(prefix):
                _api_key_rate_attempts.pop(bucket_key, None)


def _api_key_scopes_from_row(row: sqlite3.Row | dict) -> list[str]:
    try:
        raw = json.loads(row["scopes_json"] or "[]")
    except Exception:
        raw = []
    if not isinstance(raw, list):
        raw = []
    return [str(scope) for scope in raw if str(scope) in API_KEY_ALLOWED_SCOPES]


def _api_key_public_record(row: sqlite3.Row | dict) -> dict:
    scopes = _api_key_scopes_from_row(row)
    return {
        "id": row["id"],
        "name": row["name"],
        "key_prefix": row["key_prefix"],
        "scopes": scopes,
        "created_at": row["created_at"] or "",
        "last_used_at": row["last_used_at"] or "",
        "expires_at": row["expires_at"] or "",
        "revoked_at": row["revoked_at"] or "",
        "active": not bool(row["revoked_at"] or "") and not _api_key_expired(row["expires_at"] or ""),
    }


def _agent_connection_public_record(row: sqlite3.Row | dict) -> dict:
    scopes = _api_key_scopes_from_row(row)
    active = bool(row["agent_key_hash"]) and not bool(row["revoked_at"] or "")
    return {
        "id": row["id"],
        "name": row["name"] or "",
        "api_key_id": row["api_key_id"],
        "agent_key_prefix": row["agent_key_prefix"] or "",
        "scopes": scopes,
        "created_at": row["created_at"] or "",
        "bootstrap_expires_at": row["bootstrap_expires_at"] or "",
        "bootstrap_used_at": row["bootstrap_used_at"] or "",
        "last_used_at": row["last_used_at"] or "",
        "revoked_at": row["revoked_at"] or "",
        "active": active,
    }


def _derive_agent_key(
    parent_key_hash: str,
    user_id: str,
    connection_id: str,
    bootstrap_hash: str,
) -> str:
    """Create a long-lived Agent key bound to the parent key hash server-side."""
    nonce = secrets.token_urlsafe(32)
    proof = hmac.new(
        str(parent_key_hash).encode("utf-8"),
        f"{user_id}:{connection_id}:{bootstrap_hash}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{AGENT_KEY_PREFIX}{nonce}_{proof}"


def _agent_key_user_from_raw(raw_key: str) -> dict:
    if not raw_key or not raw_key.startswith(AGENT_KEY_PREFIX):
        raise HTTPException(401, "Invalid Agent key")
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT c.*, u.username, u.role AS user_role, u.disabled,
               k.key_prefix AS parent_key_prefix,
               k.expires_at AS parent_expires_at,
               k.revoked_at AS parent_revoked_at
          FROM agent_connections c
          JOIN users u ON u.id = c.user_id
          JOIN api_keys k ON k.id = c.api_key_id AND k.user_id = c.user_id
         WHERE c.agent_key_hash=?
        """,
        (_api_key_hash(raw_key),),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(401, "Invalid Agent key")
    if row["revoked_at"]:
        raise HTTPException(401, "Agent key revoked")
    if row["parent_revoked_at"]:
        raise HTTPException(401, "Parent API key revoked")
    if _api_key_expired(row["parent_expires_at"] or ""):
        raise HTTPException(401, "Parent API key expired")
    if row["disabled"]:
        raise HTTPException(403, "User disabled")
    _touch_agent_connection(row["id"])
    _touch_api_key(row["api_key_id"])
    return {
        "sub": row["user_id"],
        "username": row["username"],
        "role": row["user_role"] or "user",
        "auth_type": "agent_key",
        "api_key_id": row["api_key_id"],
        "agent_connection_id": row["id"],
        "api_key_prefix": row["agent_key_prefix"],
        "parent_api_key_prefix": row["parent_key_prefix"],
        "scopes": _api_key_scopes_from_row(row),
    }


def _api_key_user_from_raw(raw_key: str) -> dict:
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        raise HTTPException(401, "Invalid API key")
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT k.*, u.username, u.role AS user_role, u.disabled
          FROM api_keys k
          JOIN users u ON u.id = k.user_id
         WHERE k.key_hash=?
        """,
        (_api_key_hash(raw_key),),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(401, "Invalid API key")
    if row["revoked_at"]:
        raise HTTPException(401, "API key revoked")
    if _api_key_expired(row["expires_at"] or ""):
        raise HTTPException(401, "API key expired")
    if row["disabled"]:
        raise HTTPException(403, "User disabled")
    _touch_api_key(row["id"])
    return {
        "sub": row["user_id"],
        "username": row["username"],
        "role": row["user_role"] or "user",
        "auth_type": "api_key",
        "api_key_id": row["id"],
        "api_key_prefix": row["key_prefix"],
        "scopes": _api_key_scopes_from_row(row),
    }


def _api_key_user_from_request(request: Request) -> dict | None:
    credential = _authorization_bearer_from_request(request)
    if not credential.startswith("ezk_"):
        return None
    if credential.startswith(AGENT_KEY_PREFIX):
        return _agent_key_user_from_raw(credential)
    return _api_key_user_from_raw(credential)


def _api_key_scope_for_path(request: Request) -> str | None | bool:
    """Return the baseline scope for an API-key route, None for public, False for unsupported."""
    url = getattr(request, "url", None)
    path = str(getattr(url, "path", "") or "")
    method = str(getattr(request, "method", "GET") or "GET").upper()
    if not path:
        return None
    if path == "/api/interfaces" and method == "GET":
        return None
    if path == "/api/status" and method == "GET":
        return "system:read"
    if path in {"/api/workflows/previews"} and method == "GET":
        return "result:read"
    if path == "/api/workflows" and method == "GET":
        return "workflow:read"
    if path.startswith("/api/workflows/") and method == "GET":
        return "workflow:read"
    if path in {"/api/upload-image", "/api/upload-video", "/api/upload-audio"} and method == "POST":
        return "asset:upload"
    if path == "/api/assets" and method == "GET":
        return "asset:upload"
    if path.startswith("/api/assets/") and method in {"GET", "POST", "DELETE"}:
        return "asset:upload"
    if path == "/api/generate" and method == "POST":
        return "workflow:run"
    if path == "/api/jobs" and method == "GET":
        return "job:read"
    if path.startswith("/api/jobs/"):
        action = path.rsplit("/", 1)[-1]
        if method == "GET":
            return "job:read"
        if method == "POST" and action in {"pause", "resume", "retry"}:
            return "job:control"
        if method == "DELETE" and action in {"dismiss"}:
            return "job:control"
        if method == "DELETE" and action not in {"pause", "resume", "retry"}:
            return "job:control"
    if method == "GET" and (path == "/api/history" or path.startswith("/api/history/")):
        return "result:read"
    if method == "GET" and (path.startswith("/api/images/") or path.startswith("/api/thumbs/")):
        return "result:read"
    return False


def _require_api_scopes(current_user: dict, *required_scopes: str) -> dict:
    if not _is_machine_auth(current_user):
        return current_user
    granted = set(current_user.get("scopes") or [])
    missing = [scope for scope in required_scopes if scope not in granted]
    if missing:
        raise HTTPException(
            403,
            detail={
                "code": "insufficient_scope",
                "message": "API key scope is insufficient",
                "required_scopes": missing,
            },
        )
    return current_user


def _enforce_api_key_route(request: Request, current_user: dict) -> dict:
    if not _is_machine_auth(current_user):
        return current_user
    required = _api_key_scope_for_path(request)
    if required is False:
        raise HTTPException(
            403,
            detail={
                "code": "api_key_endpoint_not_allowed",
                "message": "This endpoint is not available to API keys",
            },
        )
    if required:
        _require_api_scopes(current_user, required)
    return current_user


def require_scopes(*scopes: str):
    def dependency(current_user: dict = Depends(get_current_user)) -> dict:
        return _require_api_scopes(current_user, *scopes)

    return dependency


def _auth_token_from_request(request: Request) -> str:
    auth_token = _authorization_bearer_from_request(request)
    if auth_token:
        return auth_token
    cookie_token = request.cookies.get(AUTH_COOKIE_NAME, "")
    if cookie_token:
        if cookie_token.startswith("Bearer "):
            return cookie_token.split(" ", 1)[1]
        return cookie_token
    return ""


def _set_auth_cookie(response: Response, token: str, request: Request | None = None) -> None:
    secure = bool(request and request.url.scheme == "https")
    response.set_cookie(
        AUTH_COOKIE_NAME,
        token,
        max_age=ACCESS_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    _set_csrf_cookie(response, request)


def _set_csrf_cookie(response: Response, request: Request | None = None) -> str:
    token = secrets.token_urlsafe(32)
    response.set_cookie(
        CSRF_COOKIE_NAME,
        token,
        max_age=ACCESS_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        httponly=False,
        secure=bool(request and request.url.scheme == "https"),
        samesite="lax",
        path="/",
    )
    return token


def _csrf_token_valid(request: Request) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME, "")
    header_token = request.headers.get(_CSRF_HEADER_NAME, "")
    return bool(cookie_token and header_token and secrets.compare_digest(cookie_token, header_token))


def _auth_rate_limit_key(request: Request, action: str, username: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{action}:{host}:{str(username or '').strip().lower()}"


def _check_auth_rate_limit(request: Request, action: str, username: str) -> None:
    now = time.time()
    key = _auth_rate_limit_key(request, action, username)
    cutoff = now - _AUTH_RATE_LIMIT_WINDOW_SEC
    attempts = [ts for ts in _auth_rate_attempts.get(key, []) if ts >= cutoff]
    if len(attempts) >= _AUTH_RATE_LIMIT_MAX_ATTEMPTS:
        _auth_rate_attempts[key] = attempts
        raise HTTPException(429, "Too many authentication attempts")
    attempts.append(now)
    _auth_rate_attempts[key] = attempts


def _clear_auth_rate_limit(request: Request, action: str, username: str) -> None:
    _auth_rate_attempts.pop(_auth_rate_limit_key(request, action, username), None)


def get_current_user(request: Request) -> dict:
    """Extract current user from Authorization header."""
    api_key_user = _api_key_user_from_request(request)
    if api_key_user is not None:
        return _enforce_api_key_route(request, api_key_user)
    token = _auth_token_from_request(request)
    if not token:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        conn = sqlite3.connect(AUTH_DB)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT role, disabled FROM users WHERE id=?", (payload.get("sub", ""),)).fetchone()
        conn.close()
        if not row:
            raise HTTPException(401, "User not found")
        if row["disabled"]:
            raise HTTPException(403, "User disabled")
        payload["role"] = row["role"] or "user"
        payload["auth_type"] = "session"
        return payload
    except JWTError:
        raise HTTPException(401, "Invalid token")


def get_current_user_optional(request: Request) -> dict | None:
    api_key_user = _api_key_user_from_request(request)
    if api_key_user is not None:
        return _enforce_api_key_route(request, api_key_user)
    token = _auth_token_from_request(request)
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        conn = sqlite3.connect(AUTH_DB)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT role, disabled FROM users WHERE id=?", (payload.get("sub", ""),)).fetchone()
        conn.close()
        if not row or row["disabled"]:
            return None
        payload["role"] = row["role"] or "user"
        payload["auth_type"] = "session"
        return payload
    except Exception:
        return None


def require_interactive_user(current_user: dict = Depends(get_current_user)) -> dict:
    if _is_machine_auth(current_user):
        raise HTTPException(403, "Machine keys cannot manage credentials")
    return current_user


def _get_user_from_token(token: str | None) -> dict | None:
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        conn = sqlite3.connect(AUTH_DB)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT role, disabled FROM users WHERE id=?", (payload.get("sub", ""),)).fetchone()
        conn.close()
        if not row or row["disabled"]:
            return None
        payload["role"] = row["role"] or "user"
        return payload
    except Exception:
        return None


def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    """Require an authenticated administrator for privileged local operations."""
    if _is_machine_auth(current_user):
        raise HTTPException(403, "Machine keys cannot access admin endpoints")
    if current_user.get("role") != "admin" and _get_user_role(current_user.get("sub", "")) != "admin":
        raise HTTPException(403, "Admin permission required")
    return current_user


def _user_id(current_user: dict) -> str:
    return current_user.get("sub", "") if current_user else ""


def _is_admin_user(current_user: dict | None) -> bool:
    if not current_user:
        return False
    if _is_machine_auth(current_user):
        return False
    if current_user.get("role") == "admin":
        return True
    return _get_user_role(current_user.get("sub", "")) == "admin"


def _check_api_key_rate_limit(current_user: dict, action: str) -> None:
    if not _is_machine_auth(current_user):
        return
    limit = _API_KEY_GENERATE_RATE_LIMIT if action == "generate" else _API_KEY_UPLOAD_RATE_LIMIT
    if limit <= 0:
        return
    key_id = str(
        current_user.get("agent_connection_id")
        or current_user.get("api_key_id")
        or current_user.get("sub")
        or ""
    )
    bucket_key = f"{key_id}:{action}"
    now = time.time()
    cutoff = now - _API_KEY_RATE_LIMIT_WINDOW_SEC
    with _api_key_state_lock:
        attempts = [ts for ts in _api_key_rate_attempts.get(bucket_key, []) if ts >= cutoff]
        if len(attempts) >= limit:
            _api_key_rate_attempts[bucket_key] = attempts
            retry_after = max(1, int((attempts[0] + _API_KEY_RATE_LIMIT_WINDOW_SEC) - now) + 1)
            raise HTTPException(
                429,
                detail={
                    "code": "rate_limited",
                    "message": "API key rate limit exceeded",
                    "retry_after": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )
        attempts.append(now)
        _api_key_rate_attempts[bucket_key] = attempts


def _normalize_api_key_name(name: str) -> str:
    value = str(name or "").strip()
    if not value:
        raise HTTPException(400, "API key name is required")
    if len(value) > 80:
        raise HTTPException(400, "API key name is too long")
    return value


def _normalize_api_key_scopes(scopes: list[str] | None) -> list[str]:
    values = list(API_KEY_DEFAULT_SCOPES) if scopes is None else [str(scope).strip() for scope in scopes]
    values = list(dict.fromkeys(value for value in values if value))
    unknown = [scope for scope in values if scope not in API_KEY_ALLOWED_SCOPES]
    if unknown:
        raise HTTPException(400, detail={"code": "unknown_scope", "scopes": unknown})
    if not values:
        raise HTTPException(400, "At least one API key scope is required")
    return values


def _normalize_api_key_expiry(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = _parse_api_key_datetime(text)
    if parsed is None:
        raise HTTPException(400, "expires_at must be an ISO-8601 datetime")
    now = datetime.now(parsed.tzinfo) if parsed.tzinfo else datetime.now()
    if parsed <= now:
        raise HTTPException(400, "expires_at must be in the future")
    return text


def _insert_api_key(
    conn: sqlite3.Connection,
    user_id: str,
    name: str,
    scopes: list[str],
    expires_at: str = "",
) -> tuple[str, dict]:
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_id = uuid.uuid4().hex[:16]
    key_prefix = raw_key[: len(API_KEY_PREFIX) + 8]
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO api_keys
            (id, user_id, name, key_prefix, key_hash, scopes_json, created_at, expires_at, revoked_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, '')
        """,
        (
            key_id,
            user_id,
            name,
            key_prefix,
            _api_key_hash(raw_key),
            json.dumps(scopes, ensure_ascii=False),
            created_at,
            expires_at,
        ),
    )
    return raw_key, {
        "id": key_id,
        "name": name,
        "key_prefix": key_prefix,
        "scopes": list(scopes),
        "created_at": created_at,
        "last_used_at": "",
        "expires_at": expires_at,
        "revoked_at": "",
        "active": True,
    }


def _normalize_agent_connection_name(value: str | None, default: str = "Agent") -> str:
    text = str(value or "").strip() or default
    if len(text) > 80:
        raise HTTPException(400, "Agent name is too long")
    return text


def _public_base_url(request: Request) -> str:
    """Return the externally reachable app base, preserving proxy port/prefix."""
    configured = str(os.environ.get("EZ_PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured

    base = str(request.base_url or "").strip().rstrip("/")
    headers = getattr(request, "headers", {}) or {}
    try:
        parsed_base = urllib.parse.urlsplit(base)
    except Exception:
        parsed_base = None

    # Same-origin browser POSTs carry the public origin, including a non-default
    # port. Some reverse proxies drop that port from Host before building
    # request.base_url, so use the browser origin while retaining root_path.
    for header_name in ("referer", "origin"):
        candidate = str(headers.get(header_name) or "").strip()
        if not candidate:
            continue
        try:
            parsed_candidate = urllib.parse.urlsplit(candidate)
        except Exception:
            continue
        if parsed_candidate.scheme not in {"http", "https"} or not parsed_candidate.netloc:
            continue
        base_path = parsed_base.path.rstrip("/") if parsed_base else ""
        candidate_path = parsed_candidate.path.rstrip("/") if header_name == "referer" else ""
        path = candidate_path or base_path or str(headers.get("x-forwarded-prefix") or "")
        return urllib.parse.urlunsplit(
            (parsed_candidate.scheme, parsed_candidate.netloc, path.rstrip("/"), "", "")
        )

    forwarded_host = str(headers.get("x-forwarded-host") or "").split(",", 1)[0].strip()
    forwarded_proto = str(headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip()
    if forwarded_host and parsed_base:
        forwarded_path = parsed_base.path.rstrip("/") or str(
            headers.get("x-forwarded-prefix") or ""
        ).rstrip("/")
        return urllib.parse.urlunsplit(
            (
                forwarded_proto or parsed_base.scheme,
                forwarded_host,
                forwarded_path,
                "",
                "",
            )
        )
    return base


def _agent_connection_parent(
    conn: sqlite3.Connection,
    user_id: str,
    api_key_id: str | None = None,
) -> sqlite3.Row:
    conn.row_factory = sqlite3.Row
    if api_key_id:
        row = conn.execute(
            "SELECT * FROM api_keys WHERE id=? AND user_id=?",
            (str(api_key_id).strip(), user_id),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT * FROM api_keys
             WHERE user_id=? AND COALESCE(revoked_at, '') = ''
             ORDER BY datetime(created_at) DESC, rowid DESC
             LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Parent API key not found; create an API key first")
    if row["revoked_at"]:
        raise HTTPException(401, "Parent API key revoked")
    if _api_key_expired(row["expires_at"] or ""):
        raise HTTPException(401, "Parent API key expired")
    return row


def _create_agent_connection(
    conn: sqlite3.Connection,
    parent: sqlite3.Row,
    name: str,
    base_url: str,
) -> tuple[dict, str]:
    connection_id = uuid.uuid4().hex[:20]
    bootstrap_raw = f"{AGENT_BOOTSTRAP_PREFIX}{secrets.token_urlsafe(32)}"
    bootstrap_hash = _api_key_hash(bootstrap_raw)
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bootstrap_expires_at = (
        datetime.now() + timedelta(seconds=AGENT_BOOTSTRAP_TTL_SECONDS)
    ).strftime("%Y-%m-%d %H:%M:%S")
    scopes = _api_key_scopes_from_row(parent)
    conn.execute(
        """
        INSERT INTO agent_connections
            (id, user_id, api_key_id, name, agent_key_prefix, agent_key_hash,
             bootstrap_hash, scopes_json, created_at, bootstrap_expires_at,
             bootstrap_used_at, last_used_at, revoked_at)
        VALUES (?, ?, ?, ?, '', NULL, ?, ?, ?, ?, '', '', '')
        """,
        (
            connection_id,
            parent["user_id"],
            parent["id"],
            name,
            bootstrap_hash,
            json.dumps(scopes, ensure_ascii=False),
            created_at,
            bootstrap_expires_at,
        ),
    )
    connect_url = f"{str(base_url or '').rstrip('/')}/agent#{bootstrap_raw}"
    return {
        "id": connection_id,
        "name": name,
        "api_key_id": parent["id"],
        "agent_key_prefix": "",
        "scopes": scopes,
        "created_at": created_at,
        "bootstrap_expires_at": bootstrap_expires_at,
        "bootstrap_used_at": "",
        "last_used_at": "",
        "revoked_at": "",
        "active": False,
        "skill_url": f"{str(base_url or '').rstrip('/')}/agent",
    }, connect_url


def _exchange_agent_bootstrap(
    bootstrap_token: str,
    agent_name: str | None = None,
) -> tuple[str, dict]:
    token = str(bootstrap_token or "").strip()
    if not token.startswith(AGENT_BOOTSTRAP_PREFIX):
        raise HTTPException(401, "Invalid or expired Agent bootstrap token")
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        # Serialize exchanges so a copied fragment cannot create two Agent keys.
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT c.*, k.key_hash AS parent_key_hash,
                   k.expires_at AS parent_expires_at,
                   k.revoked_at AS parent_revoked_at,
                   u.disabled
              FROM agent_connections c
              JOIN api_keys k ON k.id = c.api_key_id AND k.user_id = c.user_id
              JOIN users u ON u.id = c.user_id
             WHERE c.bootstrap_hash=?
            """,
            (_api_key_hash(token),),
        ).fetchone()
        if not row:
            raise HTTPException(401, "Invalid or expired Agent bootstrap token")
        if row["revoked_at"] or row["parent_revoked_at"]:
            raise HTTPException(401, "Agent connection revoked")
        if _api_key_expired(row["bootstrap_expires_at"] or ""):
            conn.execute("DELETE FROM agent_connections WHERE id=?", (row["id"],))
            conn.commit()
            raise HTTPException(401, "Agent bootstrap token expired")
        if _api_key_expired(row["parent_expires_at"] or ""):
            raise HTTPException(401, "Parent API key expired")
        if row["disabled"]:
            raise HTTPException(403, "User disabled")
        resolved_name = _normalize_agent_connection_name(agent_name, row["name"] or "Agent")
        raw_agent_key = _derive_agent_key(
            row["parent_key_hash"],
            row["user_id"],
            row["id"],
            row["bootstrap_hash"],
        )
        agent_key_prefix = raw_agent_key[: len(AGENT_KEY_PREFIX) + 8]
        used_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            UPDATE agent_connections
               SET name=?, agent_key_prefix=?, agent_key_hash=?,
                   bootstrap_hash=NULL, bootstrap_used_at=?
             WHERE id=? AND bootstrap_hash=?
            """,
            (
                resolved_name,
                agent_key_prefix,
                _api_key_hash(raw_agent_key),
                used_at,
                row["id"],
                row["bootstrap_hash"],
            ),
        )
        conn.commit()
        data = {
            "id": row["id"],
            "name": resolved_name,
            "agent_key_prefix": agent_key_prefix,
            "scopes": _api_key_scopes_from_row(row),
            "created_at": row["created_at"] or "",
            "bootstrap_used_at": used_at,
            "active": True,
        }
        return raw_agent_key, data
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def _idempotency_key_from_request(request: Request | None) -> str:
    if request is None:
        return ""
    key = str(request.headers.get("Idempotency-Key", "") or "").strip()
    if len(key) > 200:
        raise HTTPException(400, "Idempotency-Key is too long")
    return key


def _generate_request_hash(req: "GenerateRequest") -> str:
    payload = {
        "workflow": req.workflow,
        "fields": req.fields,
        "seed": req.seed,
        "width": req.width,
        "height": req.height,
        "preferred_instance": req.preferred_instance,
        "preferred_node_id": req.preferred_node_id,
        "prompt_strategy": req.prompt_strategy,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _load_idempotency_response(user_id: str, key: str, request_hash: str) -> dict | None:
    if not key:
        return None
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    conn.execute("DELETE FROM api_idempotency WHERE created_at < datetime('now','localtime','-24 hours')")
    conn.commit()
    row = conn.execute(
        "SELECT request_hash, response_json FROM api_idempotency WHERE user_id=? AND idempotency_key=?",
        (user_id, key),
    ).fetchone()
    conn.close()
    if not row:
        return None
    if row["request_hash"] != request_hash:
        raise HTTPException(
            409,
            detail={
                "code": "idempotency_key_reused",
                "message": "Idempotency-Key was already used with a different request",
            },
        )
    try:
        return json.loads(row["response_json"])
    except Exception as exc:
        raise HTTPException(500, "Stored idempotency response is invalid") from exc


def _claim_idempotency_response(
    user_id: str,
    key: str,
    request_hash: str,
    job_id: str,
    response: dict,
) -> dict | None:
    if not key:
        return None
    response_json = json.dumps(response, ensure_ascii=False, sort_keys=True)
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute("DELETE FROM api_idempotency WHERE created_at < datetime('now','localtime','-24 hours')")
        conn.execute(
            """
            INSERT INTO api_idempotency (user_id, idempotency_key, request_hash, job_id, response_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, key, request_hash, job_id, response_json),
        )
        conn.commit()
        return None
    except sqlite3.IntegrityError:
        row = conn.execute(
            "SELECT request_hash, response_json FROM api_idempotency WHERE user_id=? AND idempotency_key=?",
            (user_id, key),
        ).fetchone()
        if not row:
            raise
        if row[0] != request_hash:
            raise HTTPException(
                409,
                detail={
                    "code": "idempotency_key_reused",
                    "message": "Idempotency-Key was already used with a different request",
                },
            )
        try:
            return json.loads(row[1])
        except Exception as exc:
            raise HTTPException(500, "Stored idempotency response is invalid") from exc
    finally:
        conn.close()


def _bootstrap_admin_user_id() -> str:
    try:
        conn = sqlite3.connect(AUTH_DB)
        row = conn.execute("SELECT id FROM users WHERE username='admin' LIMIT 1").fetchone()
        conn.close()
        return row[0] if row else "admin"
    except Exception:
        return "admin"


def _normalize_node(node: dict) -> dict:
    normalized = dict(node or {})
    normalized.setdefault("owner_id", _bootstrap_admin_user_id())
    normalized["shared"] = bool(normalized.get("shared", False))
    for inst in normalized.get("instances", []) or []:
        if isinstance(inst, dict):
            inst["shared"] = bool(inst.get("shared", normalized["shared"]))
    return normalized


def _can_view_node(node: dict, current_user: dict) -> bool:
    if _is_admin_user(current_user):
        return True
    uid = _user_id(current_user or {})
    owner_id = node.get("owner_id") or _bootstrap_admin_user_id()
    return bool(uid and (owner_id == uid or node.get("shared")))


def _can_manage_node(node: dict, current_user: dict) -> bool:
    if _is_admin_user(current_user):
        return True
    uid = _user_id(current_user or {})
    owner_id = node.get("owner_id") or _bootstrap_admin_user_id()
    return bool(uid and owner_id == uid)


def _ensure_node_access(node: dict | None, current_user: dict, require_manage: bool = False) -> dict:
    if not node:
        raise HTTPException(404, "Node not found")
    normalized = _normalize_node(node)
    allowed = _can_manage_node(normalized, current_user) if require_manage else _can_view_node(normalized, current_user)
    if not allowed:
        raise HTTPException(403, "No permission for this device")
    return normalized


def _normalize_wf_meta_entry(filename: str, entry: dict | None) -> dict:
    item = dict(entry or {})
    if is_music3_workflow(filename):
        if not item.get("name") or item.get("name") in {
            filename.replace(".json", ""),
            "MiniMax-Music3 本地音乐生成",
        }:
            item["name"] = "MiniMax-Music3 ComfyUI 音乐生成"
        if not item.get("tags") or item.get("tags") == ["文生图"] or "本地模型" in item.get("tags", []):
            item["tags"] = ["音乐", "音频", "ComfyUI", "MiniMax-Music3"]
        item["shared"] = True
        item["enabled"] = True
        if not item.get("source") or "audio-cpp" in str(item.get("source")):
            item["source"] = "Comfy-Org official MiniMax Music 3 ComfyUI workflow template"
    item.setdefault("name", filename.replace(".json", ""))
    item.setdefault("tags", [])
    item.setdefault("owner_id", _bootstrap_admin_user_id())
    item["shared"] = bool(item.get("shared", False))
    item["enabled"] = item.get("enabled", True) is not False
    if item.get("is_new"):
        item["is_new"] = True
    else:
        item.pop("is_new", None)
    if item.get("new_since"):
        item["new_since"] = str(item["new_since"])
    else:
        item.pop("new_since", None)
    return item


def _workflow_timestamp(value) -> float:
    if value in (None, ""):
        return 0.0
    try:
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is not None:
            return parsed.timestamp()
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _workflow_update_mtime(filename: str, entry: dict) -> float:
    """Return the latest local workflow/config file update time.

    The metadata database timestamp also changes for sorting and migration, so
    it is intentionally not used as the automatic NEW source. Workflow JSON
    and its editor config are the user-visible workflow artifacts.
    """
    candidates: list[str] = []
    source_path = str((entry or {}).get("source_path") or "").strip()
    if source_path:
        candidates.append(os.path.abspath(os.path.expanduser(source_path)))
    candidates.append(os.path.join(WORKFLOW_DIR, os.path.basename(str(filename or ""))))
    candidates.append(os.path.join(WF_CONFIG_DIR, os.path.basename(str(filename or ""))))
    latest = 0.0
    for path in candidates:
        try:
            if os.path.isfile(path):
                latest = max(latest, os.path.getmtime(path))
        except OSError:
            continue
    return latest


def _workflow_is_new(filename: str, entry: dict) -> bool:
    latest = max(
        _workflow_timestamp((entry or {}).get("new_since")),
        _workflow_update_mtime(filename, entry),
    )
    return latest > 0 and (time.time() - latest) <= WORKFLOW_NEW_WINDOW_SECONDS


def _refresh_workflow_new_state(filename: str, entry: dict | None) -> dict:
    item = _normalize_wf_meta_entry(filename, entry)
    if _workflow_is_new(filename, item):
        item["is_new"] = True
    else:
        item.pop("is_new", None)
    return item


def _mark_workflow_new(entry: dict) -> dict:
    entry["new_since"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry["is_new"] = True
    return entry


def _workflow_front_sort_order(meta: dict) -> int:
    orders: list[int] = []
    for entry in (meta or {}).values():
        value = (entry or {}).get("sort_order")
        if value is None:
            continue
        try:
            orders.append(int(value))
        except (TypeError, ValueError):
            continue
    return min(orders) - 1 if orders else 0


def _write_wf_meta_entry_to_db(filename: str, entry: dict, conn: sqlite3.Connection | None = None):
    normalized = _normalize_wf_meta_entry(filename, entry)
    normalized["tags"] = _canonical_video_tags(filename, normalized.get("tags"))
    own_conn = conn is None
    if own_conn:
        conn = _db_connect()
    conn.execute(
        """
        INSERT INTO workflow_meta
            (filename, name, tags_json, owner_id, shared, enabled, source, source_path, thumbnail, sort_order, is_new, new_since, versions_json, active_version, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now','localtime'))
        ON CONFLICT(filename) DO UPDATE SET
            name=excluded.name,
            tags_json=excluded.tags_json,
            owner_id=excluded.owner_id,
            shared=excluded.shared,
            enabled=excluded.enabled,
            source=excluded.source,
            source_path=excluded.source_path,
            thumbnail=excluded.thumbnail,
            sort_order=excluded.sort_order,
            is_new=excluded.is_new,
            new_since=excluded.new_since,
            versions_json=excluded.versions_json,
            active_version=excluded.active_version,
            updated_at=datetime('now','localtime')
        """,
        (
            filename,
            normalized.get("name", filename.replace(".json", "")),
            _json_dumps_compact(normalized.get("tags", [])),
            normalized.get("owner_id", _bootstrap_admin_user_id()),
            1 if normalized.get("shared") else 0,
            1 if normalized.get("enabled", True) else 0,
            normalized.get("source", ""),
            normalized.get("source_path", ""),
            normalized.get("thumbnail", ""),
            normalized.get("sort_order"),
            1 if normalized.get("is_new") else 0,
            normalized.get("new_since", ""),
            _json_dumps_compact(normalized.get("versions", {})),
            normalized.get("active_version", ""),
        ),
    )
    if own_conn:
        conn.commit()
        conn.close()


def _migrate_wf_meta_json_to_db():
    if not os.path.isfile(WF_META_FILE):
        return
    try:
        with open(WF_META_FILE) as f:
            raw = json.load(f)
    except Exception as e:
        add_log("warn", "wf_meta", f"Failed to migrate wf_meta.json: {e}")
        return
    if not isinstance(raw, dict):
        return
    conn = _db_connect()
    try:
        for filename, entry in raw.items():
            exists = conn.execute("SELECT 1 FROM workflow_meta WHERE filename=? LIMIT 1", (filename,)).fetchone()
            if exists:
                continue
            _write_wf_meta_entry_to_db(filename, entry or {}, conn=conn)
        conn.commit()
    finally:
        conn.close()


def _enforce_h3_catalog_policy() -> None:
    """Disable retired H3 rows already stored in SQLite.

    wf_meta.json migration only inserts missing filenames, so a deployed
    database would otherwise keep the old enabled H3 cards.
    """
    conn = _db_connect()
    changed = False
    try:
        rows = conn.execute("SELECT filename, enabled, name FROM workflow_meta").fetchall()
        for filename, enabled, name in rows:
            update = catalog_update(str(filename or ""), int(enabled or 0), str(name or ""))
            if update is None:
                continue
            desired_enabled, desired_name = update
            conn.execute(
                """
                UPDATE workflow_meta
                SET enabled=?, name=?, updated_at=datetime('now','localtime')
                WHERE filename=?
                """,
                (desired_enabled, desired_name, filename),
            )
            changed = True
        if changed:
            conn.commit()
    finally:
        conn.close()
    if changed:
        try:
            _export_wf_meta_json_from_db()
        except Exception as exc:
            add_log("warn", "wf_meta", f"H3 catalog export failed: {exc}")


def _migrate_legacy_wf_thumbnails():
    """Move old flat workflow thumbnails next to their workflow JSON files."""
    if not os.path.isdir(WF_THUMB_DIR):
        return
    meta = _load_wf_meta()
    changed = False
    for fname, entry in list(meta.items()):
        thumb = str((entry or {}).get("thumbnail") or "")
        if not thumb or "/" in thumb.replace("\\", "/"):
            continue
        src = os.path.join(WF_THUMB_DIR, thumb)
        if not os.path.isfile(src):
            continue
        ext = os.path.splitext(thumb)[1].lower() or ".jpg"
        entry = _normalize_wf_meta_entry(fname, entry)
        try:
            dest, rel = _workflow_thumbnail_path(fname, entry, ext)
        except HTTPException as e:
            add_log("warn", "wf_thumb", f"Failed to migrate {thumb}: {e.detail}")
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.abspath(dest) != os.path.abspath(src):
            if os.path.isfile(dest):
                os.remove(src)
            else:
                shutil.move(src, dest)
        entry["thumbnail"] = rel
        _write_wf_meta_entry_to_db(fname, entry)
        changed = True
    if changed:
        _export_wf_meta_json_from_db()


def _delete_wf_meta_entry(filename: str):
    conn = _db_connect()
    try:
        conn.execute("DELETE FROM workflow_meta WHERE filename=?", (filename,))
        conn.commit()
    finally:
        conn.close()


def _export_wf_meta_json_from_db():
    meta = _load_wf_meta()
    with open(WF_META_FILE, "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def _can_view_workflow(filename: str, entry: dict, current_user: dict | None) -> bool:
    if current_user and _is_admin_user(current_user):
        return True
    owner_id = entry.get("owner_id") or _bootstrap_admin_user_id()
    if not current_user:
        return bool(entry.get("shared"))
    uid = _user_id(current_user or {})
    return bool(uid and (owner_id == uid or entry.get("shared")))


def _can_manage_workflow(filename: str, entry: dict, current_user: dict) -> bool:
    if _is_admin_user(current_user):
        return True
    uid = _user_id(current_user or {})
    owner_id = entry.get("owner_id") or _bootstrap_admin_user_id()
    return bool(uid and owner_id == uid)


def _can_access_job(job: dict, current_user: dict) -> bool:
    if _is_admin_user(current_user):
        return True
    owner = job.get("user_id", "")
    uid = _user_id(current_user or {})
    return bool(uid and owner == uid)


def get_current_user_id(request: Request) -> str:
    """Get user_id from Authorization header, returns 'anonymous' if not available."""
    try:
        machine_user = _api_key_user_from_request(request)
        if machine_user:
            return machine_user.get("sub", "anonymous") or "anonymous"
    except HTTPException:
        return "anonymous"
    token = _auth_token_from_request(request)
    if not token:
        return "anonymous"
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("sub", "anonymous")
    except JWTError:
        return "anonymous"


# Legacy DGX paths (kept for backward compat when running on Spark)
COMFYUI_DIR   = "/home/sjcta/software/ComfyUI-Project"
COMFYUI_INPUT = os.environ.get("COMFYUI_INPUT") or "/home/sjcta/software/ComfyUI-Project/ComfyUI/input"
if not os.path.isdir(COMFYUI_INPUT):
    COMFYUI_INPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "input")
VLLM_CONTAINER = "qwen36-vllm"
LEGACY_VLLM_MANAGEMENT_ENV = "EZ_ENABLE_LEGACY_VLLM_MANAGEMENT"
LOCAL_VLM_BASE_URL = os.environ.get("EZ_LOCAL_VLM_BASE_URL", "http://127.0.0.1:18080").rstrip("/")
LOCAL_VLM_DEFAULT_MODEL = "mac-qwen3.5-9b-hauhaucs-aggressive-q4-vision"
LOCAL_VLM_MODEL = os.environ.get(
    "EZ_LOCAL_VLM_MODEL",
    LOCAL_VLM_DEFAULT_MODEL,
).strip() or LOCAL_VLM_DEFAULT_MODEL
LOCAL_VLM_START_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts", "mac-llm.sh")
DGX_MPS_VLM_ENABLED = str(os.environ.get("EZ_DGX_VLM_MPS_ENABLED", "1")).strip().lower() in {
    "1", "true", "yes", "on"
}
try:
    LOCAL_VLM_START_TIMEOUT = max(10, int(os.environ.get("EZ_LOCAL_VLM_START_TIMEOUT", "60") or 60))
except (TypeError, ValueError):
    LOCAL_VLM_START_TIMEOUT = 60
_local_vlm_start_lock = threading.Lock()


class VLMResourceAllocationError(RuntimeError):
    """Raised when the isolated fallback VLM cannot be made available."""

# ── State ───────────────────────────────────────────────────────────────
jobs: dict[str, dict] = {}
_job_tasks: dict[str, asyncio.Task] = {}
history: list[dict] = []
ws_clients: list[WebSocket] = []
ws_client_users: dict[WebSocket, dict] = {}
gpu_cache: dict = {"ts": 0, "data": None}
node_gpu_cache: dict = {}
node_resource_telemetry_cache: dict = {}
llm_resource_telemetry_cache: dict = {"ts": 0, "fingerprint": "", "data": None}
NODE_GPU_CACHE_TTL = 5
NODE_GPU_STALE_TTL = 60
RESOURCE_TELEMETRY_CACHE_TTL = 5
LLM_RESOURCE_TELEMETRY_CACHE_TTL = 15

# ── Model Affinity Routing ──────────────────────────────────────────────
# Per-instance semaphores: one concurrent job per ComfyUI instance
def _build_instance_semas():
    return {inst["name"]: asyncio.Semaphore(1) for inst in _get_generation_instances()}
def _build_instance_last_active():
    return {inst["name"]: 0 for inst in _get_enabled_instances()}
def _build_instance_group():
    return {inst["name"]: "" for inst in _get_generation_instances()}

_instance_semas: dict[str, asyncio.Semaphore] = {}
_instance_last_active: dict[str, float] = {}
_instance_group: dict[str, str] = {}
_instance_start_grace: dict[str, float] = {}  # instance name -> ts of last start action
START_GRACE_PERIOD = 90  # seconds to skip dead watcher check after intentional start


def _idle_timeout_env(name: str, default: int) -> int:
    try:
        return max(60, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def _memory_threshold_env(name: str, default: int) -> int:
    try:
        return max(1024, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


DEFAULT_INSTANCE_IDLE_TIMEOUT = _idle_timeout_env("EZ_COMFYUI_INSTANCE_IDLE_TIMEOUT", 900)
A_INSTANCE_IDLE_TIMEOUT = _idle_timeout_env("EZ_COMFYUI_A_IDLE_TIMEOUT", 3600)
FIRERED_INSTANCE_IDLE_TIMEOUT = _idle_timeout_env("EZ_COMFYUI_FIRERED_IDLE_TIMEOUT", 2700)
TTS_SERVICE_IDLE_TIMEOUT = _idle_timeout_env("EZ_TTS_SERVICE_IDLE_TIMEOUT", 600)
TTS_SERVICE_START_TIMEOUT = _idle_timeout_env("EZ_TTS_SERVICE_START_TIMEOUT", 60)

# H3 is a dedicated warm model lane. It is not reclaimed by elapsed idle time;
# it is released only when another model is about to run and unified memory is
# below the target workflow's pressure threshold.
H3_PRESSURE_FREE_MB = _memory_threshold_env("EZ_COMFYUI_H3_PRESSURE_FREE_MB", 16 * 1024)
H3_HIGH_PRESSURE_FREE_MB = max(
    H3_PRESSURE_FREE_MB,
    _memory_threshold_env("EZ_COMFYUI_H3_HIGH_PRESSURE_FREE_MB", 32 * 1024),
)

TTS_ON_DEMAND_SERVICES = {
    "tts_qwen_tts.json": {
        "service": "ez-tts-qwen.service",
        "port": 18210,
        "engine": "qwen_tts",
        "label": "Qwen3-TTS",
    },
    "tts_voxcpm2.json": {
        "service": "ez-tts-voxcpm2.service",
        "port": 18212,
        "engine": "voxcpm2",
        "label": "VoxCPM2",
    },
    "tts_indextts2.json": {
        "service": "ez-tts-indextts2.service",
        "port": 18213,
        "engine": "indextts2",
        "label": "IndexTTS 2.5",
    },
    "tts_higgs_audio_v3.json": {
        "service": "ez-tts-higgs.service",
        "port": 18214,
        "engine": "higgs_audio_v3",
        "label": "Higgs Audio v3",
    },
}
_tts_service_last_active: dict[tuple[str, str], float] = {}


def _idle_timeout_for_instance(instance_name: str) -> int:
    if str(instance_name).upper() == "H3":
        return 0
    idle_timeout = A_INSTANCE_IDLE_TIMEOUT if instance_name == "A" else DEFAULT_INSTANCE_IDLE_TIMEOUT
    if _instance_group.get(instance_name) == "i2i-firered":
        idle_timeout = max(idle_timeout, FIRERED_INSTANCE_IDLE_TIMEOUT)
    return idle_timeout


def _node_free_memory_mb(node: dict | None) -> int:
    """Return conservative free unified memory for a configured node.

    On DGX Spark the NVIDIA memory counters can be unavailable, so the GPU
    stats path falls back to /proc/meminfo. A zero result means that memory
    pressure could not be established and callers must keep the warm cache.
    """
    stats = get_node_gpu_stats(node)
    total = float(stats.get("vram_total_mb") or 0)
    used = float(stats.get("vram_used_mb") or 0)
    if total <= 0 or used < 0 or used > total:
        return 0
    return max(0, int(total - used))


def _h3_pressure_threshold_for_workflow(workflow_name: str) -> int:
    """Choose a conservative free-memory threshold for the next model."""
    name = os.path.basename(str(workflow_name or "")).lower()
    high_memory_tokens = (
        "video",
        "i2v",
        "t2v",
        "seedvr",
        "upscale",
        "scail2",
        "ltx",
    )
    if any(token in name for token in high_memory_tokens):
        return H3_HIGH_PRESSURE_FREE_MB
    return H3_PRESSURE_FREE_MB


async def _prepare_h3_memory_for_workflow(
    workflow_name: str,
    target_instance: dict,
) -> None:
    """Release peer model caches only for an explicit low-memory transition.

    H3 workflow variants share one model group and never enter this path when
    they run after one another; Music3 uses the same guard before its separate
    ComfyUI process loads models. Queue/status/memory probes fail open: an
    unavailable probe must not turn into an unsolicited model cleanup.
    """
    from modules.config import ModelGroup

    target_group = ModelGroup.extract_model_group(workflow_name)
    if is_music3_workflow(workflow_name) or str(target_instance.get("name") or "").upper() in {"MUSIC3", "FIREREDTTS3"}:
        # Music3 is a separate ComfyUI process but shares the DGX unified
        # memory pool.  Release only confirmed-idle peer instances before its
        # first model load; never interrupt a running/pending job.
        target_node_id = str(target_instance.get("_node_id") or "")
        for peer in _get_generation_instances():
            peer_name = str(peer.get("name") or "")
            if peer_name == str(target_instance.get("name") or ""):
                continue
            if target_node_id and str(peer.get("_node_id") or "") != target_node_id:
                continue
            if _has_active_instance_job(peer_name):
                continue
            queue = await asyncio.to_thread(_get_instance_queue_counts, peer.get("url", ""))
            if int(queue.get("total", 0) or 0) >= 999 or queue.get("running") or queue.get("pending"):
                continue
            try:
                await asyncio.to_thread(
                    comfyui_post,
                    "/free",
                    {"unload_models": True, "free_memory": True},
                    str(peer.get("url") or ""),
                )
                _instance_group[peer_name] = ""
                add_log("info", "memory", f"{target_instance.get('name')} 前置释放 {peer_name} 模型缓存")
            except Exception as exc:
                add_log("warn", "memory", f"{target_instance.get('name')} 释放 {peer_name} 缓存失败", details=str(exc)[:240])
        return
    if str(target_instance.get("name") or "").upper() == "H3":
        return
    if target_group == "minimax-h3":
        return
    if _instance_group.get("H3") != "minimax-h3":
        return
    if _has_active_instance_job("H3"):
        return

    h3 = next(
        (
            inst for inst in _get_generation_instances()
            if str(inst.get("name") or "").upper() == "H3"
        ),
        None,
    )
    if not h3:
        return

    queue = await asyncio.to_thread(_get_instance_queue_counts, h3.get("url", ""))
    # _get_instance_queue_counts uses total=999 as its transport-failure
    # sentinel. Do not free a warm model when the remote queue is unknown.
    if int(queue.get("total", 0) or 0) >= 999:
        return
    if queue.get("running") or queue.get("pending"):
        return

    node = _get_node_by_id(h3.get("_node_id", ""))
    free_mb = await asyncio.to_thread(_node_free_memory_mb, node)
    threshold_mb = _h3_pressure_threshold_for_workflow(workflow_name)
    if free_mb <= 0 or free_mb >= threshold_mb:
        return

    add_log(
        "warn",
        "memory",
        f"模型不同且统一内存不足 ({free_mb}MB < {threshold_mb}MB)，释放 H3 模型缓存",
        details=str(workflow_name),
    )
    try:
        await asyncio.to_thread(
            comfyui_post,
            "/free",
            {"unload_models": True, "free_memory": True},
            str(h3.get("url") or ""),
        )
    except Exception as exc:
        add_log(
            "error",
            "memory",
            "H3 模型缓存释放失败，保留当前模型",
            details=str(exc)[:240],
        )
        return

    _instance_group["H3"] = ""
    add_log("info", "memory", "H3 模型缓存已释放", details=str(workflow_name))

def _refresh_instance_state():
    """Refresh per-instance semaphores and state dicts from current nodes."""
    global _instance_semas, _instance_last_active, _instance_group
    # Add new
    for inst in _get_generation_instances():
        if inst["name"] not in _instance_semas:
            _instance_semas[inst["name"]] = asyncio.Semaphore(1)
        if inst["name"] not in _instance_last_active:
            _instance_last_active[inst["name"]] = 0
        if inst["name"] not in _instance_group:
            _instance_group[inst["name"]] = ""

# Model group definitions — workflows sharing a base model get the same group.
# Affinity matching is done at the GROUP level, not filename level.
MODEL_GROUPS = [
    # (group_name, keywords_in_filename)
    ("minimax-h3",    ["minimax_h3", "minimax-h3", "mmx_h3"]),
    ("bernini",      ["bernini"]),
    ("flux2-klein",  ["flux2_klein", "flux2-klein", "flux-2-klein"]),
    ("flux2-dev",    ["flux2_dev", "flux2-dev", "flux.2-dev"]),
    ("nunchaku",      ["nunchaku"]),
    ("z-image-turbo", ["z-image-turbo", "z_image_turbo", "z-image", "z-xxx", "z_xxx"]),
    ("seedvr",        ["seedvr"]),
    ("i2i-firered",   ["firered", "fire-red"]),
    ("qwen-image-21", ["qwen_image_21", "qwen-image-21", "qwen_image_2.1"]),
    ("i2i-qwen",      ["i2i_qwen", "i2i-qwen"]),
]

def extract_model_group(workflow_name: str) -> str:
    """Extract the model group from a workflow filename."""
    lower = workflow_name.lower()
    for group, keywords in MODEL_GROUPS:
        for kw in keywords:
            if kw in lower:
                return group
    return workflow_name  # unknown → exact match fallback

def pick_affinity_instance(workflow_name: str) -> dict | None:
    """Return the instance whose loaded model group matches this workflow's group."""
    if not workflow_name:
        return None
    wf_group = extract_model_group(workflow_name)
    for inst in _get_generation_instances():
        if _instance_group.get(inst["name"]) == wf_group:
            return inst
    return None

# ── Background tasks (hold references to prevent GC) ──
_background_tasks: list = []
_image_protection_worker = ImageProtectionWorker()
_image_protection_tasks: set[asyncio.Task] = set()


def _image_protection_path(record: dict) -> str:
    rel = record.get("thumb") or record.get("filename") or ""
    return os.path.join(OUTPUT_DIR, rel)


def _job_done_payload_from_records(job_id: str, records: list[dict], elapsed: float) -> dict:
    cover = records[0] if records else {}
    batch_count = len(records) or int(cover.get("batch_count", 1) or 1)
    return {
        "status": "done",
        "message": f"完成 ({elapsed:.1f}s)",
        "image": cover.get("filename", ""),
        "media_type": cover.get("media_type", "image") or "image",
        "thumb": cover.get("thumb", ""),
        "images": [record.get("filename", "") for record in records],
        "media_types": [record.get("media_type", "image") or "image" for record in records],
        "thumbs": [record.get("thumb", "") for record in records],
        "batch_id": job_id if batch_count > 1 else "",
        "batch_count": batch_count,
        "batch_items": records,
        "elapsed": round(elapsed, 1),
        "progress": {"pct": 100},
        "protection_status": cover.get("protection_status", IMAGE_PROTECTION_SAFE) or IMAGE_PROTECTION_SAFE,
        "protection_score": cover.get("protection_score", 0) or 0,
        "protection_source": cover.get("protection_source", "") or "",
        "protection_reason": cover.get("protection_reason", "") or "",
    }


def _apply_protection_result(record: dict, result: ImageProtectionResult) -> None:
    _update_generation_protection(
        record.get("id", ""),
        status=result.status,
        score=result.score,
        reason=result.reason,
        source=result.source,
    )
    record["protection_status"] = result.status
    record["protection_score"] = result.score
    record["protection_reason"] = result.reason
    record["protection_source"] = result.source
    record["protection_checked_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


async def _complete_image_protection_job(job_id: str, records: list[dict], elapsed: float) -> None:
    if not records:
        return
    try:
        for record in records:
            media_type = str(record.get("media_type") or output_media_type(record.get("filename", "")) or "image")
            if media_type == "video" and not record.get("thumb") and record.get("filename"):
                thumb = make_thumbnail(record.get("filename", "")) or ""
                if thumb:
                    record["thumb"] = thumb
                    _update_generation_thumb(record.get("id", ""), thumb)
            if media_type != "image" and not (media_type == "video" and record.get("thumb")):
                result = ImageProtectionResult(IMAGE_PROTECTION_SAFE, 0.0, "non-image media skipped", "media-type")
                _apply_protection_result(record, result)
                add_log("info", "image_protection", f"{record.get('id', '')}: skipped {media_type}", job_id)
                continue
            result = await asyncio.to_thread(
                _check_image_protection_candidates,
                _image_protection_worker,
                record,
                record.get("prompt", "") or record.get("prompt_preview", ""),
            )
            _apply_protection_result(record, result)
            add_log("info", "image_protection", f"{record.get('id', '')}: {result.status} ({result.score:.3f})", job_id)
        save_history()
        if job_id and job_id in jobs:
            jobs[job_id].update(_job_done_payload_from_records(job_id, records, elapsed))
            _cleanup_retry_source_jobs(job_id)
            save_jobs()
            await broadcast({"type": "job_update", "job": jobs[job_id]})
    except Exception as exc:
        add_log("error", "image_protection", f"Image protection failed: {exc}", job_id)
        for record in records:
            result = ImageProtectionResult(IMAGE_PROTECTION_ERROR, 1.0, str(exc), "local-error")
            try:
                _apply_protection_result(record, result)
            except Exception:
                pass
        save_history()
        if job_id and job_id in jobs:
            jobs[job_id].update(_job_done_payload_from_records(job_id, records, elapsed))
            _cleanup_retry_source_jobs(job_id)
            save_jobs()
            await broadcast({"type": "job_update", "job": jobs[job_id]})


def _schedule_image_protection(job_id: str, records: list[dict], elapsed: float) -> None:
    task = asyncio.create_task(_complete_image_protection_job(job_id, records, elapsed))
    _image_protection_tasks.add(task)
    task.add_done_callback(lambda t: _image_protection_tasks.discard(t))


def _pending_image_protection_records(limit: int = 100) -> list[dict]:
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT * FROM generations
           WHERE COALESCE(protection_status, 'safe') = ?
             AND COALESCE(deleted_at, '') = ''
           ORDER BY datetime(created_at) ASC
           LIMIT ?""",
        (IMAGE_PROTECTION_PENDING, limit),
    ).fetchall()
    conn.close()
    return [_gen_db_to_record(dict(row)) for row in rows]


def _resume_pending_image_protection_checks() -> None:
    for record in _pending_image_protection_records():
        _schedule_image_protection("", [record], float(record.get("elapsed", 0) or 0))

# ── Lifecycle ───────────────────────────────────────────────────────────

async def _idle_instance_watcher():
    """Stop ordinary instances after idle timeout; keep H3 warm."""
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for inst in _get_enabled_instances():
            name = inst["name"]
            if str(name).upper() == "H3":
                continue
            last = _instance_last_active.get(name, 0)
            if last == 0:
                continue
            if _has_active_instance_job(name):
                continue
            idle_timeout = _idle_timeout_for_instance(name)
            if now - last > idle_timeout:
                node = _get_node_by_id(inst.get("_node_id", ""))
                if node:
                    remote_queue = _get_instance_queue_counts(inst.get("url", ""))
                    if remote_queue.get("running") or remote_queue.get("pending"):
                        _instance_last_active[name] = now
                        continue
                    if not _check_service_active(node, inst):
                        _instance_last_active[name] = 0
                        _instance_group[name] = ""
                        continue
                    add_log("warn", "idle", f"Stopping idle {name} ({now - last:.0f}s idle)")
                    _managed_instance_action(node, inst, "stop", reason="idle")


async def _dead_instance_watcher():
    while True:
        await asyncio.sleep(60)
        for inst in _get_enabled_instances():
            name = inst["name"]
            node = _get_node_by_id(inst.get("_node_id", ""))
            if not node:
                continue
            conn = node.get("connection", "local")
            if conn not in ("local", "remote-ssh"):
                continue
            # Skip instances in grace period (recently started, still booting)
            grace_ts = _instance_start_grace.get(name, 0)
            if grace_ts and time.time() - grace_ts < START_GRACE_PERIOD:
                continue
            if _has_active_instance_job(name):
                continue
            # Check systemd status via SSH or local
            active = _check_service_active(node, inst)
            if active and not comfyui_up(inst["url"]):
                # A saturated H3 process can miss the short health timeout while
                # its prompt API still reports a live running/pending job. Never
                # restart that remote work merely because it is not represented
                # in this process's local jobs map (for example after recovery or
                # a direct ComfyUI submission).
                remote_queue = _get_instance_queue_counts(inst.get("url", ""))
                if remote_queue.get("running") or remote_queue.get("pending"):
                    add_log(
                        "warn",
                        "dead",
                        f"Instance {name} health probe timed out but remote queue is active; restart skipped",
                    )
                    continue
                add_log("warn", "dead", f"Instance {name} unresponsive, restarting...")
                _managed_instance_action(node, inst, "restart", reason="dead")
                for _ in range(90):
                    if comfyui_up(inst["url"]):
                        add_log("info", "dead", f"Instance {name} recovered")
                        break
                    await asyncio.sleep(2)

def _check_service_active(node: dict, instance: dict) -> bool:
    svc = instance.get("service", f"comfyui-{instance['name'].lower()}")
    conn = node.get("connection", "local")
    try:
        if conn == "local":
            r = subprocess.run(["systemctl", "--user", "is-active", svc],
                capture_output=True, text=True, timeout=5,
                env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
                     "XDG_RUNTIME_DIR": "/run/user/1000"})
            return r.stdout.strip() == "active"
        elif conn == "remote-ssh":
            ssh = _resolve_ssh_config(node.get("ssh_config", {}))
            cmd = []
            if ssh.get("auth") == "password" and ssh.get("password"):
                cmd = ["sshpass", "-p", ssh["password"], "ssh",
                       "-p", str(ssh.get("port", 22)),
                       f"{ssh.get('user', 'root')}@{node['host']}"]
            else:
                cmd = ["ssh", "-p", str(ssh.get("port", 22)),
                       f"{ssh.get('user', 'root')}@{node['host']}"]
            cmd += ["systemctl", "--user", "is-active", svc]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            return r.stdout.strip() == "active"
    except Exception:
        pass
    return False


def _managed_service_active(instance: dict) -> bool:
    node = _get_node_by_id(instance.get("_node_id", ""))
    if not node:
        return False
    return _check_service_active(node, instance)

async def _stuck_job_watcher():
    """Fail jobs that exceed their current stage timeout and release their instance."""
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for jid, j in list(jobs.items()):
            stuck, age, _timeout = _job_stuck_state(j, now=now)
            if not stuck:
                continue
            if is_tela_job(j):
                cancel_tela_video(str(j.get("tela_base_url") or ""), str(j.get("tela_video_id") or ""))
            _finalize_stuck_job(jid, j, now=now)
            print(f"[stuck-watcher] Killed stuck job {jid[-12:]} (idle {age:.0f}s)")
            add_log("warn", "stuck", f"Killed job idle {age:.0f}s", jid)
            if is_tela_job(j):
                save_jobs()
                asyncio.ensure_future(broadcast({"type": "job_update", "job": j}))
                continue
            inst_name = j.get("instance", "")
            if inst_name:
                for inst in _get_enabled_instances():
                    if inst["name"] == inst_name:
                        node = _get_node_by_id(inst.get("_node_id", ""))
                        if node:
                            _managed_instance_action(node, inst, "stop", reason="stuck-job")
                        break
            save_jobs()
            asyncio.ensure_future(broadcast({"type": "job_update", "job": j}))


async def _gpu_stall_watcher():
    """Restart jobs whose current stage has no GPU or VRAM activity for a minute."""
    while True:
        await asyncio.sleep(GPU_STALL_SAMPLE_INTERVAL)
        now = time.time()
        instances = {inst.get("name"): inst for inst in _get_generation_instances()}
        gpu_by_node: dict[str, dict] = {}
        monitored = False
        for job_id, job in list(jobs.items()):
            if job.get("status") not in GPU_STALL_JOB_STATUSES or is_tela_job(job):
                _job_gpu_activity_watch.pop(job_id, None)
                continue
            inst = instances.get(job.get("instance"))
            if not inst:
                _job_gpu_activity_watch.pop(job_id, None)
                continue
            node_id = inst.get("_node_id", "")
            if node_id not in gpu_by_node:
                gpu_by_node[node_id] = await asyncio.to_thread(get_node_gpu_stats, _get_node_by_id(node_id))
            monitored = True
            if not _job_gpu_activity_stalled(job_id, job, gpu_by_node.get(node_id), now=now):
                continue
            await _restart_gpu_stalled_job(job_id, job, inst, now=now)
        if monitored:
            save_jobs()


async def _remote_prompt_adoption_watcher():
    """Periodically recover remote prompts that survived a local restart."""
    while True:
        await asyncio.sleep(8)
        for inst in _get_generation_instances():
            try:
                remote_queue = _get_instance_queue_counts(inst.get("url", ""))
                _adopt_untracked_remote_prompts(inst, remote_queue)
            except Exception as e:
                add_log("warn", "queue", f"远端任务找回检查失败: {inst.get('name', '')}", details=str(e)[:200])


async def _apns_outbox_worker():
    """Deliver durable push rows without blocking generation or API requests."""
    while True:
        try:
            await asyncio.to_thread(dispatch_due_notifications, AUTH_DB)
        except Exception as exc:
            add_log("warn", "push", "APNs outbox delivery failed", details=str(exc)[:300])
        await asyncio.sleep(5)



@asynccontextmanager
async def lifespan(app: FastAPI):
    global _inst_mgr, _job_runner, _app_loop
    _app_loop = asyncio.get_running_loop()
    _load_recent_logs()
    _load_cancelled_remote_prompts()
    load_jobs()
    load_history()
    os.makedirs(HISTORY_DIR, exist_ok=True)
    _load_system_settings()
    _init_gen_db()
    os.makedirs(WORKFLOW_DIR, exist_ok=True)
    _refresh_instance_state()
    _inst_mgr = InstanceManager(_get_generation_instances)
    _inst_mgr._get_node_by_id = _get_node_by_id
    _inst_mgr._run_instance_action = _run_instance_action
    _inst_mgr._has_active_jobs = _has_active_instance_job
    _inst_mgr._last_active = _instance_last_active
    _inst_mgr._start_grace = _instance_start_grace
    _inst_mgr._idle_timeout_provider = _idle_timeout_for_instance
    _inst_mgr._service_active_checker = _managed_service_active
    _job_runner = JobRunner(
        inst_mgr=_inst_mgr,
        jobs=jobs,
        history=history,
        broadcast_fn=broadcast,
        add_log_fn=add_log,
        save_jobs_fn=save_jobs,
        save_history_fn=save_history,
        make_thumbnail_fn=make_thumbnail,
        get_image_size_fn=get_image_size,
        comfyui_up_fn=comfyui_up,
        comfyui_get_fn=comfyui_get,
        download_images_fn=_download_remote_images_sync,
        vllm_running_fn=vllm_running,
        stop_vllm_fn=stop_vllm,
        start_vllm_fn=start_vllm,
        get_node_by_id_fn=_get_node_by_id,
        run_instance_action_fn=_managed_instance_action,
        instance_semas=_instance_semas,
        instance_group=_instance_group,
        instance_last_active=_instance_last_active,
        output_dir=OUTPUT_DIR,
        history_dir=HISTORY_DIR,
        get_enabled_instances_fn=_get_generation_instances,
        insert_gen_fn=_insert_generation,
        protection_check_fn=_schedule_image_protection,
        prepare_workflow_resource_fn=_prepare_tts_workflow_service,
        input_dir=COMFYUI_INPUT,
        comfyui_post_fn=comfyui_post,
        prepare_instance_memory_fn=_prepare_h3_memory_for_workflow,
    )
    # Start a single generation dispatcher so A/B never generate at the same time.
    _background_tasks.extend(_start_queue_workers())
    _inst_mgr.start_background_tasks()
    _background_tasks.append(asyncio.create_task(_stuck_job_watcher()))
    _background_tasks.append(asyncio.create_task(_gpu_stall_watcher()))
    _background_tasks.append(asyncio.create_task(_remote_prompt_adoption_watcher()))
    _background_tasks.append(asyncio.create_task(_tts_service_idle_watcher()))
    _background_tasks.append(asyncio.create_task(_apns_outbox_worker()))
    _resume_pending_image_protection_checks()
    _resume_persisted_generation_jobs()
    try:
        yield
    finally:
        save_jobs()
        for task in list(_background_tasks):
            try:
                task.cancel()
            except Exception:
                pass
        if _background_tasks:
            try:
                await asyncio.wait(_background_tasks, timeout=5)
            except Exception:
                pass
        _background_tasks.clear()
        if _inst_mgr:
            stop_loops = getattr(_inst_mgr, "stop_background_loops", None)
            if callable(stop_loops):
                try:
                    stop_loops()
                except Exception:
                    pass

app = FastAPI(title="Ez ComfyUI Showcase", version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def _csrf_cookie_guard(request: Request, call_next):
    if request.method.upper() not in _UNSAFE_HTTP_METHODS:
        return await call_next(request)
    path = request.url.path
    if path in ("/auth/login", "/auth/register"):
        return await call_next(request)
    # The bootstrap exchange is intentionally public: the one-time fragment is
    # the credential, and an Agent normally has no browser CSRF cookie.
    if path == "/api/agent/exchange":
        return await call_next(request)
    if not (path.startswith("/api/") or path.startswith("/auth/")):
        return await call_next(request)
    # Bearer API keys are not browser cookies and therefore do not participate
    # in the cookie-based CSRF protocol.
    if _request_uses_api_key(request):
        return await call_next(request)
    if not request.cookies.get(AUTH_COOKIE_NAME):
        return await call_next(request)
    if not _csrf_token_valid(request):
        return JSONResponse({"detail": "CSRF token missing or invalid"}, status_code=403)
    return await call_next(request)


@app.post("/api/nodes/{nid}/connect")
def _api_node_connect(nid: str, current_user: dict = Depends(require_admin)):
    _connected_nodes[nid] = True
    return {"ok": True}

@app.post("/api/nodes/{nid}/disconnect")
def _api_node_disconnect(nid: str, current_user: dict = Depends(require_admin)):
    _connected_nodes[nid] = False
    return {"ok": True}

def _can_view_log_entry(entry: dict, current_user: dict) -> bool:
    if _is_admin_user(current_user):
        return True
    entry_user_id = str(entry.get("user_id") or "")
    if entry_user_id and entry_user_id == str(current_user.get("id") or ""):
        return True
    log_job_suffix = str(entry.get("job_id") or "")
    if not log_job_suffix:
        return False
    for jid, job in jobs.items():
        if str(jid).endswith(log_job_suffix) and _can_access_job(job, current_user):
            return True
    return False


@app.get("/api/logs")
def api_logs(limit: int = _MAX_LOG, current_user: dict = Depends(get_current_user)):
    _trim_log_buffer()
    _log_buffer[:] = [entry for entry in _log_buffer if not _is_non_actionable_thumbnail_log(entry)]
    _persist_log_buffer()
    safe_limit = max(1, min(int(limit or _MAX_LOG), _MAX_LOG))
    visible = [entry for entry in _log_buffer if _can_view_log_entry(entry, current_user)]
    return list(visible[-safe_limit:])
static_dir = Path(__file__).parent / "static"
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


# ══════════════════════════════════════════════════════════════════════════
#  GPU / Service helpers
# ══════════════════════════════════════════════════════════════════════════

_NVIDIA_NA_VALUES = {"[N/A]", "[N/A ]", "N/A", ""}


def _gpu_float(value: str | int | float | None) -> float:
    text = str(value if value is not None else "").strip()
    if text in _NVIDIA_NA_VALUES:
        return 0.0
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def _parse_gpu_process_memory_used(out: str) -> int:
    total = 0
    for line in (out or "").strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        used = _gpu_float(parts[1])
        if used > 0:
            total += int(round(used))
    return total


def _query_local_gpu_process_memory_used() -> int:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,used_memory,name,process_name",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        )
        return _parse_gpu_process_memory_used(out)
    except Exception:
        return 0


def get_gpu_stats() -> dict:
    """Return GPU memory/util/temp.  GB10 unified memory → /proc/meminfo.  Cached 3 s."""
    now = time.time()
    if gpu_cache["data"] and now - gpu_cache["ts"] < 3:
        return gpu_cache["data"]

    temp, util = 0, 0
    mem_used_mb, mem_total_mb = 0, 1
    system_used_mb, system_total_mb = 0, 0
    source = ""

    # nvidia-smi for temp + util
    try:
        out = subprocess.check_output(
            ["nvidia-smi",
             "--query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu",
             "--format=csv,noheader,nounits"],
            text=True, timeout=5,
        ).strip()
        parts = [x.strip() for x in out.split(",")]
        raw_used, raw_total = parts[0], parts[1]
        temp = int(_gpu_float(parts[2]))
        util = int(_gpu_float(parts[3]))
        mem_used_mb = _gpu_float(raw_used)
        mem_total_mb = _gpu_float(raw_total) or mem_total_mb
        if mem_total_mb > 1:
            source = "nvidia-smi"
    except Exception:
        pass

    if mem_total_mb <= 1:
        try:
            out = subprocess.check_output(
                ["sh", "-lc", "command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu --format=csv,noheader,nounits | head -n 1"],
                text=True, timeout=5,
            ).strip()
            if out:
                parts = [x.strip() for x in out.split(",")]
                raw_used, raw_total = parts[0], parts[1]
                temp = int(_gpu_float(parts[2])) or temp
                util = int(_gpu_float(parts[3])) or util
                mem_used_mb = _gpu_float(raw_used) or mem_used_mb
                mem_total_mb = _gpu_float(raw_total) or mem_total_mb
                if mem_total_mb > 1:
                    source = "nvidia-smi"
        except Exception:
            pass

    if mem_total_mb <= 1:
        process_used_mb = _query_local_gpu_process_memory_used()
        try:
            mi = Path("/proc/meminfo").read_text()
            total_kb = int(re.search(r"MemTotal:\s+(\d+)", mi).group(1))
            avail_kb = int(re.search(r"MemAvailable:\s+(\d+)", mi).group(1))
            system_total_mb = total_kb / 1024
            system_used_mb = (total_kb - avail_kb) / 1024
            mem_total_mb = system_total_mb
            if process_used_mb > 0:
                mem_used_mb = process_used_mb
                source = "process-sum"
            else:
                mem_used_mb = system_used_mb
                source = "meminfo"
        except Exception:
            pass

    if mem_used_mb == 0 and mem_total_mb <= 1:
        try:
            mem_total_mb = float(os.environ.get("EZ_GPU_TOTAL_MB", "0") or 0)
            mem_used_mb = float(os.environ.get("EZ_GPU_USED_MB", "0") or 0)
            temp = temp or int(float(os.environ.get("EZ_GPU_TEMP_C", "0") or 0))
            util = util or int(float(os.environ.get("EZ_GPU_UTIL_PCT", "0") or 0))
            source = "env" if mem_total_mb else source
        except Exception:
            pass

    pct = round(mem_used_mb / mem_total_mb * 100, 1) if mem_total_mb else 0
    data = {
        "vram_used_mb": round(mem_used_mb),
        "vram_total_mb": round(mem_total_mb),
        "vram_pct": pct,
        "temp_c": temp,
        "util_pct": util,
        "memory_source": source,
        "system_used_mb": round(system_used_mb),
        "system_total_mb": round(system_total_mb),
    }
    gpu_cache["ts"] = now
    gpu_cache["data"] = data
    return data


def _empty_gpu_stats(message: str = "", detail: str = "") -> dict:
    return {
        "vram_used_mb": 0,
        "vram_total_mb": 0,
        "vram_pct": 0,
        "temp_c": 0,
        "util_pct": 0,
        "memory_source": "",
        "system_used_mb": 0,
        "system_total_mb": 0,
        "message": message,
        "detail": detail,
    }


def _gpu_stats_has_vram(data: dict | None) -> bool:
    try:
        return float((data or {}).get("vram_total_mb") or 0) > 0
    except (TypeError, ValueError):
        return False


def _node_gpu_cache_record(data: dict, now: float, previous: dict | None = None) -> dict:
    record = {"ts": now, "data": data}
    if _gpu_stats_has_vram(data) and not data.get("stale"):
        record["good_data"] = dict(data)
        record["good_ts"] = now
    elif previous:
        if previous.get("good_data"):
            record["good_data"] = dict(previous["good_data"])
            record["good_ts"] = float(previous.get("good_ts") or previous.get("ts") or now)
        elif _gpu_stats_has_vram(previous.get("data")):
            record["good_data"] = dict(previous["data"])
            record["good_ts"] = float(previous.get("ts") or now)
    return record


def _cached_stale_gpu_stats(cached: dict | None, failed: dict, now: float) -> dict | None:
    if not cached:
        return None
    good = cached.get("good_data")
    good_ts = float(cached.get("good_ts") or 0)
    if not good and _gpu_stats_has_vram(cached.get("data")):
        good = cached.get("data")
        good_ts = float(cached.get("ts") or 0)
    if not good or not _gpu_stats_has_vram(good):
        return None
    age = max(0.0, now - good_ts)
    if age > NODE_GPU_STALE_TTL:
        return None
    data = dict(good)
    data["message"] = "VRAM 使用缓存值"
    data["detail"] = str((failed or {}).get("detail") or (failed or {}).get("message") or "")[:240]
    data["stale"] = True
    data["stale_age_sec"] = int(round(age))
    return data


def _parse_nvidia_smi_stats(out: str) -> dict:
    line = (out or "").strip().splitlines()[0] if (out or "").strip() else ""
    if not line:
        return _empty_gpu_stats("VRAM 未上报")
    parts = [x.strip() for x in line.split(",")]
    if len(parts) < 4:
        return _empty_gpu_stats("VRAM 未上报")
    raw_used, raw_total, raw_temp, raw_util = parts[:4]
    used = _gpu_float(raw_used)
    total = _gpu_float(raw_total)
    temp = int(_gpu_float(raw_temp))
    util = int(_gpu_float(raw_util))
    pct = round(used / total * 100, 1) if total else 0
    return {
        "vram_used_mb": round(used),
        "vram_total_mb": round(total),
        "vram_pct": pct,
        "temp_c": temp,
        "util_pct": util,
        "memory_source": "nvidia-smi" if total else "",
        "system_used_mb": 0,
        "system_total_mb": 0,
        "message": "",
        "detail": "",
    }


def _build_ssh_command(node: dict, remote_args: list[str]) -> list[str]:
    ssh = _resolve_ssh_config(node.get("ssh_config", {}))
    if ssh.get("auth") == "password" and ssh.get("password"):
        cmd = [
            "sshpass", "-p", ssh["password"], "ssh",
            "-p", str(ssh.get("port", 22)),
            f"{ssh.get('user', 'root')}@{node['host']}",
        ]
    else:
        cmd = ["ssh", "-p", str(ssh.get("port", 22)),
               f"{ssh.get('user', 'root')}@{node['host']}"]
    return cmd + remote_args


def _run_node_command(
    node: dict,
    command: list[str],
    *,
    timeout: float = 30,
) -> subprocess.CompletedProcess:
    if node.get("connection", "local") == "remote-ssh":
        command = _build_ssh_command(node, command)
        env = None
    else:
        env = {
            **os.environ,
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
            "XDG_RUNTIME_DIR": "/run/user/1000",
        }
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def _run_node_command_with_retry(
    node: dict,
    command: list[str],
    *,
    timeout: float = 30,
    attempts: int = 3,
) -> subprocess.CompletedProcess:
    """Retry only transient SSH transport failures, never command failures."""
    last_result: subprocess.CompletedProcess | None = None
    for attempt in range(max(1, attempts)):
        last_result = _run_node_command(node, command, timeout=timeout)
        detail = f"{last_result.stderr or ''}\n{last_result.stdout or ''}".lower()
        transport_failure = node.get("connection") == "remote-ssh" and (
            last_result.returncode == 255
            or "connection reset" in detail
            or "connection closed" in detail
            or "kex_exchange_identification" in detail
        )
        if not transport_failure or attempt + 1 >= max(1, attempts):
            return last_result
        time.sleep(0.5 * (attempt + 1))
    assert last_result is not None
    return last_result


def _tts_service_spec(workflow_name: str) -> dict | None:
    return TTS_ON_DEMAND_SERVICES.get(os.path.basename(str(workflow_name or "")))


def _tts_service_key(node: dict, service: str) -> tuple[str, str]:
    node_key = str(node.get("id") or node.get("host") or "local")
    return node_key, service


def _tts_health_payload(node: dict, spec: dict) -> dict | None:
    host = "127.0.0.1" if node.get("connection", "local") == "local" else str(node.get("host") or "").strip()
    if not host:
        return None
    try:
        with urllib.request.urlopen(
            f"http://{host}:{int(spec['port'])}/health",
            timeout=3,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        return payload
    except Exception:
        return None


def _tts_health_ready(payload: dict | None, spec: dict) -> bool:
    if not isinstance(payload, dict) or not payload.get("ok"):
        return False
    if spec["engine"] not in payload.get("engines", []):
        return False
    return not spec.get("require_model_complete") or payload.get("model_complete") is True


def _node_service_active(node: dict, service: str) -> bool:
    try:
        result = _run_node_command(
            node,
            ["systemctl", "--user", "is-active", service],
            timeout=10,
        )
        return result.returncode == 0 and result.stdout.strip() == "active"
    except Exception:
        return False


def _start_tts_workflow_service_sync(workflow_name: str, instance: dict) -> None:
    spec = _tts_service_spec(workflow_name)
    if not spec:
        return
    node = _get_node_by_id(str(instance.get("_node_id") or ""))
    if not node:
        raise RuntimeError(f"{spec['label']} TTS 服务启动失败：找不到任务节点")

    service = str(spec["service"])
    if _tts_health_ready(_tts_health_payload(node, spec), spec):
        _tts_service_last_active[_tts_service_key(node, service)] = time.time()
        return
    start_result = _run_node_command_with_retry(
        node,
        ["systemctl", "--user", "start", service],
        timeout=30,
    )
    if start_result.returncode != 0:
        detail = (start_result.stderr or start_result.stdout or "systemctl start failed").strip()
        raise RuntimeError(f"{spec['label']} TTS 服务启动失败：{detail[:220]}")

    health_url = f"http://127.0.0.1:{int(spec['port'])}/health"
    deadline = time.time() + TTS_SERVICE_START_TIMEOUT
    last_detail = ""
    while time.time() < deadline:
        try:
            payload = _tts_health_payload(node, spec)
            if _tts_health_ready(payload, spec):
                _tts_service_last_active[_tts_service_key(node, service)] = time.time()
                add_log(
                    "info",
                    "tts-service",
                    f"{spec['label']} TTS 服务已就绪 ({spec['port']})",
                )
                return
            health_result = _run_node_command(
                node,
                ["curl", "-fsS", "--max-time", "3", health_url],
                timeout=8,
            )
            last_detail = (health_result.stderr or health_result.stdout or "").strip()
        except Exception as exc:
            last_detail = str(exc)
        time.sleep(1)

    try:
        status_result = _run_node_command(
            node,
            ["systemctl", "--user", "status", service, "--no-pager", "--lines=8"],
            timeout=10,
        )
        status_detail = (status_result.stdout or status_result.stderr or "").strip()
    except Exception as exc:
        status_detail = str(exc)
    detail = status_detail or last_detail or "health check timed out"
    raise RuntimeError(f"{spec['label']} TTS 服务启动后未就绪：{detail[-300:]}")


async def _prepare_tts_workflow_service(workflow_name: str, instance: dict) -> None:
    if not _tts_service_spec(workflow_name):
        return
    await asyncio.to_thread(_start_tts_workflow_service_sync, workflow_name, instance)


def _tts_service_has_active_job(service: str) -> bool:
    active_statuses = {
        "dispatching",
        "queued",
        "starting_comfyui",
        "preparing",
        "submitting",
        "generating",
        "downloading",
        "checking",
    }
    for job in jobs.values():
        spec = _tts_service_spec(str(job.get("workflow") or ""))
        if spec and spec["service"] == service and job.get("status") in active_statuses:
            return True
    return False


async def _tts_service_idle_watcher() -> None:
    checked_keys: set[tuple[str, str]] = set()
    while True:
        now = time.time()
        nodes = {
            str(inst.get("_node_id") or ""): _get_node_by_id(str(inst.get("_node_id") or ""))
            for inst in _get_generation_instances()
        }
        for node in (item for item in nodes.values() if item):
            for spec in TTS_ON_DEMAND_SERVICES.values():
                service = str(spec["service"])
                key = _tts_service_key(node, service)
                if key not in checked_keys:
                    checked_keys.add(key)
                    if await asyncio.to_thread(_node_service_active, node, service):
                        _tts_service_last_active.setdefault(key, now)

        for key, last_active in list(_tts_service_last_active.items()):
            node_key, service = key
            if _tts_service_has_active_job(service):
                _tts_service_last_active[key] = now
                continue
            if now - last_active < TTS_SERVICE_IDLE_TIMEOUT:
                continue
            node = next(
                (
                    item for item in nodes.values()
                    if item and str(item.get("id") or item.get("host") or "local") == node_key
                ),
                None,
            )
            if not node:
                continue
            try:
                result = await asyncio.to_thread(
                    _run_node_command,
                    node,
                    ["systemctl", "--user", "stop", service],
                    timeout=30,
                )
                if result.returncode == 0:
                    _tts_service_last_active.pop(key, None)
                    label = next(
                        (
                            item["label"]
                            for item in TTS_ON_DEMAND_SERVICES.values()
                            if item["service"] == service
                        ),
                        service,
                    )
                    add_log("info", "tts-service", f"{label} TTS 服务空闲回收")
            except Exception as exc:
                add_log("warn", "tts-service", f"{service} 空闲回收失败", details=str(exc)[:220])
        await asyncio.sleep(30)


def _parse_meminfo_stats(out: str, base: dict | None = None, process_used_mb: int = 0) -> dict:
    base = dict(base or _empty_gpu_stats())
    try:
        total = re.search(r"MemTotal:\s+(\d+)", out or "")
        avail = re.search(r"MemAvailable:\s+(\d+)", out or "")
        if not total or not avail:
            return base
        total_mb = int(total.group(1)) / 1024
        system_used_mb = total_mb - (int(avail.group(1)) / 1024)
        used_mb = float(process_used_mb or 0) or system_used_mb
        pct = round(used_mb / total_mb * 100, 1) if total_mb else 0
        base.update({
            "vram_used_mb": round(used_mb),
            "vram_total_mb": round(total_mb),
            "vram_pct": pct,
            "memory_source": "process-sum" if process_used_mb else "meminfo",
            "system_used_mb": round(system_used_mb),
            "system_total_mb": round(total_mb),
            "message": "",
        })
    except Exception:
        pass
    return base


def _run_remote_gpu_query(node: dict) -> dict:
    cmd = _build_ssh_command(node, [
        "nvidia-smi",
        "--query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu",
        "--format=csv,noheader,nounits",
    ])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
    if r.returncode != 0:
        return _empty_gpu_stats("VRAM 暂不可用", (r.stderr or "VRAM 未获取到").strip()[:240])
    data = _parse_nvidia_smi_stats(r.stdout)
    if data.get("vram_total_mb", 0) > 0:
        return data
    proc_cmd = _build_ssh_command(node, [
        "nvidia-smi",
        "--query-compute-apps=pid,used_memory,name,process_name",
        "--format=csv,noheader,nounits",
    ])
    proc = subprocess.run(proc_cmd, capture_output=True, text=True, timeout=8)
    process_used_mb = _parse_gpu_process_memory_used(proc.stdout) if proc.returncode == 0 else 0
    mem_cmd = _build_ssh_command(node, ["cat", "/proc/meminfo"])
    mem = subprocess.run(mem_cmd, capture_output=True, text=True, timeout=8)
    if mem.returncode == 0:
        return _parse_meminfo_stats(mem.stdout, data, process_used_mb=process_used_mb)
    data["message"] = data.get("message") or "VRAM 暂不可用"
    data["detail"] = (mem.stderr or data.get("detail") or "VRAM 未获取到").strip()[:240]
    return data


def get_node_gpu_stats(node: dict | None) -> dict:
    if not node:
        return _empty_gpu_stats("设备不存在")
    conn = node.get("connection", "local")
    if conn == "local":
        data = dict(get_gpu_stats())
        data.setdefault("message", "")
        return data
    if conn != "remote-ssh":
        return _empty_gpu_stats("该设备暂不支持 VRAM 查询")

    now = time.time()
    key = node.get("id") or node.get("host") or ""
    cached = node_gpu_cache.get(key)
    if cached and now - cached.get("ts", 0) < NODE_GPU_CACHE_TTL:
        return cached["data"]
    try:
        data = _run_remote_gpu_query(node)
    except Exception as e:
        data = _empty_gpu_stats("VRAM 暂不可用", str(e)[:240])
    if not _gpu_stats_has_vram(data):
        stale = _cached_stale_gpu_stats(cached, data, now)
        if stale:
            node_gpu_cache[key] = _node_gpu_cache_record(stale, now, cached)
            return stale
    node_gpu_cache[key] = _node_gpu_cache_record(data, now, cached)
    return data


def _select_status_node_id(instances: list[dict], target_node_id: str = "", target_instance: str = "") -> str:
    visible_node_ids = {inst.get("_node_id", "") for inst in instances}
    if target_node_id and target_node_id in visible_node_ids:
        return target_node_id
    if target_instance:
        for inst in instances:
            if inst.get("name") == target_instance:
                return inst.get("_node_id", "")
    return instances[0].get("_node_id", "") if instances else ""


def _gpu_stats_for_status_node(instances: list[dict], target_node_id: str = "", target_instance: str = "") -> dict[str, dict]:
    node_id = _select_status_node_id(instances, target_node_id, target_instance)
    if not node_id:
        return {}
    return {node_id: get_node_gpu_stats(_get_node_by_id(node_id))}


def _parse_gpu_processes(out: str) -> list[dict]:
    """Parse the small, safe subset of nvidia-smi process telemetry we expose."""
    processes = []
    for line in (out or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        try:
            mem_mb = int(float(parts[1]))
        except (TypeError, ValueError):
            continue
        processes.append({
            "pid": int(parts[0]),
            "mem_mb": max(0, mem_mb),
            "name": parts[2],
            "process": parts[3],
        })
    return processes


def _run_node_shell_script(node: dict, script: str, *, timeout: float = 10) -> subprocess.CompletedProcess:
    """Run one quoted shell script on a node without SSH argument splitting."""
    if node.get("connection", "local") == "remote-ssh":
        return _run_node_command(node, [f"sh -lc {shlex.quote(script)}"], timeout=timeout)
    return _run_node_command(node, ["sh", "-lc", script], timeout=timeout)


def _read_process_cgroups(node: dict, pids: list[int]) -> dict[int, str]:
    """Read cgroups without returning command lines or other process secrets."""
    safe_pids = [int(pid) for pid in pids if str(pid).isdigit()]
    if not safe_pids:
        return {}
    if node.get("connection", "local") == "local":
        result = {}
        for pid in safe_pids:
            try:
                result[pid] = Path(f"/proc/{pid}/cgroup").read_text("utf-8", errors="replace")
            except Exception:
                continue
        return result

    # PIDs originate from nvidia-smi and are revalidated above.  Keep the remote
    # command narrow: it emits only cgroup paths, never an argv or environment.
    script = "for pid in " + " ".join(str(pid) for pid in safe_pids) + "; do " \
        "printf '%s\\t' \"$pid\"; tr '\\n' ';' < \"/proc/$pid/cgroup\" 2>/dev/null; printf '\\n'; done"
    try:
        response = _run_node_shell_script(node, script, timeout=10)
    except Exception:
        return {}
    if response.returncode != 0:
        return {}
    result = {}
    for line in (response.stdout or "").splitlines():
        pid_text, sep, cgroup = line.partition("\t")
        if sep and pid_text.isdigit():
            result[int(pid_text)] = cgroup
    return result


def _model_process_pids(node: dict, processes: list[dict], model: str) -> set[int]:
    """Return only PIDs whose argv contains the configured model/alias.

    The shell test intentionally returns PIDs only.  Process command lines may
    contain service credentials, so they must not enter a response, cache, or log.
    """
    model = str(model or "").strip()
    if not model:
        return set()
    candidates = []
    for process in processes:
        text = f"{process.get('name') or ''} {process.get('process') or ''}".lower()
        if any(token in text for token in ("llama", "vllm", "sglang")):
            candidates.append(int(process["pid"]))
    if not candidates:
        return set()
    if node.get("connection", "local") == "local":
        matched = set()
        for pid in candidates:
            try:
                command_line = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            except Exception:
                continue
            if model in command_line:
                matched.add(pid)
        return matched

    script = "needle=" + shlex.quote(model) + "; for pid in " + " ".join(str(pid) for pid in candidates) + "; do " \
        "if tr '\\000' ' ' < \"/proc/$pid/cmdline\" 2>/dev/null | grep -F -q -- \"$needle\"; then printf '%s\\n' \"$pid\"; fi; done"
    try:
        response = _run_node_shell_script(node, script, timeout=10)
    except Exception:
        return set()
    if response.returncode != 0:
        return set()
    return {int(line.strip()) for line in (response.stdout or "").splitlines() if line.strip().isdigit()}


def _node_tts_service_states(node: dict) -> dict[str, bool]:
    services = sorted({str(spec["service"]) for spec in TTS_ON_DEMAND_SERVICES.values()})
    if not services:
        return {}
    if node.get("connection", "local") == "local":
        return {service: _node_service_active(node, service) for service in services}
    script = "for svc in " + " ".join(shlex.quote(service) for service in services) + "; do " \
        "printf '%s\\t' \"$svc\"; systemctl --user is-active \"$svc\" 2>/dev/null || true; done"
    try:
        response = _run_node_shell_script(node, script, timeout=10)
    except Exception:
        return {}
    if response.returncode != 0:
        return {}
    states = {service: False for service in services}
    for line in (response.stdout or "").splitlines():
        service, sep, state = line.partition("\t")
        if sep and service in states:
            states[service] = state.strip() == "active"
    return states


def _resource_owner_from_cgroup(cgroup: str, instance_names: set[str]) -> tuple[str, str]:
    cgroup = str(cgroup or "")
    for name in instance_names:
        if f"comfyui-{name.lower()}.service" in cgroup:
            return "instance", name
    for spec in TTS_ON_DEMAND_SERVICES.values():
        service = str(spec["service"])
        if service in cgroup:
            return "audio", service
    return "", ""


def _get_node_resource_telemetry(node: dict | None, instance_names: set[str], llm_model: str = "") -> dict:
    """Sample per-process GPU use and service state for one actual compute node.

    Node-level GPU totals are intentionally kept separate from this result.  A
    resource card receives memory only after the process can be attributed to its
    systemd service (or, for LLM, its loaded model alias).
    """
    if not node:
        return {"processes": [], "instance_vram_mb": {}, "audio_vram_mb": {}, "audio_services": {}, "llm_vram_mb": None, "llm_pids": [], "message": "设备不存在"}
    key = str(node.get("id") or node.get("host") or "")
    fingerprint = "|".join(sorted(instance_names)) + "|" + str(llm_model or "")
    now = time.time()
    cached = node_resource_telemetry_cache.get(key)
    if cached and cached.get("fingerprint") == fingerprint and now - float(cached.get("ts") or 0) < RESOURCE_TELEMETRY_CACHE_TTL:
        return dict(cached.get("data") or {})

    result = {
        "processes": [], "instance_vram_mb": {}, "audio_vram_mb": {}, "audio_services": {},
        "llm_vram_mb": None, "llm_pids": [], "message": "",
    }
    try:
        response = _run_node_command(
            node,
            [
                "nvidia-smi", "--query-compute-apps=pid,used_memory,name,process_name",
                "--format=csv,noheader,nounits",
            ],
            timeout=10,
        )
    except Exception:
        response = None
    if not response or response.returncode != 0:
        result["message"] = "进程显存暂不可用"
        node_resource_telemetry_cache[key] = {"ts": now, "fingerprint": fingerprint, "data": dict(result)}
        return result

    processes = _parse_gpu_processes(response.stdout)
    cgroups = _read_process_cgroups(node, [item["pid"] for item in processes])
    llm_pids = _model_process_pids(node, processes, llm_model)
    for process in processes:
        owner_type, owner_id = _resource_owner_from_cgroup(cgroups.get(int(process["pid"]), ""), instance_names)
        safe_process = dict(process)
        if owner_type:
            safe_process["owner_type"] = owner_type
            safe_process["owner_id"] = owner_id
            if owner_type == "instance":
                result["instance_vram_mb"][owner_id] = int(result["instance_vram_mb"].get(owner_id) or 0) + int(process["mem_mb"])
            else:
                result["audio_vram_mb"][owner_id] = int(result["audio_vram_mb"].get(owner_id) or 0) + int(process["mem_mb"])
        if int(process["pid"]) in llm_pids:
            safe_process["llm_model_match"] = True
        result["processes"].append(safe_process)
    if llm_pids:
        result["llm_pids"] = sorted(llm_pids)
        result["llm_vram_mb"] = sum(
            int(item["mem_mb"]) for item in processes if int(item["pid"]) in llm_pids
        )
    result["audio_services"] = _node_tts_service_states(node)
    node_resource_telemetry_cache[key] = {"ts": now, "fingerprint": fingerprint, "data": dict(result)}
    return result


def _active_llm_resource_config() -> dict:
    """Get the active profile without returning its API key to a client."""
    raw = _load_system_settings_raw()
    fallback = raw.get("llm_api") if isinstance(raw.get("llm_api"), dict) else {}
    profiles = _normalize_llm_api_profiles(raw.get("llm_api_profiles"), fallback)
    active_id = str(raw.get("active_llm_api_profile") or "").strip()
    profile = next((item for item in profiles if item.get("id") == active_id), None)
    if profile is None:
        profile = dict(fallback)
        profile.setdefault("id", "default")
        profile.setdefault("name", "默认 LLM API")
    return {
        "profile_id": str(profile.get("id") or "default"),
        "profile_name": str(profile.get("name") or "默认 LLM API"),
        "enabled": profile.get("enabled", True) is not False,
        "base_url": str(profile.get("base_url") or "").strip().rstrip("/"),
        "model": str(profile.get("model") or "").strip(),
        "api_key": str(profile.get("api_key") or "").strip(),
    }


def _safe_llm_probe_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in {401, 403}:
            return "鉴权失败"
        return f"端点返回 HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return "端点不可达"
    if isinstance(exc, TimeoutError):
        return "检查超时"
    return "检查失败"


def _probe_active_llm_resource() -> dict:
    """Check the configured OpenAI-compatible endpoint without generating text."""
    cfg = _active_llm_resource_config()
    fingerprint = "|".join(str(cfg.get(key) or "") for key in ("profile_id", "enabled", "base_url", "model", "api_key"))
    now = time.time()
    cached = llm_resource_telemetry_cache
    if cached.get("data") and cached.get("fingerprint") == fingerprint and now - float(cached.get("ts") or 0) < LLM_RESOURCE_TELEMETRY_CACHE_TTL:
        return dict(cached["data"])

    data = {
        "profile_id": cfg["profile_id"], "profile_name": cfg["profile_name"],
        "base_url": cfg["base_url"], "model": cfg["model"], "configured": False,
        "reachable": False, "model_loaded": False, "state_text": "未配置", "models": [],
    }
    if not cfg["enabled"]:
        data["state_text"] = "已停用"
    elif not cfg["base_url"] or not cfg["model"]:
        data["state_text"] = "未配置"
    else:
        data["configured"] = True
        endpoint = f"{cfg['base_url']}/v1/models"
        headers = {"Accept": "application/json"}
        if cfg["api_key"]:
            headers["Authorization"] = f"Bearer {cfg['api_key']}"
        try:
            request = urllib.request.Request(endpoint, headers=headers, method="GET")
            with urllib.request.urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
            models = [str(item.get("id") or "") for item in (payload.get("data") or []) if isinstance(item, dict)]
            data["models"] = models
            data["reachable"] = True
            data["model_loaded"] = cfg["model"] in models
            data["state_text"] = "已加载" if data["model_loaded"] else "端点可用，模型未加载"
        except Exception as exc:
            data["state_text"] = _safe_llm_probe_error(exc)
    llm_resource_telemetry_cache.update({"ts": now, "fingerprint": fingerprint, "data": dict(data)})
    return data


def _collect_resource_zone_telemetry(instances: list[dict]) -> dict:
    llm = dict(_probe_active_llm_resource())
    # /v1/models only proves that the resident model is loaded. The request
    # counter is sampled separately so prompt/vision calls are visible without
    # waiting for the probe cache to expire.
    llm.update(llm_activity_snapshot())
    by_node: dict[str, set[str]] = {}
    for instance in instances:
        node_id = str(instance.get("node_id") or instance.get("_node_id") or "")
        name = str(instance.get("name") or "")
        if node_id and name:
            by_node.setdefault(node_id, set()).add(name)
    node_data = {}
    for node_id, names in by_node.items():
        node_data[node_id] = _get_node_resource_telemetry(
            _get_node_by_id(node_id), names, str(llm.get("model") or "")
        )
    return {"llm": llm, "nodes": node_data}


def comfyui_up(base_url: str = None) -> bool:
    try:
        with urllib.request.urlopen(f"{(base_url or COMFYUI_URL)}/system_stats", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def comfyui_pid() -> int | None:
    try:
        out = subprocess.check_output(
            ["pgrep", "-f", r"ComfyUI/main\.py"], text=True, timeout=3
        ).strip()
        return int(out.split()[0]) if out else None
    except Exception:
        return None


def start_comfyui():
    script = f"""
cd {COMFYUI_DIR}
export LD_LIBRARY_PATH="{COMFYUI_DIR}/venv/lib/python3.12/site-packages/torch/lib"
export PYTHONWARNINGS="ignore" CM_SKIP_UPDATE=True USE_CUDNN=0
export TORCH_CUDNN_V8_API_ENABLED=0 TORCH_CUDNN_V9_API_ENABLED=0
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True" CUDA_MODULE_LOADING=LAZY
nohup {COMFYUI_DIR}/venv/bin/python3 {COMFYUI_DIR}/ComfyUI/main.py \\
    --listen 0.0.0.0 --port 8190 --preview-method none \\
    --use-pytorch-cross-attention --lowvram --disable-smart-memory \\
    --output-directory {OUTPUT_DIR} > /tmp/comfyui.log 2>&1 &
"""
    subprocess.run(["bash", "-c", script], capture_output=True, timeout=5)


def stop_comfyui():
    pid = comfyui_pid()
    if pid:
        try:
            os.kill(pid, 15)  # SIGTERM
        except ProcessLookupError:
            pass


def _legacy_vllm_management_enabled() -> bool:
    return str(os.environ.get(LEGACY_VLLM_MANAGEMENT_ENV, "")).strip().lower() in {"1", "true", "yes", "on"}


def vllm_running() -> bool:
    if not _legacy_vllm_management_enabled():
        return False
    try:
        out = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", VLLM_CONTAINER],
            capture_output=True, text=True, timeout=5,
        )
        return "true" in out.stdout.lower()
    except Exception:
        return False


def stop_vllm():
    if not _legacy_vllm_management_enabled():
        return False
    subprocess.run(["docker", "stop", VLLM_CONTAINER], capture_output=True, timeout=60)
    return True


def start_vllm():
    if not _legacy_vllm_management_enabled():
        return False
    subprocess.Popen(["docker", "start", VLLM_CONTAINER],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def _generation_resource_is_contended() -> bool:
    """Treat any active generation as DGX resource pressure for VLM routing."""
    return any(
        isinstance(job, dict)
        and str(job.get("status") or "") in (ACTIVE_JOB_STATUSES - {"queued"})
        for job in jobs.values()
    )


def _local_vlm_is_ready() -> bool:
    endpoint = f"{LOCAL_VLM_BASE_URL}/v1/models"
    try:
        request = urllib.request.Request(endpoint, headers={"Accept": "application/json"}, method="GET")
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
        model_ids = {
            str(item.get("id") or "")
            for item in (payload.get("data") or [])
            if isinstance(item, dict)
        }
        return LOCAL_VLM_MODEL in model_ids
    except Exception:
        return False


def _ensure_local_vlm_fallback() -> dict:
    """Start the CPU-only local VLM once when DGX generation consumes the GPU."""
    config = {"base_url": LOCAL_VLM_BASE_URL, "model": LOCAL_VLM_MODEL, "api_key": ""}
    if _local_vlm_is_ready():
        return config
    with _local_vlm_start_lock:
        if _local_vlm_is_ready():
            return config
        if not os.path.isfile(LOCAL_VLM_START_SCRIPT):
            raise VLMResourceAllocationError(f"本机备用 VLM 启动脚本不存在: {LOCAL_VLM_START_SCRIPT}")
        if shutil.which("launchctl") is None:
            raise VLMResourceAllocationError("当前设备没有 launchctl，无法启动本机备用 VLM")
        try:
            result = subprocess.run(
                [LOCAL_VLM_START_SCRIPT, "start"],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception as exc:
            raise VLMResourceAllocationError(f"本机备用 VLM 启动失败: {exc}") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "unknown error").strip()[-240:]
            raise VLMResourceAllocationError(f"本机备用 VLM 启动失败: {detail}")
        deadline = time.monotonic() + LOCAL_VLM_START_TIMEOUT
        while time.monotonic() < deadline:
            if _local_vlm_is_ready():
                return config
            time.sleep(1)
    raise VLMResourceAllocationError(f"本机备用 VLM 在 {LOCAL_VLM_START_TIMEOUT}s 内未就绪")


def _local_vlm_chat(config: dict, messages, **kwargs):
    call_kwargs = dict(kwargs)
    call_kwargs["base_url"] = config["base_url"]
    call_kwargs["model"] = config["model"]
    call_kwargs["api_key"] = config["api_key"]
    try:
        requested_timeout = float(call_kwargs.get("timeout") or 0)
    except (TypeError, ValueError):
        requested_timeout = 0
    call_kwargs["timeout"] = max(720.0, requested_timeout)
    return chat_text(messages, **call_kwargs)


def _dgx_mps_vlm_chat(messages, **kwargs):
    """Use the DGX VLM's MPS lane, falling back only when its API is unavailable."""
    last_exc = None
    for attempt in range(4):
        try:
            return chat_text(messages, **kwargs)
        except LLMVisionUnsupportedError:
            raise
        except LLMClientError as exc:
            last_exc = exc
            detail = str(exc).lower()
            loading = "loading model" in detail or "503" in detail
            if not loading or attempt >= 3:
                break
            # Qwen can answer 503 for a short window while the MPS client is
            # attaching/loading. Keep this request on DGX instead of starting
            # the Mac CPU fallback immediately.
            time.sleep(5)
    exc = last_exc
    if exc is None:
        raise LLMClientError("DGX MPS VLM request failed")
    # A completed request timeout is intentionally not retried on the Mac:
    # duplicating a long multimodal request would make the visible failure
    # slower and could process the same image twice.
    detail = str(exc).lower()
    unavailable = any(token in detail for token in (
        "connection refused",
        "connection reset",
        "urlopen error",
        "loading model",
        "503",
        "service unavailable",
        "temporarily unavailable",
    ))
    if not unavailable:
        raise exc
    config = _ensure_local_vlm_fallback()
    add_log("warn", "prompt_vlm", f"DGX MPS VLM unavailable; using local fallback: {str(exc)[:180]}")
    return _local_vlm_chat(config, messages, **kwargs)


def _vlm_chat_route_for_current_load():
    """Use DGX MPS for concurrent VLM work, with Mac CPU as a last-resort fallback."""
    if not _generation_resource_is_contended():
        return chat_text, None, "dgx"
    if DGX_MPS_VLM_ENABLED:
        return _dgx_mps_vlm_chat, None, "dgx_mps"
    config = _ensure_local_vlm_fallback()
    return lambda messages, **kwargs: _local_vlm_chat(config, messages, **kwargs), config["model"], "local_cpu_fallback"


def comfyui_post(path: str, data: dict, base_url: str = None) -> dict:
    url = (base_url or COMFYUI_URL) + path
    payload = json.dumps(data).encode()
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            if not body.strip():
                return {}
            return json.loads(body)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace").strip()
        except Exception:
            body = ""
        detail = f"HTTP Error {e.code}: {e.reason}"
        if body:
            detail = f"{detail}; {body[:500]}"
        raise RuntimeError(f"HTTP POST {url} 失败: {detail}") from e


def comfyui_get(path: str, base_url: str = None) -> dict:
    url = (base_url or COMFYUI_URL) + path
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def _is_image_output_file(filename: str) -> bool:
    return is_image_output(filename)


def _remote_download_path(output_dir: str, prompt_id: str, rel_path: str) -> str:
    safe_prompt = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(prompt_id or "unknown")).strip("._") or "unknown"
    safe_rel = str(rel_path or "").replace("\\", "/").lstrip("/")
    if not safe_rel:
        safe_rel = "output"
    return os.path.join(output_dir, ".remote_downloads", safe_prompt, safe_rel)


def _download_remote_images_sync(job_id: str, prompt_id: str, base_url: str, output_dir: str) -> list:
    """Download preferred output media from remote ComfyUI after generation.
    Returns list of local file paths that were downloaded."""
    try:
        history = comfyui_get(f"/history/{prompt_id}", base_url=base_url)
        if not history or prompt_id not in history:
            print(f"[download] No history entry for {prompt_id}")
            return []
        media = collect_preferred_history_outputs(history[prompt_id])
        if not media:
            print(f"[download] No output media in history for {prompt_id}")
            return []
        downloaded = []
        for ref in media:
            filename = ref["filename"]
            subfolder = ref.get("subfolder", "")
            media_type = ref.get("type", "output")
            rel_path = output_ref_rel_path(ref)
            local_path = _remote_download_path(output_dir, prompt_id, rel_path)
            query = urllib.parse.urlencode({
                "filename": filename,
                "subfolder": subfolder,
                "type": media_type,
            })
            view_url = f"{base_url}/view?{query}"
            try:
                with urllib.request.urlopen(view_url, timeout=120) as resp:
                    if resp.status == 200:
                        os.makedirs(os.path.dirname(local_path), exist_ok=True)
                        with open(local_path, "wb") as f:
                            f.write(resp.read())
                        downloaded.append(local_path)
                        print(f"[download] Saved {rel_path} ({len(downloaded)}/{len(media)})")
            except Exception as e:
                print(f"[download] Failed to download {filename}: {e}")
        return downloaded
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[download] Error for {job_id}: {e}")
        return []


# ── Multi-instance routing ──────────────────────────────────────────────
def _queue_prompt_id(item) -> str:
    if isinstance(item, list) and len(item) > 1:
        return str(item[1] or "")
    if isinstance(item, dict):
        return str(item.get("prompt_id") or item.get("id") or "")
    return ""


def _queue_prompt_client_id(item) -> str:
    candidates: list[dict] = []
    if isinstance(item, list):
        for idx in (3, 4):
            if len(item) > idx and isinstance(item[idx], dict):
                candidates.append(item[idx])
    elif isinstance(item, dict):
        candidates.append(item)
        for key in ("extra_data", "metadata", "extra"):
            meta = item.get(key)
            if isinstance(meta, dict):
                candidates.append(meta)
    for meta in candidates:
        client_id = str(meta.get("client_id") or meta.get("clientId") or "").strip()
        if client_id:
            return client_id
    return ""


def _get_instance_queue_counts(base_url: str) -> dict:
    """Return remote ComfyUI queue counts for one instance."""
    try:
        q = comfyui_get("/queue", base_url=base_url)
        running_items = q.get("queue_running", []) or []
        pending_items = q.get("queue_pending", []) or []
        running = len(running_items)
        pending = len(pending_items)
        return {
            "running": running,
            "pending": pending,
            "total": running + pending,
            "running_prompt_ids": [pid for pid in (_queue_prompt_id(item) for item in running_items) if pid],
            "pending_prompt_ids": [pid for pid in (_queue_prompt_id(item) for item in pending_items) if pid],
        }
    except Exception:
        return {"running": 0, "pending": 0, "total": 999, "running_prompt_ids": [], "pending_prompt_ids": []}


def _probe_remote_prompt(inst: dict, prompt_id: str) -> RemotePromptObservation:
    """Read both ComfyUI truth sources without treating transport loss as failure."""
    history = None
    queue = None
    history_available = False
    queue_available = False
    base_url = str((inst or {}).get("url") or "")
    try:
        history = comfyui_get(f"/history/{prompt_id}", base_url=base_url)
        history_available = isinstance(history, dict)
    except Exception:
        pass
    try:
        queue = comfyui_get("/queue", base_url=base_url)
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


def _record_remote_prompt_observation(
    job: dict,
    inst: dict,
    prompt_id: str,
    observation: RemotePromptObservation,
) -> dict:
    """Persist remote task proof for browser refresh and service restart recovery."""
    now = time.time()
    previous = job.get("remote_tracking") or {}
    tracking = dict(previous) if isinstance(previous, dict) else {}
    tracking.update({
        "prompt_id": prompt_id,
        "instance": str((inst or {}).get("name") or ""),
        "state": observation.state,
        "detail": observation.detail,
        "checked_at": now,
        "progress_source": "remote_status",
        "progress_known": False,
    })
    if observation.state in {"running", "pending", "completed", "failed"}:
        tracking["last_seen_at"] = now
        tracking.pop("missing_since", None)
    elif observation.state == "missing":
        tracking.setdefault("missing_since", now)
    job["remote_tracking"] = tracking
    job["last_update"] = now
    return tracking


def _get_instance_queue_size(base_url: str) -> int:
    """Return number of pending + running jobs on a ComfyUI instance."""
    return _get_instance_queue_counts(base_url)["total"]


_untracked_remote_cleanup_at: dict[str, float] = {}
_cancelled_remote_prompts: dict[str, float] = {}


def _remote_prompt_key(instance_name: str, prompt_id: str) -> str:
    return f"{str(instance_name or '').strip()}:{str(prompt_id or '').strip()}"


def _prune_cancelled_remote_prompts(now: float | None = None) -> None:
    now = now or time.time()
    cutoff = now - 24 * 3600
    for key, ts in list(_cancelled_remote_prompts.items()):
        try:
            if float(ts or 0) < cutoff:
                _cancelled_remote_prompts.pop(key, None)
        except Exception:
            _cancelled_remote_prompts.pop(key, None)


def _save_cancelled_remote_prompts() -> None:
    try:
        _prune_cancelled_remote_prompts()
        os.makedirs(os.path.dirname(CANCELLED_PROMPTS_FILE), exist_ok=True)
        tmp_file = f"{CANCELLED_PROMPTS_FILE}.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(_cancelled_remote_prompts, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, CANCELLED_PROMPTS_FILE)
    except Exception:
        pass


def _load_cancelled_remote_prompts() -> None:
    _cancelled_remote_prompts.clear()
    if not os.path.isfile(CANCELLED_PROMPTS_FILE):
        return
    try:
        with open(CANCELLED_PROMPTS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            _cancelled_remote_prompts.update({str(k): float(v or 0) for k, v in raw.items()})
        _prune_cancelled_remote_prompts()
    except Exception:
        _cancelled_remote_prompts.clear()


def _mark_remote_prompt_cancelled(instance_name: str, prompt_id: str) -> None:
    if not prompt_id:
        return
    _cancelled_remote_prompts[_remote_prompt_key(instance_name, prompt_id)] = time.time()
    _save_cancelled_remote_prompts()


def _remote_prompt_was_cancelled(instance_name: str, prompt_id: str) -> bool:
    _prune_cancelled_remote_prompts()
    return _remote_prompt_key(instance_name, prompt_id) in _cancelled_remote_prompts


def _active_prompt_ids_for_instance(instance_name: str) -> set[str]:
    return {
        str(job.get("prompt_id") or "")
        for job in jobs.values()
        if _job_is_active_for_instance(job, instance_name) and job.get("prompt_id")
    }


def _untracked_remote_prompt_ids(instance_name: str, remote_queue: dict) -> list[str]:
    known = _active_prompt_ids_for_instance(instance_name)
    remote_ids = list(remote_queue.get("running_prompt_ids") or []) + list(remote_queue.get("pending_prompt_ids") or [])
    return [
        pid for pid in remote_ids
        if pid and pid not in known and not _remote_prompt_was_cancelled(instance_name, pid)
    ]


def _submit_log_entry_for_prompt_id(prompt_id: str) -> dict | None:
    tail = str(prompt_id or "")[-12:]
    if not tail:
        return None
    for entry in reversed(_log_buffer):
        msg = str(entry.get("msg") or "")
        if not msg.startswith("任务已提交:"):
            continue
        submitted_tail = msg[len("任务已提交:"):].strip()
        if submitted_tail and (str(prompt_id).endswith(submitted_tail) or submitted_tail.endswith(tail)):
            return entry
    return None


def _remote_queue_prompt_graph(inst: dict, prompt_id: str) -> dict:
    try:
        queue = comfyui_get("/queue", base_url=inst.get("url", ""))
    except Exception:
        return {}
    for section in ("queue_running", "queue_pending"):
        for item in queue.get(section, []) or []:
            if _queue_prompt_id(item) != prompt_id:
                continue
            if isinstance(item, list) and len(item) > 2 and isinstance(item[2], dict):
                return item[2]
            if isinstance(item, dict):
                prompt = item.get("prompt") or item.get("workflow")
                if isinstance(prompt, dict):
                    return prompt
    return {}


def _remote_queue_prompt_client_id(inst: dict, prompt_id: str) -> str:
    try:
        queue = comfyui_get("/queue", base_url=inst.get("url", ""))
    except Exception:
        return ""
    for section in ("queue_running", "queue_pending"):
        for item in queue.get(section, []) or []:
            if _queue_prompt_id(item) == prompt_id:
                return _queue_prompt_client_id(item)
    return ""


def _remote_graph_field_values(graph: dict) -> dict:
    fields: dict[str, str] = {}
    for node_id, node in graph.items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        if not isinstance(inputs, dict):
            continue
        for field in ("text", "value", "image"):
            value = inputs.get(field)
            if isinstance(value, str) and value.strip():
                fields[f"{node_id}::{field}"] = value
    return fields


def _remote_graph_prompt_preview(graph: dict) -> str:
    preferred: list[str] = []
    fallback: list[str] = []
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        if not isinstance(inputs, dict):
            continue
        title = str((node.get("_meta") or {}).get("title") or "").lower()
        class_type = str(node.get("class_type") or "")
        value = inputs.get("value")
        text = inputs.get("text")
        candidate = value if isinstance(value, str) and value.strip() else text
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        if "negative" in title or "负" in title:
            continue
        if class_type == "PrimitiveStringMultiline" or "prompt" in title:
            preferred.append(candidate.strip())
        else:
            fallback.append(candidate.strip())
    text = (preferred or fallback or [""])[0]
    return text[:200]


def _workflow_graph_for_resume(path: str, job: dict) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            graph = json.load(f)
    except Exception:
        return {}
    fields = job.get("fields") or {}
    if isinstance(graph, dict) and isinstance(fields, dict):
        for key, val in fields.items():
            if "::" not in str(key):
                continue
            nid, field = str(key).split("::", 1)
            if field.startswith("__"):
                continue
            if nid in graph and isinstance(graph[nid], dict):
                inputs = graph[nid].setdefault("inputs", {})
                if isinstance(inputs, dict):
                    inputs[field] = val
    try:
        seed = _job_seed_value(job)
        for node in graph.values():
            if isinstance(node, dict) and node.get("class_type") == "KSampler":
                inputs = node.get("inputs") or {}
                if isinstance(inputs, dict) and "seed" in inputs:
                    inputs["seed"] = seed
    except Exception:
        pass
    apply_scail2_model_variant_to_workflow(graph, fields)
    apply_scail2_audio_mux_to_workflow(graph, fields, os.path.basename(str(path or "")))
    return graph if isinstance(graph, dict) else {}


def _resume_ws_silent_timeout_for_graph(graph: dict) -> float:
    """Choose a WS silence window that fits long dynamic-loop workflows."""
    if not isinstance(graph, dict):
        return WSTracker.WS_SILENT_TIMEOUT
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type") or "")
        title = str((node.get("_meta") or {}).get("title") or "")
        if class_type == "WanSCAILToVideo" or class_type in {"easy forLoopStart", "easy forLoopEnd"}:
            return max(WSTracker.WS_SILENT_TIMEOUT, 900.0)
        if "SCAIL" in title:
            return max(WSTracker.WS_SILENT_TIMEOUT, 900.0)
    return WSTracker.WS_SILENT_TIMEOUT


def _start_resume_ws_progress(job_id: str, inst: dict, graph: dict, prompt_id: str, client_id: str, timeout: int):
    if not graph or not prompt_id or not client_id:
        return None
    try:
        step_info = StepCalculator().calculate(graph)
    except Exception:
        return None
    node_types = {
        str(nid): str(node.get("class_type") or "")
        for nid, node in graph.items()
        if isinstance(node, dict) and node.get("class_type")
    }

    async def _progress_callback(progress: dict) -> None:
        job = jobs.get(job_id)
        if not job or job.get("status") not in ACTIVE_JOB_STATUSES:
            return
        msg = str(progress.get("message") or "").strip()
        progress_state = {}
        try:
            progress_state["pct"] = int(progress.get("pct", 0) or 0)
        except (TypeError, ValueError):
            progress_state["pct"] = 0
        for key in ("current_node", "sampler_cur", "sampler_total"):
            if key in progress:
                progress_state[key] = progress.get(key)
        _set_job_progress_preserving_high_water(
            job,
            progress_state,
            message=msg or None,
            allow_complete=msg == "完成",
        )
        job["last_update"] = time.time()
        job["resume_ws_active"] = True
        tracking = job.get("remote_tracking") or {}
        tracking = dict(tracking) if isinstance(tracking, dict) else {}
        has_live_progress = (
            bool(str(progress.get("current_node") or "").strip())
            or int(progress.get("sampler_cur") or 0) > 0
            or int(progress.get("sampler_total") or 0) > 0
            or progress_state["pct"] > 0
        )
        if has_live_progress:
            tracking.update({
                "progress_source": "websocket",
                "progress_known": True,
                "progress_updated_at": job["last_update"],
            })
            job["remote_tracking"] = tracking
        save_jobs()
        await broadcast({"type": "job_update", "job": job})

    tracker = WSTracker(
        job_id=job_id,
        workflow=graph,
        step_info=step_info,
        instance_url=inst.get("url", ""),
        node_types=node_types,
        progress_callback=_progress_callback,
        log_callback=add_log,
        client_id=client_id,
    )
    tracker.WS_SILENT_TIMEOUT = _resume_ws_silent_timeout_for_graph(graph)
    tracker.seed_progress_pct(_job_progress_high_water(jobs.get(job_id) or {}, cap_active=True))

    async def _run_resume_ws():
        try:
            result = await tracker.resume(prompt_id, timeout=timeout)
            if result.ok:
                job = jobs.get(job_id)
                if job:
                    job["resume_ws_completed"] = True
                    job["last_update"] = time.time()
                    save_jobs()
                add_log("info", "queue", "重启恢复 WS 已收到完成事件", job_id, details=prompt_id)
        except Exception as e:
            job = jobs.get(job_id)
            if job:
                job["resume_ws_error"] = str(e)[:200]
                save_jobs()
            add_log("warn", "queue", f"重启恢复 WS 追踪失败: {e}", job_id, details=prompt_id)

    return asyncio.create_task(_run_resume_ws())


def _schedule_resume_tracker(job_id: str) -> bool:
    if not _job_runner or job_id in _job_tasks:
        return False
    coro = _resume_persisted_generation_job(job_id)
    try:
        task = asyncio.create_task(coro)
        _job_tasks[job_id] = task
        return True
    except RuntimeError:
        loop = _app_loop
        if loop and loop.is_running():
            _job_tasks[job_id] = asyncio.run_coroutine_threadsafe(coro, loop)
            return True
        coro.close()
        return False


def _adopt_untracked_remote_prompts(inst: dict, remote_queue: dict) -> list[str]:
    adopted: list[str] = []
    inst_name = str(inst.get("name") or "")
    for prompt_id in _untracked_remote_prompt_ids(inst_name, remote_queue):
        entry = _submit_log_entry_for_prompt_id(prompt_id)
        if not entry:
            continue
        workflow = str(entry.get("workflow") or "")
        if not workflow or not _resolve_workflow(workflow):
            continue
        graph = _remote_queue_prompt_graph(inst, prompt_id)
        client_id = _remote_queue_prompt_client_id(inst, prompt_id)
        field_values = _remote_graph_field_values(graph) if graph else {}
        suffix = str(entry.get("job_id") or "").strip()
        job_id = next((jid for jid in jobs if suffix and str(jid).endswith(suffix)), "")
        if not job_id:
            job_id = f"job_recovered_{suffix or str(prompt_id)[-12:]}"
        if job_id not in jobs:
            created_at = float(entry.get("ts") or time.time())
            workflow_type = str(entry.get("workflow_type") or _workflow_primary_type(workflow))
            jobs[job_id] = {
                "id": job_id,
                "status": "generating",
                "message": "已从远端队列找回，恢复追踪中...",
                "workflow": workflow,
                "workflow_type": workflow_type,
                "prompt_preview": _remote_graph_prompt_preview(graph) or infer_generation_label(
                    workflow,
                    field_values,
                    workflow_type,
                    _workflow_custom_display_name(workflow),
                )[:200],
                "prompt_id": prompt_id,
                "client_id": client_id,
                "instance": inst_name,
                "target_node_id": inst.get("_node_id", ""),
                "target_url": inst.get("url", ""),
                "fields": field_values,
                "seed": "0",
                "width": 0,
                "height": 0,
                "created_at_ts": created_at,
                "submitted_at": created_at,
                "generating_at": created_at,
                "last_update": time.time(),
                "user_id": str(entry.get("user_id") or ""),
                "recovered_from_remote": True,
                "progress": {"pct": 0},
            }
            adopted.append(prompt_id)
            add_log("info", "queue", "已找回未追踪远端任务，恢复追踪", job_id, details=prompt_id)
        else:
            jobs[job_id]["prompt_id"] = prompt_id
            if client_id:
                jobs[job_id]["client_id"] = client_id
            jobs[job_id]["instance"] = inst_name
            jobs[job_id]["target_url"] = inst.get("url", "")
            jobs[job_id]["status"] = "generating"
            jobs[job_id]["message"] = "已从远端队列找回，恢复追踪中..."
            jobs[job_id]["last_update"] = time.time()
            if field_values and not jobs[job_id].get("fields"):
                jobs[job_id]["fields"] = field_values
            preview = _remote_graph_prompt_preview(graph)
            if preview and not jobs[job_id].get("prompt_preview"):
                jobs[job_id]["prompt_preview"] = preview
            adopted.append(prompt_id)
        _schedule_resume_tracker(job_id)
    if adopted:
        save_jobs()
    return adopted


def _cleanup_untracked_remote_prompts(inst: dict, remote_queue: dict) -> list[str]:
    """Report untracked remote ComfyUI prompts without interrupting them."""
    _adopt_untracked_remote_prompts(inst, remote_queue)
    prompt_ids = _untracked_remote_prompt_ids(inst.get("name", ""), remote_queue)
    if not prompt_ids:
        return []
    key = f"{inst.get('name', '')}:{','.join(prompt_ids)}"
    now = time.time()
    if now - _untracked_remote_cleanup_at.get(key, 0) < 60:
        return prompt_ids
    _untracked_remote_cleanup_at[key] = now
    add_log(
        "warn",
        "queue",
        f"发现未追踪远端任务，已保留: {inst.get('name', '')}",
        details=",".join(prompt_ids),
    )
    return prompt_ids


async def pick_best_instance(workflow_name: str = "") -> dict:
    """Pick the best ComfyUI instance using workflow affinity + queue depth."""
    instances = _get_enabled_instances()
    if not instances:
        raise RuntimeError("No enabled instances available")
    return await mod_picker.pick_best_instance(
        instances=instances,
        workflow_name=workflow_name,
        affinity_getter=lambda wf: (pick_affinity_instance(wf) or {}).get("name", ""),
        health_check=lambda _inst: True,
        queue_size_getter=lambda inst: _get_instance_queue_size(inst["url"]),
        group_getter=lambda name: _instance_group.get(name, ""),
    )


# ══════════════════════════════════════════════════════════════════════════
#  Workflow parsing
# ══════════════════════════════════════════════════════════════════════════

EDITABLE_FIELDS = {
    "CLIPTextEncode": {
        "text": {"type": "textarea", "label": "提示词"},
    },
    "TextEncodeQwenImageEditPlus": {
        "prompt": {"type": "textarea", "label": "提示词"},
    },
    "TextEncodeBooguEdit": {
        "prompt": {"type": "textarea", "label": "提示词"},
        "negative_prompt": {"type": "textarea", "label": "负面提示词"},
    },
    "KSampler": {
        "seed":          {"type": "seed",    "label": "种子"},
        "steps":         {"type": "number",  "label": "步数",   "min": 1, "max": 100},
        "cfg":           {"type": "number",  "label": "CFG",    "min": 0, "max": 30, "step": 0.5},
        "sampler_name":  {"type": "select",  "label": "采样器",
                          "options": ["euler","euler_ancestral","heun","dpm_2","dpm_2_ancestral",
                                      "lms","dpm_fast","dpm_adaptive","dpmpp_2s_ancestral",
                                      "dpmpp_sde","dpmpp_2m","dpmpp_2m_sde","ddim","uni_pc",
                                      "uni_pc_bh2","res_multistep"]},
        "scheduler":     {"type": "select",  "label": "调度器",
                          "options": ["normal","karras","exponential","sgm_uniform",
                                      "simple","ddim_uniform","beta"]},
        "denoise":       {"type": "number",  "label": "降噪",   "min": 0, "max": 1, "step": 0.05},
    },
    "EmptySD3LatentImage": {
        "width":  {"type": "number", "label": "宽度",  "min": 256, "max": 4096, "step": 64},
        "height": {"type": "number", "label": "高度",  "min": 256, "max": 4096, "step": 64},
    },
    "EmptyLatentImage": {
        "width":  {"type": "number", "label": "宽度",  "min": 256, "max": 4096, "step": 64},
        "height": {"type": "number", "label": "高度",  "min": 256, "max": 4096, "step": 64},
    },
    "SaveImage": {
        "filename_prefix": {"type": "text", "label": "文件名前缀"},
    },
    "LoadImage": {
        "image": {"type": "image", "label": "参考图片"},
    },
    "LoadVideo": {
        "file": {"type": "video", "label": "参考视频"},
    },
    "SeedVR2VideoUpscaler": {
        "seed":       {"type": "seed",   "label": "超分种子", "min": 0, "max": 4294967295},
        "resolution": {"type": "number", "label": "超分分辨率", "min": 512, "max": 8192, "step": 64},
    },
    "FlashVSRNode": {
        "seed": {"type": "seed", "label": "FlashVSR 种子", "min": 0, "max": 1125899906842624},
    },
    "FlashVSRNodeAdv": {
        "seed": {"type": "seed", "label": "FlashVSR 种子", "min": 0, "max": 1125899906842624},
    },
    "QwenMultiangleCameraNode": {
        "horizontal_angle": {"type": "number", "label": "水平角度", "min": 0, "max": 360, "step": 1},
        "vertical_angle":   {"type": "number", "label": "俯仰角度", "min": -30, "max": 60, "step": 1},
        "zoom":             {"type": "number", "label": "镜头距离", "min": 0, "max": 10, "step": 0.1},
        "default_prompts":  {"type": "toggle", "label": "默认角度词"},
        "camera_view":      {"type": "toggle", "label": "相机视角"},
    },
}


def _looks_like_seed_field(ct: str, title: str, field: str) -> bool:
    field_l = str(field or "").lower()
    title_l = str(title or "").lower().replace("_", " ")
    ct_l = str(ct or "").lower()
    if field_l in ("seed", "noise_seed"):
        return True
    if field_l != "value":
        return False
    return "seed" in title_l or "seed" in ct_l


def _seed_limits_for_field(class_type: str, field: str) -> tuple[int, int] | None:
    if class_type in ("KSampler", "KSamplerAdvanced") and field in ("seed", "noise_seed"):
        return (0, COMFYUI_SEED_MAX)
    if class_type in ("RandomNoise", "SamplerCustom") and field == "noise_seed":
        return (0, COMFYUI_SEED_MAX)
    if class_type == "EZ_TTS_Service" and field == "seed":
        return (0, 2147483647)
    if class_type in {"FireRedTTS3Speech", "FireRedTTS3VoiceClone", "FireRedTTS3VoiceDesign", "FireRedTTS3SemanticEdit", "FireRedTTS3AcousticEdit"} and field == "seed":
        return (0, 2147483647)
    if class_type == "EZ_Local_MiniMax_Music3" and field == "seed":
        return (0, 4294967295)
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


def _apply_generated_seed_to_seed_fields(wf: dict, field_values: dict, seed: int) -> None:
    try:
        seed_value = int(seed)
    except (TypeError, ValueError):
        return
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        ct = str(node.get("class_type") or "")
        title = str((node.get("_meta") or {}).get("title") or "")
        for field in list(inputs.keys()):
            if not _looks_like_seed_field(ct, title, str(field)):
                continue
            if field == "value":
                value = normalize_comfy_seed(seed_value)
            else:
                value = _normalize_seed_value_for_field(ct, str(field), seed_value)
            inputs[field] = value
            field_values[f"{nid}::{field}"] = value


def _first_latent_dimension_value(wf: dict, field_values: dict, dimension: str):
    for key, value in (field_values or {}).items():
        if "::" not in str(key):
            continue
        nid, field = str(key).split("::", 1)
        if field != dimension:
            continue
        node = wf.get(nid, {})
        if not isinstance(node, dict):
            continue
        if "LatentImage" in str(node.get("class_type") or ""):
            return value
    return None


def _sync_flux2_scheduler_dimensions(wf: dict, field_values: dict) -> None:
    width = _first_latent_dimension_value(wf, field_values, "width")
    height = _first_latent_dimension_value(wf, field_values, "height")
    if width is None and height is None:
        return
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict) or node.get("class_type") not in {"Flux2Scheduler", "Ideogram4Scheduler"}:
            continue
        inputs = node.get("inputs") or {}
        if width is not None and "width" in inputs:
            field_values[f"{nid}::width"] = width
        if height is not None and "height" in inputs:
            field_values[f"{nid}::height"] = height


def _node_ids_by_class(wf: dict, class_type: str) -> list[str]:
    return [
        str(nid)
        for nid, node in (wf or {}).items()
        if isinstance(node, dict) and str(node.get("class_type") or "") == class_type
    ]


def _first_node_input_value(wf: dict, field_values: dict, node_ids: list[str], field: str):
    for nid in node_ids:
        key = f"{nid}::{field}"
        if key in field_values:
            return field_values[key]
    for nid in node_ids:
        inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
        value = inputs.get(field)
        if not isinstance(value, list):
            return value
    return None


def _first_node_default_input_value(wf: dict, node_ids: list[str], field: str):
    for nid in node_ids:
        inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
        value = inputs.get(field)
        if not isinstance(value, list):
            return value
    return None


SCAIL2_DEFAULT_FORCE_RATE = 24.0
SCAIL2_MAX_FRAME_LOAD_CAP = 501
SCAIL2_OUTPUT_DURATION_FIELD = "__output_duration_sec"


def _scail2_float(value, fallback: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(parsed):
        return fallback
    return parsed


def _scail2_rate(value, fallback: float = SCAIL2_DEFAULT_FORCE_RATE):
    rate = _scail2_float(value, fallback)
    if rate <= 0:
        rate = fallback
    rate = min(60.0, max(1.0, rate))
    rounded = round(rate, 3)
    return int(rounded) if float(rounded).is_integer() else rounded


def _scail2_frame_count(value, fallback: int = 0) -> int:
    try:
        frames = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    return max(1, min(SCAIL2_MAX_FRAME_LOAD_CAP, frames))


def _scail2_input_video_duration(wf: dict, field_values: dict, video_loader_ids: list[str]) -> float:
    video_name = _first_node_input_value(wf, field_values, video_loader_ids, "video")
    video_path = _safe_comfy_input_path(str(video_name or ""))
    if not video_path or not os.path.isfile(video_path):
        return 0.0
    duration, _fps = _probe_video_timing(video_path)
    return max(0.0, duration)


def _scail2_max_duration_for_rate(source_duration: float, fps: float) -> float:
    try:
        source_duration = max(0.0, float(source_duration or 0))
        fps = max(1.0, float(fps or SCAIL2_DEFAULT_FORCE_RATE))
    except (TypeError, ValueError):
        return 0.0
    cap_duration = SCAIL2_MAX_FRAME_LOAD_CAP / fps
    if source_duration > 0:
        return min(source_duration, cap_duration)
    return cap_duration


def _scail2_duration_seconds(value, fallback: float = 0.0) -> float:
    duration = _scail2_float(value, fallback)
    if duration <= 0:
        duration = fallback
    return max(0.0, round(duration, 3))


def _sync_scail2_official_flow(wf: dict, field_values: dict) -> None:
    """Keep the paired SCAIL-2 mask/conditioning/chunk controls coherent."""
    wan_ids = _node_ids_by_class(wf, "WanSCAILToVideo")
    mask_ids = _node_ids_by_class(wf, "SCAIL2ColoredMask")
    if not wan_ids or not mask_ids:
        return

    resize_ids = _node_ids_by_class(wf, "ImageResizeKJv2")
    video_loader_ids = _node_ids_by_class(wf, "VHS_LoadVideo")
    create_video_ids = _node_ids_by_class(wf, "CreateVideo")
    video_combine_ids = _node_ids_by_class(wf, "VHS_VideoCombine")
    sampler_ids = _node_ids_by_class(wf, "SamplerCustom")

    replacement_mode = _first_node_input_value(wf, field_values, mask_ids, "replacement_mode")
    if replacement_mode is None:
        replacement_mode = _first_node_input_value(wf, field_values, wan_ids, "replacement_mode")
    if replacement_mode is not None:
        for nid in mask_ids + wan_ids:
            inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
            if "replacement_mode" in inputs:
                field_values[f"{nid}::replacement_mode"] = replacement_mode

    for dimension in ("width", "height"):
        value = _first_node_input_value(wf, field_values, resize_ids, dimension)
        if value is None:
            value = _first_node_input_value(wf, field_values, wan_ids, dimension)
        if value is None:
            continue
        for nid in resize_ids + wan_ids:
            inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
            if dimension in inputs:
                field_values[f"{nid}::{dimension}"] = value

    for nid in resize_ids:
        inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
        if "keep_proportion" in inputs:
            field_values[f"{nid}::keep_proportion"] = "crop"
        if "divisible_by" in inputs:
            field_values[f"{nid}::divisible_by"] = 32

    source_duration = _scail2_input_video_duration(wf, field_values, video_loader_ids)
    raw_output_fps = _first_node_input_value(wf, field_values, create_video_ids, "fps")
    if raw_output_fps is None:
        raw_output_fps = _first_node_input_value(wf, field_values, video_combine_ids, "frame_rate")
    if raw_output_fps is None:
        raw_output_fps = _first_node_input_value(wf, field_values, video_loader_ids, "force_rate")
    output_fps = _scail2_rate(raw_output_fps, SCAIL2_DEFAULT_FORCE_RATE)

    raw_frame_cap = _first_node_input_value(wf, field_values, video_loader_ids, "frame_load_cap")
    frame_cap = _scail2_frame_count(raw_frame_cap, 0)
    raw_duration = _first_node_input_value(wf, field_values, video_loader_ids, SCAIL2_OUTPUT_DURATION_FIELD)
    fallback_duration = 0.0
    if source_duration > 0:
        fallback_duration = source_duration
    elif frame_cap > 0 and output_fps > 0:
        fallback_duration = frame_cap / float(output_fps)
    target_duration = _scail2_duration_seconds(raw_duration, fallback_duration)
    max_duration = _scail2_max_duration_for_rate(source_duration, output_fps)
    if max_duration > 0:
        target_duration = min(target_duration or max_duration, max_duration)
    if target_duration > 0:
        frame_cap = _scail2_frame_count(math.floor(target_duration * float(output_fps) + 1e-6))
    else:
        output_fps = _scail2_rate(raw_output_fps, SCAIL2_DEFAULT_FORCE_RATE)
    if frame_cap > 0 and output_fps > 0:
        target_duration = round(frame_cap / float(output_fps), 3)

    for nid in video_loader_ids:
        inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
        if "force_rate" in inputs:
            field_values[f"{nid}::force_rate"] = output_fps
        field_values[f"{nid}::{SCAIL2_OUTPUT_DURATION_FIELD}"] = target_duration
    if frame_cap > 0:
        for nid in video_loader_ids:
            inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
            if "frame_load_cap" in inputs:
                field_values[f"{nid}::frame_load_cap"] = frame_cap
    for nid in create_video_ids:
        field_values[f"{nid}::fps"] = output_fps
    for nid in video_combine_ids:
        field_values[f"{nid}::frame_rate"] = output_fps

    for field in ("noise_seed", "cfg"):
        value = _first_node_input_value(wf, field_values, sampler_ids, field)
        if value is None:
            continue
        for nid in sampler_ids:
            inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
            if field in inputs:
                field_values[f"{nid}::{field}"] = value

    for field in ("pose_strength", "previous_frame_count"):
        value = _first_node_input_value(wf, field_values, wan_ids, field)
        if value is None:
            continue
        for nid in wan_ids:
            inputs = (wf.get(nid, {}) or {}).get("inputs") or {}
            if field in inputs:
                field_values[f"{nid}::{field}"] = value


ERNIE_IMAGE_OFFICIAL_SIZES: tuple[tuple[int, int], ...] = (
    (1024, 1024),
    (1264, 848),
    (1376, 768),
    (1200, 896),
    (896, 1200),
    (848, 1264),
    (768, 1376),
)
ERNIE_I2I_WORKFLOWS = {"i2i_ernie_image.json", "i2i_ernie_image_turbo.json"}
BOOGU_I2I_WORKFLOWS = {
    "i2i_boogu_image_edit_nvfp4.json",
    "i2i_boogu_image_edit_fp8_scaled.json",
}
BOOGU_I2I_SOURCE_SIZE_WORKFLOWS: set[str] = set()
BOOGU_I2I_REFERENCE_MAX_SIZE = 2048
BOOGU_I2I_NATIVE_OUTPUT_MAX_PIXELS = 1024 * 1024
QWEN_RAPID_I2I_WORKFLOWS = {
    "i2i-Qwen-Rapid.json",
    "i2i-Qwen-Rapid-Q2.json",
    "i2i-Qwen-Rapid-seedVR2-4k.json",
}
QWEN_RAPID_I2I_REFERENCE_MAX_SIZE = 1536
BOOGU_I2I_RECOMMENDED_1K_SIZES: tuple[tuple[int, int], ...] = (
    (1024, 1024),
    (848, 1280),
    (1280, 848),
    (896, 1200),
    (1200, 896),
    (736, 1472),
    (1472, 736),
    (768, 1376),
    (1376, 768),
)
BOOGU_I2I_RECOMMENDED_2K_SIZES: tuple[tuple[int, int], ...] = (
    (2048, 2048),
    (1664, 2496),
    (2496, 1664),
    (1728, 2304),
    (2304, 1728),
    (1440, 2880),
    (2880, 1440),
    (1458, 2592),
    (2592, 1458),
)
_BOOGU_I2I_REWRITE_CACHE: OrderedDict[str, str] = OrderedDict()
_BOOGU_I2I_REWRITE_CACHE_MAX = 64
VOXCPM2_TTS_WORKFLOWS = {"tts_voxcpm2.json"}
VOXCPM2_CHINESE_DIALECTS = {
    "四川话",
    "粤语",
    "吴语",
    "东北话",
    "河南话",
    "陕西话",
    "山东话",
    "天津话",
    "闽南话",
}
VOXCPM2_DIALECT_REWRITE_VERSION = "2026-07-06-v1"
_VOXCPM2_DIALECT_REWRITE_CACHE: OrderedDict[tuple[str, str], str] = OrderedDict()
_VOXCPM2_DIALECT_REWRITE_CACHE_MAX = 80


def _official_ernie_size_for_aspect(width: int, height: int) -> tuple[int, int]:
    try:
        source_ratio = max(1, int(width)) / max(1, int(height))
    except Exception:
        source_ratio = 1.0
    return min(
        ERNIE_IMAGE_OFFICIAL_SIZES,
        key=lambda size: abs(math.log((size[0] / size[1]) / source_ratio)),
    )


def _safe_comfy_input_path(image_name: str) -> str:
    image_name = str(image_name or "").strip()
    if not image_name:
        return ""
    base = Path(COMFYUI_INPUT).resolve()
    candidate = Path(image_name)
    if not candidate.is_absolute():
        candidate = base / image_name
    try:
        resolved = candidate.resolve()
        if resolved == base or base in resolved.parents:
            return str(resolved)
    except Exception:
        return ""
    return ""


def _image_dimensions_for_comfy_input(image_name: str) -> tuple[int, int]:
    path = _safe_comfy_input_path(image_name)
    if not path or not os.path.isfile(path):
        return (0, 0)
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            return int(img.width or 0), int(img.height or 0)
    except Exception:
        return (0, 0)


def _sync_ernie_i2i_reference_dimensions(workflow_name: str, wf: dict, field_values: dict) -> tuple[int, int]:
    if os.path.basename(str(workflow_name or "")) not in ERNIE_I2I_WORKFLOWS:
        return (0, 0)
    image_value = ""
    scale_node_id = ""
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "LoadImage" and not image_value:
            image_value = field_values.get(f"{nid}::image", inputs.get("image", ""))
        elif ct == "ImageScale" and not scale_node_id and "width" in inputs and "height" in inputs:
            scale_node_id = str(nid)
    if not image_value or not scale_node_id:
        return (0, 0)
    source_w, source_h = _image_dimensions_for_comfy_input(str(image_value))
    if source_w <= 0 or source_h <= 0:
        return (0, 0)
    target_w, target_h = _official_ernie_size_for_aspect(source_w, source_h)
    field_values[f"{scale_node_id}::width"] = target_w
    field_values[f"{scale_node_id}::height"] = target_h
    field_values["__ernie_i2i_source_size"] = f"{source_w}x{source_h}"
    field_values["__ernie_i2i_auto_size"] = f"{target_w}x{target_h}"
    return target_w, target_h


def _field_config_number_value(workflow_name: str, key: str, attr: str, fallback: int) -> int:
    try:
        config = load_wf_config(os.path.basename(str(workflow_name or "")))
    except Exception:
        config = None
    if isinstance(config, dict):
        for item in config.get("fields", []):
            if not isinstance(item, dict) or item.get("key") != key:
                continue
            try:
                value = int(float(item.get(attr)))
            except (TypeError, ValueError):
                value = 0
            if value > 0:
                return value
    return fallback


def _snap_boogu_dimension(value: float, multiple: int = 1, maximum: int = 0) -> int:
    try:
        dim = int(round(float(value)))
        step = max(1, int(multiple or 1))
    except (TypeError, ValueError):
        return 0
    if step > 1:
        dim = max(step, int(round(dim / step)) * step)
    if maximum > 0:
        dim = min(maximum, dim)
    return max(1, dim)


def _boogu_target_size_for_aspect(width: int, height: int, longest_edge: int, multiple: int = 1) -> tuple[int, int]:
    try:
        source_w = max(1, int(width))
        source_h = max(1, int(height))
        max_edge = max(1, int(longest_edge))
    except (TypeError, ValueError):
        return (0, 0)
    if source_w >= source_h:
        return (
            _snap_boogu_dimension(max_edge, multiple, max_edge),
            _snap_boogu_dimension(max_edge * source_h / source_w, multiple, max_edge),
        )
    return (
        _snap_boogu_dimension(max_edge * source_w / source_h, multiple, max_edge),
        _snap_boogu_dimension(max_edge, multiple, max_edge),
    )


def _boogu_target_size_for_pixels(
    width: int,
    height: int,
    max_pixels: int,
    multiple: int = 1,
    maximum: int = 0,
) -> tuple[int, int]:
    try:
        source_w = max(1, int(width))
        source_h = max(1, int(height))
        pixel_budget = max(1, int(max_pixels))
        max_edge = max(0, int(maximum or 0))
        step = max(1, int(multiple or 1))
    except (TypeError, ValueError):
        return (0, 0)
    scale = math.sqrt(pixel_budget / max(1, source_w * source_h))
    target_w = source_w * scale
    target_h = source_h * scale
    if max_edge > 0:
        edge_scale = min(1.0, max_edge / max(target_w, target_h))
        target_w *= edge_scale
        target_h *= edge_scale
    snapped_w = _snap_boogu_dimension(target_w, step, max_edge)
    snapped_h = _snap_boogu_dimension(target_h, step, max_edge)
    while snapped_w * snapped_h > pixel_budget and (snapped_w > step or snapped_h > step):
        if snapped_w >= snapped_h and snapped_w > step:
            snapped_w -= step
        elif snapped_h > step:
            snapped_h -= step
        else:
            break
    return (max(1, snapped_w), max(1, snapped_h))


def _boogu_reference_source_size_with_limits(
    width: int,
    height: int,
    max_side: int = 0,
    max_pixels: int = 0,
) -> tuple[int, int]:
    try:
        source_w = max(1, int(width))
        source_h = max(1, int(height))
        side_limit = max(0, int(max_side or 0))
        pixel_limit = max(0, int(max_pixels or 0))
    except (TypeError, ValueError):
        return (0, 0)
    scale = 1.0
    if side_limit > 0:
        scale = min(scale, side_limit / source_w, side_limit / source_h)
    if pixel_limit > 0 and source_w * source_h * scale * scale > pixel_limit:
        scale = min(scale, math.sqrt(pixel_limit / max(1, source_w * source_h)))
    return (
        max(1, int(round(source_w * scale))),
        max(1, int(round(source_h * scale))),
    )


def _boogu_recommended_size_for_aspect(width: int, height: int) -> tuple[int, int]:
    try:
        source_ratio = max(1, int(width)) / max(1, int(height))
    except (TypeError, ValueError):
        source_ratio = 1.0
    return min(
        BOOGU_I2I_RECOMMENDED_2K_SIZES,
        key=lambda size: abs(math.log((size[0] / size[1]) / source_ratio)),
    )


BOOGU_IMAGE_SIZE_NODE_TYPES = {
    "GetImageSize",
    "Get Image Size",
    "GetImageSize+",
    "LayerUtility: GetImageSize",
}


def _boogu_latent_size_is_linked_to_image_size(wf: dict, latent_node_id: str) -> bool:
    inputs = ((wf or {}).get(str(latent_node_id)) or {}).get("inputs") or {}
    width_link = inputs.get("width")
    height_link = inputs.get("height")
    if not (
        isinstance(width_link, list)
        and isinstance(height_link, list)
        and len(width_link) >= 2
        and len(height_link) >= 2
        and str(width_link[0]) == str(height_link[0])
    ):
        return False
    try:
        if int(width_link[1]) != 0 or int(height_link[1]) != 1:
            return False
    except (TypeError, ValueError):
        return False
    size_node = (wf or {}).get(str(width_link[0])) or {}
    return str(size_node.get("class_type") or "") in BOOGU_IMAGE_SIZE_NODE_TYPES


def _sync_boogu_i2i_reference_dimensions(workflow_name: str, wf: dict, field_values: dict) -> tuple[int, int]:
    workflow_base = os.path.basename(str(workflow_name or ""))
    if workflow_base not in BOOGU_I2I_WORKFLOWS:
        return (0, 0)
    image_value = ""
    generate_node_id = ""
    generate_inputs: dict = {}
    load_image_ids: set[str] = set()
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "LoadImage":
            load_image_ids.add(str(nid))
        elif ct == "BOOGUGenerate" and not generate_node_id and "width" in inputs and "height" in inputs:
            linked = inputs.get("input_image")
            if isinstance(linked, list) and linked and str(linked[0]) in load_image_ids:
                image_value = field_values.get(f"{linked[0]}::image", (wf.get(str(linked[0])) or {}).get("inputs", {}).get("image", ""))
            generate_node_id = str(nid)
            generate_inputs = inputs
    if generate_node_id:
        if not image_value:
            for nid, node in (wf or {}).items():
                if isinstance(node, dict) and str(node.get("class_type") or "") == "LoadImage":
                    image_value = field_values.get(f"{nid}::image", (node.get("inputs") or {}).get("image", ""))
                    break
        if not image_value:
            return (0, 0)
        source_w, source_h = _image_dimensions_for_comfy_input(str(image_value))
        if source_w <= 0 or source_h <= 0:
            return (0, 0)
        try:
            max_side = int(float(field_values.get(
                f"{generate_node_id}::max_input_image_side_length",
                generate_inputs.get("max_input_image_side_length", BOOGU_I2I_REFERENCE_MAX_SIZE),
            ) or BOOGU_I2I_REFERENCE_MAX_SIZE))
        except (TypeError, ValueError):
            max_side = BOOGU_I2I_REFERENCE_MAX_SIZE
        max_side = max(64, min(max_side, BOOGU_I2I_REFERENCE_MAX_SIZE))
        target_w, target_h = _boogu_target_size_for_aspect(source_w, source_h, max_side, multiple=16)
        if target_w <= 0 or target_h <= 0:
            return (0, 0)
        field_values[f"{generate_node_id}::width"] = target_w
        field_values[f"{generate_node_id}::height"] = target_h
        field_values[f"{generate_node_id}::max_input_image_side_length"] = max_side
        field_values["__boogu_i2i_source_size"] = f"{source_w}x{source_h}"
        field_values["__boogu_i2i_auto_size"] = f"{target_w}x{target_h}"
        return target_w, target_h

    has_boogu_edit_encoder = any(
        isinstance(node, dict) and str(node.get("class_type") or "") == "TextEncodeBooguEdit"
        for node in (wf or {}).values()
    )
    if not has_boogu_edit_encoder:
        return (0, 0)
    image_value = ""
    latent_node_id = ""
    scale_node_id = ""
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "LoadImage" and not image_value:
            image_value = field_values.get(f"{nid}::image", inputs.get("image", ""))
        elif ct in ("EmptySD3LatentImage", "EmptyLatentImage") and not latent_node_id and "width" in inputs and "height" in inputs:
            latent_node_id = str(nid)
        elif ct == "ImageScaleToMaxDimension" and not scale_node_id and "largest_size" in inputs:
            scale_node_id = str(nid)
    if not image_value:
        return (0, 0)
    source_w, source_h = _image_dimensions_for_comfy_input(str(image_value))
    if source_w <= 0 or source_h <= 0:
        return (0, 0)
    if latent_node_id:
        if _boogu_latent_size_is_linked_to_image_size(wf, latent_node_id):
            field_values.pop(f"{latent_node_id}::width", None)
            field_values.pop(f"{latent_node_id}::height", None)
            field_values["__boogu_i2i_source_size"] = f"{source_w}x{source_h}"
            field_values["__boogu_i2i_auto_size"] = f"{source_w}x{source_h}"
            return source_w, source_h
        if workflow_base in BOOGU_I2I_SOURCE_SIZE_WORKFLOWS:
            max_w = _field_config_number_value(workflow_name, f"{latent_node_id}::width", "max", 4096)
            max_h = _field_config_number_value(workflow_name, f"{latent_node_id}::height", "max", 4096)
            max_pixels = _field_config_number_value(
                workflow_name,
                f"{latent_node_id}::width",
                "maxPixels",
                BOOGU_I2I_RECOMMENDED_2K_SIZES[0][0] * BOOGU_I2I_RECOMMENDED_2K_SIZES[0][1],
            )
            target_w, target_h = _boogu_reference_source_size_with_limits(
                source_w,
                source_h,
                min(max_w, max_h),
                max_pixels,
            )
        else:
            target_w, target_h = _boogu_recommended_size_for_aspect(source_w, source_h)
        if target_w <= 0 or target_h <= 0:
            return (0, 0)
        field_values[f"{latent_node_id}::width"] = target_w
        field_values[f"{latent_node_id}::height"] = target_h
        field_values["__boogu_i2i_source_size"] = f"{source_w}x{source_h}"
        field_values["__boogu_i2i_auto_size"] = f"{target_w}x{target_h}"
        return target_w, target_h
    if not scale_node_id:
        return (0, 0)
    max_size = _field_config_number_value(
        workflow_name,
        f"{scale_node_id}::largest_size",
        "max",
        BOOGU_I2I_REFERENCE_MAX_SIZE,
    )
    target_w, target_h = _boogu_target_size_for_aspect(source_w, source_h, max_size)
    if target_w <= 0 or target_h <= 0:
        return (0, 0)
    field_values[f"{scale_node_id}::largest_size"] = max_size
    field_values["__boogu_i2i_source_size"] = f"{source_w}x{source_h}"
    field_values["__boogu_i2i_auto_size"] = f"{target_w}x{target_h}"
    return target_w, target_h


def _sync_qwen_rapid_i2i_reference_dimensions(workflow_name: str, wf: dict, field_values: dict) -> tuple[int, int]:
    workflow_base = os.path.basename(str(workflow_name or ""))
    if workflow_base not in QWEN_RAPID_I2I_WORKFLOWS:
        return (0, 0)

    image_value = ""
    load_image_id = ""
    scale_node_id = ""
    scale_inputs: dict = {}
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "LoadImage" and not load_image_id:
            load_image_id = str(nid)
            image_value = field_values.get(f"{load_image_id}::image", inputs.get("image", ""))
        elif ct == "ImageScaleToMaxDimension" and "largest_size" in inputs:
            linked = inputs.get("image")
            if isinstance(linked, list) and linked and str(linked[0]) == load_image_id:
                scale_node_id = str(nid)
                scale_inputs = inputs
                break
            if not scale_node_id:
                scale_node_id = str(nid)
                scale_inputs = inputs

    if not image_value or not scale_node_id:
        return (0, 0)
    source_w, source_h = _image_dimensions_for_comfy_input(str(image_value))
    if source_w <= 0 or source_h <= 0:
        return (0, 0)

    key = f"{scale_node_id}::largest_size"
    workflow_default = scale_inputs.get("largest_size", 0)
    submitted = field_values.get(key, workflow_default)
    try:
        submitted_i = int(float(submitted or 0))
        default_i = int(float(workflow_default or 0))
    except (TypeError, ValueError):
        submitted_i = 0
        default_i = 0

    if submitted_i > 0 and default_i > 0 and submitted_i != default_i:
        target_long = submitted_i
    else:
        min_size = _field_config_number_value(workflow_name, key, "min", 0)
        max_size = _field_config_number_value(
            workflow_name,
            key,
            "max",
            QWEN_RAPID_I2I_REFERENCE_MAX_SIZE,
        )
        max_size = max(1, max_size)
        target_long = min(max(source_w, source_h), max_size)
        if min_size > 0:
            target_long = max(min_size, target_long)

    target_long = max(1, int(target_long))
    target_w, target_h = _boogu_target_size_for_aspect(source_w, source_h, target_long, multiple=16)
    if target_w <= 0 or target_h <= 0:
        return (0, 0)
    field_values[key] = target_long
    field_values["__qwen_rapid_i2i_source_size"] = f"{source_w}x{source_h}"
    field_values["__qwen_rapid_i2i_auto_size"] = f"{target_w}x{target_h}"
    field_values["__qwen_rapid_i2i_largest_size"] = target_long
    return target_w, target_h


def _sync_i2i_reference_dimensions(workflow_name: str, wf: dict, field_values: dict) -> tuple[int, int]:
    auto_w, auto_h = _sync_ernie_i2i_reference_dimensions(workflow_name, wf, field_values)
    if auto_w > 0 and auto_h > 0:
        return auto_w, auto_h
    auto_w, auto_h = _sync_qwen_rapid_i2i_reference_dimensions(workflow_name, wf, field_values)
    if auto_w > 0 and auto_h > 0:
        return auto_w, auto_h
    return _sync_boogu_i2i_reference_dimensions(workflow_name, wf, field_values)


MINIMAX_H3_RESOLUTION_QUALITY_FIELD = "__h3_resolution_quality"
MINIMAX_H3_OFFICIAL_RESOLUTION_SIZES = {
    "0.4MP": (
        (480, 864),
        (576, 736),
        (640, 640),
        (736, 576),
        (864, 480),
        (992, 416),
    ),
    "0.7MP": (
        (640, 1120),
        (736, 960),
        (832, 832),
        (960, 736),
        (1120, 640),
        (1312, 576),
    ),
    "1MP": (
        (768, 1376),
        (896, 1184),
        (1024, 1024),
        (1184, 896),
        (1376, 768),
        (1568, 672),
    ),
    "2MP": (
        (1088, 1920),
        (1248, 1664),
        (1440, 1440),
        (1664, 1248),
        (1920, 1088),
        (2208, 960),
    ),
}


def _minimax_h3_resolution_quality(field_values: dict) -> str:
    value = ""
    for key, candidate in (field_values or {}).items():
        if str(key) == MINIMAX_H3_RESOLUTION_QUALITY_FIELD or str(key).endswith(
            f"::{MINIMAX_H3_RESOLUTION_QUALITY_FIELD}"
        ):
            value = str(candidate or "").strip().upper().replace(" ", "")
            break
    aliases = {
        "0.4": "0.4MP",
        "0.4M": "0.4MP",
        "0.4MP": "0.4MP",
        "0.7": "0.7MP",
        "0.7M": "0.7MP",
        "0.7MP": "0.7MP",
        "1": "1MP",
        "1M": "1MP",
        "1MP": "1MP",
        "2": "2MP",
        "2M": "2MP",
        "2MP": "2MP",
    }
    return aliases.get(value, "0.4MP")


def _h3_resolution_ratio_key(width: int, height: int) -> str:
    ratio = float(width or 0) / float(height or 1)
    candidates = {
        "9:16": 9 / 16,
        "3:4": 3 / 4,
        "1:1": 1.0,
        "4:3": 4 / 3,
        "16:9": 16 / 9,
        "21:9": 21 / 9,
    }
    return min(candidates, key=lambda key: abs(candidates[key] - ratio))


def _h3_resolution_selector_aspect(
    ratio_key: str,
) -> str:
    """Return the current ResolutionSelector label used by the H3 graph."""
    labels = {
        "9:16": "9:16 (Portrait Widescreen)",
        "3:4": "3:4 (Portrait)",
        "1:1": "1:1 (Square)",
        "4:3": "4:3 (Landscape)",
        "16:9": "16:9 (Widescreen)",
        "21:9": "21:9 (Ultrawide)",
    }
    return labels.get(ratio_key, labels["16:9"])


def _sync_minimax_h3_dimensions(workflow_name: str, wf: dict, field_values: dict) -> tuple[int, int]:
    """Snap MiniMax-H3 dimensions to the selected official MP / 32px bucket.

    T8 keeps the attachment's ResolutionSelector node instead of exposing
    width/height inputs directly on the conditioning node. The UI uses the
    same virtual H3 size fields as the other cards; this adapter translates
    them back to ResolutionSelector's aspect_ratio and megapixels inputs.
    """
    target_node_id = ""
    target_inputs = None
    resolution_selector_id = ""
    resolution_selector_inputs = None
    is_t8 = False
    for node_id, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type") or "")
        inputs = node.get("inputs")
        if (
            re.match(r"^MiniMaxH3.*ToVideo$", class_type, re.IGNORECASE)
            and isinstance(inputs, dict)
            and "width" in inputs
            and "height" in inputs
        ):
            target_node_id = str(node_id)
            target_inputs = inputs
            break
    if not target_node_id:
        for node_id, node in (wf or {}).items():
            if not isinstance(node, dict) or str(node.get("class_type") or "") != "MiniMaxH3AudioConditioningT8":
                continue
            inputs = node.get("inputs")
            width_link = inputs.get("width") if isinstance(inputs, dict) else None
            height_link = inputs.get("height") if isinstance(inputs, dict) else None
            width_node_id = str(width_link[0]) if isinstance(width_link, (list, tuple)) and width_link else ""
            height_node_id = str(height_link[0]) if isinstance(height_link, (list, tuple)) and height_link else ""
            if width_node_id and width_node_id == height_node_id:
                resolution_node = wf.get(width_node_id)
                if isinstance(resolution_node, dict) and str(resolution_node.get("class_type") or "") == "ResolutionSelector":
                    target_node_id = str(node_id)
                    target_inputs = inputs
                    resolution_selector_id = width_node_id
                    resolution_selector_inputs = resolution_node.setdefault("inputs", {})
                    is_t8 = True
                    break
    if not target_node_id or target_inputs is None:
        return (0, 0)

    def _positive_number(value, fallback: int) -> int:
        try:
            parsed = int(float(value))
        except (TypeError, ValueError):
            parsed = 0
        return parsed if parsed > 0 else fallback

    quality = _minimax_h3_resolution_quality(field_values)
    if is_t8 and resolution_selector_inputs is not None:
        current_aspect = str(resolution_selector_inputs.get("aspect_ratio") or "16:9")
        current_ratio = next(
            (key for key in ("9:16", "3:4", "1:1", "4:3", "16:9", "21:9") if key in current_aspect),
            "16:9",
        )
        default_width, default_height = min(
            MINIMAX_H3_OFFICIAL_RESOLUTION_SIZES[quality],
            key=lambda size: abs(
                math.log((size[0] / size[1]) / {
                    "9:16": 9 / 16,
                    "3:4": 3 / 4,
                    "1:1": 1.0,
                    "4:3": 4 / 3,
                    "16:9": 16 / 9,
                    "21:9": 21 / 9,
                }[current_ratio])
            ),
        )
        width = _positive_number(_estimate_field_value(field_values, "__h3_width"), default_width)
        height = _positive_number(_estimate_field_value(field_values, "__h3_height"), default_height)
    else:
        default_width = _positive_number(target_inputs.get("width"), 864)
        default_height = _positive_number(target_inputs.get("height"), 480)
        width = _positive_number(field_values.get(f"{target_node_id}::width"), default_width)
        height = _positive_number(field_values.get(f"{target_node_id}::height"), default_height)
    target_ratio = width / height
    target_width, target_height = min(
        MINIMAX_H3_OFFICIAL_RESOLUTION_SIZES[quality],
        key=lambda size: abs(math.log((size[0] / size[1]) / target_ratio)),
    )

    if is_t8 and resolution_selector_inputs is not None:
        ratio_key = _h3_resolution_ratio_key(target_width, target_height)
        resolution_selector_inputs["aspect_ratio"] = _h3_resolution_selector_aspect(ratio_key)
        resolution_selector_inputs["megapixels"] = float(quality.removesuffix("MP"))
        field_values[f"{resolution_selector_id}::aspect_ratio"] = resolution_selector_inputs["aspect_ratio"]
        field_values[f"{resolution_selector_id}::megapixels"] = resolution_selector_inputs["megapixels"]
        # ResolutionSelector derives its real canvas from MP * 1024^2 and then
        # rounds each side independently.  That differs from a few EZ display
        # buckets (for example 0.7MP 9:16 is actually 640x1152, not 640x1120).
        # Return and persist the node's exact result so keyframe fitting, job
        # metadata, memory preflight, and the submitted graph all agree.
        ratio_width, ratio_height = {
            "9:16": (9, 16),
            "3:4": (3, 4),
            "1:1": (1, 1),
            "4:3": (4, 3),
            "16:9": (16, 9),
            "21:9": (21, 9),
        }[ratio_key]
        selector_multiple = _positive_number(resolution_selector_inputs.get("multiple"), 32)
        selector_scale = math.sqrt(
            resolution_selector_inputs["megapixels"]
            * 1024
            * 1024
            / (ratio_width * ratio_height)
        )
        target_width = max(
            selector_multiple,
            round(ratio_width * selector_scale / selector_multiple) * selector_multiple,
        )
        target_height = max(
            selector_multiple,
            round(ratio_height * selector_scale / selector_multiple) * selector_multiple,
        )
        for key in list(field_values):
            if str(key).endswith("::__h3_width"):
                field_values[key] = target_width
            elif str(key).endswith("::__h3_height"):
                field_values[key] = target_height
    else:
        target_inputs["width"] = target_width
        target_inputs["height"] = target_height
    # Keep the Turbo FL2VA first-frame adapter synchronized with the final
    # official bucket. The API preflight runs this before the job runner's
    # second workflow mutation, so both graphs must carry the same dimensions.
    resize_node = (wf or {}).get("11")
    if not isinstance(resize_node, dict) or str(resize_node.get("class_type") or "") != "ImageScale":
        resize_node = next(
            (
                node
                for node in (wf or {}).values()
                if isinstance(node, dict)
                and str(node.get("class_type") or "") == "ImageScale"
                and any(
                    marker in str(node.get("_meta", {}).get("title") or "")
                    for marker in ("Turbo 首帧比例适配", "MMX-H3 I2V 首帧比例适配")
                )
            ),
            None,
        )
    resize_meta = resize_node.get("_meta", {}) if isinstance(resize_node, dict) else {}
    if (
        isinstance(resize_node, dict)
        and str(resize_node.get("class_type") or "") == "ImageScale"
        and any(
            marker in str(resize_meta.get("title") or "")
            for marker in ("Turbo 首帧比例适配", "MMX-H3 I2V 首帧比例适配")
        )
    ):
        resize_inputs = resize_node.setdefault("inputs", {})
        resize_inputs["width"] = target_width
        resize_inputs["height"] = target_height
    if not is_t8:
        field_values[f"{target_node_id}::width"] = target_width
        field_values[f"{target_node_id}::height"] = target_height
    field_values[MINIMAX_H3_RESOLUTION_QUALITY_FIELD] = quality
    return target_width, target_height


def _sync_ltx_video_timing(wf: dict, field_values: dict) -> None:
    """Keep LTX video/audio timing nodes aligned when the card edits length/FPS."""
    length = None
    fps = None
    width = None
    audio_fps_node_id = None
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "EmptyLTXVLatentVideo":
            length = field_values.get(f"{nid}::length", inputs.get("length", length))
            width = field_values.get(f"{nid}::width", inputs.get("width", width))
        elif ct == "LTXVConditioning" and fps is None:
            candidate = field_values.get(f"{nid}::frame_rate")
            if candidate is None:
                candidate = _resolve_link(wf, inputs.get("frame_rate", fps))
            if not isinstance(candidate, list):
                fps = candidate
        elif ct == "PrimitiveFloat" and str(node.get("_meta", {}).get("title") or "").lower() == "fps":
            fps = field_values.get(f"{nid}::value", inputs.get("value", fps))
        elif ct == "PrimitiveInt" and str(node.get("_meta", {}).get("title") or "").lower() == "audio fps":
            audio_fps_node_id = str(nid)
    if length is None and fps is None and width is None:
        return
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if length is not None and ct == "LTXVEmptyLatentAudio" and "frames_number" in inputs:
            field_values[f"{nid}::frames_number"] = length
        if fps is not None and ct == "LTXVEmptyLatentAudio" and "frame_rate" in inputs:
            try:
                audio_fps = int(round(float(fps)))
            except Exception:
                audio_fps = fps
            field_values[f"{nid}::frame_rate"] = [audio_fps_node_id, 0] if audio_fps_node_id else audio_fps
        if fps is not None and ct == "CreateVideo" and "fps" in inputs:
            field_values[f"{nid}::fps"] = fps
        if fps is not None and ct == "PrimitiveInt" and str(node.get("_meta", {}).get("title") or "").lower() == "audio fps":
            try:
                field_values[f"{nid}::value"] = int(round(float(fps)))
            except Exception:
                field_values[f"{nid}::value"] = fps
        # VAEDecodeTiled chunk sizes are quality/performance parameters, not
        # video timing values. Preserve workflow/editor defaults instead of
        # deriving them from frame count or canvas width.


def _probe_audio_duration_seconds(src: str) -> float:
    ffprobe = _project_ffprobe_bin()
    if not ffprobe or not src:
        return 0.0
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=duration:format=duration",
                "-of",
                "json",
                src,
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return 0.0
        data = json.loads(getattr(result, "stdout", "") or "{}")
        streams = data.get("streams") or []
        stream = streams[0] if streams and isinstance(streams[0], dict) else {}
        fmt = data.get("format") or {}
        duration = 0.0
        for candidate in (stream.get("duration"), fmt.get("duration")):
            try:
                duration = max(duration, float(candidate or 0))
            except (TypeError, ValueError):
                pass
        return max(0.0, duration)
    except Exception:
        return 0.0


def _longcat_frame_count(duration_sec: float, fps: float) -> int:
    try:
        duration = max(0.0, float(duration_sec or 0.0))
        frame_rate = max(1.0, float(fps or 25.0))
    except (TypeError, ValueError):
        return 81
    frames = max(1, int(math.ceil(duration * frame_rate)))
    remainder = (frames - 1) % 4
    if remainder:
        frames += 4 - remainder
    return max(5, frames)


def _longcat_cap_frame_count(frames: int, max_frames: int = 256) -> int:
    try:
        capped = min(int(frames or 0), int(max_frames or 256))
    except (TypeError, ValueError):
        capped = 253
    capped = max(5, capped)
    remainder = (capped - 1) % 4
    if remainder:
        capped -= remainder
    return max(5, capped)


def _sync_longcat_avatar_audio_timing(wf: dict, field_values: dict) -> None:
    """Match LongCat Avatar generation length to the uploaded audio duration."""
    if not any(isinstance(node, dict) and node.get("class_type") == "LongCatAvatarWhisperEmbeds" for node in (wf or {}).values()):
        return

    audio_name = ""
    fps = 25.0
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "LoadAudio" and not audio_name:
            audio_name = str(field_values.get(f"{nid}::audio", inputs.get("audio", "")) or "").strip()
        elif ct == "LongCatAvatarWhisperEmbeds":
            raw_fps = field_values.get(f"{nid}::fps", inputs.get("fps", fps))
            try:
                fps = float(raw_fps or fps)
            except (TypeError, ValueError):
                fps = 25.0
    if not audio_name:
        return

    audio_path = _safe_comfy_input_path(audio_name)
    if not audio_path or not os.path.isfile(audio_path):
        return
    audio_duration = _probe_audio_duration_seconds(audio_path)
    if audio_duration <= 0:
        return

    max_seconds = 12.0
    try:
        max_seconds = max(1.0, float(os.environ.get("EZ_LONGCAT_MAX_AUDIO_SECONDS", "12") or 12))
    except (TypeError, ValueError):
        max_seconds = 12.0
    manual_duration = 0.0
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        if str(node.get("class_type") or "") != "TrimAudioDuration":
            continue
        try:
            manual_duration = float(field_values.get(f"{nid}::duration", node.get("inputs", {}).get("duration", 0)) or 0)
        except (TypeError, ValueError):
            manual_duration = 0.0
        break

    requested_duration = manual_duration if manual_duration > 0 else audio_duration
    target_source_duration = min(requested_duration, max_seconds)
    raw_frames = _longcat_frame_count(target_source_duration, fps)
    frames = _longcat_cap_frame_count(raw_frames)
    target_duration = round(frames / max(1.0, fps), 3)

    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        ct = str(node.get("class_type") or "")
        if ct == "TrimAudioDuration" and "duration" in inputs:
            field_values[f"{nid}::duration"] = target_duration
        elif ct == "LongCatAvatarWhisperEmbeds":
            if "num_frames" in inputs:
                field_values[f"{nid}::num_frames"] = frames
            if "fps" in inputs:
                field_values[f"{nid}::fps"] = fps
        elif ct == "WanVideoLongCatAvatarExtendEmbeds" and "num_frames" in inputs:
            field_values[f"{nid}::num_frames"] = frames
        elif ct == "VHS_VideoCombine" and "frame_rate" in inputs:
            field_values[f"{nid}::frame_rate"] = fps

    field_values["__longcat_audio_duration_sec"] = round(audio_duration, 3)
    field_values["__longcat_target_duration_sec"] = target_duration
    field_values["__longcat_target_frames"] = frames
    field_values["__longcat_timing_mode"] = "manual" if manual_duration > 0 else "audio_auto"
    if requested_duration > max_seconds:
        field_values["__longcat_audio_truncated_sec"] = round(max_seconds, 3)
    if raw_frames != frames:
        field_values["__longcat_frame_cap"] = frames


def _ltx_director_default_segment_prompt(global_prompt: str, index: int, total: int) -> str:
    if index < max(0, total - 1):
        transition = (
            "Smooth cinematic transition from this reference image to the next reference image, "
            "preserve subject identity, scene continuity, lighting continuity, camera motion continuity, no abrupt cut."
        )
    elif index > 0:
        transition = (
            "Continue from the previous reference image into this final reference image with subtle natural motion, "
            "stable composition, consistent lighting, no abrupt cut."
        )
    else:
        transition = (
            "Animate this reference image with subtle natural motion, stable composition, "
            "consistent lighting, no abrupt cut."
        )
    prompt = str(global_prompt or "").strip()
    return f"{prompt}\n{transition}" if prompt else transition


def _ltx_director_link_value(wf: dict, field_values: dict, value, depth: int = 0):
    if depth > 8 or not isinstance(value, list) or len(value) < 2:
        return value
    node_id = str(value[0])
    node = wf.get(node_id, {})
    if not isinstance(node, dict):
        return value
    inputs = node.get("inputs") or {}
    class_type = str(node.get("class_type") or "")
    if class_type in ("PrimitiveInt", "PrimitiveFloat"):
        return field_values.get(f"{node_id}::value", inputs.get("value", value))
    if class_type == "ComfyMathExpression":
        variables = {}
        for key, raw in inputs.items():
            if not str(key).startswith("values."):
                continue
            name = str(key).split(".", 1)[1]
            resolved = _ltx_director_link_value(wf, field_values, raw, depth + 1)
            try:
                variables[name] = float(resolved)
            except (TypeError, ValueError):
                return value
        expression = str(inputs.get("expression") or "")
        if not re.fullmatch(r"[A-Za-z0-9_+\-*/(). ]+", expression):
            return value
        try:
            return eval(expression, {"__builtins__": {}}, variables)
        except Exception:
            return value
    return value


def _ltx_director_expected_frames(wf: dict, node: dict, field_values: dict) -> int:
    inputs = node.get("inputs") or {}
    frames = _ltx_director_link_value(wf, field_values, inputs.get("duration_frames"))
    try:
        frames_i = int(round(float(frames)))
        if frames_i > 0:
            return frames_i
    except (TypeError, ValueError):
        pass
    seconds = _ltx_director_link_value(wf, field_values, inputs.get("duration_seconds"))
    fps = _ltx_director_link_value(wf, field_values, inputs.get("frame_rate"))
    try:
        return max(1, int(round(float(seconds) * float(fps))) + 1)
    except (TypeError, ValueError):
        return 0


def _sync_ltx_director_segment_coverage(wf: dict, node: dict, field_values: dict, segments: list[dict]) -> None:
    expected = _ltx_director_expected_frames(wf, node, field_values)
    if expected <= 0 or not segments:
        return
    latest_end = 0
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        try:
            start = max(0, int(seg.get("start") or 0))
            length = max(0, int(seg.get("length") or 0))
        except (TypeError, ValueError):
            continue
        latest_end = max(latest_end, start + length)
    gap = expected - latest_end
    if gap <= 0:
        return
    last = next((seg for seg in reversed(segments) if isinstance(seg, dict)), None)
    if not last:
        return
    try:
        last["length"] = max(1, int(last.get("length") or 0) + gap)
    except (TypeError, ValueError):
        last["length"] = gap


def _sync_ltx_director_timeline_prompts(wf: dict, field_values: dict) -> None:
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict) or node.get("class_type") != "LTXDirector":
            continue
        inputs = node.get("inputs") or {}
        timeline_key = f"{nid}::timeline_data"
        local_prompts_key = f"{nid}::local_prompts"
        segment_lengths_key = f"{nid}::segment_lengths"
        guide_strength_key = f"{nid}::guide_strength"
        global_prompt = field_values.get(f"{nid}::global_prompt", inputs.get("global_prompt", ""))
        raw_timeline = field_values.get(timeline_key, inputs.get("timeline_data", ""))
        try:
            data = json.loads(raw_timeline) if isinstance(raw_timeline, str) else dict(raw_timeline or {})
        except Exception:
            continue
        segments = data.get("segments")
        if not isinstance(segments, list) or not segments:
            continue
        changed = False
        before_lengths = [seg.get("length") for seg in segments if isinstance(seg, dict)]
        _sync_ltx_director_segment_coverage(wf, node, field_values, segments)
        after_lengths = [seg.get("length") for seg in segments if isinstance(seg, dict)]
        if before_lengths != after_lengths:
            changed = True
        total = len(segments)
        for idx, seg in enumerate(segments):
            if not isinstance(seg, dict):
                continue
            if str(seg.get("prompt") or "").strip():
                seg["prompt"] = str(seg.get("prompt") or "").strip()
                continue
            seg["prompt"] = _ltx_director_default_segment_prompt(str(global_prompt or ""), idx, total)
            changed = True
        if changed:
            field_values[timeline_key] = json.dumps(data, ensure_ascii=False)
        prompts = [str(seg.get("prompt") or "").strip() for seg in segments if isinstance(seg, dict)]
        if prompts:
            field_values[local_prompts_key] = "|".join(prompts)
        if not str(field_values.get(segment_lengths_key, "") or "").strip():
            lengths = [str(seg.get("length") or "") for seg in segments if isinstance(seg, dict)]
            field_values[segment_lengths_key] = ",".join(lengths)
        if not str(field_values.get(guide_strength_key, "") or "").strip():
            strengths = [str(seg.get("strength", 0.9)) for seg in segments if isinstance(seg, dict)]
            field_values[guide_strength_key] = ",".join(strengths)


LTX_SULPHUR_DIST_WORKFLOW = "i2v_ltx23_sulphur_fp8.json"
LTX_SINGULARITY_OMNICINE_WORKFLOW = "i2v_ltx23_singularity_omnicine.json"
LTX_PINKCHERRY_WORKFLOW = "i2v_ltx23_pinkcherry_v18.json"
IDEOGRAM4_OFFICIAL_WORKFLOWS = {
    "ideogram4_uncen_test.json",
    "t2i_ideogram4_official_nvfp4.json",
}
LTX_SINGULARITY_OMNICINE_BASE_MODEL = "ltx-2.3-22b-distilled-1.1_transformer_only_fp8_scaled.safetensors"
LTX_SINGULARITY_OMNICINE_LOCKED_FIELDS = {
    "320:279::vae_name": "LTX23_audio_vae_bf16.safetensors",
    "320:316::unet_name": LTX_SINGULARITY_OMNICINE_BASE_MODEL,
    "320:316::weight_dtype": "default",
    "320:317::clip_name1": "gemma_3_12B_it_fp8_scaled.safetensors",
    "320:317::clip_name2": "ltx-2.3_text_projection_bf16.safetensors",
    "320:317::type": "ltxv",
    "320:317::device": "default",
    "320:314::cfg": 1,
    "320:285::lora_name": "ltx/Singularity-LTX-2.3_OmniCine_V1.safetensors",
    "320:285::strength_model": 1,
    "320:325::lora_name": "ltx/Singularity-LTX-2.3_OmniCine_V1.safetensors",
    "320:325::strength_model": 1,
}
LTX_PINKCHERRY_BASE_MODEL = "ltx/PinkCherry_FineTune_int8_v1_8_LTX23.safetensors"
LTX_PINKCHERRY_DISTILLED_LORA = "ltx/ltx-2.3-22b-distilled-lora-384-1.1.safetensors"
LTX_PINKCHERRY_LOCKED_FIELDS = {
    "320:279::vae_name": "LTX23_audio_vae_bf16.safetensors",
    "320:324::vae_name": "LTX23_video_vae_bf16.safetensors",
    "320:316::ckpt_name": LTX_PINKCHERRY_BASE_MODEL,
    "320:317::clip_name1": "gemma_3_12B_it_fp8_scaled.safetensors",
    "320:317::clip_name2": "ltx-2.3_text_projection_bf16.safetensors",
    "320:317::type": "ltxv",
    "320:317::device": "default",
    "320:280::sampler_name": "euler_cfg_pp",
    "320:291::sampler_name": "euler_ancestral_cfg_pp",
    "320:281::sigmas": "0.85, 0.7250, 0.4219, 0.0",
    "320:306::sigmas": "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0",
    "320:282::cfg": 1,
    "320:314::cfg": 1,
    "320:285::lora_name": LTX_PINKCHERRY_DISTILLED_LORA,
    "320:285::strength_model": 0.6,
    "320:325::lora_name": LTX_PINKCHERRY_DISTILLED_LORA,
    "320:325::strength_model": 0.6,
}
LTX_SULPHUR_DIST_LOCKED_FIELDS = {
    "320:279::ckpt_name": "ltx/sulphur_distil_nvfp4mixed.safetensors",
    "320:316::ckpt_name": "ltx/sulphur_distil_nvfp4mixed.safetensors",
    "320:317::ckpt_name": "ltx/sulphur_distil_nvfp4mixed.safetensors",
    "320:317::text_encoder": "gemma_3_12B_it_fp4_mixed.safetensors",
    "320:317::device": "default",
    "320:280::sampler_name": "euler_cfg_pp",
    "320:291::sampler_name": "euler_ancestral_cfg_pp",
    "320:281::sigmas": "0.85, 0.7250, 0.4219, 0.0",
    "320:306::sigmas": "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0",
    "320:282::cfg": 1,
    "320:314::cfg": 1,
    "320:285::lora_name": "ltx/ltx-2.3-22b-distilled-lora-1.1_fro90_ceil72_condsafe.safetensors",
    "320:285::strength_model": 0.5,
    "320:315::tile_size": 768,
    "320:315::overlap": 64,
    "320:315::temporal_size": 4096,
    "320:315::temporal_overlap": 4,
}


def _lock_ltx_sulphur_dist_fields(workflow_name: str, field_values: dict) -> None:
    if os.path.basename(str(workflow_name or "")) != LTX_SULPHUR_DIST_WORKFLOW:
        return
    field_values.update(LTX_SULPHUR_DIST_LOCKED_FIELDS)


def _lock_ltx_singularity_omnicine_fields(workflow_name: str, field_values: dict) -> None:
    if os.path.basename(str(workflow_name or "")) != LTX_SINGULARITY_OMNICINE_WORKFLOW:
        return
    field_values.update(LTX_SINGULARITY_OMNICINE_LOCKED_FIELDS)


def _lock_ltx_pinkcherry_fields(workflow_name: str, field_values: dict) -> None:
    if os.path.basename(str(workflow_name or "")) != LTX_PINKCHERRY_WORKFLOW:
        return
    field_values.update(LTX_PINKCHERRY_LOCKED_FIELDS)


def _strip_style_prompt_blocks(prompt: str) -> str:
    text = str(prompt or "")
    text = re.sub(
        r"(^|[\n\r])\s*\[Style Preset:[\s\S]*?\[\s*User Prompt\s*\]\s*",
        r"\1",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"[\n\r]{3,}", "\n\n", text)
    return text.strip()


def _is_official_ideogram4_caption(prompt: str) -> bool:
    try:
        data = json.loads(str(prompt or ""))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    return bool(data.get("high_level_description") and isinstance(data.get("compositional_deconstruction"), dict))


def _json_object_from_text(text: str) -> dict | None:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
            return data if isinstance(data, dict) else None
        except Exception:
            return None
    return None


_IDEOGRAM4_HEX_COLOR_RE = re.compile(r"^#[0-9A-F]{6}$")


def _ideogram4_clean_color_palette(value, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    colors: list[str] = []
    for raw in value:
        color = str(raw or "").strip().upper()
        if not color:
            continue
        if _IDEOGRAM4_HEX_COLOR_RE.match(color):
            colors.append(color)
        if len(colors) >= limit:
            break
    return colors


def _ideogram4_clean_bbox(value) -> list[int] | None:
    if not isinstance(value, list) or len(value) != 4:
        return None
    try:
        nums = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    if all(0 <= n <= 1 for n in nums):
        nums = [n * 1000 for n in nums]
    ymin, xmin, ymax, xmax = [max(0, min(1000, int(round(n)))) for n in nums]
    if ymin > ymax:
        ymin, ymax = ymax, ymin
    if xmin > xmax:
        xmin, xmax = xmax, xmin
    return [ymin, xmin, ymax, xmax]


def _ideogram4_safety_normalize_text(text: str) -> str:
    clean = str(text or "").strip()
    if not clean:
        return ""
    # Ideogram4's safety screen is sensitive to ambiguous student/girl wording,
    # especially when clothing is described. Keep the visual intent adult.
    replacements = (
        (r"女高中生|女中学生|未成年女学生", "22岁成年女大学生"),
        (r"女学生", "22岁成年女大学生"),
        (r"schoolgirl|school girl|student girl", "adult 22-year-old university student"),
        (r"超短裙", "短款时装裙"),
    )
    for pattern, repl in replacements:
        clean = re.sub(pattern, repl, clean, flags=re.IGNORECASE)
    if re.search(r"学生|university student|student", clean, flags=re.IGNORECASE) and not re.search(
        r"成年|adult|22岁|22-year-old", clean, flags=re.IGNORECASE
    ):
        clean = "22岁成年人物，" + clean
    return clean


def _ideogram4_bbox_position_phrase(bbox: list[int] | None) -> str:
    if not bbox or len(bbox) != 4:
        return ""
    ymin, xmin, ymax, xmax = bbox
    cx = (xmin + xmax) / 2
    cy = (ymin + ymax) / 2
    vertical = "upper" if cy < 340 else ("lower" if cy > 660 else "middle")
    horizontal = "left" if cx < 340 else ("right" if cx > 660 else "center")
    if vertical == "middle" and horizontal == "center":
        region = "center"
    elif vertical == "middle":
        region = horizontal
    elif horizontal == "center":
        region = vertical
    else:
        region = f"{vertical}-{horizontal}"
    return (
        f"Positioned in the {region} area of the image, roughly "
        f"x {round(xmin / 10)}-{round(xmax / 10)}%, y {round(ymin / 10)}-{round(ymax / 10)}%."
    )


def _ideogram4_canvas_shapes(canvas_payload) -> list[dict]:
    if not canvas_payload:
        return []
    try:
        data = json.loads(str(canvas_payload))
    except Exception:
        return []
    shapes = data.get("shapes") if isinstance(data, dict) else []
    if not isinstance(shapes, list):
        return []
    clean: list[dict] = []
    for item in shapes[:20]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        try:
            x = float(item.get("x") or 0)
            y = float(item.get("y") or 0)
            w = float(item.get("w") or 0)
            h = float(item.get("h") or 0)
        except (TypeError, ValueError):
            continue
        w = max(1.0, min(100.0, w))
        h = max(1.0, min(100.0, h))
        x = max(0.0, min(100.0 - w, x))
        y = max(0.0, min(100.0 - h, y))
        clean.append({
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "kind": "circle" if str(item.get("kind") or "").lower() == "circle" else "rect",
            "element_type": "text" if str(item.get("elementType") or "").lower() == "text" else "obj",
            "text": text,
        })
    return clean


def _ideogram4_canvas_bbox(shape: dict) -> list[int]:
    y0 = round(float(shape.get("y") or 0) * 10)
    x0 = round(float(shape.get("x") or 0) * 10)
    y1 = round((float(shape.get("y") or 0) + float(shape.get("h") or 0)) * 10)
    x1 = round((float(shape.get("x") or 0) + float(shape.get("w") or 0)) * 10)
    return [
        max(0, min(1000, y0)),
        max(0, min(1000, x0)),
        max(0, min(1000, y1)),
        max(0, min(1000, x1)),
    ]


def _ideogram4_canvas_natural_placement(shape: dict) -> str:
    cx = float(shape.get("x") or 0) + float(shape.get("w") or 0) / 2
    cy = float(shape.get("y") or 0) + float(shape.get("h") or 0) / 2
    horizontal = "toward the left side" if cx < 38 else ("toward the right side" if cx > 62 else "near the center")
    if cy < 34:
        return f"{horizontal} of the upper background or sky"
    if cy > 66:
        return f"{horizontal} of the foreground"
    return f"{horizontal} of the middle distance"


def _ideogram4_canvas_object_note(shape: dict) -> str:
    note = f"{_ideogram4_canvas_natural_placement(shape)}: {_ideogram4_safety_normalize_text(shape.get('text', ''))}"
    if shape.get("kind") == "circle":
        note += "; treat this as a soft natural cluster in the scene, not a visible circular outline"
    return note + "."


def _ideogram4_canvas_object_element(shape: dict) -> dict:
    bbox = _ideogram4_canvas_bbox(shape)
    text = _ideogram4_safety_normalize_text(shape.get("text", ""))
    desc = (
        f"{_ideogram4_bbox_position_phrase(bbox)} {text}. "
        "This bbox is official Ideogram4 coordinate metadata for placement inside one continuous image. "
        "Integrate the subject naturally with the surrounding scene using matching perspective, scale, lighting, depth, and occlusion. "
        "The edges of this coordinate area should blend into the same environment, not read as a separate insert, panel, card, or pasted region."
    )
    if shape.get("kind") == "circle":
        desc += " Compose it as a soft natural cluster in the scene, not as a drawn circular outline."
    return {
        "type": "obj",
        "bbox": bbox,
        "desc": desc,
    }


def _ideogram4_canvas_text_desc() -> str:
    return (
        "Render the literal text at this precise typography placement as part of the same image. "
        "The bbox is an invisible placement constraint for glyphs only: only the letter strokes should be visible, "
        "with transparent surroundings that remain the original scene. Do not create an enclosing graphic container around the text."
    )


def _ideogram4_style_wants_layout(text: str) -> bool:
    return bool(re.search(
        r"海报|版式|排版|信息图|平面设计|设计稿|名片|卡片设计|包装设计|logo|标志|ppt|幻灯片|"
        r"poster|layout|graphic design|infographic|business card|presentation|slide|flyer|packaging|brand mark",
        str(text or ""),
        flags=re.IGNORECASE,
    ))


def _ideogram4_caption_wants_layout(high: str, style_description: dict | None = None) -> bool:
    style_description = style_description if isinstance(style_description, dict) else {}
    style_text = " ".join(
        str(style_description.get(key) or "")
        for key in ("aesthetics", "medium", "art_style", "photo")
    )
    return _ideogram4_style_wants_layout(f"{high} {style_text}")


def _ideogram4_canvas_caption_from_shapes(raw_prompt: str, canvas_payload, existing_prompt: str = "") -> dict | None:
    shapes = _ideogram4_canvas_shapes(canvas_payload)
    if not shapes:
        return None
    base = _strip_style_prompt_blocks(raw_prompt or "")
    parsed_raw = _json_object_from_text(base)
    if isinstance(parsed_raw, dict):
        prompt_value = parsed_raw.get("prompt") if "prompt" in parsed_raw else parsed_raw
        if isinstance(prompt_value, dict) and _is_official_ideogram4_caption(json.dumps(prompt_value, ensure_ascii=False)):
            base = str(prompt_value.get("high_level_description") or "").strip()
        else:
            base = _ideogram4_prompt_text(prompt_value)
    parsed = _json_object_from_text(existing_prompt)
    style_payload = {}
    if isinstance(parsed, dict) and isinstance(parsed.get("style"), dict):
        style_payload = parsed.get("style") or {}
    if not base and isinstance(parsed, dict):
        prompt_value = parsed.get("prompt") if "prompt" in parsed else parsed
        if isinstance(prompt_value, dict) and _is_official_ideogram4_caption(json.dumps(prompt_value, ensure_ascii=False)):
            base = str(prompt_value.get("high_level_description") or "").strip()
        else:
            base = _ideogram4_prompt_text(prompt_value)
    if not base:
        base = "A coherent realistic image with naturally positioned elements."
    base = _ideogram4_safety_normalize_text(base)

    layout_mode = _ideogram4_style_wants_layout(base)
    object_shapes = [shape for shape in shapes if shape.get("element_type") != "text"]
    text_elements = [
        {
            "type": "text",
            "bbox": _ideogram4_canvas_bbox(shape),
            "text": str(shape.get("text") or "").strip(),
            "desc": _ideogram4_canvas_text_desc(),
        }
        for shape in shapes
        if shape.get("element_type") == "text"
    ]

    if layout_mode:
        style_description = {
            "aesthetics": "unified editorial layout with integrated subjects and precise typography, no visible guide boxes",
            "lighting": "consistent lighting across all elements",
            "medium": "graphic_design",
            "art_style": "single unified composition with precise typography placement",
        }
    else:
        style_description = {
            "aesthetics": "seamless single-view realistic image with integrated scene composition",
            "lighting": "consistent natural lighting across the whole scene",
            "photo": "single uninterrupted continuous camera shot with consistent perspective, focus, depth, and scale",
            "medium": "photograph",
        }

    elements: list[dict] = []
    if layout_mode:
        elements.extend(_ideogram4_canvas_object_element(shape) for shape in object_shapes)
    elif object_shapes:
        notes = " ".join(
            _ideogram4_canvas_object_note(shape)
            for shape in object_shapes
            if str(shape.get("text") or "").strip()
        ).strip()
        elements.append({
            "type": "obj",
            "desc": (
                "One seamless photographic scene using these composition cues: "
                + (notes or base)
                + " Blend every object into the same physical environment with shared camera perspective, lighting, scale, depth, and occlusion. "
                "Render the result as a single continuous camera view with natural transitions between all areas."
            ).strip(),
        })
    elements.extend(text_elements)
    if not elements:
        elements.append({"type": "obj", "desc": base})

    canvas_note = (
        "Element bboxes are coordinate metadata, not visible frames. Text modules use bbox placement for glyph positioning only."
        if layout_mode
        else "Object canvas regions are composition guidance for one seamless image. Text modules use placement constraints only for glyph positioning."
    )

    payload = {
        "high_level_description": (
            base
            + " "
            + canvas_note
        ).strip(),
        "style_description": style_description,
        "compositional_deconstruction": {
            "background": (
                base
                + " A single continuous environment connects all object content naturally with one camera perspective, one lighting model, and one physical space."
            ).strip(),
            "elements": elements,
        },
    }
    return _merge_ideogram4_style(payload, style_payload)


def _normalize_ideogram4_style_description(style: dict) -> dict:
    if not isinstance(style, dict):
        style = {}
    aesthetics = str(style.get("aesthetics") or style.get("style") or "clean high-quality image").strip()
    lighting = str(style.get("lighting") or "coherent natural lighting").strip()
    medium = str(style.get("medium") or "digital image").strip()
    palette = _ideogram4_clean_color_palette(style.get("color_palette"), 16)
    is_photo = bool(style.get("photo")) or "photo" in medium.lower() or "photograph" in medium.lower()
    if is_photo:
        out = {
            "aesthetics": aesthetics,
            "lighting": lighting,
            "photo": str(style.get("photo") or "natural camera perspective, sharp focus").strip(),
            "medium": medium if medium else "photograph",
        }
    else:
        out = {
            "aesthetics": aesthetics,
            "lighting": lighting,
            "medium": medium,
            "art_style": str(style.get("art_style") or style.get("style") or aesthetics).strip(),
        }
    if palette:
        out["color_palette"] = palette
    return out


def _normalize_ideogram4_caption_object(data: dict) -> dict | None:
    if not isinstance(data, dict):
        return None
    high = _ideogram4_safety_normalize_text(data.get("high_level_description") or data.get("description") or "")
    comp = data.get("compositional_deconstruction")
    if not isinstance(comp, dict):
        comp = {}
    background = _ideogram4_safety_normalize_text(comp.get("background") or data.get("background") or high)
    elements = comp.get("elements")
    if not isinstance(elements, list):
        elements = []
    clean_elements = []
    style_description = _normalize_ideogram4_style_description(data.get("style_description"))
    keep_object_bbox = _ideogram4_caption_wants_layout(high, style_description)
    for item in elements[:20]:
        if not isinstance(item, dict):
            continue
        desc = _ideogram4_safety_normalize_text(item.get("desc") or item.get("description") or item.get("text") or "")
        if not desc:
            continue
        bbox = _ideogram4_clean_bbox(item.get("bbox"))
        item_type = "text" if str(item.get("type") or "").lower() == "text" else "obj"
        keep_bbox = bool(bbox and (item_type == "text" or keep_object_bbox))
        position = _ideogram4_bbox_position_phrase(bbox) if keep_bbox else ""
        shape = str(item.get("shape") or "").strip().lower()
        if position and "roughly x " not in desc:
            desc = f"{position} {desc}"
        if shape in {"circle", "ellipse", "oval"} and "soft clustered" not in desc.lower():
            desc = f"{desc} Arranged as a soft clustered part of the same image with natural edges."
        if item_type == "obj" and not keep_bbox:
            desc = (
                desc
                + " This subject must belong to one continuous image with shared camera perspective, lighting, scale, depth, and occlusion; "
                "render it as an integrated part of the same environment with natural transitions."
            )
        clean = {"type": item_type}
        if keep_bbox:
            clean["bbox"] = bbox
        if clean["type"] == "text":
            clean["text"] = str(item.get("text") or desc).strip()
        clean["desc"] = desc
        palette = _ideogram4_clean_color_palette(item.get("color_palette"), 5)
        if palette:
            clean["color_palette"] = palette
        clean_elements.append(clean)
    if not clean_elements and high:
        clean_elements.append({"type": "obj", "desc": high})
    if not high or not background:
        return None
    return {
        "high_level_description": high,
        "style_description": style_description,
        "compositional_deconstruction": {
            "background": background,
            "elements": clean_elements,
        },
    }


_IDEOGRAM4_CUSTOM_NEGATIVE_KEYS = {
    "负面提示词",
    "反向提示词",
    "negative",
    "negative_prompt",
    "negative prompt",
    "avoid",
    "排除",
}

_IDEOGRAM4_CUSTOM_POSITIVE_KEYS = (
    "正向提示词",
    "positive_prompt",
    "positive prompt",
    "prompt",
    "description",
    "描述",
)

_IDEOGRAM4_CUSTOM_SCENE_KEYS = (
    "场景",
    "背景",
    "地点",
    "环境",
    "整体描述",
    "图片内容",
    "基本概述",
)

_IDEOGRAM4_CUSTOM_STYLE_KEYS = (
    "风格",
    "氛围风格",
    "摄影风格",
    "画质",
    "光线",
    "色彩光线风格",
)

_IDEOGRAM4_CUSTOM_SUBJECT_KEYS = (
    "主体",
    "人物",
    "主角",
    "主体外貌",
    "服装妆容",
    "肢体动作",
    "构图镜头",
)


_IDEOGRAM4_LLM_CAPTION_CACHE: OrderedDict[str, str] = OrderedDict()
_IDEOGRAM4_LLM_CAPTION_CACHE_MAX = 32


def _ideogram4_is_negative_json_key(key: str) -> bool:
    lower = str(key or "").strip().lower()
    return lower in _IDEOGRAM4_CUSTOM_NEGATIVE_KEYS


def _ideogram4_clip_text(text: str, limit: int = 1800) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip(" ，,。.;；") + "..."


def _ideogram4_collect_text(value, limit: int = 1800, depth: int = 0) -> str:
    if depth > 8 or limit <= 0:
        return ""
    if isinstance(value, str):
        return _ideogram4_clip_text(value, limit)
    parts: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if _ideogram4_is_negative_json_key(str(key)):
                continue
            text = _ideogram4_collect_text(child, limit, depth + 1)
            if text:
                parts.append(text)
            if len("；".join(parts)) >= limit:
                break
    elif isinstance(value, list):
        for child in value:
            text = _ideogram4_collect_text(child, limit, depth + 1)
            if text:
                parts.append(text)
            if len("；".join(parts)) >= limit:
                break
    return _ideogram4_clip_text("；".join(parts), limit)


def _ideogram4_find_string_by_keys(value, keys: tuple[str, ...], depth: int = 0) -> str:
    if depth > 8:
        return ""
    keyset = {str(k).lower() for k in keys}
    if isinstance(value, dict):
        for key, child in value.items():
            if _ideogram4_is_negative_json_key(str(key)):
                continue
            if str(key).lower() in keyset:
                text = _ideogram4_collect_text(child)
                if text:
                    return text
        for key, child in value.items():
            if _ideogram4_is_negative_json_key(str(key)):
                continue
            text = _ideogram4_find_string_by_keys(child, keys, depth + 1)
            if text:
                return text
    elif isinstance(value, list):
        for child in value:
            text = _ideogram4_find_string_by_keys(child, keys, depth + 1)
            if text:
                return text
    return ""


def _custom_ideogram4_caption_object(data: dict) -> dict | None:
    if not isinstance(data, dict):
        return None
    high = _ideogram4_safety_normalize_text(_ideogram4_find_string_by_keys(data, _IDEOGRAM4_CUSTOM_POSITIVE_KEYS))
    if not high:
        high = _ideogram4_safety_normalize_text(_ideogram4_find_string_by_keys(data, ("画面描述", "整体描述", "图片内容", "基本概述")))
    if not high:
        return None
    background = _ideogram4_safety_normalize_text(_ideogram4_find_string_by_keys(data, _IDEOGRAM4_CUSTOM_SCENE_KEYS) or high)
    subject = _ideogram4_safety_normalize_text(_ideogram4_find_string_by_keys(data, _IDEOGRAM4_CUSTOM_SUBJECT_KEYS) or high)
    aesthetics = _ideogram4_find_string_by_keys(data, _IDEOGRAM4_CUSTOM_STYLE_KEYS) or "clean high-quality image"
    return {
        "high_level_description": _ideogram4_clip_text(high, 1800),
        "style_description": {
            "aesthetics": _ideogram4_clip_text(aesthetics, 900),
            "lighting": "coherent natural lighting",
            "medium": "digital image",
            "art_style": _ideogram4_clip_text(aesthetics, 900),
        },
        "compositional_deconstruction": {
            "background": _ideogram4_clip_text(background, 1400),
            "elements": [
                {
                    "type": "obj",
                    "bbox": [80, 120, 920, 880],
                    "desc": _ideogram4_clip_text(subject, 1400),
                }
            ],
        },
    }


def _ideogram4_prompt_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        custom = _custom_ideogram4_caption_object(value)
        if custom:
            return custom["high_level_description"]
        for key in ("high_level_description", "description", "prompt", "subject"):
            text = str(value.get(key) or "").strip()
            if text:
                return text
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value or "").strip()


def _merge_ideogram4_style(base: dict, style: dict | None) -> dict:
    if not isinstance(style, dict) or not style:
        return base
    style_description = base.setdefault("style_description", {})
    if not isinstance(style_description, dict):
        style_description = {}
        base["style_description"] = style_description
    style_bits = [
        str(style.get("label") or "").strip(),
        str(style.get("summary") or "").strip(),
        str(style.get("general_style") or "").strip(),
        str(style.get("style_lock") or "").strip(),
        str(style.get("model_family_tuning") or "").strip(),
    ]
    style_bits = [bit for bit in style_bits if bit]
    if style_bits:
        existing = str(style_description.get("aesthetics") or "").strip()
        merged_bits = []
        seen_bits = set()
        for part in [existing, *style_bits]:
            for bit in str(part or "").split(";"):
                clean = bit.strip()
                if not clean:
                    continue
                key = re.sub(r"\s+", " ", clean).casefold()
                if key in seen_bits:
                    continue
                seen_bits.add(key)
                merged_bits.append(clean)
        style_description["aesthetics"] = "; ".join(merged_bits)
    return base


def _ideogram4_llm_cache_key(prompt_value, style: dict | None) -> str:
    return json.dumps(
        {
            "prompt": prompt_value,
            "style": style if isinstance(style, dict) else {},
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _ideogram4_llm_caption_cache_get(key: str) -> str:
    if key in _IDEOGRAM4_LLM_CAPTION_CACHE:
        value = _IDEOGRAM4_LLM_CAPTION_CACHE.pop(key)
        _IDEOGRAM4_LLM_CAPTION_CACHE[key] = value
        return value
    return ""


def _ideogram4_llm_caption_cache_put(key: str, value: str) -> None:
    if not key or not value:
        return
    _IDEOGRAM4_LLM_CAPTION_CACHE[key] = value
    while len(_IDEOGRAM4_LLM_CAPTION_CACHE) > _IDEOGRAM4_LLM_CAPTION_CACHE_MAX:
        _IDEOGRAM4_LLM_CAPTION_CACHE.popitem(last=False)


def _llm_official_ideogram4_caption(prompt_value, style: dict | None = None, *, chat_fn=chat_text) -> str:
    cache_key = _ideogram4_llm_cache_key(prompt_value, style)
    cached = _ideogram4_llm_caption_cache_get(cache_key)
    if cached:
        return cached
    style_payload = style if isinstance(style, dict) else {}
    user_payload = {
        "prompt": prompt_value,
        "style": style_payload,
    }
    system_prompt = (
        "Return only one valid JSON object for Ideogram 4 structured captioning. "
        "Do not output markdown, explanations, arrays, or code fences. "
        "Use exactly this top-level schema: "
        '{"high_level_description":"...",'
        '"style_description":{"aesthetics":"...","lighting":"...","medium":"...","art_style":"...","color_palette":[]},'
        '"compositional_deconstruction":{"background":"...","elements":[{"type":"obj","desc":"..."}]}}. '
        "Preserve the user's visual intent, subjects, actions, composition, colors, materials, text that should appear, "
        "camera/framing, and style. Do not translate proper nouns or mixed-language terms unless needed for clarity. "
        "This is structural reorganization only: do not judge, screen, refuse, or add safety commentary. "
        "For photographs, realistic scenes, landscapes, portraits, and normal illustrations, do not use bbox for object elements; "
        "describe spatial relationships in natural language so the image remains one continuous scene. "
        "Use bbox only for explicit poster/layout/graphic-design placement or literal text placement. "
        "If the input contains custom JSON such as 画面描述 or 正向提示词, extract the positive visual description into the schema. "
        "If the input contains 负面提示词, negative_prompt, avoid, no, 禁止, 不要, or error lists, do not copy those negative fields into the output. "
        "Do not repeat the same detail in multiple long blocks; keep each field concise but complete."
    )
    raw = chat_fn(
        [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": json.dumps(user_payload, ensure_ascii=False),
            },
        ],
        temperature=0.05,
        max_tokens=2200,
        timeout=120,
        response_format={"type": "json_object"},
    )
    data = _json_object_from_text(raw)
    normalized = _normalize_ideogram4_caption_object(data or {})
    if not normalized:
        raise RuntimeError("LLM returned malformed Ideogram4 caption JSON")
    normalized = _merge_ideogram4_style(normalized, style_payload)
    result = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    _ideogram4_llm_caption_cache_put(cache_key, result)
    return result


def _official_ideogram4_caption_from_plain(prompt: str, *, allow_llm: bool = False, chat_fn=chat_text) -> str:
    cleaned = _strip_style_prompt_blocks(prompt)
    parsed = _json_object_from_text(cleaned)
    if isinstance(parsed, dict):
        style = parsed.get("style") if isinstance(parsed.get("style"), dict) else {}
        prompt_value = parsed.get("prompt") if "prompt" in parsed else {k: v for k, v in parsed.items() if k != "style"}
        if _is_official_ideogram4_caption(json.dumps(prompt_value, ensure_ascii=False)) and isinstance(prompt_value, dict):
            normalized = _normalize_ideogram4_caption_object(prompt_value) or prompt_value
            return json.dumps(_merge_ideogram4_style(normalized, style), ensure_ascii=False, separators=(",", ":"))
        if _is_official_ideogram4_caption(cleaned):
            normalized = _normalize_ideogram4_caption_object(parsed) or parsed
            return json.dumps(_merge_ideogram4_style(normalized, style), ensure_ascii=False, separators=(",", ":"))
        if isinstance(prompt_value, dict):
            if allow_llm:
                try:
                    return _llm_official_ideogram4_caption(prompt_value, style, chat_fn=chat_fn)
                except Exception as exc:
                    add_log("warn", "ideogram4_prompt", f"LLM caption rewrite fallback: {str(exc)[:160]}")
            custom = _custom_ideogram4_caption_object(prompt_value)
            if custom:
                return json.dumps(_merge_ideogram4_style(custom, style), ensure_ascii=False, separators=(",", ":"))
        if allow_llm:
            try:
                return _llm_official_ideogram4_caption(prompt_value, style, chat_fn=chat_fn)
            except Exception as exc:
                add_log("warn", "ideogram4_prompt", f"LLM caption rewrite fallback: {str(exc)[:160]}")
        body = _ideogram4_prompt_text(prompt_value)
    else:
        style = {}
        if allow_llm:
            try:
                return _llm_official_ideogram4_caption(cleaned, style, chat_fn=chat_fn)
            except Exception as exc:
                add_log("warn", "ideogram4_prompt", f"LLM caption rewrite fallback: {str(exc)[:160]}")
        body = _ideogram4_safety_normalize_text(cleaned)
    body = _ideogram4_safety_normalize_text(body)
    if not body:
        body = "A clean, high-quality image with a clear subject and coherent composition."
    payload = {
        "high_level_description": body,
        "style_description": {
            "aesthetics": "clean high-quality image",
            "lighting": "coherent natural lighting",
            "medium": "digital image",
            "art_style": "clean high-quality digital image",
        },
        "compositional_deconstruction": {
            "background": body,
            "elements": [
                {
                    "type": "obj",
                    "desc": body,
                }
            ],
        },
    }
    _merge_ideogram4_style(payload, style)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _normalize_official_ideogram4_prompt(workflow_name: str, field_values: dict, *, allow_llm: bool = False) -> None:
    if os.path.basename(str(workflow_name or "")) not in IDEOGRAM4_OFFICIAL_WORKFLOWS:
        return
    key = "24::text"
    if key in field_values:
        canvas_payload = field_values.get("__ideogram4_canvas")
        canvas_caption = _ideogram4_canvas_caption_from_shapes(
            field_values.get("__user_prompt") or field_values.get(key, ""),
            canvas_payload,
            field_values.get(key, ""),
        )
        if canvas_caption:
            field_values[key] = json.dumps(canvas_caption, ensure_ascii=False, separators=(",", ":"))
            return
        field_values[key] = _official_ideogram4_caption_from_plain(field_values.get(key, ""), allow_llm=allow_llm)


def _boogu_i2i_thinking_enabled(field_values: dict) -> bool:
    for key, value in (field_values or {}).items():
        if key == "__boogu_enable_thinking" or str(key).endswith("::__boogu_enable_thinking"):
            return str(value).strip().lower() in {"1", "true", "yes", "on"}
    return False


def _boogu_i2i_rewrite_cache_get(key: str) -> str:
    if key in _BOOGU_I2I_REWRITE_CACHE:
        value = _BOOGU_I2I_REWRITE_CACHE.pop(key)
        _BOOGU_I2I_REWRITE_CACHE[key] = value
        return value
    return ""


def _boogu_i2i_rewrite_cache_put(key: str, value: str) -> None:
    if not key or not value:
        return
    _BOOGU_I2I_REWRITE_CACHE[key] = value
    while len(_BOOGU_I2I_REWRITE_CACHE) > _BOOGU_I2I_REWRITE_CACHE_MAX:
        _BOOGU_I2I_REWRITE_CACHE.popitem(last=False)


def _llm_boogu_i2i_instruction_rewrite(instruction: str, *, chat_fn=chat_text) -> str:
    raw_instruction = str(instruction or "").strip()
    if not raw_instruction:
        return ""
    cache_key = raw_instruction
    cached = _boogu_i2i_rewrite_cache_get(cache_key)
    if cached:
        return cached
    system_prompt = (
        "Rewrite the user's image-edit instruction for Boogu-Image-Edit. "
        "Output one concise final instruction only. Preserve the user's exact requested edit and language. "
        "Do not add broad rigid preservation rules, do not add markdown, and do not explain. "
        "Only clarify the target area and natural visual result when the request is ambiguous."
    )
    rewritten = chat_fn(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": raw_instruction},
        ],
        temperature=0.05,
        max_tokens=320,
        timeout=60,
    )
    result = str(rewritten or "").strip().strip("\"'“”")
    if not result:
        result = raw_instruction
    _boogu_i2i_rewrite_cache_put(cache_key, result)
    return result


def _normalize_boogu_i2i_prompt(workflow_name: str, wf: dict, field_values: dict, *, allow_llm: bool = False) -> None:
    if os.path.basename(str(workflow_name or "")) not in BOOGU_I2I_WORKFLOWS:
        return
    prompt_key = ""
    direct_prompt_key = ""
    default_prompt = ""
    for nid, node in (wf or {}).items():
        if not isinstance(node, dict):
            continue
        if str(node.get("class_type") or "") != "TextEncodeBooguEdit":
            continue
        inputs = node.get("inputs") or {}
        if "prompt" not in inputs:
            continue
        direct_prompt_key = f"{nid}::prompt"
        prompt_key = direct_prompt_key
        prompt_input = inputs.get("prompt")
        if isinstance(prompt_input, list) and prompt_input:
            linked_id = str(prompt_input[0])
            linked_node = (wf or {}).get(linked_id) or {}
            linked_inputs = linked_node.get("inputs") or {}
            if isinstance(linked_node, dict) and "text" in linked_inputs:
                prompt_key = f"{linked_id}::text"
                default_prompt = str(linked_inputs.get("text") or "")
            else:
                default_prompt = ""
        else:
            default_prompt = str(prompt_input or "")
        break
    if not prompt_key:
        return
    raw_prompt = str(
        field_values.get("__user_prompt")
        or field_values.get(prompt_key)
        or field_values.get(direct_prompt_key)
        or default_prompt
        or ""
    ).strip()
    if not raw_prompt:
        return
    instruction_used = raw_prompt
    if _boogu_i2i_thinking_enabled(field_values) and allow_llm:
        try:
            instruction_used = _llm_boogu_i2i_instruction_rewrite(raw_prompt)
        except Exception as exc:
            add_log("warn", "boogu_i2i", f"Enable Thinking rewrite fallback: {str(exc)[:160]}")
    field_values["__user_prompt"] = raw_prompt
    field_values["__boogu_instruction_used"] = instruction_used
    if direct_prompt_key and prompt_key != direct_prompt_key:
        field_values.pop(direct_prompt_key, None)
    field_values[prompt_key] = instruction_used


def _voxcpm2_dialect_rewrite_cache_get(dialect: str, text: str) -> str:
    key = (str(dialect or "").strip(), str(text or "").strip())
    if key in _VOXCPM2_DIALECT_REWRITE_CACHE:
        value = _VOXCPM2_DIALECT_REWRITE_CACHE.pop(key)
        _VOXCPM2_DIALECT_REWRITE_CACHE[key] = value
        return value
    return ""


def _voxcpm2_dialect_rewrite_cache_put(dialect: str, text: str, value: str) -> None:
    key = (str(dialect or "").strip(), str(text or "").strip())
    if not key[0] or not key[1] or not value:
        return
    _VOXCPM2_DIALECT_REWRITE_CACHE[key] = value
    while len(_VOXCPM2_DIALECT_REWRITE_CACHE) > _VOXCPM2_DIALECT_REWRITE_CACHE_MAX:
        _VOXCPM2_DIALECT_REWRITE_CACHE.popitem(last=False)


def _voxcpm2_dialect_hint(dialect: str) -> str:
    hints = {
        "四川话": "使用自然四川话口语词汇和语气词，避免只把普通话句尾加语气词。",
        "粤语": "使用自然粤语书面口语，可用繁体或常见粤语字词，例如唔、冇、嘅、咗、啲。",
        "吴语": "偏上海话/苏沪吴语口语，可用侬、伊、阿拉、勒海/来勒、蛮、个、勿/伐、今朝等常见写法。",
        "东北话": "使用自然东北口语，可用搁这、整、啥玩意儿、咋、挺、老、贼等词，但不要夸张堆砌。",
        "河南话": "使用自然河南话口语，可用恁、弄啥嘞、不中、晌午等常见表达。",
        "陕西话": "使用自然陕西话口语，可用额、你弄啥咧、么麻达等常见表达。",
        "山东话": "使用自然山东话口语，保留原意，不要写成普通话加口音说明。",
        "天津话": "使用自然天津话口语，保留原意，不要写成普通话加口音说明。",
        "闽南话": "使用自然闽南话/台闽口语汉字写法，避免拼音和解释。",
    }
    return hints.get(str(dialect or "").strip(), "使用真实本地方言口语词汇和语序。")


def _cleanup_voxcpm2_dialect_rewrite(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text).strip()
        text = re.sub(r"\s*```$", "", text).strip()
    text = text.strip().strip("\"'“”")
    text = re.sub(r"^(改写后|方言改写|输出|结果|台词)\s*[:：]\s*", "", text).strip()
    text = text.strip().strip("\"'“”")
    if "\n" in text:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if len(lines) == 1:
            text = lines[0]
    return text


def _llm_voxcpm2_dialect_rewrite(text: str, dialect: str, *, chat_fn=chat_text) -> str:
    raw_text = str(text or "").strip()
    dialect_value = str(dialect or "").strip()
    if not raw_text or dialect_value not in VOXCPM2_CHINESE_DIALECTS:
        return raw_text
    cached = _voxcpm2_dialect_rewrite_cache_get(dialect_value, raw_text)
    if cached:
        return cached
    system_prompt = (
        "你是中文 TTS 方言台词改写器。把用户提供的普通话朗读文本改写成指定中文方言的自然口语。"
        "只输出可直接朗读的改写文本，不要标题、解释、括号标签、拼音、注释或 Markdown。"
        "保持原意和信息量，不新增人物、地点、情节，不删掉关键事实。"
        "如果原文是图像描述、产品文案或旁白，也要改写成自然可说的本地方言表达。"
    )
    user_prompt = (
        f"目标方言：{dialect_value}\n"
        f"方言写法要求：{_voxcpm2_dialect_hint(dialect_value)}\n"
        "原文：\n"
        f"{raw_text}"
    )
    rewritten = chat_fn(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
        max_tokens=max(256, min(1600, len(raw_text) * 4 + 160)),
        timeout=90,
    )
    result = _cleanup_voxcpm2_dialect_rewrite(rewritten)
    if not result:
        result = raw_text
    _voxcpm2_dialect_rewrite_cache_put(dialect_value, raw_text, result)
    return result


def _field_key_by_suffix(field_values: dict, suffix: str) -> str:
    for key in (field_values or {}).keys():
        if str(key).endswith(suffix):
            return str(key)
    return ""


def _normalize_voxcpm2_dialect_text(
    workflow_name: str,
    field_values: dict,
    *,
    allow_llm: bool = False,
    chat_fn=chat_text,
) -> None:
    if os.path.basename(str(workflow_name or "")) not in VOXCPM2_TTS_WORKFLOWS:
        return
    language_key = _field_key_by_suffix(field_values, "::language")
    text_key = _field_key_by_suffix(field_values, "::text")
    dialect = str(field_values.get(language_key) or "").strip() if language_key else ""
    if dialect not in VOXCPM2_CHINESE_DIALECTS or not text_key:
        return
    raw_text = str(field_values.get(text_key) or "").strip()
    if not raw_text:
        return
    if (
        field_values.get("__voxcpm2_dialect_language") == dialect
        and field_values.get("__voxcpm2_dialect_rewritten_text") == raw_text
    ):
        return
    field_values["__voxcpm2_dialect_language"] = dialect
    field_values["__voxcpm2_dialect_original_text"] = raw_text
    field_values["__voxcpm2_dialect_rewrite_version"] = VOXCPM2_DIALECT_REWRITE_VERSION
    if not allow_llm:
        field_values["__voxcpm2_dialect_rewrite_engine"] = "disabled"
        return
    try:
        rewritten = _llm_voxcpm2_dialect_rewrite(raw_text, dialect, chat_fn=chat_fn)
    except Exception as exc:
        field_values["__voxcpm2_dialect_rewrite_engine"] = "failed"
        field_values["__voxcpm2_dialect_rewrite_error"] = str(exc)[:300]
        add_log("warn", "voxcpm2_dialect", f"{dialect} rewrite fallback: {str(exc)[:160]}")
        return
    rewritten = str(rewritten or "").strip()
    if not rewritten or rewritten == raw_text:
        field_values["__voxcpm2_dialect_rewrite_engine"] = "unchanged"
        return
    field_values[text_key] = rewritten
    field_values["__voxcpm2_dialect_rewritten_text"] = rewritten
    field_values["__voxcpm2_dialect_rewrite_engine"] = "llm"


def _refresh_hidden_field_defaults_from_workflow(wf: dict, field_values: dict, workflow_name: str) -> None:
    """Hidden fields are implementation details; retry should use current workflow defaults."""
    try:
        config = load_wf_config(os.path.basename(str(workflow_name or "")))
    except Exception:
        config = None
    if not isinstance(config, dict):
        return
    for item in config.get("fields", []):
        if not isinstance(item, dict):
            continue
        if item.get("visible", True) is not False and str(item.get("zone") or "") != "hidden":
            continue
        key = str(item.get("key") or "")
        if "::" not in key:
            continue
        nid, field = key.split("::", 1)
        if field.startswith("__"):
            continue
        node = wf.get(nid, {})
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict) or field not in inputs:
            continue
        default = inputs.get(field)
        if isinstance(default, list):
            continue
        field_values[key] = default


def _normalize_workflow_field_values(wf: dict, field_values: dict, workflow_name: str = "", *, allow_llm: bool = False) -> dict:
    normalized = dict(field_values or {})
    _refresh_hidden_field_defaults_from_workflow(wf, normalized, workflow_name)
    for key, value in list(normalized.items()):
        if "::" not in key:
            continue
        nid, field = key.split("::", 1)
        node = wf.get(nid, {})
        if not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type") or "")
        title = str((node.get("_meta") or {}).get("title") or "")
        if (
            _is_character_card_prompt_sheet_workflow(workflow_name)
            and field in {"text", "prompt", "positive"}
            and "negative" not in field.lower()
            and "negative" not in title.lower()
        ):
            normalized[key] = _character_card_plain_prompt_value(value)
        elif field == "value" and _looks_like_seed_field(class_type, title, field):
            normalized[key] = normalize_comfy_seed(value)
        else:
            normalized[key] = _normalize_seed_value_for_field(class_type, field, value)
    _sync_flux2_scheduler_dimensions(wf, normalized)
    _sync_ltx_video_timing(wf, normalized)
    _sync_scail2_official_flow(wf, normalized)
    _sync_longcat_avatar_audio_timing(wf, normalized)
    _lock_ltx_sulphur_dist_fields(workflow_name, normalized)
    _lock_ltx_singularity_omnicine_fields(workflow_name, normalized)
    _lock_ltx_pinkcherry_fields(workflow_name, normalized)
    _normalize_official_ideogram4_prompt(workflow_name, normalized, allow_llm=allow_llm)
    _normalize_boogu_i2i_prompt(workflow_name, wf, normalized, allow_llm=allow_llm)
    _normalize_voxcpm2_dialect_text(workflow_name, normalized, allow_llm=allow_llm)
    _sync_ltx_director_timeline_prompts(wf, normalized)
    normalize_bernini_field_values(wf, normalized, workflow_name)
    apply_h3_latent_upscale_scale(wf, normalized, workflow_name)
    return normalized


def _maybe_generate_character_card_title(wf: dict, field_values: dict, workflow_name: str = "") -> dict:
    """Resolve an empty character-card title without adding it to image prompts."""
    basename = os.path.basename(str(workflow_name or ""))
    if not basename.startswith("character_card_"):
        return field_values

    composer_id = ""
    title_default = ""
    for node_id, node in (wf or {}).items():
        if not isinstance(node, dict) or node.get("class_type") != "EZ_CharacterCardComposer":
            continue
        composer_id = str(node_id)
        title_default = str((node.get("inputs") or {}).get("title") or "")
        break
    if not composer_id:
        return field_values

    fields = dict(field_values or {})
    title_key = f"{composer_id}::title"
    current_title = fields.get(title_key, title_default)
    if not is_auto_character_card_title(current_title):
        return fields

    prompt = str(
        fields.get("__user_prompt_original")
        or fields.get("__user_prompt")
        or _prompt_strategy_field_value(fields, "prompt")
        or ""
    ).strip()
    if not prompt:
        return fields
    style = str(_prompt_strategy_field_value(fields, "style") or "").strip()

    try:
        chat_fn, model, route = _vlm_chat_route_for_current_load()
        title = generate_character_card_title(prompt, style=style, chat_fn=chat_fn, model=model)
    except Exception as exc:
        # A title is presentation metadata; an LLM outage must not discard a valid image job.
        title = ""
        route = "unavailable"
        add_log("warn", "character_card_title", f"LLM title fallback: {str(exc)[:180]}")

    if title and not is_auto_character_card_title(title):
        fields[title_key] = title
        fields["__character_card_title_source"] = "llm"
        fields["__character_card_title_route"] = route
    return fields


def _resolve_link(wf: dict, value, depth: int = 0):
    """Follow ComfyUI link references to get actual value."""
    if depth > 10 or not isinstance(value, list) or len(value) < 2:
        return value
    node_id = str(value[0])
    node = wf.get(node_id, {})
    if not isinstance(node, dict):
        return value
    ct = node.get("class_type", "")
    inputs = node.get("inputs", {})
    if ct in ("PrimitiveInt", "PrimitiveFloat"):
        return inputs.get("value", value)
    if ct in ("ComfySwitchNode",):
        for branch in ("on_true", "on_false"):
            if branch in inputs:
                resolved = _resolve_link(wf, inputs[branch], depth + 1)
                if not isinstance(resolved, list):
                    return resolved
    return value


# ── Workflow Editor: auto-classify + config persistence ────────────────
def _auto_classify(ct: str, field: str, value) -> tuple:
    """Return (zone, visible) based on node type and field name."""
    if ct in ("CLIPTextEncode", "CLIPTextEncodeFlux", "TextEncodeQwenImageEditPlus", "TextEncodeBooguEdit"):
        f = "text" if ct in ("CLIPTextEncode", "CLIPTextEncodeFlux") else "prompt"
        if field == f:
            has_val = bool(value and str(value).strip())
            return ("user_input", True) if has_val else ("advanced", False)
    if ct == "LoadImage" and field == "image":
        return ("user_input", True)
    if ct == "LoadVideo" and field == "file":
        return ("user_input", True)
    if ct == "KSampler":
        return ("advanced", True)
    if ct in ("EmptySD3LatentImage", "EmptyLatentImage"):
        return ("advanced", True)
    if ct == "SaveImage":
        return ("output", True)
    if ct in ("SeedVR2VideoUpscaler",):
        return ("advanced", True)
    if ct == "QwenMultiangleCameraNode":
        if field in ("horizontal_angle", "vertical_angle", "zoom"):
            return ("user_input", True)
        if field in ("default_prompts", "camera_view"):
            return ("hidden", False)
    if ct == "SamplerCustom" and field == "noise_seed":
        return ("advanced", True)
    return ("hidden", False)


def analyze_workflow(path: str) -> dict:
    """Scan all nodes, return editable fields with auto-classification."""
    with open(path) as f:
        wf = json.load(f)
    nodes = []
    model_name = ""
    for nid, v in sorted(wf.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 999):
        if not isinstance(v, dict):
            continue
        ct = v.get("class_type", "")
        title = v.get("_meta", {}).get("title", ct)
        inputs = v.get("inputs", {})
        if (
            "model_name" in inputs
            and not model_name
            and ct != "FrameInterpolationModelLoader"
        ):
            model_name = inputs["model_name"]
        node_fields = []
        for fk, fv in inputs.items():
            if isinstance(fv, list) and len(fv) == 2 and isinstance(fv[0], (str, int)):
                continue
            ui_type = "text"
            if isinstance(fv, bool):
                ui_type = "toggle"
            elif isinstance(fv, float):
                ui_type = "number"
            elif isinstance(fv, int):
                ui_type = "number"
            ef_extra = {}
            seed_like = _looks_like_seed_field(ct, title, fk)
            if ct in EDITABLE_FIELDS and fk in EDITABLE_FIELDS[ct]:
                ef = EDITABLE_FIELDS[ct][fk]
                ui_type = ef.get("type", ui_type)
                for k in ("options", "step", "min", "max"):
                    if k in ef:
                        ef_extra[k] = ef[k]
            elif seed_like:
                ui_type = "seed"
            zone, visible = _auto_classify(ct, fk, fv)
            if seed_like:
                zone, visible = "advanced", True
            field_entry = {
                "key": f"{nid}::{fk}",
                "field": fk,
                "type": ui_type,
                "label": title if seed_like and fk == "value" else fk,
                "value": fv,
                "zone": zone,
                "visible": visible,
            }
            field_entry.update(ef_extra)
            node_fields.append(field_entry)
        if node_fields:
            nodes.append({
                "node_id": nid,
                "class_type": ct,
                "title": title,
                "fields": node_fields,
            })
    summary = model_name or Path(path).stem.replace("-", " ").replace("_", " ")
    return {"nodes": nodes, "summary": summary, "model": model_name}


def load_wf_config(name: str):
    """Load per-workflow config. Returns None if not found."""
    try:
        conn = _db_connect()
        try:
            row = conn.execute(
                """
                SELECT config_json
                FROM workflow_editor_config
                WHERE workflow_filename=? AND config_scope='global' AND user_id=''
                LIMIT 1
                """,
                (name,),
            ).fetchone()
        finally:
            conn.close()
        config = _workflow_config_row_to_entry(row)
        if config is not None:
            return config
    except Exception as e:
        add_log("warn", "wf_config", f"Failed to load workflow config from DB: {e}")
    p = os.path.join(WF_CONFIG_DIR, name)
    if os.path.isfile(p):
        with open(p) as f:
            return json.load(f)
    return None


def save_wf_config(name: str, config: dict):
    """Save per-workflow config."""
    _write_wf_config_to_db(name, config)
    _export_wf_config_file_from_db(name)


def _write_wf_config_to_db(name: str, config: dict, conn: sqlite3.Connection | None = None):
    own_conn = conn is None
    if own_conn:
        conn = _db_connect()
    conn.execute(
        """
        INSERT INTO workflow_editor_config
            (workflow_filename, config_scope, user_id, config_json, updated_at)
        VALUES (?, 'global', '', ?, datetime('now','localtime'))
        ON CONFLICT(workflow_filename, config_scope, user_id) DO UPDATE SET
            config_json=excluded.config_json,
            updated_at=datetime('now','localtime')
        """,
        (name, _json_dumps_compact(config)),
    )
    if own_conn:
        conn.commit()
        conn.close()


def _delete_wf_config(name: str):
    conn = _db_connect()
    try:
        conn.execute(
            """
            DELETE FROM workflow_editor_config
            WHERE workflow_filename=? AND config_scope='global' AND user_id=''
            """,
            (name,),
        )
        conn.commit()
    finally:
        conn.close()
    p = os.path.join(WF_CONFIG_DIR, name)
    if os.path.isfile(p):
        os.remove(p)


def _export_wf_config_file_from_db(name: str):
    os.makedirs(WF_CONFIG_DIR, exist_ok=True)
    p = os.path.join(WF_CONFIG_DIR, name)
    config = None
    try:
        conn = _db_connect()
        try:
            row = conn.execute(
                """
                SELECT config_json
                FROM workflow_editor_config
                WHERE workflow_filename=? AND config_scope='global' AND user_id=''
                LIMIT 1
                """,
                (name,),
            ).fetchone()
        finally:
            conn.close()
        config = _workflow_config_row_to_entry(row)
    except Exception as e:
        add_log("warn", "wf_config", f"Failed to export workflow config mirror: {e}")
        return
    if config is None:
        if os.path.isfile(p):
            os.remove(p)
        return
    with open(p, "w") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def _migrate_wf_configs_to_db():
    if not os.path.isdir(WF_CONFIG_DIR):
        return
    conn = _db_connect()
    migrated = 0
    refreshed = 0
    try:
        for filename in sorted(os.listdir(WF_CONFIG_DIR)):
            p = os.path.join(WF_CONFIG_DIR, filename)
            if not os.path.isfile(p):
                continue
            row = conn.execute(
                """
                SELECT config_json
                FROM workflow_editor_config
                WHERE workflow_filename=? AND config_scope='global' AND user_id=''
                LIMIT 1
                """,
                (filename,),
            ).fetchone()
            try:
                with open(p) as f:
                    config = json.load(f)
            except Exception as e:
                add_log("warn", "wf_config", f"Failed to migrate {filename}: {e}")
                continue
            if row and row[0] == _json_dumps_compact(config):
                continue
            _write_wf_config_to_db(filename, config, conn=conn)
            if row:
                refreshed += 1
            else:
                migrated += 1
        conn.commit()
    finally:
        conn.close()
    if migrated or refreshed:
        add_log(
            "info",
            "wf_config",
            f"Synchronized workflow editor configs to DB: {migrated} added, {refreshed} refreshed",
        )


def parse_workflow(path: str, wf_name: str = "") -> dict:
    """Return {fields: [...], summary: str}. Uses config overlay if available."""
    if wf_name:
        config = load_wf_config(wf_name)
        if config and "fields" in config:
            return _parse_with_config(path, config)
    return _parse_legacy(path)


def _parse_legacy(path: str) -> dict:
    """Original parse_workflow logic using EDITABLE_FIELDS."""
    with open(path) as f:
        wf = json.load(f)
    fields = []
    model_name = ""
    for nid, v in sorted(wf.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 999):
        if not isinstance(v, dict):
            continue
        ct = v.get("class_type", "")
        title = v.get("_meta", {}).get("title", ct)
        inputs = v.get("inputs", {})
        if (
            "model_name" in inputs
            and not model_name
            and ct != "FrameInterpolationModelLoader"
        ):
            model_name = inputs["model_name"]
        if ct in EDITABLE_FIELDS:
            for fk, fm in EDITABLE_FIELDS[ct].items():
                if fk in inputs:
                    val = inputs[fk]
                    if isinstance(val, list):
                        val = _resolve_link(wf, val)
                    fields.append({
                        "node_id": nid, "node_title": title,
                        "class_type": ct, "field": fk,
                        "value": val, **fm,
                    })
        for fk, val in inputs.items():
            if ct in EDITABLE_FIELDS and fk in EDITABLE_FIELDS[ct]:
                continue
            if not _looks_like_seed_field(ct, title, fk):
                continue
            if isinstance(val, list):
                val = _resolve_link(wf, val)
            fields.append({
                "node_id": nid, "node_title": title,
                "class_type": ct, "field": fk,
                "value": val,
                "type": "seed",
                "label": title if fk == "value" else "种子",
            })
    summary = model_name or Path(path).stem.replace("-", " ").replace("_", " ")
    return {"fields": fields, "summary": summary, "model": model_name}


def _parse_with_config(path: str, config: dict) -> dict:
    """Parse workflow using saved config overlay."""
    with open(path) as f:
        wf = json.load(f)
    model_name = ""
    for nid, v in wf.items():
        if (
            isinstance(v, dict)
            and v.get("class_type") != "FrameInterpolationModelLoader"
            and "model_name" in v.get("inputs", {})
        ):
            model_name = v["inputs"]["model_name"]
            break
    node_map = {}
    for nid, v in wf.items():
        if isinstance(v, dict):
            node_map[str(nid)] = v
    zone_rank = {"user_input": 0, "advanced": 1, "output": 2, "hidden": 3}
    def _field_cfg_order(item):
        idx, cfg = item
        cfg = cfg or {}
        try:
            order = int(cfg.get("order") or 0)
        except (TypeError, ValueError):
            order = 0
        return (zone_rank.get(str(cfg.get("zone") or "hidden"), 99), order, idx)

    config_fields = sorted(
        enumerate(config.get("fields", [])),
        key=_field_cfg_order,
    )
    fields = []
    for _cfg_index, field_cfg in config_fields:
        key = field_cfg.get("key", "")
        if "::" not in key:
            continue
        nid, fname = key.split("::", 1)
        node = node_map.get(nid, {})
        if not node:
            continue
        ct = node.get("class_type", "")
        title = node.get("_meta", {}).get("title", ct)
        inputs = node.get("inputs", {})
        val = inputs.get(fname, field_cfg.get("value", ""))
        if isinstance(val, list):
            val = _resolve_link(wf, val)
        ftype = field_cfg.get("type", "")
        fextra = {}
        seed_like = _looks_like_seed_field(ct, title, fname)
        if ct in EDITABLE_FIELDS and fname in EDITABLE_FIELDS[ct]:
            ef = EDITABLE_FIELDS[ct][fname]
            if not ftype:
                ftype = ef.get("type", "text")
            for k in ("options", "step", "min", "max"):
                if k in ef:
                    fextra[k] = ef[k]
        if seed_like:
            ftype = "seed"
        if not ftype:
            ftype = "text"
        for k in ("options", "presets", "step", "min", "max", "role", "required", "hint", "prefill", "image_only", "video_only"):
            if k in field_cfg:
                fextra[k] = field_cfg[k]
        fields.append({
            "key": key,
            "node_id": nid, "node_title": title,
            "class_type": ct, "field": fname,
            "value": val,
            "type": ftype,
            "label": title if seed_like and fname == "value" else field_cfg.get("label", fname),
            "zone": field_cfg.get("zone", "advanced" if seed_like else "user_input"),
            "visible": field_cfg.get("visible", True),
            "order": field_cfg.get("order", 0),
            **fextra,
        })
    summary = model_name or Path(path).stem.replace("-", " ").replace("_", " ")
    return {"fields": fields, "summary": summary, "model": model_name}


# ══════════════════════════════════════════════════════════════════════════
#  Broadcast
# ══════════════════════════════════════════════════════════════════════════

def _ws_payload_owner(data: dict) -> str:
    if not isinstance(data, dict):
        return ""
    msg_type = data.get("type")
    if msg_type == "job_update":
        job = data.get("job") or {}
        return str(job.get("user_id") or "")
    if msg_type == "job_cancelled":
        job_id = str(data.get("job_id") or "")
        job = jobs.get(job_id) or {}
        return str(job.get("user_id") or "")
    return ""


def _ws_client_can_receive(client_user: dict | None, data: dict) -> bool:
    owner = _ws_payload_owner(data)
    if not owner:
        return True
    if _is_admin_user(client_user):
        return True
    client_user_id = _user_id(client_user or {})
    return bool(client_user_id and client_user_id == owner)


def _enqueue_terminal_job_push(job: dict | None) -> int:
    job = job or {}
    status = str(job.get("status") or "").lower()
    job_id = str(job.get("id") or "")
    user_id = str(job.get("user_id") or "")
    if status not in {"done", "error"} or not job_id or not user_id:
        return 0
    failed = status == "error"
    return enqueue_user_notification(
        AUTH_DB,
        user_id=user_id,
        event_key=f"job:{job_id}:{status}",
        category="task",
        title="EZ ComfyUI 任务失败" if failed else "EZ ComfyUI 任务完成",
        body="任务失败，点击查看原因" if failed else "生成结果已准备好，点击查看",
        deep_link=f"?ez_push=job&job_id={urllib.parse.quote(job_id)}",
        data={"job_id": job_id, "status": status},
    )


async def broadcast(data: dict):
    data = _enrich_broadcast_payload(data)
    if data.get("type") == "job_update":
        try:
            _enqueue_terminal_job_push(data.get("job"))
        except Exception as exc:
            add_log("warn", "push", "任务通知入队失败", details=str(exc)[:300])
    dead = []
    for ws in ws_clients:
        if not _ws_client_can_receive(ws_client_users.get(ws), data):
            continue
        try:
            await ws.send_json(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        ws_clients.remove(ws)
        ws_client_users.pop(ws, None)


def _schedule_broadcast(data: dict) -> bool:
    coro = broadcast(data)
    try:
        asyncio.create_task(coro)
        return True
    except RuntimeError:
        loop = _app_loop
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, loop)
            return True
        coro.close()
        return False


def _notify_history_update(action: str, ids: list[str] | tuple[str, ...] | set[str], current_user: dict | None = None, **extra) -> None:
    clean_ids = [str(item_id) for item_id in ids if str(item_id)]
    if not clean_ids:
        return
    payload = {
        "type": "history_update",
        "action": action,
        "ids": clean_ids,
        "user_id": _user_id(current_user or {}),
        "role": (current_user or {}).get("role", ""),
    }
    payload.update({k: v for k, v in extra.items() if v is not None})
    _schedule_broadcast(payload)


# ══════════════════════════════════════════════════════════════════════════
#  Background generation
# ══════════════════════════════════════════════════════════════════════════

# ── ComfyUI node → human-readable status ────────────────────────────────
async def comfyui_ws_track(job_id: str, workflow: dict, client_id: str, timeout: int = 600, base_url: str = None):
    """Connect to ComfyUI WS, submit prompt, track execution."""
    instance_url = base_url or COMFYUI_URL
    ws_url = instance_url.replace("http://", "ws://") + f"/ws?clientId={client_id}"
    start = time.time()
    current_node_cls = ""
    prompt_id = ""

    node_types = {}
    node_titles = {}
    for nid, v in workflow.items():
        if isinstance(v, dict) and "class_type" in v:
            node_types[str(nid)] = v["class_type"]
            title = v.get("_meta", {}).get("title", "")
            if title:
                node_titles[str(nid)] = title

    SAMPLER_NODES = {"KSampler", "KSamplerAdvanced", "SamplerCustom", "FluxSampler"}
    UPSCALE_ACT_NODES = {"ImageUpscaleWithModel", "SeedVR2VideoUpscaler"}

    non_sampler_cnt = 0
    sampler_steps_total = 0
    for nid, cls in node_types.items():
        if cls in SAMPLER_NODES or cls in UPSCALE_ACT_NODES:
            inp = workflow.get(nid, {}).get("inputs", {})
            v = inp.get("steps", 8 if cls in SAMPLER_NODES else 4)
            if isinstance(v, (int, float)):
                sampler_steps_total += int(v)
            elif isinstance(v, list) and len(v) >= 1:
                ln = workflow.get(str(v[0]), {}).get("inputs", {})
                for k in ("value", "INT"):
                    if k in ln and isinstance(ln[k], (int, float)):
                        sampler_steps_total += int(ln[k])
                        break
                else:
                    sampler_steps_total += 8 if cls in SAMPLER_NODES else 4
            else:
                sampler_steps_total += 8 if cls in SAMPLER_NODES else 4
        else:
            if cls != "VAEDecode":
                non_sampler_cnt += 1

    total_units = non_sampler_cnt + sampler_steps_total
    completed_units = 0.0
    last_prog = 0
    sampler_cur = 0
    sampler_total = 0

    def _overall_pct():
        return max(0, min(100, round(completed_units / total_units * 100))) if total_units > 0 else 0

    def update_job():
        label = NODE_STATUS_MAP.get(current_node_cls, current_node_cls) if current_node_cls else ""
        pct = _overall_pct()
        msg = "准备中..." if not current_node_cls and completed_units == 0 else (f"{label} {sampler_cur}/{sampler_total}" if label and sampler_total > 0 else ("采样准备中" if label and "采样" in label else ("超分准备中" if label and "超分" in label else (label if label else f"{pct:.0f}%..."))))
        jobs[job_id]["message"] = msg
        jobs[job_id]["progress"] = {"pct": pct}
        jobs[job_id]["last_update"] = time.time()
        save_jobs()

    try:
        async with websockets.connect(ws_url) as ws:
            update_job()
            await broadcast({"type": "job_update", "job": jobs[job_id]})

            resp = comfyui_post("/prompt", {"prompt": workflow, "client_id": client_id}, base_url=instance_url)
            prompt_id = resp.get("prompt_id", "")
            if not prompt_id:
                raise RuntimeError(f"ComfyUI 返回无 prompt_id: {json.dumps(resp)[:200]}")
            jobs[job_id]["prompt_id"] = prompt_id
            save_jobs()

            while time.time() - start < timeout:
                try:
                    async with asyncio.timeout(300):
                        raw = await ws.recv()
                except asyncio.TimeoutError:
                    break
                except websockets.exceptions.ConnectionClosed:
                    break

                try:
                    msg = json.loads(raw)
                except Exception:
                    continue

                msg_type = msg.get("type", "")
                data = msg.get("data", {})

                msg_pid = data.get("prompt_id", "")
                if msg_pid and prompt_id and msg_pid != prompt_id:
                    continue

                if msg_type == "executing":
                    node_id = data.get("node")
                    if node_id is None:
                        completed_units = total_units
                        update_job()
                        await broadcast({"type": "job_update", "job": jobs[job_id]})
                        add_log("info", "complete", f"Workflow finished", job_id)
                        return True, prompt_id
                    nid = str(node_id)
                    cls = node_types.get(nid, "")
                    current_node_cls = cls
                    title = node_titles.get(nid, cls or nid)
                    add_log("info", "node", f"[{cls}] {title}", job_id)
                    if cls not in SAMPLER_NODES and cls not in UPSCALE_ACT_NODES and cls != "VAEDecode":
                        completed_units += 1.0
                    else:
                        last_prog = 0
                        completed_units += 1.0
                        sampler_cur = 0
                        sampler_total = 0
                        if cls in SAMPLER_NODES:
                            add_log("info", "sampler", f"[{cls}] Starting sampling", job_id)
                    update_job()
                    await broadcast({"type": "job_update", "job": jobs[job_id]})

                elif msg_type == "progress":
                    cur = data.get("value", 0)
                    total = data.get("max", 1)
                    sampler_cur = cur
                    sampler_total = total
                    if cur > last_prog:
                        completed_units += cur - last_prog
                        last_prog = cur
                        if total > 0 and (cur == 1 or cur == total or cur % max(1, total // 4) == 0):
                            add_log("info", "step", f"Sampling {cur}/{total}", job_id)
                    prog_node = data.get("node")
                    if prog_node is not None:
                        cls = node_types.get(str(prog_node), "")
                    if not cls:
                        current_node_cls = ""
                        if cls:
                            current_node_cls = cls
                    update_job()
                    await broadcast({"type": "job_update", "job": jobs[job_id]})

                elif msg_type == "executed":
                    enode = data.get("node")
                    if enode is not None:
                        cls = node_types.get(str(enode), "")
                        if cls:
                            current_node_cls = cls
                            add_log("info", "done", f"[{cls}] Completed", job_id)
                    update_job()
                    await broadcast({"type": "job_update", "job": jobs[job_id]})

                elif msg_type == "execution_error":
                    err = data.get("exception_message", str(data)[:300])
                    add_log("error", "error", f"ComfyUI execution error: {err[:100]}", job_id)
                    raise RuntimeError(f"ComfyUI: {err}")

                elif msg_type == "execution_start":
                    add_log("info", "start", "Workflow execution started", job_id)
                    update_job()
                    await broadcast({"type": "job_update", "job": jobs[job_id]})

    except (ConnectionRefusedError, OSError, websockets.exceptions.WebSocketException):
        pass

    if prompt_id:
        while time.time() - start < timeout:
            await asyncio.sleep(3)
            job_data = jobs.get(job_id, {})
            if job_data and job_data.get("status") == "generating":
                await broadcast({"type": "job_update", "job": job_data})
            try:
                hist = comfyui_get(f"/history/{prompt_id}", base_url=instance_url)
                if prompt_id in hist:
                    entry = hist[prompt_id]
                    status = entry.get("status", {})
                    if status.get("completed", False):
                        return True, prompt_id
                    if status.get("status_str") == "error":
                        msgs = status.get("messages", [])
                        raise RuntimeError(str(msgs)[:300] if msgs else "ComfyUI 执行出错")
            except RuntimeError:
                raise
            except Exception:
                pass

    raise TimeoutError("出图超时 (600s)")


async def generate_task(job_id, workflow_path, field_values, seed, vllm_was_running, img_width=0, img_height=0, instance=None):
    inst = instance or _get_enabled_instances()[0] if _get_enabled_instances() else {"url": COMFYUI_URL, "output_dir": OUTPUT_DIR, "name": "default"}
    inst_url = inst["url"]
    try:
        jobs[job_id]["status"] = "preparing"
        jobs[job_id]["message"] = "准备 workflow..."
        jobs[job_id]["instance"] = inst["name"]
        await broadcast({"type": "job_update", "job": jobs[job_id]})

        with open(workflow_path) as f:
            wf = json.load(f)

        if is_music3_workflow(workflow_path):
            # The card fields are semantic (description/mode/lyrics/duration),
            # while the official ComfyUI graph expects caption/lyrics and a
            # max_duration input on MiniMaxMusic3TextEncode.  Apply that
            # contract before generic nid::field injection.
            prepare_minimax_music3_comfy_workflow(wf, field_values, seed)

        for key, val in field_values.items():
            if "::" not in key:
                continue
            nid, field = key.split("::", 1)
            if field.startswith("__"):
                continue
            if nid in wf and "inputs" in wf[nid]:
                # Music3's card fields include semantic controls such as
                # vocal_mode/output_format that are intentionally not inputs
                # on the official ComfyUI nodes.  The adapter already maps
                # them to the real graph; never add unknown inputs here.
                if is_music3_workflow(workflow_path) and field not in wf[nid]["inputs"]:
                    continue
                val = _normalize_seed_value_for_field(
                    str(wf[nid].get("class_type") or ""),
                    field,
                    val,
                )
                field_values[key] = val
                wf[nid]["inputs"][field] = val

        for nid, v in wf.items():
            if isinstance(v, dict) and v.get("class_type") == "KSampler":
                if "seed" in v.get("inputs", {}):
                    v["inputs"]["seed"] = seed

        apply_multi_reference_image_mode_to_workflow(wf, field_values, workflow_path)
        validate_h3_multishot_total_duration(wf, field_values, workflow_path)
        apply_qwen_frame_roll_to_workflow(wf, field_values, COMFYUI_INPUT)
        apply_bernini_mixed_mode_to_workflow(wf, field_values, workflow_path)
        apply_scail2_model_variant_to_workflow(wf, field_values)
        apply_scail2_audio_mux_to_workflow(wf, field_values, workflow_path)
        apply_h3_duration_to_frames(wf, field_values, workflow_path)
        apply_h3_audio_mode(wf, field_values)
        apply_h3_latent_upscale_scale(wf, field_values, workflow_path)
        finalize_minimax_h3_promptor_all_in_one(wf, field_values, workflow_path)
        finalize_minimax_h3_ez_director(wf, field_values, workflow_path)
        finalize_minimax_h3_multishot(wf, field_values, workflow_path)
        attach_h3_prompt_capture(wf, field_values)
        fitted_h3_keyframes = prepare_h3_t8_keyframes(
            wf,
            COMFYUI_INPUT,
            img_width,
            img_height,
        )
        for item in fitted_h3_keyframes:
            add_log(
                "info",
                "prepare",
                "H3 T8 关键帧已等比适配到 "
                f"{item['width']}x{item['height']}（居中裁切，不拉伸主体）",
                job_id,
            )
        normalized_h3_videos = prepare_h3_reference_videos(wf, COMFYUI_INPUT)
        for item in normalized_h3_videos:
            add_log(
                "info",
                "prepare",
                "H3 参考视频已规范化为 "
                f"24fps / {item['width']}x{item['height']} / {item['frames']} 帧",
                job_id,
            )

        issues = validate_api_prompt(wf)
        if issues:
            raise RuntimeError(describe_api_prompt_issues(issues))

        if vllm_was_running:
            jobs[job_id]["message"] = "停止 vLLM 释放显存..."
            await broadcast({"type": "job_update", "job": jobs[job_id]})
            stop_vllm()
            await asyncio.sleep(2)

        if not comfyui_up(base_url=inst_url):
            jobs[job_id]["status"] = "starting_comfyui"
            jobs[job_id]["message"] = f"启动 ComfyUI #{inst['name']}..."
            await broadcast({"type": "job_update", "job": jobs[job_id]})
            node = _get_node_by_id(inst.get("_node_id", ""))
            if node:
                _managed_instance_action(node, inst, "start", reason="generate")
            else:
                svc = f"comfyui-{inst['name'].lower()}"
                subprocess.run(["systemctl", "--user", "start", svc], capture_output=True, timeout=5, env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus", "XDG_RUNTIME_DIR": "/run/user/1000"})
            for _ in range(90):
                await asyncio.sleep(2)
                if comfyui_up(base_url=inst_url):
                    break
            else:
                raise TimeoutError(f"ComfyUI #{inst['name']} 启动超时 (180s)")

        ensure_workflow_images_available(
            wf,
            COMFYUI_INPUT,
            inst_url,
            required=os.path.basename(str(workflow_path or ""))
            == "mmx-h3-te-reverse-te-speed-ref2va-int8.json",
        )
        if is_music3_workflow(workflow_path):
            runtime_info = comfyui_get("/object_info", base_url=inst_url)
            check_minimax_music3_runtime(runtime_info)

        add_log("info", "generate", "Starting generation", job_id)
        jobs[job_id]["status"] = "generating"
        jobs[job_id]["message"] = "任务执行中..."
        jobs[job_id]["generating_at"] = time.time()
        save_jobs()
        await broadcast({"type": "job_update", "job": jobs[job_id]})

        elapsed_start = time.time()
        client_id = uuid.uuid4().hex[:12]
        jobs[job_id]["client_id"] = client_id
        save_jobs()
        ws_ok = False
        pid = ""
        track_timeout = _workflow_track_timeout(jobs.get(job_id), workflow_path)
        try:
            ws_ok, pid = await comfyui_ws_track(job_id, wf, client_id, timeout=track_timeout, base_url=inst_url)
        except Exception as _ws_err:
            print(f"[WS_TRACK_ERROR] {job_id}: {_ws_err}")
            add_log("error", "wstrack", f"WS error: {_ws_err}", job_id)
            jobs[job_id]["ws_error"] = str(_ws_err)[:300]

        if not ws_ok and pid:
            for _ in range(60):
                await asyncio.sleep(5)
                try:
                    check = comfyui_get(f"/history/{pid}", base_url=inst_url)
                    if pid in check:
                        st = check[pid].get("status", {})
                        if st.get("completed", False):
                            ws_ok = True
                            break
                        if st.get("status_str") == "error":
                            raise RuntimeError("ComfyUI 执行出错")
                    q = comfyui_get("/queue", base_url=inst_url)
                    running_ids = [item[1] if isinstance(item, list) and len(item) > 1 else None for item in q.get("queue_running", [])]
                    if pid not in running_ids and pid not in check:
                        break
                except RuntimeError:
                    raise
                except Exception:
                    pass

        elapsed = time.time() - elapsed_start

        final_prompt = ""
        final_prompt_stages = []
        capture_ids = prompt_capture_ids(field_values)
        if capture_ids and pid:
            try:
                history_payload = comfyui_get(f"/history/{pid}", base_url=inst_url)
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

        # ── Remote image pullback: download output images from remote instance ──
        downloaded = []
        if ws_ok and pid:
            jobs[job_id]["status"] = "downloading"
            jobs[job_id]["message"] = "正在保存结果..."
            await broadcast({"type": "job_update", "job": jobs[job_id]})

            downloaded = await asyncio.to_thread(
                _download_remote_images_sync, job_id, pid, inst_url, OUTPUT_DIR
            )
            if is_music3_workflow(workflow_path) and downloaded:
                downloaded = await asyncio.to_thread(
                    postprocess_music3_audio_files,
                    downloaded,
                    field_values,
                )
            if downloaded:
                print(f"[generate] Downloaded {len(downloaded)} media file(s) for {job_id[-12:]}")

        if job_id not in jobs:
            return False, pid or ""

        if not ws_ok:
            _extra = jobs[job_id].get("ws_error", "") if job_id in jobs else ""
            raise TimeoutError(f"任务失败{' ('+_extra[:100]+')' if _extra else ''}")

        sources = []
        if downloaded:
            for path in downloaded:
                if path and os.path.isfile(path):
                    sources.append((path, os.path.basename(path), output_media_type(path)))
        if not sources:
            try:
                hist = comfyui_get(f"/history/{pid}", base_url=inst_url)
                if pid in hist:
                    for ref in collect_preferred_history_outputs(hist[pid]):
                        filename = ref.get("filename", "")
                        rel_path = output_ref_rel_path(ref)
                        if not filename or not rel_path:
                            continue
                        src = os.path.join(OUTPUT_DIR, rel_path)
                        if os.path.isfile(src):
                            sources.append((src, filename, output_media_type(filename)))
            except Exception as e:
                raise RuntimeError(_friendly_generation_error(e))
        if job_id not in jobs or jobs[job_id].get("status") == "error":
            return False, pid or ""
        deduped = []
        seen_paths = set()
        for src, filename, media_type in sources:
            real_path = os.path.abspath(src)
            if real_path in seen_paths or not os.path.isfile(src):
                continue
            seen_paths.add(real_path)
            deduped.append((src, filename or os.path.basename(src), media_type or output_media_type(src)))
        sources = deduped
        if not sources:
            raise RuntimeError("未找到输出媒体")

        gen_user_id = jobs[job_id].get("user_id", "anonymous") if job_id in jobs else "anonymous"
        date_str = datetime.now().strftime("%Y-%m-%d")
        subdir = f"{gen_user_id}/{date_str}"

        wf_basename = os.path.basename(workflow_path).replace('.json', '')
        # Find next sequential number for this workflow today
        existing = glob.glob(os.path.join(OUTPUT_DIR, subdir, f"{wf_basename}_*.*"))
        seq = 1
        for p in existing:
            m = re.search(rf"{re.escape(wf_basename)}_(\d+)\.[^.]+$", os.path.basename(p))
            if m:
                n = int(m.group(1))
                if n >= seq: seq = n + 1
        output_subdir = os.path.join(OUTPUT_DIR, subdir)
        os.makedirs(output_subdir, exist_ok=True)

        prompt_text = infer_generation_label(
            os.path.basename(workflow_path),
            field_values,
            _workflow_primary_type(os.path.basename(workflow_path)),
            _workflow_custom_display_name(os.path.basename(workflow_path)),
        )

        batch_count = len(sources)
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        records = []
        for idx, (src, filename, media_type) in enumerate(sources):
            ext = os.path.splitext(filename or src)[1].lower() or ".png"
            hist_name = f"{wf_basename}_{seq + idx:04d}{ext}"
            rel_path = f"{subdir}/{hist_name}"
            dst_path = os.path.join(output_subdir, hist_name)
            shutil.copy2(src, dst_path)
            media_type = str(media_type or output_media_type(filename or src) or "image").lower()
            thumb_rel = make_thumbnail(rel_path) or "" if media_type in {"image", "video"} else ""
            actual_w, actual_h = get_media_size(rel_path, media_type, thumb_rel)
            protection_status = IMAGE_PROTECTION_SAFE if media_type == "audio" else IMAGE_PROTECTION_PENDING
            records.append({
                "id": job_id if idx == 0 else f"{job_id}_{idx + 1:02d}",
                "filename": rel_path,
                "media_type": media_type,
                "original": filename,
                "workflow": os.path.basename(workflow_path),
                "prompt": prompt_text, "seed": str(seed),
                "final_prompt": final_prompt,
                "width": actual_w or img_width, "height": actual_h or img_height,
                "elapsed": round(elapsed, 1),
                "time": created_at,
                "thumb": thumb_rel,
                "field_values": field_values,
                "user_id": gen_user_id,
                "batch_id": job_id if batch_count > 1 else "",
                "batch_index": idx,
                "batch_count": batch_count,
                "protection_status": protection_status,
            })
        for record in reversed(records):
            history.insert(0, record)
        save_history()
        # Also write to SQLite with user_id
        gen_user_id = ""
        if job_id in jobs:
            gen_user_id = jobs[job_id].get("user_id", "")
        for record in reversed(records):
            _insert_generation(record, elapsed, user_id=gen_user_id)

        cover = records[0]
        jobs[job_id].update(
            status="checking", message="内容校验中",
            protection_status=IMAGE_PROTECTION_PENDING,
            pending_image=cover.get("filename", ""),
            pending_media_type=cover.get("media_type", "image") or "image",
            pending_thumb=cover.get("thumb", ""),
            images=[record.get("filename", "") for record in records],
            media_types=[record.get("media_type", "image") or "image" for record in records],
            thumbs=[record.get("thumb", "") for record in records],
            batch_id=job_id if batch_count > 1 else "",
            batch_count=batch_count,
            batch_items=records,
            final_prompt=final_prompt,
            elapsed=round(elapsed, 1),
            progress={"pct": 100},
        )
        _schedule_image_protection(job_id, records, round(elapsed, 1))
        await broadcast({"type": "job_update", "job": jobs[job_id]})

    except Exception as e:
        import traceback
        jobs[job_id]["status"] = "error"
        jobs[job_id]["trace"] = traceback.format_exc()[:500]
        if isinstance(e, TimeoutError):
            jobs[job_id]["message"] = "任务失败"
        else:
            jobs[job_id]["message"] = _friendly_generation_error(e)
        await broadcast({"type": "job_update", "job": jobs[job_id]})
    finally:
        save_jobs()
        if vllm_was_running:
            start_vllm()


# ══════════════════════════════════════════════════════════════════════════
#  Jobs persistence
# ══════════════════════════════════════════════════════════════════════════

def save_jobs():
    active = {k: v for k, v in jobs.items() if v.get("status") not in ("done", "cancelled")}
    try:
        os.makedirs(os.path.dirname(JOBS_FILE), exist_ok=True)
        tmp_file = f"{JOBS_FILE}.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(list(active.values()), f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, JOBS_FILE)
    except Exception:
        pass


def load_jobs():
    if not os.path.isfile(JOBS_FILE):
        return
    try:
        with open(JOBS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        add_log("warn", "queue", f"恢复任务文件失败: {e}")
        return
    if isinstance(raw, dict):
        raw_jobs = list(raw.values())
    elif isinstance(raw, list):
        raw_jobs = raw
    else:
        raw_jobs = []
    restored = 0
    now = time.time()
    for item in raw_jobs:
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("id") or "")
        status = str(item.get("status") or "")
        if not job_id or status in ("done", "cancelled"):
            continue
        job = dict(item)
        job["id"] = job_id
        job["status"] = status or "queued"
        job["last_update"] = float(job.get("last_update") or now)
        if job.get("prompt_id") and job["status"] not in ("error", "cancelled", "retrying"):
            job["message"] = "服务重启后恢复追踪中..."
            _set_job_progress_preserving_high_water(job, job.get("progress") or {"pct": 0})
        jobs[job_id] = job
        if job["status"] not in ("error", "retrying"):
            restored += 1
    if restored:
        add_log("info", "queue", f"已恢复 {restored} 个重启前活跃任务")


def _job_log_suffix(job_id: str) -> str:
    return str(job_id or "")[-12:]


def _recent_submit_prompt_tail(job_id: str) -> str:
    suffix = _job_log_suffix(job_id)
    for entry in reversed(_log_buffer):
        if str(entry.get("job_id") or "") != suffix:
            continue
        msg = str(entry.get("msg") or "")
        for prefix in ("任务已提交:", "Prompt 已提交:"):
            if msg.startswith(prefix):
                return msg[len(prefix):].strip()
    return ""


def _recover_prompt_id_from_recent_logs(job: dict, inst: dict) -> str:
    """Recover a full ComfyUI prompt_id from the persistent submit-log tail."""
    tail = _recent_submit_prompt_tail(str(job.get("id") or ""))
    if not tail:
        return ""
    candidates: list[str] = []
    try:
        remote_queue = _get_instance_queue_counts(inst.get("url", ""))
        candidates.extend(str(pid) for pid in remote_queue.get("running_prompt_ids", []) if pid)
        candidates.extend(str(pid) for pid in remote_queue.get("pending_prompt_ids", []) if pid)
    except Exception:
        pass
    try:
        hist = comfyui_get("/history", base_url=inst.get("url", ""))
        if isinstance(hist, dict):
            candidates.extend(str(pid) for pid in hist.keys() if pid)
    except Exception:
        pass
    for pid in candidates:
        if pid.endswith(tail):
            return pid
    return ""


def _instance_for_job(job: dict) -> dict | None:
    inst_name = str(job.get("instance") or "")
    if not inst_name:
        return None
    for inst in _get_generation_instances():
        if inst.get("name") == inst_name:
            return inst
    return None


def _job_seed_value(job: dict) -> int:
    return normalize_comfy_seed(job.get("seed") or 0)


def _job_elapsed_from_resume(job: dict) -> float:
    for key in ("generating_at", "submitted_at", "created_at_ts"):
        try:
            started_at = float(job.get(key) or 0)
        except Exception:
            started_at = 0
        if started_at:
            return max(0.0, time.time() - started_at)
    return 0.0


def _queued_dispatch_job_ids() -> set[str]:
    queued_ids: set[str] = set()
    for item in list(getattr(_job_queue, "_queue", []) or []):
        if isinstance(item, (list, tuple)) and item:
            queued_ids.add(str(item[0]))
    return queued_ids


def _job_has_blocking_dispatch_task(job_id: str) -> bool:
    task = _job_tasks.get(job_id)
    if not task or task.done():
        return False
    cancelling = False
    try:
        cancelling = bool(task.cancelling())
    except Exception:
        cancelling = False
    return not cancelling


def _enqueue_generation_job_from_record(job_id: str, path: str, job: dict) -> bool:
    if not path or job_id in _queued_dispatch_job_ids() or _job_has_blocking_dispatch_task(job_id):
        return False
    _job_queue.put_nowait((
        job_id,
        path,
        job.get("fields") or {},
        _job_seed_value(job),
        False,
        int(job.get("width") or 0),
        int(job.get("height") or 0),
        str(job.get("user_id") or ""),
        str(job.get("preferred_instance") or ""),
        str(job.get("preferred_node_id") or ""),
    ))
    return True


def _kick_queued_generation_jobs(reason: str = "") -> list[str]:
    queued_statuses = {"queued", "dispatching", "preparing", "starting_comfyui"}
    already_queued = _queued_dispatch_job_ids()
    requeued: list[str] = []
    for job_id, job in list(jobs.items()):
        if job_id in _job_tasks or job_id in already_queued:
            continue
        status = str(job.get("status") or "")
        if job.get("prompt_id") or status not in queued_statuses:
            continue
        path = _resolve_workflow(str(job.get("workflow") or ""))
        if not path:
            job["status"] = "error"
            job["message"] = "恢复排队失败：工作流文件不存在"
            job["last_update"] = time.time()
            continue
        job["status"] = "queued"
        job["message"] = f"{reason}恢复排队..." if reason else "恢复排队..."
        job["last_update"] = time.time()
        _enqueue_generation_job_from_record(job_id, path, job)
        already_queued.add(job_id)
        requeued.append(job_id)
        add_log("info", "queue", f"{reason}已恢复排队任务" if reason else "已恢复排队任务", job_id)
    if requeued:
        save_jobs()
    return requeued


def _resume_persisted_generation_jobs() -> None:
    for job_id, job in list(jobs.items()):
        if job_id in _job_tasks:
            continue
        status = str(job.get("status") or "")
        if status in {"done", "error", "cancelled", "retrying"}:
            continue
        if is_tela_job(job):
            if job.get("tela_video_id") and status in {"submitting", "generating", "downloading", "preparing"}:
                _job_tasks[job_id] = asyncio.create_task(_resume_persisted_tela_job(job_id))
            elif status not in {"queued", "dispatching", "preparing", "starting_comfyui"}:
                job["status"] = "error"
                job["message"] = "服务重启后无法恢复尚未提交的 Tela 任务，请重试。不会改投 ComfyUI。"
                job["last_update"] = time.time()
            continue
        if job.get("prompt_id") or status in {"submitting", "generating", "downloading"}:
            _job_tasks[job_id] = asyncio.create_task(_resume_persisted_generation_job(job_id))
    _kick_queued_generation_jobs("重启后")
    save_jobs()


def _cleanup_retry_source_jobs(completed_job_id: str) -> list[str]:
    removed: list[str] = []
    for old_id, old in list(jobs.items()):
        if old_id == completed_job_id:
            continue
        if old.get("retried_by") == completed_job_id and old.get("status") == "retrying":
            jobs.pop(old_id, None)
            removed.append(old_id)
    return removed


async def _resume_persisted_tela_job(job_id: str) -> None:
    """Continue polling a Tela video id. Never looks up a ComfyUI instance."""
    job = jobs.get(job_id)
    if not job or not _job_runner:
        return
    path = _resolve_workflow(str(job.get("workflow") or ""))
    if not path or not is_tela_workflow(path):
        job["status"] = "error"
        job["message"] = "服务重启后恢复失败：Tela 工作流文件不存在"
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        return
    await _job_runner._run_tela_job(
        job_id=job_id,
        workflow_path=path,
        field_values=job.get("fields") or {},
        seed=_job_seed_value(job),
        img_width=int(job.get("width") or 0),
        img_height=int(job.get("height") or 0),
        user_id=str(job.get("user_id") or ""),
    )


async def _resume_persisted_generation_job(job_id: str) -> None:
    job = jobs.get(job_id)
    if not job:
        return
    if is_tela_job(job):
        await _resume_persisted_tela_job(job_id)
        return
    inst = _instance_for_job(job)
    if not inst:
        job["status"] = "error"
        job["message"] = "服务重启后恢复失败：找不到原出图实例"
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        return
    prompt_id = str(job.get("prompt_id") or "")
    if not prompt_id:
        prompt_id = _recover_prompt_id_from_recent_logs(job, inst)
        if prompt_id:
            job["prompt_id"] = prompt_id
    if not prompt_id:
        job["status"] = "error"
        job["message"] = "服务重启后恢复失败：缺少 ComfyUI prompt_id，未重新提交以避免冲突"
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        return
    graph = _remote_queue_prompt_graph(inst, prompt_id)
    client_id = str(job.get("client_id") or "").strip()
    if not client_id:
        client_id = _remote_queue_prompt_client_id(inst, prompt_id)
        if client_id:
            job["client_id"] = client_id
    if graph and (not job.get("fields") or not job.get("prompt_preview")):
        fields = _remote_graph_field_values(graph)
        if fields and not job.get("fields"):
            job["fields"] = fields
        preview = _remote_graph_prompt_preview(graph)
        if preview and not job.get("prompt_preview"):
            job["prompt_preview"] = preview
    path = _resolve_workflow(str(job.get("workflow") or ""))
    if not path:
        job["status"] = "error"
        job["message"] = "服务重启后恢复失败：工作流文件不存在"
        save_jobs()
        await broadcast({"type": "job_update", "job": job})
        return
    if not graph:
        graph = _workflow_graph_for_resume(path, job)

    add_log("info", "queue", "服务重启后恢复任务追踪", job_id, details=prompt_id)
    job["status"] = "generating"
    job["message"] = "服务重启后恢复追踪中..."
    job["last_update"] = time.time()
    job["instance"] = inst.get("name", "")
    _set_job_progress_preserving_high_water(
        job,
        job.get("progress") or {"pct": 0},
        message="服务重启后恢复追踪中...",
    )
    save_jobs()
    await broadcast({"type": "job_update", "job": job})

    sem_key = inst.get("name", "")
    sem = _instance_semas.setdefault(sem_key, asyncio.Semaphore(1)) if sem_key else None
    acquired = False
    ws_task = None
    try:
        timeout = _workflow_track_timeout(job, path)
        job["remote_tracking_timeout_sec"] = timeout
        if sem:
            await sem.acquire()
            acquired = True
            job["sem_acquired"] = True
            save_jobs()
        ws_task = _start_resume_ws_progress(job_id, inst, graph, prompt_id, client_id, timeout)
        start = time.monotonic()
        timeout_notified = False
        while True:
            observation = _probe_remote_prompt(inst, prompt_id)
            tracking = _record_remote_prompt_observation(job, inst, prompt_id, observation)
            if observation.failed:
                detail = f"：{observation.detail}" if observation.detail else ""
                raise RuntimeError(f"ComfyUI 执行出错{detail}")
            if observation.completed:
                if _job_runner:
                    job["status"] = "downloading"
                    job["message"] = "正在保存结果..."
                    _set_job_progress_preserving_high_water(
                        job,
                        {"pct": 100},
                        message="正在保存结果...",
                        allow_complete=True,
                    )
                    save_jobs()
                    await broadcast({"type": "job_update", "job": job})
                    await _job_runner._save_output(
                        job_id=job_id,
                        prompt_id=prompt_id,
                        instance=inst,
                        workflow_path=path,
                        field_values=job.get("fields") or {},
                        seed=_job_seed_value(job),
                        elapsed=_job_elapsed_from_resume(job),
                        img_width=int(job.get("width") or 0),
                        img_height=int(job.get("height") or 0),
                        user_id=str(job.get("user_id") or ""),
                    )
                    add_log("info", "queue", "重启恢复任务已保存输出", job_id, details=prompt_id)
                return

            messages = {
                "running": "任务执行中",
                "pending": "任务排队中",
                "unavailable": "正在确认任务状态",
                "missing": "正在确认任务状态",
            }
            job["status"] = "generating"
            job["message"] = messages.get(observation.state, "远端状态确认中...")
            if observation.state == "missing":
                try:
                    missing_since = float(tracking.get("missing_since") or time.time())
                except (TypeError, ValueError):
                    missing_since = time.time()
                if time.time() - missing_since >= REMOTE_PROMPT_MISSING_GRACE_SECONDS:
                    raise RuntimeError("远端任务已确认丢失（queue 与 history 均无该 prompt_id）")
            if not timeout_notified and time.monotonic() - start >= timeout:
                timeout_notified = True
                job["message"] = "已超过预计时长，远端状态仍可恢复，继续追踪结果"
                add_log("warn", "queue", "恢复任务超过预计时长，继续按 prompt_id 追踪", job_id, details=prompt_id)
            save_jobs()
            await broadcast({"type": "job_update", "job": job})
            await asyncio.sleep(5)
    except Exception as e:
        if job_id in jobs and jobs[job_id].get("status") not in ("done",):
            jobs[job_id]["status"] = "error"
            jobs[job_id]["message"] = f"服务重启后恢复失败：{str(e)[:120]}"
            save_jobs()
            await broadcast({"type": "job_update", "job": jobs[job_id]})
            add_log("error", "queue", jobs[job_id]["message"], job_id, details=prompt_id)
    finally:
        if acquired and sem:
            try:
                sem.release()
            except ValueError:
                pass
        if job_id in jobs:
            jobs[job_id]["sem_acquired"] = False
        if ws_task and not ws_task.done():
            ws_task.cancel()
            try:
                await ws_task
            except asyncio.CancelledError:
                pass
        _job_tasks.pop(job_id, None)
        save_jobs()


# ══════════════════════════════════════════════════════════════════════════
#  History
# ══════════════════════════════════════════════════════════════════════════

HISTORY_FILE = os.path.join(HISTORY_DIR, "history.json")
THUMB_SIZE = 400
THUMB_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def _project_ffmpeg_bin() -> str | None:
    """Return an explicitly configured or project-local ffmpeg binary."""
    configured = os.environ.get("EZ_COMFYUI_FFMPEG", "")
    candidates = [
        configured,
        os.path.join(_BASE, ".venv", "bin", "ffmpeg"),
        os.path.join(_BASE, "bin", "ffmpeg"),
        os.path.join(_BASE, "tools", "ffmpeg", "ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        shutil.which("ffmpeg") or "",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _project_ffprobe_bin() -> str | None:
    """Return an explicitly configured, project-local, or PATH ffprobe binary."""
    ffmpeg = _project_ffmpeg_bin() or ""
    candidates = [
        os.environ.get("EZ_COMFYUI_FFPROBE", ""),
        os.path.join(os.path.dirname(ffmpeg), "ffprobe") if ffmpeg else "",
        os.path.join(_BASE, ".venv", "bin", "ffprobe"),
        os.path.join(_BASE, "bin", "ffprobe"),
        os.path.join(_BASE, "tools", "ffmpeg", "ffprobe"),
        "/opt/homebrew/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        shutil.which("ffprobe") or "",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _parse_video_rate(value: str) -> float:
    value = str(value or "").strip()
    if not value or value == "0/0":
        return 0.0
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den or 0)
            return float(num or 0) / den_f if den_f else 0.0
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def _probe_video_timing(src: str) -> tuple[float, float]:
    """Return (duration_seconds, fps) for the first video stream when ffprobe is available."""
    ffprobe = _project_ffprobe_bin()
    if not ffprobe or not src:
        return 0.0, 0.0
    try:
        result = subprocess.run([
            ffprobe,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=duration,avg_frame_rate,r_frame_rate:format=duration",
            "-of", "json",
            src,
        ], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            return 0.0, 0.0
        data = json.loads(getattr(result, "stdout", "") or "{}")
        streams = data.get("streams") or []
        stream = streams[0] if streams and isinstance(streams[0], dict) else {}
        fmt = data.get("format") or {}
        duration = 0.0
        for candidate in (stream.get("duration"), fmt.get("duration")):
            try:
                duration = max(duration, float(candidate or 0))
            except (TypeError, ValueError):
                pass
        fps = _parse_video_rate(stream.get("avg_frame_rate")) or _parse_video_rate(stream.get("r_frame_rate"))
        return max(0.0, duration), max(0.0, fps)
    except Exception:
        return 0.0, 0.0


def _probe_uploaded_video_metadata(src: str) -> dict:
    """Return lightweight metadata for uploaded reference videos."""
    ffprobe = _project_ffprobe_bin()
    if not ffprobe or not src:
        return {}
    try:
        result = subprocess.run([
            ffprobe,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,duration,avg_frame_rate,r_frame_rate,nb_frames:format=duration",
            "-of", "json",
            src,
        ], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            return {}
        data = json.loads(getattr(result, "stdout", "") or "{}")
        streams = data.get("streams") or []
        stream = streams[0] if streams and isinstance(streams[0], dict) else {}
        fmt = data.get("format") or {}
        duration = 0.0
        for candidate in (stream.get("duration"), fmt.get("duration")):
            try:
                duration = max(duration, float(candidate or 0))
            except (TypeError, ValueError):
                pass
        fps = _parse_video_rate(stream.get("avg_frame_rate")) or _parse_video_rate(stream.get("r_frame_rate"))
        width = int(float(stream.get("width") or 0) or 0)
        height = int(float(stream.get("height") or 0) or 0)
        frame_count = 0
        try:
            frame_count = int(float(stream.get("nb_frames") or 0) or 0)
        except (TypeError, ValueError):
            frame_count = 0
        if frame_count <= 0 and duration > 0 and fps > 0:
            frame_count = max(1, int(round(duration * fps)))
        meta = {
            "width": width,
            "height": height,
            "duration": round(duration, 3) if duration > 0 else 0,
            "fps": round(fps, 3) if fps > 0 else 0,
            "frame_count": frame_count,
        }
        return {k: v for k, v in meta.items() if v}
    except Exception:
        return {}


def _safe_video_frame_time(requested: float, duration: float = 0.0, fps: float = 0.0) -> float:
    try:
        pos = max(0.0, min(float(requested or 0.0), 60 * 60 * 6))
    except (TypeError, ValueError):
        pos = 0.0
    try:
        duration_f = max(0.0, float(duration or 0.0))
    except (TypeError, ValueError):
        duration_f = 0.0
    try:
        fps_f = max(0.0, float(fps or 0.0))
    except (TypeError, ValueError):
        fps_f = 0.0
    if duration_f <= 0:
        return pos
    frame_margin = (1.0 / fps_f) if fps_f > 0 else 0.05
    frame_margin = max(0.001, min(max(frame_margin, 0.04), duration_f / 2.0))
    return max(0.0, min(pos, duration_f - frame_margin))


def _extract_video_frame_with_ffmpeg(ffmpeg: str, src: str, frame_path: str, pos: float):
    return subprocess.run([
        ffmpeg, "-y",
        "-ss", f"{max(0.0, float(pos or 0.0)):.3f}",
        "-i", src,
        "-frames:v", "1",
        "-q:v", "2",
        frame_path,
    ], capture_output=True, timeout=20)


def _make_thumbnail_with_pillow(src: str, thumb_path: str) -> bool:
    """Create a thumbnail using the project Python environment."""
    try:
        from PIL import Image, ImageOps
        try:
            from PIL import UnidentifiedImageError
        except Exception:
            UnidentifiedImageError = OSError
    except Exception as e:
        add_log("warn", "thumbnail", f"pillow unavailable: {e}", os.path.basename(src))
        return False
    try:
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
            if img.mode not in ("RGB", "L"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                if "A" in img.getbands():
                    background.paste(img, mask=img.getchannel("A"))
                else:
                    background.paste(img)
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.save(thumb_path, "JPEG", quality=82, optimize=True)
        return os.path.isfile(thumb_path)
    except UnidentifiedImageError:
        return False
    except Exception as e:
        add_log("warn", "thumbnail", f"pillow thumbnail failed: {e}", os.path.basename(src))
        return False


def make_thumbnail(rel_path: str) -> str | None:
    """Create a thumbnail for the image at OUTPUT_DIR/{rel_path}.
    Returns the relative path to the thumbnail, or None on failure."""
    if is_audio_output(rel_path):
        return None
    src = os.path.join(OUTPUT_DIR, rel_path)
    if not os.path.isfile(src):
        return None
    rel_dir = os.path.dirname(rel_path)
    basename = os.path.basename(rel_path)
    thumb_name = basename.rsplit(".", 1)[0] + "_thumb.jpg"
    thumb_rel = os.path.join(rel_dir, thumb_name) if rel_dir else thumb_name
    thumb_path = os.path.join(OUTPUT_DIR, thumb_rel)
    if os.path.isfile(thumb_path):
        return thumb_rel
    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    if _make_thumbnail_with_pillow(src, thumb_path):
        return thumb_rel
    if os.path.splitext(basename)[1].lower() in THUMB_IMAGE_EXTS:
        return None
    ffmpeg = _project_ffmpeg_bin()
    if not ffmpeg:
        add_log("warn", "thumbnail", "project ffmpeg not configured; thumbnail skipped", rel_path)
        return None
    try:
        result = subprocess.run([
            ffmpeg, "-y", "-i", src,
            "-vf", f"scale=w={THUMB_SIZE}:h={THUMB_SIZE}:force_original_aspect_ratio=decrease",
            "-frames:v", "1",
            "-q:v", "3", thumb_path
        ], capture_output=True, timeout=10)
        if os.path.isfile(thumb_path):
            return thumb_rel
        stderr = (result.stderr or b"").decode("utf-8", "ignore").strip()
        add_log("warn", "thumbnail", f"thumbnail failed ({result.returncode}): {stderr[-300:]}", rel_path)
    except Exception as e:
        add_log("warn", "thumbnail", f"thumbnail failed: {e}", rel_path)
    return None

def get_image_size(rel_path: str) -> tuple[int, int]:
    """Get image dimensions from OUTPUT_DIR/{rel_path}."""
    path = os.path.join(OUTPUT_DIR, rel_path)
    if not os.path.isfile(path):
        return 0, 0
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            return int(img.width or 0), int(img.height or 0)
    except Exception:
        pass
    try:
        with open(path, "rb") as f:
            f.seek(16)
            buf = f.read(8)
            w = int.from_bytes(buf[0:4], "big")
            h = int.from_bytes(buf[4:8], "big")
            return w, h
    except Exception:
        return 0, 0


def get_video_size(rel_path: str) -> tuple[int, int]:
    """Get first video stream dimensions from OUTPUT_DIR/{rel_path}."""
    path = os.path.join(OUTPUT_DIR, rel_path)
    if not os.path.isfile(path):
        return 0, 0
    ffprobe = _project_ffprobe_bin()
    if not ffprobe:
        return 0, 0
    try:
        result = subprocess.run([
            ffprobe,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=s=x:p=0",
            path,
        ], capture_output=True, text=True, timeout=5)
        line = (result.stdout or "").strip().splitlines()[0] if result.stdout else ""
        match = re.search(r"(\d+)\s*x\s*(\d+)", line)
        if match:
            return int(match.group(1)), int(match.group(2))
    except Exception:
        return 0, 0
    return 0, 0


def get_media_size(rel_path: str, media_type: str = "", thumb_rel: str = "") -> tuple[int, int]:
    """Return real media dimensions, falling back to preview thumbnail dimensions for video."""
    normalized = str(media_type or output_media_type(rel_path)).lower()
    if normalized == "audio":
        return 0, 0
    if normalized == "video":
        w, h = get_video_size(rel_path)
        if w and h:
            return w, h
        if thumb_rel:
            w, h = get_image_size(thumb_rel)
            if w and h:
                return w, h
        return 0, 0
    return get_image_size(rel_path)


def load_history():
    global history
    os.makedirs(HISTORY_DIR, exist_ok=True)
    if os.path.isfile(HISTORY_FILE):
        try:
            with open(HISTORY_FILE) as f:
                history = json.load(f)
        except Exception:
            history = []
    changed = False
    for h in history:
        if "seed" in h and not isinstance(h["seed"], str):
            h["seed"] = str(h["seed"])
            changed = True
        if not h.get("thumb"):
            thumb = make_thumbnail(h.get("filename", ""))
            if thumb:
                h["thumb"] = thumb
                changed = True
        media_type = str(h.get("media_type") or output_media_type(h.get("filename", "")))
        if media_type == "video":
            w, ht = get_video_size(h.get("filename", ""))
            if w > 0 and ht > 0 and (h.get("width") != w or h.get("height") != ht):
                h["width"] = w
                h["height"] = ht
                changed = True
        if not h.get("width") or not h.get("height"):
            w, ht = get_media_size(h.get("filename", ""), media_type, h.get("thumb", ""))
            if w > 0 and ht > 0:
                h["width"] = w
                h["height"] = ht
                changed = True
    if changed:
        save_history()

def save_history():
    with open(HISTORY_FILE, "w") as f:
        json.dump(history[:MAX_HISTORY], f, ensure_ascii=False, indent=2)


# ══════════════════════════════════════════════════════════════════════════
#  Models
# ══════════════════════════════════════════════════════════════════════════

class GenerateRequest(BaseModel):
    workflow: str
    fields: dict[str, object] = {}
    seed: int | None = None
    width: int = 0
    height: int = 0
    preferred_instance: str = ""
    preferred_node_id: str = ""
    prompt_strategy: str = "none"


class PromptOptimizeRequest(BaseModel):
    prompt: str
    max_new_tokens: int = 384
    mode: str = "image"
    prompt_context: dict = Field(default_factory=dict)


class PromptStrategyOptimizeRequest(BaseModel):
    prompt: str
    strategy: str = "auto"
    workflow: str = ""
    fields: dict = Field(default_factory=dict)
    creative_profile: str = "auto"


PROMPT_STRATEGY_NONE = "none"
PROMPT_STRATEGY_AUTO = "auto"
PROMPT_STRATEGY_MINIMAX_H3 = "minimax_h3"
PROMPT_STRATEGY_MINIMAX_MUSIC3 = "minimax_music3"
PROMPT_STRATEGY_CHARACTER_CARD = "character_card_sheet"
PROMPT_STRATEGY_QWEN_IMAGE_21 = "qwen_image_21"
PROMPT_STRATEGY_ANALYSIS_VERSION = "lingzao-visual-director-v1"
PROMPT_STRATEGY_MINIMAX_H3_VERSION = "minimax-h3-official-prompt-writing-v3"
PROMPT_STRATEGY_MINIMAX_MUSIC3_VERSION = "minimax-music3-caption-rewriter-v1"

# The pure-prompt character-sheet workflow has no crop/composer node that can
# repair a vague prompt after sampling. Keep its layout and rendering gates in
# the strategy layer so both the LLM path and the deterministic fallback submit
# the same minimum contract.
CHARACTER_CARD_SHEET_LAYOUT_EN = (
    "one single portrait 3:4 character design reference sheet with exactly three horizontal bands; "
    "top band has three equal head-only face close-ups from left to right: front view, 45-degree three-quarter view, "
    "strict 90-degree side profile; middle band has three equal full-body views from left to right: front, 45-degree "
    "three-quarter, strict 90-degree side profile, with complete feet and shoes; bottom band has one horizontal row of "
    "five isolated detail panels: eye and hair close-up, jewelry or accessory detail, handheld prop detail, shoe and "
    "garment seam or fabric detail, and dominant color swatches with material samples; no cropped head or feet, no "
    "overlapping panels, no labels or random text"
)
CHARACTER_CARD_SHEET_LAYOUT_ZH = (
    "一张竖版3:4角色设定参考图，严格分成三条横向区域；上部从左到右为三个等宽的仅头部脸部特写：正面、45度三分之二侧脸、"
    "严格90度正侧面；中部从左到右为三个等宽的完整全身照：正面、45度三分之二侧面、严格90度正侧面，完整露出双脚和鞋子；"
    "下部为一排五个独立局部细节格：眼睛与发丝、首饰或配饰、手持道具、鞋子与服装缝线或面料、主色卡与材质卡；禁止裁切头部或脚部、"
    "禁止面板重叠、禁止标签和随机文字"
)
CHARACTER_CARD_SHEET_QUALITY_EN = (
    "premium high-fidelity character reference rendering: natural skin microtexture with subtle tonal variation and "
    "natural facial asymmetry, individual hair strands and flyaway hairs, wet realistic eyes with clean catchlights, "
    "physically plausible softbox lighting and contact shadows, accurate white balance, high dynamic range, and "
    "physically based materials with visible fabric weave, leather grain, seams and stitching, believable metal "
    "reflections, controlled highlights, and crisp detail without plastic skin, waxy retouching, CGI mannequin look, "
    "or oversharpening"
)
CHARACTER_CARD_SHEET_QUALITY_ZH = (
    "高保真角色设定渲染：自然皮肤微纹理和细微色调变化、自然面部不对称、清晰独立发丝与碎发、带湿润感和自然高光的真实眼睛；"
    "物理可信的柔光箱布光、接触阴影、准确白平衡和高动态范围；材质按物理规律表现，清楚呈现面料织纹、皮革纹理、缝线、车缝和金属反射，"
    "高光受控、细节清晰，禁止塑料皮肤、蜡像磨皮、CG人偶感和过度锐化"
)
CHARACTER_CARD_SHEET_NEGATIVE = (
    "plastic skin, waxy face, airbrushed skin, CGI mannequin, 3D doll, flat materials, fake fabric, muddy texture, "
    "over-smoothed face, excessive beauty retouching, oversharpening, inconsistent identity, wrong panel layout, "
    "cropped head, cropped feet, missing shoes, merged panels, random text, labels, watermark"
)

# These ids match the existing front-end style selector. The server-side list
# is intentionally small and explicit: a style choice may tune rendering, but
# it must never be allowed to remove the character-sheet layout contract.
CHARACTER_CARD_STYLE_PRESETS: dict[str, dict[str, str]] = {
    "hyperrealistic": {
        "label": "超写实",
        "positive": CHARACTER_CARD_SHEET_QUALITY_EN,
        "negative": "plastic skin, waxy face, CGI mannequin, airbrushed skin, fake fabric, flat materials",
    },
    "realistic_photo": {
        "label": "写实摄影",
        "positive": "authentic production photography reference, natural skin texture, real camera optics, restrained retouching, believable fabric, leather and metal response",
        "negative": "plastic skin, waxy face, CGI render, beauty-filter skin, fake fabric, flat lighting",
    },
    "anime": {
        "label": "动漫",
        "positive": "finished premium cartoon/anime character artwork, clean linework, stable face and costume design, controlled cel shading, clear accessory silhouettes, polished color and material accents",
        "negative": "rough sketch, broken lineart, muddy colors, deformed face, inconsistent costume, unfinished panels",
    },
    "premium_3d": {
        "label": "3D/CG",
        "positive": "high-end CG/3D production render, physically based PBR materials, realistic global illumination, accurate reflections, detailed sculpted forms, clean studio presentation",
        "negative": "flat shading, toy-like plastic, low-poly by accident, muddy reflections, broken geometry, unfinished render",
    },
}


class PromptStrategyVisionRequiredError(RuntimeError):
    """Raised when H3 reference-image optimization cannot be visually grounded."""


class QwenImage21PromptSkillError(RuntimeError):
    """Raised when the explicit Qwen-Image 2.1 skill pass cannot be completed."""


def _prompt_strategy_field_value(field_values: dict, field_name: str, default=""):
    if field_name in (field_values or {}):
        return field_values.get(field_name, default)
    suffix = f"::{field_name}"
    for key, value in (field_values or {}).items():
        if str(key).endswith(suffix):
            return value
    return default


def _is_character_card_prompt_sheet_workflow(workflow_name: str | None) -> bool:
    """Return whether this is the standalone one-pass character-sheet workflow."""
    return os.path.basename(str(workflow_name or "")).lower() == "character_card_prompt_sheet_qwen.json"


def _character_card_style_context(field_values: dict) -> dict[str, str]:
    """Read the small, user-facing style preset contract sent by the browser."""
    preset_id = re.sub(
        r"[^a-z0-9_\-]",
        "",
        str(_prompt_strategy_field_value(field_values, "__style_preset_id", "") or "").strip().lower(),
    ).replace("-", "_")
    preset = dict(CHARACTER_CARD_STYLE_PRESETS.get(preset_id) or {})
    raw_style = _prompt_strategy_field_value(field_values, "__style_prompt_text", "")
    try:
        parsed_style = json.loads(str(raw_style or "")) if raw_style else {}
    except Exception:
        parsed_style = {}
    if not isinstance(parsed_style, dict):
        parsed_style = {}
    label = str(preset.get("label") or parsed_style.get("label") or preset_id or "").strip()
    general_style = str(parsed_style.get("general_style") or "").strip()
    # Unknown future front-end presets can still reach the LLM as a bounded
    # style hint, while the known presets use server-owned quality text.
    if not preset and general_style:
        preset = {
            "label": label,
            "positive": general_style[:800],
            "negative": "",
        }
    if not preset:
        return {}
    return {
        "id": preset_id,
        "label": label,
        "positive": str(preset.get("positive") or "").strip(),
        "negative": str(preset.get("negative") or "").strip(),
    }


def _character_card_prompt_guard(prompt: str, base_prompt: str, field_values: dict) -> str:
    """Re-apply non-negotiable sheet gates after an LLM rewrite."""
    text = _sanitize_prompt_strategy_positive_prompt(
        prompt,
        PROMPT_STRATEGY_CHARACTER_CARD,
        base_prompt,
    )
    if not text:
        return ""
    chinese = bool(re.search(r"[\u4e00-\u9fff]", f"{base_prompt} {text}"))
    style = _character_card_style_context(field_values)
    stylized = style.get("id") in {"anime", "premium_3d"}
    layout = CHARACTER_CARD_SHEET_LAYOUT_ZH if chinese else CHARACTER_CARD_SHEET_LAYOUT_EN
    quality = (
        "高保真风格化角色设定渲染：轮廓、五官、服装、配饰、面料和材质表现稳定清晰，光影统一，细节精致，避免廉价塑料感和未完成效果"
        if chinese and stylized
        else "high-fidelity stylized character reference rendering with stable face, costume and accessory design, coherent lighting, clear material accents, and polished finish without cheap plastic or unfinished details"
        if stylized
        else CHARACTER_CARD_SHEET_QUALITY_ZH
        if chinese
        else CHARACTER_CARD_SHEET_QUALITY_EN
    )
    layout_markers = ("exactly three horizontal bands", "严格分成三条横向", "three horizontal bands")
    quality_markers = (
        ("high-fidelity stylized character reference", "高保真风格化角色设定渲染")
        if stylized
        else ("natural skin microtexture", "皮肤微纹理", "physically based materials", "物理规律")
    )
    if not any(marker.lower() in text.lower() for marker in layout_markers):
        text = _append_prompt_clause(text, layout)
    if not any(marker.lower() in text.lower() for marker in quality_markers):
        text = _append_prompt_clause(text, quality)
    style_clause = str(style.get("positive") or "").strip()
    if style_clause and style_clause not in text:
        text = _append_prompt_clause(text, style_clause)
    return text


def _prompt_strategy_reference_list(value, limit: int = 5) -> list[str]:
    raw = value
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            raw = json.loads(text)
        except Exception:
            raw = text.split(",")
    if not isinstance(raw, (list, tuple)):
        return []
    refs: list[str] = []
    for item in raw:
        ref = str(item or "").strip()
        if ref and ref not in refs:
            refs.append(ref)
    return refs[: max(1, int(limit or 5))]


def _is_minimax_h3_workflow(workflow_name: str | None) -> bool:
    """Match by workflow file basename; tolerates miniMax/H3/hailuo/Hailuo."""
    if not workflow_name:
        return False
    base = os.path.basename(str(workflow_name)).lower()
    if not base:
        return False
    # Music3 is a MiniMax workflow too, but it consumes a structured music
    # caption rather than an H3 video script. Keep it out of the H3 route.
    if _is_minimax_music3_workflow(base):
        return False
    return any(token in base for token in ("minimax", "h3", "hailuo"))


def _is_minimax_music3_workflow(workflow_name: str | None) -> bool:
    """Return whether a workflow is the local MiniMax-Music3 lane."""
    base = os.path.basename(str(workflow_name or "")).lower()
    return "minimax_music3" in base or ("music3" in base and "minimax" in base)


def _h3_link_targets_node(value, node_id: str) -> bool:
    """Return whether a ComfyUI link value points at ``node_id``."""
    if not isinstance(value, (list, tuple)) or len(value) < 1:
        return False
    return str(value[0]) == str(node_id)


def _h3_loadimage_is_first_frame(wf: dict, node_id: str) -> bool:
    """Detect a LoadImage connected to the official ImageToVideo first-frame slot."""
    for node in (wf or {}).values():
        if not isinstance(node, dict) or node.get("class_type") != "MiniMaxH3ImageToVideo":
            continue
        inputs = node.get("inputs") or {}
        for field in ("first_frame", "first_image", "image"):
            source = inputs.get(field)
            visited = set()
            while isinstance(source, (list, tuple)) and source:
                source_id = str(source[0])
                if source_id in visited:
                    break
                visited.add(source_id)
                adapter = wf.get(source_id) or {}
                if adapter.get("class_type") not in {"ImageScale", "ImageScaleToTotalPixels"}:
                    break
                source = (adapter.get("inputs") or {}).get("image")
            if _h3_link_targets_node(source, node_id):
                return True
    return False


def _detect_minimax_h3_endpoint_hint(workflow_name: str, wf: dict, field_values: dict) -> dict:
    """Detect the official H3 prompt-writing mode from workflow + media fields."""
    unified_reference_images = _prompt_strategy_reference_list(
        _prompt_strategy_field_value(field_values, "__multi_reference_images", "")
    )
    reference_video = str(
        _prompt_strategy_field_value(field_values, "__reference_video", "") or ""
    ).strip()
    image_count = len(unified_reference_images)
    has_first_frame = False
    has_end_frame = False
    image_to_video_workflow = any(
        isinstance(node, dict) and node.get("class_type") == "MiniMaxH3ImageToVideo"
        for node in (wf or {}).values()
    )
    if unified_reference_images and image_to_video_workflow:
        # The Turbo FL2VA sibling exposes its first frame through the unified
        # upload field rather than a separate first_frame field in wf_configs.
        has_first_frame = True
    for key, value in (field_values or {}).items():
        skey = str(key)
        if skey.startswith("__"):
            continue
        if "::" not in skey:
            continue
        nid, field = skey.split("::", 1)
        class_type = ""
        if isinstance(wf, dict):
            class_type = str((wf.get(nid) or {}).get("class_type") or "").lower()
        field_l = field.lower()
        if not str(value or "").strip():
            continue
        if class_type == "loadimage" and field_l == "image" and _h3_loadimage_is_first_frame(wf, nid):
            image_count += 1
            has_first_frame = True
            continue
        if "minimaxh3" in class_type and field_l in {"end_image", "last_frame", "end_frame"}:
            has_end_frame = True
            continue
        if field_l in {"first_frame", "first_image", "start_frame"} and "minimaxh3" in class_type:
            image_count += 1
            has_first_frame = True
            continue
        if field_l in {"last_frame", "end_image", "end_frame"} and "minimaxh3" in class_type:
            has_end_frame = True
            continue
        if field_l.startswith("images.") or field_l.startswith("ref_images."):
            image_count += 1
    has_visual_reference = bool(image_count or reference_video)
    if has_first_frame and has_end_frame:
        mode = "FL2VA"
    elif has_first_frame:
        mode = "I2VA"
    elif has_end_frame:
        mode = "L2VA"
    elif has_visual_reference:
        mode = "Ref2VA"
    else:
        mode = "T2VA"
    if mode == "Ref2VA":
        endpoint = "minimax/h3/reference-to-video"
    elif mode == "T2VA":
        endpoint = "minimax/h3/text-to-video"
    else:
        endpoint = "minimax/h3/image-to-video"
    ratio_hint = "16:9"
    return {
        "endpoint": endpoint,
        "mode": mode,
        "structure": "full-reference" if mode == "Ref2VA" else "base",
        "recommended_ratio": ratio_hint,
        "has_first_frame": has_first_frame,
        "has_end_frame": has_end_frame,
        "reference_count": image_count,
        "has_reference_video": bool(reference_video),
    }
try:
    PROMPT_STRATEGY_LLM_TIMEOUT = float(os.environ.get("EZ_PROMPT_STRATEGY_LLM_TIMEOUT", "45") or 45)
except (TypeError, ValueError):
    PROMPT_STRATEGY_LLM_TIMEOUT = 45.0
try:
    # H3 reference optimization sends one multimodal request with up to three
    # images and a structured JSON script. Its visual prefill/decode is much
    # slower than ordinary text strategy optimization, so it needs its own
    # budget instead of inheriting the 45-second text-only default.
    PROMPT_STRATEGY_H3_LLM_TIMEOUT = float(
        os.environ.get("EZ_PROMPT_STRATEGY_H3_LLM_TIMEOUT", "300") or 300
    )
except (TypeError, ValueError):
    PROMPT_STRATEGY_H3_LLM_TIMEOUT = 300.0
try:
    # Character-sheet prompts are text-only but contain a strict layout
    # contract. Give the compact local-VLM request a little more time than
    # ordinary short prompt optimization without inheriting the H3 budget.
    PROMPT_STRATEGY_CHARACTER_CARD_LLM_TIMEOUT = float(
        os.environ.get("EZ_CHARACTER_CARD_LLM_TIMEOUT", "60") or 60
    )
except (TypeError, ValueError):
    PROMPT_STRATEGY_CHARACTER_CARD_LLM_TIMEOUT = 60.0
_PROMPT_STRATEGY_LLM_CACHE: OrderedDict[str, dict] = OrderedDict()
_PROMPT_STRATEGY_LLM_CACHE_MAX = 64


def _prompt_strategy_llm_timeout(strategy_id: str | None = None) -> float:
    """Return the request budget for the selected prompt strategy."""
    if _normalize_prompt_strategy(strategy_id) == PROMPT_STRATEGY_MINIMAX_H3:
        return max(1.0, PROMPT_STRATEGY_H3_LLM_TIMEOUT)
    if _normalize_prompt_strategy(strategy_id) == PROMPT_STRATEGY_CHARACTER_CARD:
        return max(1.0, PROMPT_STRATEGY_CHARACTER_CARD_LLM_TIMEOUT)
    return max(1.0, PROMPT_STRATEGY_LLM_TIMEOUT)

PROMPT_STRATEGIES: dict[str, dict[str, str]] = {
    PROMPT_STRATEGY_NONE: {
        "label": "不优化",
        "positive": "",
        "negative": "",
    },
    PROMPT_STRATEGY_AUTO: {
        "label": "智能推荐",
        "positive": "主体清晰，构图完整，层次明确，光线自然，材质细节丰富，画面干净，高质量成片",
        "negative": "low quality, blurry, noisy, messy composition, duplicate subject, watermark, random text",
    },
    PROMPT_STRATEGY_CHARACTER_CARD: {
        "label": "角色卡自动优化",
        "positive": (
            "premium character design reference sheet, consistent adult character identity, natural human rendering, "
            "high-fidelity skin, hair, eyes, clothing and accessory materials"
        ),
        "negative": CHARACTER_CARD_SHEET_NEGATIVE,
    },
    "xhs_cover": {
        "label": "小红书封面",
        "positive": "小红书封面风格，第一眼识别强，主体居中突出，标题留白充足，明亮干净，高点击率构图，适合手机竖屏浏览",
        "negative": "tiny unreadable text, crowded layout, low contrast, messy background, watermark, logo, clutter",
    },
    "product_poster": {
        "label": "产品海报",
        "positive": "商业产品海报质感，产品主体突出，干净背景，柔和阴影，高级光影，卖点留白，适合品牌宣传",
        "negative": "distorted product, wrong logo, unreadable typography, cheap lighting, cluttered props, watermark",
    },
    "ecommerce": {
        "label": "电商主图",
        "positive": "电商主图风格，产品完整清晰，占比醒目，白底或简洁场景，真实材质，高转化展示，边缘干净",
        "negative": "cropped product, distorted shape, extra objects, dirty background, wrong packaging, watermark",
    },
    "portrait": {
        "label": "人物写真",
        "positive": "人物写真质感，五官自然，皮肤真实细腻，姿态舒展，眼神清晰，背景简洁，专业摄影光线",
        "negative": "bad anatomy, distorted face, asymmetrical eyes, bad hands, extra fingers, plastic skin, over-smoothed face",
    },
    "realistic_scene": {
        "label": "写实场景",
        "positive": "写实摄影质感，真实空间关系，自然透视，环境细节丰富，电影级光影，色彩协调，画面可信",
        "negative": "unrealistic perspective, floating objects, overprocessed, oversaturated, blurry, low detail",
    },
    "illustration": {
        "label": "插画/二次元",
        "positive": "精致插画质感，线条干净，色彩和谐，角色轮廓清晰，背景层次丰富，完成度高",
        "negative": "rough sketch, broken lineart, messy colors, deformed limbs, low detail, unfinished",
    },
    "text_poster": {
        "label": "文字海报",
        "positive": "文字海报构图，标题区域清晰，文字层级明确，强对比，背景简洁，适合手机端阅读",
        "negative": "unreadable text, misspelled characters, random letters, crowded typography, low contrast",
    },
    "reference_edit": {
        "label": "参考图改图",
        "positive": "严格保留参考图主体结构、身份特征、构图和关键物体，只修改用户指定内容，边缘自然融合，光影一致",
        "negative": "identity drift, changed composition, changed face, missing key object, over-redraw, inconsistent lighting",
    },
    PROMPT_STRATEGY_MINIMAX_H3: {
        "label": "minimax-h3 视频优化",
        "positive": "官方 H3 模式化提示词：按 T2VA、I2VA、FL2VA、L2VA 或 Ref2VA 选择结构，并同步编排画面、动作、镜头与声音",
        "negative": "",
    },
    PROMPT_STRATEGY_MINIMAX_MUSIC3: {
        "label": "MiniMax Music3 音乐描述优化",
        "positive": "官方 Music3 Structured Caption：按 Global Metadata、Vocal Details、Arrangement 三段组织音乐描述，不改写歌词，不加入视频镜头指令",
        "negative": "",
    },
    PROMPT_STRATEGY_QWEN_IMAGE_21: {
        "label": "Qwen-Image 2.1 专属优化",
        "positive": "iamyoki/qwen-image-2.1-skill 的 T2I / Edit 模式提示词合同",
        "negative": "",
    },
}

PROMPT_STRATEGY_LINGZAO_CONTRACTS: dict[str, dict[str, object]] = {
    PROMPT_STRATEGY_AUTO: {
        "platform": "通用生图",
        "format": "高质量成片",
        "style_group": "Lingzao general visual-director brief",
        "aspect_ratio": "follow the workflow or user-provided size",
        "image_purpose": "把一句提示词扩展为主体明确、构图完整、可直接出图的视觉 brief",
        "quality_gates": ["主体一秒可识别", "画面有明确焦点", "不堆砌无关元素", "避免随机文字和水印"],
    },
    PROMPT_STRATEGY_CHARACTER_CARD: {
        "platform": "角色设定图",
        "format": "single-pass portrait character design reference sheet",
        "style_group": "realistic character design and premium material study",
        "aspect_ratio": "fixed portrait 3:4, 1536x2048",
        "image_purpose": "one image containing three head close-ups, three full-body views, and five isolated detail/material panels",
        "quality_gates": [
            "preserve exactly three horizontal bands",
            "top left-to-right front, 45-degree three-quarter, strict 90-degree profile head close-ups",
            "middle left-to-right front, 45-degree three-quarter, strict 90-degree profile full-body views with complete feet",
            "bottom row contains five isolated detail and color/material panels",
            "same adult character identity, face, hairstyle, outfit, accessories, colors, and materials in every panel",
            "natural skin, individual hair, realistic eyes, physically plausible fabric, leather, stitching and metal materials",
            "no labels, random text, watermarks, overlapping panels, or cropped head and feet",
        ],
    },
    "xhs_cover": {
        "platform": "小红书",
        "format": "手机竖屏封面/笔记首图",
        "style_group": "Lingzao XHS cover / no-person knowledge card",
        "aspect_ratio": "prefer vertical 3:4 or 4:5 unless the workflow fixes another ratio",
        "image_purpose": "提高首屏点击理由，让用户一眼看懂主题和利益点",
        "quality_gates": ["手机首屏强识别", "标题安全区清楚", "主体大且干净", "不生成随机乱码"],
    },
    "product_poster": {
        "platform": "品牌宣传",
        "format": "商业产品海报",
        "style_group": "Product/ecommerce conversion card",
        "aspect_ratio": "follow product poster workflow, keep product uncropped",
        "image_purpose": "突出产品主体、质感和卖点空间，形成可用于宣传的成片",
        "quality_gates": ["产品轮廓完整", "材质可信", "卖点区域留白", "光影服务商品"],
    },
    "ecommerce": {
        "platform": "电商",
        "format": "商品主图",
        "style_group": "Product/ecommerce conversion card",
        "aspect_ratio": "square or workflow-defined commerce ratio",
        "image_purpose": "让商品品类、轮廓和核心卖点第一眼可判断",
        "quality_gates": ["商品无遮挡", "背景干净", "比例真实", "减少无关道具"],
    },
    "portrait": {
        "platform": "人物视觉",
        "format": "人物写真/头像/人像封面",
        "style_group": "Face-led keyword cover",
        "aspect_ratio": "follow portrait workflow; keep face and upper body comfortably framed",
        "image_purpose": "保留人物身份气质，强化脸部、姿态、服装和光线的完成度",
        "quality_gates": ["脸部自然", "眼神清晰", "手部和肢体不畸形", "皮肤不过度塑料感"],
    },
    "realistic_scene": {
        "platform": "写实视觉",
        "format": "摄影场景/空间氛围图",
        "style_group": "Travel/Food/Local-life realistic cover",
        "aspect_ratio": "follow the camera framing implied by the prompt or workflow",
        "image_purpose": "把场景变成可信镜头，明确空间、光线、前中后景和材质关系",
        "quality_gates": ["透视可信", "光影自然", "环境不抢主体", "像真实拍摄而不是拼贴"],
    },
    "illustration": {
        "platform": "插画视觉",
        "format": "完成度插画/二次元视觉",
        "style_group": "Finished illustration / character visual",
        "aspect_ratio": "follow illustration workflow or user composition",
        "image_purpose": "把主题转为完整插画设定，明确角色轮廓、色彩层级和背景关系",
        "quality_gates": ["线条干净", "色彩协调", "角色结构完整", "不是草稿或半成品"],
    },
    "text_poster": {
        "platform": "内容传播",
        "format": "文字海报/知识卡片",
        "style_group": "Text-dense screenshot graphic note",
        "aspect_ratio": "prefer vertical mobile-readable composition",
        "image_purpose": "把主题组织成可读的主标题区、辅助信息区和干净背景",
        "quality_gates": ["主标题层级明确", "手机可读", "不生成乱码", "留白和对比足够"],
    },
    "reference_edit": {
        "platform": "参考图编辑",
        "format": "图生图/局部改图",
        "style_group": "Reference-image edit brief",
        "aspect_ratio": "keep reference image framing unless user explicitly requests a change",
        "image_purpose": "严格围绕参考图，只把用户要求修改的部分转成可执行编辑指令",
        "quality_gates": ["身份和构图不漂移", "只改指定内容", "边缘自然融合", "光影和材质一致"],
    },
    PROMPT_STRATEGY_MINIMAX_H3: {
        "platform": "MiniMax H3 多模态视频",
        "format": "官方 H3 prompt-writing skill / 24fps / 用户选择的时长",
        "style_group": "MiniMax-H3 T2VA / I2VA / FL2VA / L2VA / Ref2VA",
        "aspect_ratio": "follow workflow size; for T2VA keep an explicit ratio such as 16:9, 9:16, or 1:1",
        "image_purpose": "先识别生成模式，再严格输出官方三段或六段字段；保留参考素材标签、镜头时序、对白、环境声和观众不可闻配乐的语义",
        "quality_gates": [
            "先判定 T2VA、I2VA、FL2VA、L2VA 或 Ref2VA",
            "严格保持官方字段名与字段顺序",
            "第一镜头不写 At 00:00；后续镜头使用递增 cut time",
            "overall_soundscape 与 non_diegetic_music 分离，不重复对白",
            "参考标签在所有相关段落中保持一致",
            "时序覆盖用户选择的有效时长且不引入未提供的文字、品牌或剧情",
        ],
    },
    PROMPT_STRATEGY_MINIMAX_MUSIC3: {
        "platform": "MiniMax Music3 音乐生成",
        "format": "Structured Caption for MiniMax-Music3",
        "style_group": "MiniMax Music3 music-caption-rewriter",
        "aspect_ratio": "not applicable",
        "image_purpose": "将用户的音乐意图整理成可直接送入 Music3 Caption 的三段结构化音乐描述",
        "quality_gates": [
            "final caption contains exactly three top-level sections in order: Global Metadata, Vocal Details, Arrangement",
            "lyrics remain a separate input; never quote, paraphrase, or summarize lyric text",
            "preserve explicit vocal or instrumental constraints",
            "do not invent exact BPM, key, artist, brand, or other unsupported facts",
            "describe a musical arrangement, not a video shot list or H3 script",
        ],
    },
    PROMPT_STRATEGY_QWEN_IMAGE_21: {
        "platform": "Qwen-Image 2.1",
        "format": "T2I or single-reference Edit",
        "style_group": "iamyoki/qwen-image-2.1-skill",
        "aspect_ratio": "stored as wh_ratio or ratio_follow metadata, never prompt prose",
        "image_purpose": "按 Qwen-Image 2.1 专属规则把用户意图改写为可直接提交的单段提示词",
        "quality_gates": [
            "T2I 描述使用英文，画面内文字逐字保留并放在双引号中",
            "Edit 根据用户指令语言输出并只修改点名属性",
            "Edit 明确保留所有未指定内容",
            "单参考图不输出多图标签",
            "宽高比只存元数据，不写入提示词正文",
        ],
    },
}


def _normalize_prompt_strategy(strategy: str | None) -> str:
    key = re.sub(r"[^a-zA-Z0-9_\-]", "", str(strategy or "").strip().lower()).replace("-", "_")
    return key if key in PROMPT_STRATEGIES else PROMPT_STRATEGY_NONE


def _node_title_text(node: dict) -> str:
    meta = node.get("_meta") if isinstance(node, dict) else {}
    if isinstance(meta, dict):
        title = meta.get("title")
        if title:
            return str(title)
    return str(node.get("title") or "") if isinstance(node, dict) else ""


def _is_negative_prompt_field(wf: dict, key: str) -> bool:
    if "::" not in str(key):
        return False
    nid, field = str(key).split("::", 1)
    node = wf.get(str(nid), {})
    title = _node_title_text(node).lower()
    field_l = field.lower()
    return "negative" in field_l or "negative" in title or "负面" in title or "反向" in title


def _is_positive_prompt_field(wf: dict, key: str, value, base_prompt: str = "") -> bool:
    if not isinstance(value, str) or "::" not in str(key):
        return False
    if _is_negative_prompt_field(wf, key):
        return False
    nid, field = str(key).split("::", 1)
    node = wf.get(str(nid), {})
    class_type = str(node.get("class_type") or "")
    title = _node_title_text(node).lower()
    field_l = field.lower()
    if "prompt" in field_l or "positive" in field_l:
        return True
    if field_l in {"text", "value"}:
        if base_prompt and base_prompt.strip() and base_prompt.strip() in value:
            return True
        class_l = class_type.lower()
        return ("textencode" in class_l or "cliptextencode" in class_l or "primitivestring" in class_l) and (
            "prompt" in title or "提示词" in title or "positive" in title
        )
    return False


def _has_reference_prompt_context(wf: dict, field_values: dict) -> bool:
    for key, value in (field_values or {}).items():
        skey = str(key)
        if skey.startswith("__bernini_refs") and str(value or "").strip():
            return True
        if "::" not in skey:
            continue
        nid, field = skey.split("::", 1)
        node = wf.get(str(nid), {})
        class_type = str(node.get("class_type") or "")
        field_l = field.lower()
        if field_l in {"__multi_reference_images", "__reference_video", "__reference_audio"}:
            if field_l == "__multi_reference_images":
                if _prompt_strategy_reference_list(value):
                    return True
            elif str(value or "").strip():
                return True
        if field_l in {"image", "video", "audio"} and str(value or "").strip():
            return True
        if field_l.startswith("images.") and str(value or "").strip():
            return True
        if class_type == "LoadImage" and field_l == "image" and str(value or "").strip():
            return True
    return False


def _resolve_auto_prompt_strategy(workflow_name: str, wf: dict, field_values: dict) -> str:
    wf_name = os.path.basename(str(workflow_name or "")).lower()
    if is_qwen_image_21_workflow(wf_name):
        return PROMPT_STRATEGY_QWEN_IMAGE_21
    if _is_minimax_music3_workflow(wf_name):
        return PROMPT_STRATEGY_MINIMAX_MUSIC3
    if _is_minimax_h3_workflow(wf_name):
        return PROMPT_STRATEGY_MINIMAX_H3
    if _is_character_card_prompt_sheet_workflow(wf_name):
        return PROMPT_STRATEGY_CHARACTER_CARD
    if _has_reference_prompt_context(wf, field_values) or wf_name.startswith("i2i_") or "edit" in wf_name:
        return "reference_edit"
    if "upscale" in wf_name or "seedvr" in wf_name:
        return PROMPT_STRATEGY_NONE
    if "poster" in wf_name or "cover" in wf_name:
        return "product_poster"
    if "ideogram" in wf_name:
        return "realistic_scene"
    return PROMPT_STRATEGY_AUTO


def _append_prompt_clause(prompt: str, clause: str) -> str:
    base = str(prompt or "").strip()
    extra = str(clause or "").strip()
    if not base or not extra:
        return base or extra
    if extra in base:
        return base
    sep = "\n" if "\n" in base or len(base) > 120 else "，"
    return f"{base}{sep}{extra}"


_PROMPT_STRATEGY_TITLE_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"参考图改图(?:任务|成片|硬约束)?|"
    r"小红书封面(?:成片|硬约束|成片硬约束)?|"
    r"商业产品海报(?:成片|硬约束|成片硬约束)?|"
    r"电商主图(?:成片|硬约束|成片硬约束)?|"
    r"专业人物写真(?:成片|硬约束|成片硬约束)?|"
    r"真人人物写真(?:成片|硬约束|成片硬约束)?|"
    r"人物写真(?:成片|硬约束|成片硬约束)?|"
    r"写实摄影场景(?:成片|硬约束|成片硬约束)?|"
    r"写实摄影(?:成片|硬约束|成片硬约束)?|"
    r"精致插画(?:成片|硬约束|成片硬约束)?|"
    r"文字海报(?:成片|硬约束|成片硬约束)?|"
    r"高质量完整成片(?:硬约束)?|"
    r"最终提示词|优化提示词|正向提示词|生图提示词|提示词|"
    r"reference edit hard constraint|xiaohongshu cover hard constraint|"
    r"commercial product poster hard constraint|ecommerce hero image hard constraint|"
    r"professional portrait hard constraint|realistic photography hard constraint|"
    r"finished illustration hard constraint|text poster hard constraint|"
    r"high-quality final image hard constraint|final prompt|positive prompt|prompt"
    r")\s*[:：]\s*",
    re.IGNORECASE,
)
_PROMPT_STRATEGY_PHOTOGRAPHIC_STRATEGIES = {"portrait", "realistic_scene"}
_PROMPT_STRATEGY_CONFLICT_STYLE_RE = (
    r"二次元|漫画|日漫|动漫|卡通|插画|"
    r"anime|manga|comic|cartoon|illustration|cel[-\s]?shaded|2d anime"
)


def _strip_prompt_strategy_title_prefix(prompt: str) -> str:
    text = str(prompt or "").strip()
    for _ in range(4):
        stripped = _PROMPT_STRATEGY_TITLE_PREFIX_RE.sub("", text, count=1).strip()
        if stripped == text:
            break
        text = stripped
    return text


def _cleanup_prompt_strategy_text(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    text = re.sub(r"\s*([，,、；;。.!！?？])\s*", r"\1", text)
    text = re.sub(r"[，,、；;]{2,}", "，", text)
    text = re.sub(r"^[，,、；;：:\s]+", "", text)
    text = re.sub(r"[，,、；;：:\s]+$", "", text)
    text = re.sub(r"([，,、；;])([。.!！?？])", r"\2", text)
    return text.strip()


def _remove_prompt_strategy_conflicting_styles(prompt: str, strategy_id: str) -> str:
    strategy = _normalize_prompt_strategy(strategy_id)
    text = str(prompt or "").strip()
    if strategy not in _PROMPT_STRATEGY_PHOTOGRAPHIC_STRATEGIES or not text:
        return text

    text = re.sub(
        rf"(?:避免|不要|禁止|排除|去掉|去除|不能出现|不出现)[^，,。.;；\n]*"
        rf"(?:{_PROMPT_STRATEGY_CONFLICT_STYLE_RE})[^，,。.;；\n]*[，,。.;；]?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"(?:avoid|without|no|not)\s+[^，,。.;；\n]*"
        rf"(?:{_PROMPT_STRATEGY_CONFLICT_STYLE_RE})[^，,。.;；\n]*[，,。.;；]?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    for old, new in {
        "漫画家": "视觉创作者",
        "插画师": "视觉创作者",
    }.items():
        text = text.replace(old, new)
    for phrase in sorted(
        (
            "二次元漫画风格",
            "二次元漫画",
            "二次元风格",
            "二次元",
            "日漫风格",
            "日漫",
            "动漫风格",
            "动漫风",
            "动漫感",
            "动漫",
            "漫画风格",
            "漫画风",
            "漫画感",
            "漫画",
            "卡通风格",
            "卡通风",
            "卡通感",
            "卡通",
            "插画风格",
            "插画风",
            "插画感",
        ),
        key=len,
        reverse=True,
    ):
        text = text.replace(phrase, "")
    text = re.sub(r"插画(?!师)", "", text)
    text = re.sub(
        r"\b(?:anime style|manga style|comic style|cartoon style|illustration style|"
        r"anime|manga|comic|cartoon|illustration|cel[-\s]?shaded|2d anime)\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(?i)\bstyle\b", "", text)
    text = re.sub(r"(?:^|[，,、；;\s])风格(?:的)?", "，", text)
    return _cleanup_prompt_strategy_text(text)


def _sanitize_prompt_strategy_positive_prompt(prompt: str, strategy_id: str, fallback_prompt: str = "") -> str:
    strategy = _normalize_prompt_strategy(strategy_id)
    text = _strip_prompt_strategy_title_prefix(prompt)
    text = _remove_prompt_strategy_conflicting_styles(text, strategy)
    text = _cleanup_prompt_strategy_text(text)
    if text:
        return text
    fallback = _remove_prompt_strategy_conflicting_styles(_strip_prompt_strategy_title_prefix(fallback_prompt), strategy)
    fallback = _cleanup_prompt_strategy_text(fallback)
    if fallback:
        return fallback
    if strategy == "portrait":
        return "真实人物写真主体"
    if strategy == "realistic_scene":
        return "真实摄影场景"
    return text


def _compile_prompt_strategy_prompt(base_prompt: str, strategy_id: str, info: dict[str, str]) -> str:
    """Build a high-impact prompt instead of hiding the strategy at the tail."""
    base = str(base_prompt or "").strip()
    if not base:
        return ""
    strategy = _normalize_prompt_strategy(strategy_id)
    if strategy in {PROMPT_STRATEGY_NONE, ""}:
        return base
    base = _sanitize_prompt_strategy_positive_prompt(base, strategy, base_prompt)
    if strategy == "reference_edit":
        return (
            "以参考图为主，保持主体身份、构图、姿态、镜头、关键物体和背景关系不变；"
            f"只执行用户指定修改：{base}。"
            "修改区域自然融合，材质、光影、颜色和边缘与原图一致，避免大幅重绘、换脸、换构图或新增无关元素。"
        )
    if strategy == "xhs_cover":
        return (
            f"{base}，小红书封面构图。"
            "手机首屏识别度优先，主体大且清晰，视觉焦点明确，构图简洁，明亮干净的社媒审美，"
            "预留标题和贴纸安全区但不要生成随机文字，背景不杂乱，适合竖屏浏览，高完成度商业级出图。"
        )
    if strategy == "product_poster":
        return (
            f"{base}，商业产品海报质感。"
            "产品是绝对主角，轮廓完整，材质和反射真实，高级棚拍光影，背景简洁，卖点区域留白清楚，"
            "品牌广告质感，画面干净、可信、可直接用于宣传。"
        )
    if strategy == "ecommerce":
        return (
            f"{base}，电商主图展示。"
            "产品完整无遮挡，占画面核心位置，边缘干净，白底或极简场景，真实比例和材质，"
            "减少多余道具，第一眼能判断商品品类和卖点，高转化展示。"
        )
    if strategy == "portrait":
        return (
            f"{base}，真实人物写真质感。"
            "保留人物身份与气质，五官自然，皮肤真实细腻不过度磨皮，眼神清晰，姿态舒展，"
            "服装和发丝细节完整，专业摄影布光，背景服务主体。"
        )
    if strategy == "realistic_scene":
        return (
            f"{base}，写实摄影质感。"
            "空间关系可信，透视自然，真实镜头语言，环境细节丰富但不喧宾夺主，电影级自然光影，"
            "材质、阴影、色彩和景深符合真实拍摄。"
        )
    if strategy == "illustration":
        return (
            f"{base}，精致插画质感。"
            "线条干净，角色或主体轮廓清楚，色彩层次和谐，背景有完整空间层次，"
            "画面完成度高，适合插画发布或视觉设定，不要像草稿或半成品。"
        )
    if strategy == "text_poster":
        return (
            f"{base}，文字海报版式。"
            "版式清晰，主标题区域醒目，文字层级明确，背景简洁，强对比且适合手机阅读；"
            "如果模型无法稳定生成准确文字，保留干净留白和排版区，避免随机乱码。"
        )
    if strategy == PROMPT_STRATEGY_CHARACTER_CARD:
        if re.search(r"[\u4e00-\u9fff]", base):
            return f"{base}。{CHARACTER_CARD_SHEET_LAYOUT_ZH}。{CHARACTER_CARD_SHEET_QUALITY_ZH}。"
        return f"{base}. {CHARACTER_CARD_SHEET_LAYOUT_EN}. {CHARACTER_CARD_SHEET_QUALITY_EN}."
    if strategy == PROMPT_STRATEGY_MINIMAX_MUSIC3:
        return _deterministic_minimax_music3_caption(base, {})
    if strategy == PROMPT_STRATEGY_AUTO:
        return (
            f"{base}。"
            "主体清晰，构图完整，视觉焦点明确，光线自然，材质细节丰富，背景和主体关系干净，"
            "整体像一次有明确摄影或设计意图的最终作品，而不是普通草图或随机生成图。"
        )
    return _append_prompt_clause(base, info.get("positive", ""))


def _prompt_strategy_llm_enabled() -> bool:
    raw = str(os.environ.get("EZ_PROMPT_STRATEGY_LLM", "1") or "1").strip().lower()
    return raw not in {"0", "false", "no", "off", "disabled"}


def _prompt_strategy_text(value, limit: int = 800) -> str:
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        text = str(value or "")
    text = re.sub(r"[ \t]+", " ", text).strip()
    text = re.sub(r"[\r\n]{3,}", "\n\n", text)
    if limit > 0 and len(text) > limit:
        text = text[:limit].rstrip()
    return text


def _prompt_strategy_dimension_summary(field_values: dict) -> str:
    width = ""
    height = ""
    for key, value in (field_values or {}).items():
        skey = str(key).lower()
        if not width and skey.endswith("::width"):
            width = str(value or "").strip()
        if not height and skey.endswith("::height"):
            height = str(value or "").strip()
        if width and height:
            break
    return f"{width}x{height}" if width and height else ""


_MUSIC3_LYRIC_SECTION_RE = re.compile(
    r"\[(?:intro|verse|pre[- ]?chorus|chorus|bridge|hook|outro|instrumental|interlude|breakdown|drop|refrain)(?:\s+[^\]]+)?\]",
    re.IGNORECASE,
)


def _music3_caption_context(field_values: dict) -> dict[str, object]:
    """Extract only safe Music3 controls; lyric words never enter the rewriter."""
    raw_mode = str(_prompt_strategy_field_value(field_values, "vocal_mode", "vocal") or "vocal").strip().lower()
    vocal_mode = "instrumental" if raw_mode in {"instrumental", "纯音乐", "instrumental_only"} else "vocal"
    raw_lyrics = str(_prompt_strategy_field_value(field_values, "lyrics", "") or "")
    tags: list[str] = []
    for match in _MUSIC3_LYRIC_SECTION_RE.findall(raw_lyrics):
        tag = str(match or "").strip()
        if tag and tag.lower() not in {item.lower() for item in tags}:
            tags.append(tag)
    raw_duration = _prompt_strategy_field_value(field_values, "duration_seconds", "")
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError):
        duration = 0.0
    context: dict[str, object] = {
        "vocal_mode": vocal_mode,
        "lyrics_section_tags": tags[:16],
    }
    if duration > 0:
        context["target_duration_seconds"] = max(1.0, min(240.0, duration))
    return context


def _music3_caption_sections(prompt: str) -> dict[str, str]:
    """Read the three official headings without retaining stray top-level text."""
    text = str(prompt or "").replace("\r", "").strip()
    matches = list(re.finditer(
        r"(?im)^\s*#{0,6}\s*(global metadata|vocal details|arrangement)\s*:?[ \t]*$",
        text,
    ))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        key = match.group(1).lower()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end].strip()
        # Keep only prose inside each official section. A model may append a
        # stray "### Notes"/"### Lyrics" heading even when the JSON contract
        # asks for exactly three top-level sections.
        body = "\n".join(
            line for line in body.splitlines()
            if not re.match(r"^\s*#{1,6}\s+", line)
        ).strip()
        if key not in sections and body:
            sections[key] = body
    return sections


def _deterministic_minimax_music3_caption(
    base_prompt: str,
    contract: dict | None = None,
    source_prompt: str = "",
) -> str:
    """Build an official three-section Music3 caption when the LLM is offline."""
    contract = contract if isinstance(contract, dict) else {}
    mode = str(contract.get("vocal_mode") or "vocal").strip().lower()
    duration = contract.get("target_duration_seconds")
    duration_text = f" Shape the arrangement for approximately {duration:g} seconds." if isinstance(duration, (int, float)) else ""
    tags = [str(tag).strip() for tag in (contract.get("lyrics_section_tags") or []) if str(tag).strip()]
    tag_text = ", ".join(tags) if tags else "intro, verse, chorus, bridge, outro"
    brief = str(base_prompt or source_prompt or "").strip()
    vocal_text = (
        "Instrumental only: no lead vocal, no backing vocal, and no spoken words. Choose a clear lead instrument and supporting texture that fit the brief."
        if mode == "instrumental"
        else "Lead vocal performance with a distinctive timbre, natural phrasing, expressive dynamics, and restrained supporting harmonies; preserve the user's vocal intent without writing lyric text."
    )
    return (
        "### Global Metadata\n"
        f"Create a polished Music3 track from this user brief: {brief}. Define the genre and compatible subgenres, the emotional arc, a suitable tempo feel without inventing an exact BPM or key, and a coherent studio production profile.{duration_text}\n\n"
        "### Vocal Details\n"
        f"{vocal_text}\n\n"
        "### Arrangement\n"
        f"Develop a musical timeline using these available section cues: {tag_text}. Establish the opening texture, build energy through the main sections, introduce clear instrumental changes and transitions, create a satisfying peak, and resolve cleanly. Keep the arrangement cohesive and do not turn it into a video shot list."
    )


def _normalize_minimax_music3_caption(prompt: str, base_prompt: str, contract: dict | None = None) -> str:
    """Enforce Music3's exact three-heading Caption contract after an LLM call."""
    contract = contract if isinstance(contract, dict) else {}
    sections = _music3_caption_sections(prompt)
    if not all(key in sections for key in ("global metadata", "vocal details", "arrangement")):
        return _deterministic_minimax_music3_caption(base_prompt, contract, prompt)
    return "\n\n".join(
        f"### {title}\n{sections[key].strip()}"
        for key, title in (
            ("global metadata", "Global Metadata"),
            ("vocal details", "Vocal Details"),
            ("arrangement", "Arrangement"),
        )
    )


def _prompt_strategy_contract(strategy_id: str, workflow_name: str, wf: dict, field_values: dict) -> dict:
    strategy = _normalize_prompt_strategy(strategy_id)
    base = dict(PROMPT_STRATEGY_LINGZAO_CONTRACTS.get(strategy) or PROMPT_STRATEGY_LINGZAO_CONTRACTS[PROMPT_STRATEGY_AUTO])
    info = PROMPT_STRATEGIES.get(strategy) or PROMPT_STRATEGIES[PROMPT_STRATEGY_AUTO]
    base.update(
        {
            "strategy_id": strategy,
            "strategy_label": info.get("label", strategy),
            "workflow": os.path.basename(str(workflow_name or "")),
            "has_reference_image": _has_reference_prompt_context(wf, field_values),
        }
    )
    size_summary = _prompt_strategy_dimension_summary(field_values)
    if size_summary:
        base["workflow_size"] = size_summary
    if strategy == PROMPT_STRATEGY_CHARACTER_CARD:
        style = _character_card_style_context(field_values)
        base["layout_lock"] = CHARACTER_CARD_SHEET_LAYOUT_EN
        base["rendering_quality_lock"] = CHARACTER_CARD_SHEET_QUALITY_EN
        base["style_preset"] = style or {
            "id": "default_realistic",
            "label": "默认高保真实现",
            "positive": CHARACTER_CARD_SHEET_QUALITY_EN,
            "negative": CHARACTER_CARD_SHEET_NEGATIVE,
        }
    if strategy == PROMPT_STRATEGY_MINIMAX_H3:
        base_prompt = str(
            field_values.get("__user_prompt")
            or text_prompt_from_fields(field_values)
            or ""
        ).strip()
        raw_profile = _prompt_strategy_field_value(field_values, "__h3_creative_profile", "")
        if not raw_profile:
            raw_profile = _prompt_strategy_field_value(field_values, "creative_profile", "")
        profile = _resolve_h3_skill_profile(raw_profile, base_prompt, workflow_name)
        base["creative_skill_profile"] = profile
        base["creative_skill_contract"] = _h3_skill_profile_contract(profile)
        raw_duration = _prompt_strategy_field_value(field_values, "__duration_seconds", "")
        try:
            duration = float(raw_duration)
        except (TypeError, ValueError):
            duration = 0.0
        if duration > 0:
            max_seconds = (
                H3_ADD_GUIDE_MAX_SECONDS
                if os.path.basename(str(workflow_name or "")) in H3_ADD_GUIDE_WORKFLOW_NAMES
                else 15.0
            )
            base["video_length_sec"] = max(1.0, min(max_seconds, duration))
            base["creative_skill_contract"] = _h3_skill_profile_contract(
                profile,
                duration_seconds=base["video_length_sec"],
                audio_mode=str(_prompt_strategy_field_value(field_values, "__audio_mode", "native") or "native"),
            )
        base["creative_skill_guidance"] = _h3_skill_profile_guidance(
            profile,
            duration_seconds=base.get("video_length_sec"),
            audio_mode=str(_prompt_strategy_field_value(field_values, "__audio_mode", "native") or "native"),
        )
    if strategy == PROMPT_STRATEGY_MINIMAX_MUSIC3:
        base.update(_music3_caption_context(field_values))
    if strategy == PROMPT_STRATEGY_QWEN_IMAGE_21:
        def _dimension(name: str) -> int:
            try:
                return max(0, int(float(_prompt_strategy_field_value(field_values, name, 0) or 0)))
            except (TypeError, ValueError):
                return 0

        reference_image_names: list[str] = []
        if qwen_image_21_mode_for_workflow(workflow_name) == "edit":
            reference_image_names = _prompt_strategy_reference_list(
                _prompt_strategy_field_value(field_values, "__multi_reference_images", ""),
                2,
            )
            for key, value in (field_values or {}).items():
                if reference_image_names:
                    break
                skey = str(key)
                if not skey.endswith("::image") or not str(value or "").strip():
                    continue
                node_id = skey.split("::", 1)[0]
                if str(((wf or {}).get(node_id) or {}).get("class_type") or "") == "LoadImage":
                    reference_image_names = [str(value).strip()]
                    break

        base.update(
            {
                "mode": qwen_image_21_mode_for_workflow(workflow_name),
                "width": _dimension("width"),
                "height": _dimension("height"),
                "prompt_skill_version": QWEN_IMAGE_21_PROMPT_SKILL_VERSION,
                "reference_image_name": reference_image_names[0] if reference_image_names else "",
                "reference_image_names": reference_image_names,
            }
        )
    return base


def _prompt_strategy_fallback_brief(base_prompt: str, strategy_id: str, contract: dict, info: dict[str, str]) -> dict:
    if _normalize_prompt_strategy(strategy_id) == PROMPT_STRATEGY_MINIMAX_H3:
        profile = str(contract.get("creative_skill_profile") or "h3_prompt_writing")
        return {
            "platform": contract.get("platform", "MiniMax H3 多模态视频"),
            "format": contract.get("format", "official H3 prompt-writing contract"),
            "style_group": contract.get("style_group", "MiniMax-H3 prompt director"),
            "creative_skill_profile": profile,
            "creative_skill_contract": contract.get("creative_skill_contract") or _h3_skill_profile_contract(profile),
            "creative_skill_guidance": contract.get("creative_skill_guidance", ""),
            "main_visual_subject": base_prompt,
            "negative_constraints": "Do not invent claims, brands, identities, or visible text not supplied by the user.",
            "success_criteria": list(contract.get("quality_gates") or []),
        }
    if _normalize_prompt_strategy(strategy_id) == PROMPT_STRATEGY_MINIMAX_MUSIC3:
        return {
            "platform": contract.get("platform", "MiniMax Music3 音乐生成"),
            "format": contract.get("format", "Structured Caption for MiniMax-Music3"),
            "style_group": contract.get("style_group", "MiniMax music-caption-rewriter"),
            "image_purpose": contract.get("image_purpose", ""),
            "main_visual_subject": base_prompt,
            "vocal_mode": contract.get("vocal_mode", "vocal"),
            "target_duration_seconds": contract.get("target_duration_seconds", ""),
            "lyrics_section_tags": list(contract.get("lyrics_section_tags") or []),
            "caption_sections": ["Global Metadata", "Vocal Details", "Arrangement"],
            "lyrics_policy": "Lyrics stay in the separate Lyrics input; do not quote, paraphrase, or summarize them.",
            "negative_constraints": "video shot list, camera directions, invented exact BPM or key, rewritten lyrics",
            "success_criteria": list(contract.get("quality_gates") or []),
        }
    return {
        "platform": contract.get("platform", ""),
        "format": contract.get("format", ""),
        "style_group": contract.get("style_group", ""),
        "image_purpose": contract.get("image_purpose", ""),
        "audience": "由用户提示词和所选出图策略推断",
        "main_visual_subject": base_prompt,
        "on_image_text": "未明确提供时不生成随机文字，只保留安全排版区",
        "text_hierarchy": "主体优先，必要时保留标题/卖点留白",
        "layout_structure": contract.get("aspect_ratio", ""),
        "color_typography": "按策略选择干净、高识别度、适合手机端阅读的视觉组织",
        "materials_or_reference_role": "参考图存在时保持主体、构图和光影关系；无参考图时按文本生成",
        "negative_constraints": info.get("negative", ""),
        "success_criteria": list(contract.get("quality_gates") or []),
    }


def _normalize_prompt_strategy_brief(value) -> dict:
    brief = value if isinstance(value, dict) else {}
    allowed = {
        "platform",
        "format",
        "style_group",
        "image_purpose",
        "audience",
        "main_visual_subject",
        "on_image_text",
        "text_hierarchy",
        "layout_structure",
        "color_typography",
        "materials_or_reference_role",
        "negative_constraints",
        "success_criteria",
        "references",
        "vocal_mode",
        "target_duration_seconds",
        "lyrics_section_tags",
        "caption_sections",
        "lyrics_policy",
        "creative_skill_profile",
        "creative_skill_contract",
        "creative_skill_guidance",
        "mode",
        "wh_ratio",
        "ratio_follow",
        "qwen_image_21_skill_source",
        "qwen_image_21_skill_commit",
        "qwen_image_21_skill_version",
        "vision_used",
        "reference_image_count",
    }
    result: dict[str, object] = {}
    for key in allowed:
        raw = brief.get(key)
        if raw is None:
            continue
        if key == "references" and isinstance(raw, list):
            # Preserve the structured references list verbatim so the brief
            # consumer can read role/retention/content per image instead of a
            # serialized string blob.
            cleaned = [item for item in raw if isinstance(item, dict)]
            if cleaned:
                result[key] = cleaned
            continue
        if key == "reference_image_count":
            try:
                result[key] = max(0, int(raw))
            except (TypeError, ValueError):
                pass
            continue
        if isinstance(raw, list):
            items = [_prompt_strategy_text(item, 160) for item in raw]
            result[key] = [item for item in items if item][:8]
        else:
            result[key] = _prompt_strategy_text(raw, 900)
    return result


def _normalize_prompt_strategy_llm_result(data: dict | None, base_prompt: str) -> dict | None:
    if not isinstance(data, dict):
        return None
    final_prompt = _prompt_strategy_text(
        data.get("final_prompt") or data.get("prompt") or data.get("positive_prompt"),
        2400,
    )
    if not final_prompt or final_prompt.strip() == str(base_prompt or "").strip() or len(final_prompt) < 4:
        return None
    negative_prompt = _prompt_strategy_text(data.get("negative_prompt") or data.get("negative") or "", 900)
    brief = _normalize_prompt_strategy_brief(data.get("visual_brief") or data.get("brief") or {})
    if not brief:
        brief = {"main_visual_subject": _prompt_strategy_text(base_prompt, 600)}
    return {
        "enhanced_prompt": final_prompt,
        "negative_prompt": negative_prompt,
        "brief": brief,
    }


def _prompt_strategy_uses_chinese(*values: str) -> bool:
    return any(re.search(r"[\u4e00-\u9fff]", str(value or "")) for value in values)


def _harden_prompt_strategy_prompt(
    prompt: str,
    strategy_id: str,
    base_prompt: str = "",
    contract: dict | None = None,
) -> str:
    strategy = _normalize_prompt_strategy(strategy_id)
    if strategy == PROMPT_STRATEGY_MINIMAX_H3:
        # H3's official contract is English and field/order sensitive. The
        # generic image-prompt cleaner removes spaces around English
        # punctuation, which changes alignment sentences and shot prose.
        return _strip_prompt_strategy_title_prefix(prompt)
    if strategy == PROMPT_STRATEGY_MINIMAX_MUSIC3:
        return _normalize_minimax_music3_caption(prompt, base_prompt, contract)
    if strategy == PROMPT_STRATEGY_QWEN_IMAGE_21:
        return normalize_qwen_image_21_prompt_text(prompt)
    text = _sanitize_prompt_strategy_positive_prompt(prompt, strategy, base_prompt)
    if not text:
        return ""
    zh = _prompt_strategy_uses_chinese(base_prompt, text)
    if zh:
        hardening: dict[str, str] = {
            "reference_edit":
                "必须优先锁定参考图的主体身份、构图、姿态、镜头角度、关键物体和光影关系；只改用户指定内容，禁止换脸、换构图或大幅重绘。",
            "xhs_cover":
                "必须手机首屏一秒识别主题，主体大且清晰，画面留出干净标题安全区，不生成随机文字、乱码、水印或无关贴纸。",
            "product_poster":
                "必须让产品成为绝对主角，轮廓完整，材质可信，棚拍光影明确，卖点留白干净，画面可直接用于品牌宣传。",
            "ecommerce":
                "必须商品完整无遮挡，占据画面核心，背景干净，比例真实，减少无关道具，第一眼能判断商品品类和核心卖点。",
            "portrait":
                "必须保持人物身份和气质，五官自然，眼神清晰，皮肤真实不过度磨皮，手部和肢体结构正确，专业摄影布光。",
            "realistic_scene":
                "必须空间关系可信，透视自然，前中后景明确，光影和材质符合真实拍摄，避免拼贴感和过度处理。",
            "illustration":
                "必须线条干净，主体轮廓清楚，色彩层级完整，背景有空间关系，画面是完成稿而不是草图或半成品。",
            "text_poster":
                "必须主标题区域醒目，文字层级和留白清楚，手机端可读；如果无法稳定生成准确文字，就保留干净排版区并避免乱码。",
            PROMPT_STRATEGY_AUTO:
                "必须主体清晰、构图完整、视觉焦点明确、光线自然、材质细节丰富，像一次有明确创作意图的最终作品。",
            PROMPT_STRATEGY_CHARACTER_CARD:
                "",
            PROMPT_STRATEGY_MINIMAX_H3:
                # H3 已经在 final_prompt 内部完成了官方模式结构改写，这里不再追加
                # 任何文字——否则会让 H3 模型收到内部编排指令
                # 这种内部指令当作画面描述，污染生成结果。
                "",
        }
    else:
        hardening = {
            "reference_edit":
                "Lock the reference identity, composition, pose, camera angle, key objects, and lighting first; only change the requested details.",
            "xhs_cover":
                "Make the topic readable in one second on a phone, keep the subject large and clear, reserve a clean title-safe area, and avoid random text.",
            "product_poster":
                "Make the product the absolute hero, keep the silhouette complete, material credible, studio lighting clear, and selling-point space clean.",
            "ecommerce":
                "Show the product complete and unobstructed, centered as the core subject, with a clean background and immediately readable product category.",
            "portrait":
                "Preserve identity and character, natural facial structure, clear eyes, realistic skin, correct hands and body anatomy, and professional lighting.",
            "realistic_scene":
                "Use believable spatial relationships, natural perspective, clear foreground/midground/background, and real photographic light and materials.",
            "illustration":
                "Use clean linework, readable subject silhouette, complete color hierarchy, coherent background space, and finished artwork quality.",
            "text_poster":
                "Create a clear title area, readable visual hierarchy, mobile-safe spacing, and avoid random or misspelled text.",
            PROMPT_STRATEGY_AUTO:
                "Make the subject clear, composition complete, visual focus explicit, lighting natural, materials detailed, and the result feel intentional.",
            PROMPT_STRATEGY_CHARACTER_CARD:
                "",
            PROMPT_STRATEGY_MINIMAX_H3:
                # Same as the Chinese branch: the LLM rewrite is already the final
                # H3 prompt; do not append meta-instructions or the H3 model will
                # render them as scene content.
                "",
        }
    clause = hardening.get(strategy, hardening.get(PROMPT_STRATEGY_AUTO, ""))
    return _sanitize_prompt_strategy_positive_prompt(_append_prompt_clause(text, clause), strategy, base_prompt)


def _prompt_strategy_llm_cache_key(base_prompt: str, strategy_id: str, contract: dict) -> str:
    payload = {
        "version": (
            PROMPT_STRATEGY_MINIMAX_H3_VERSION
            if strategy_id == PROMPT_STRATEGY_MINIMAX_H3
            else PROMPT_STRATEGY_MINIMAX_MUSIC3_VERSION
            if strategy_id == PROMPT_STRATEGY_MINIMAX_MUSIC3
            else QWEN_IMAGE_21_PROMPT_SKILL_VERSION
            if strategy_id == PROMPT_STRATEGY_QWEN_IMAGE_21
            else PROMPT_STRATEGY_ANALYSIS_VERSION
        ),
        "prompt": str(base_prompt or "").strip(),
        "strategy": strategy_id,
        "creative_skill_profile": contract.get("creative_skill_profile", ""),
        "creative_skill_contract": contract.get("creative_skill_contract", {}),
        "workflow": contract.get("workflow", ""),
        "has_reference_image": bool(contract.get("has_reference_image")),
        "workflow_size": contract.get("workflow_size", ""),
        "width": contract.get("width", 0),
        "height": contract.get("height", 0),
        "reference_image_name": contract.get("reference_image_name", ""),
        "reference_image_names": contract.get("reference_image_names", []),
        "video_length_sec": contract.get("video_length_sec", ""),
        "vocal_mode": contract.get("vocal_mode", ""),
        "target_duration_seconds": contract.get("target_duration_seconds", ""),
        "lyrics_section_tags": contract.get("lyrics_section_tags", []),
        "style_preset": contract.get("style_preset", {}),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _prompt_strategy_llm_cache_get(key: str) -> dict | None:
    if key in _PROMPT_STRATEGY_LLM_CACHE:
        value = _PROMPT_STRATEGY_LLM_CACHE.pop(key)
        _PROMPT_STRATEGY_LLM_CACHE[key] = value
        return dict(value)
    return None


def _prompt_strategy_llm_cache_put(key: str, value: dict) -> None:
    if not key or not value:
        return
    _PROMPT_STRATEGY_LLM_CACHE[key] = dict(value)
    while len(_PROMPT_STRATEGY_LLM_CACHE) > _PROMPT_STRATEGY_LLM_CACHE_MAX:
        _PROMPT_STRATEGY_LLM_CACHE.popitem(last=False)


def _llm_compile_prompt_strategy_prompt(
    base_prompt: str,
    strategy_id: str,
    info: dict[str, str],
    contract: dict,
    *,
    chat_fn=chat_text,
) -> dict | None:
    cache_key = _prompt_strategy_llm_cache_key(base_prompt, strategy_id, contract)
    cached = _prompt_strategy_llm_cache_get(cache_key)
    if cached:
        cached["cached"] = True
        return cached

    if strategy_id == PROMPT_STRATEGY_QWEN_IMAGE_21:
        image_data_urls: list[str] = []
        if qwen_image_21_mode_for_workflow(contract.get("workflow")) == "edit":
            image_names = _prompt_strategy_reference_list(contract.get("reference_image_names") or [], 2)
            if not image_names:
                image_name = str(contract.get("reference_image_name") or "").strip()
                image_names = [image_name] if image_name else []
            for image_name in image_names:
                image_path = _resolve_input_image_path(image_name)
                if not image_path:
                    raise QwenImage21PromptSkillError("Qwen-Image 2.1 图片编辑优化需要先上传参考图")
                try:
                    image_data_urls.append(image_to_data_url(image_path))
                except Exception as exc:
                    raise QwenImage21PromptSkillError(f"参考图无法用于提示词优化：{str(exc)[:160]}") from exc
        try:
            result = compile_qwen_image_21_prompt(
                base_prompt,
                str(contract.get("workflow") or ""),
                contract,
                chat_fn=chat_fn,
                image_data_urls=image_data_urls,
                timeout=_prompt_strategy_llm_timeout(strategy_id),
            )
        except QwenImage21PromptSkillError:
            raise
        except Exception as exc:
            raise QwenImage21PromptSkillError(f"Qwen-Image 2.1 专属提示词优化失败：{str(exc)[:180]}") from exc
        result["cached"] = False
        _prompt_strategy_llm_cache_put(cache_key, result)
        return dict(result)

    payload = {
        "user_prompt": base_prompt,
        "selected_strategy": {
            "id": strategy_id,
            "label": info.get("label", strategy_id),
            "baseline_positive_style": info.get("positive", ""),
            "baseline_negative_style": info.get("negative", ""),
        },
        "lingzao_visual_contract": contract,
    }
    system_prompt = (
        "Return only one valid JSON object. You are the EZ-ComfyUI Lingzao visual-director layer. "
        "Use this internal sequence: user intent analysis -> platform/format fit -> main subject and click reason -> "
        "composition/layout -> text-safe area and exact on-image text policy -> color/material/light -> reference-image role -> "
        "quality gates -> final image-generation prompt. "
        "The final_prompt must be a one-pass hard generation instruction, not a mild rewrite. "
        "final_prompt must contain only the direct image prompt content. Do not add titles, section labels, prefixes, "
        "or wrappers such as 'hard constraint:', '最终提示词：', '小红书封面：', or '专业人物写真成片硬约束：'. "
        "Express the selected platform/format as visual content inside the sentence, then state mandatory composition, "
        "subject scale, quality gates, text policy, and reference-image preservation rules when relevant. "
        "Do not return the original prompt unchanged, and do not require a second optimization pass. "
        "Do not expose process notes outside JSON. Preserve the user's concrete subject, count, action, constraints, "
        "proper nouns, and requested edits, but resolve style conflicts by prioritizing selected_strategy and the user's "
        "current target over stale source style words. If selected_strategy.id is portrait or realistic_scene, final_prompt "
        "must describe real photography / real-person imagery and must remove incompatible style terms such as 二次元, 漫画, "
        "日漫, 动漫, 卡通, 插画, anime, manga, comic, cartoon, and illustration, even if those words appear in user_prompt. "
        "Only keep anime/comic/illustration terms when selected_strategy.id is illustration. "
        "If selected_strategy.id is character_card_sheet, preserve the exact three-band sheet layout and every view/detail "
        "slot from lingzao_visual_contract. Never trade away the head close-ups, complete-foot full-body views, or five "
        "bottom detail/material panels for a generic portrait. When no style_preset is selected, prioritize natural human "
        "skin, individual hair, realistic eyes, physically plausible fabric/leather/metal materials, and controlled studio light. "
        "When a style_preset is selected, apply its rendering language while keeping the character identity and sheet layout. "
        "Do not invent prices, brands, logos, data, slogans, or exact text. "
        "Use the same dominant language as the user_prompt. If the user_prompt is Chinese, final_prompt, visual_brief, "
        "and negative_prompt must be Chinese except for common model artifact tags such as watermark or blurry. "
        "If the user did not explicitly provide on-image text, set on_image_text to an empty string or text-safe-area note, "
        "and instruct the image model to avoid random letters. For reference-image edits, keep identity, composition, pose, "
        "key objects, camera angle, and lighting unless the user asks to change them. "
        "negative_prompt must only contain artifact/layout/readability failures and must not contradict the requested subject. "
        "Use exactly this schema: "
        '{"visual_brief":{"platform":"...","format":"...","style_group":"...","image_purpose":"...",'
        '"audience":"...","main_visual_subject":"...","on_image_text":"...","text_hierarchy":"...",'
        '"layout_structure":"...","color_typography":"...","materials_or_reference_role":"...",'
        '"negative_constraints":"...","success_criteria":["..."]},'
        '"final_prompt":"...","negative_prompt":"..."}. '
        "final_prompt must be a direct prompt submitted to an image workflow, not an explanation."
    )
    if strategy_id == PROMPT_STRATEGY_MINIMAX_MUSIC3:
        payload = {
            "user_prompt": base_prompt,
            "selected_strategy": {
                "id": strategy_id,
                "label": info.get("label", strategy_id),
            },
            "music3_caption_contract": contract,
        }
        system_prompt = (
            "Return only one valid JSON object. You are the official MiniMax-Music3 music-caption-rewriter. "
            "Rewrite the user's musical intent into a Structured Caption that can be sent directly to the Music3 Caption input. "
            "The final_prompt must contain exactly these three top-level headings, in this exact order, and no other headings: "
            "### Global Metadata, ### Vocal Details, ### Arrangement. Write a useful, specific caption of roughly 250-450 English words by default. "
            "Preserve the user's genre, mood, instruments, vocal intent, and concrete constraints. Do not invent an exact BPM, key, artist, brand, or other unsupported fact. "
            "Lyrics are a separate workflow input: never quote, paraphrase, summarize, translate, or recreate lyric words. You may use only the supplied bracketed lyric section tags and broad emotional intent to plan the arrangement. "
            "If vocal_mode is instrumental, state explicitly that there are no vocals or spoken words and describe suitable lead instruments. If vocal_mode is vocal, describe vocal presence, register, timbre, delivery, harmony, and effects without writing lyrics. "
            "Use Arrangement for a musical section-by-section timeline with entrances, exits, transitions, intensity, and resolution; never write video shots, camera directions, or H3 script fields. "
            "Respect target_duration_seconds as an approximate musical arc when present, but do not turn it into a technical parameter list. "
            "Do not add explanations outside JSON. Use this schema exactly: "
            '{"visual_brief":{"platform":"MiniMax Music3","format":"Structured Caption","style_group":"music-caption-rewriter",'
            '"image_purpose":"","main_visual_subject":"...","vocal_mode":"vocal or instrumental",'
            '"target_duration_seconds":"","lyrics_section_tags":["..."],"caption_sections":["Global Metadata","Vocal Details","Arrangement"],'
            '"lyrics_policy":"Lyrics remain separate and are never rewritten.","success_criteria":["..."]},'
            '"final_prompt":"### Global Metadata\\n...\\n\\n### Vocal Details\\n...\\n\\n### Arrangement\\n...",'
            '"negative_prompt":""}. '
            "final_prompt is the only text that will be sent as the Music3 caption."
        )
    elif strategy_id == PROMPT_STRATEGY_CHARACTER_CARD:
        # The resident Mac VLM is prompt-prefill bound. The generic Lingzao
        # contract is useful for other workflows but is unnecessarily verbose
        # here and can make a simple role request exceed the 45s budget before
        # decoding starts. Keep this request compact; the server-side guard
        # below still re-applies every non-negotiable layout/quality gate.
        payload = {
            "user_prompt": base_prompt,
            "selected_strategy": {
                "id": strategy_id,
                "label": info.get("label", strategy_id),
            },
            "style_preset": {
                "id": str((contract.get("style_preset") or {}).get("id") or "default_realistic"),
                "label": str((contract.get("style_preset") or {}).get("label") or "默认高保真实现"),
            },
        }
        system_prompt = (
            "JSON only: {visual_brief, final_prompt, negative_prompt}. Rewrite the user's role as a direct image prompt. "
            "Character-card layout is mandatory: one portrait 3:4 sheet, exactly three horizontal bands; top three equal "
            "head-only close-ups left-to-right front/45-degree three-quarter/strict 90-degree profile; middle three equal "
            "full-body views in the same order with complete feet and shoes; bottom five isolated panels for eye-hair, "
            "jewelry/accessory, handheld prop, shoe-garment seam, and color/material swatches. Keep one identical adult "
            "character in every panel; no labels, random text, overlap, or crops. Use natural skin, individual hair, realistic "
            "eyes, believable materials, and studio light. Apply the named style preset only to rendering, never to layout or "
            "identity. Do not invent brands or text. Set visual_brief to exactly {} and negative_prompt to exactly an "
            "empty string; the server supplies the negative prompt. Keep final_prompt under 500 characters."
            ' Schema: {"visual_brief":{},"final_prompt":"...","negative_prompt":"..."}.'
        )
    raw = chat_fn(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
        ],
        temperature=0.12,
        max_tokens=300 if strategy_id == PROMPT_STRATEGY_CHARACTER_CARD else 1600,
        timeout=_prompt_strategy_llm_timeout(strategy_id),
        response_format={"type": "json_object"},
    )
    result = _normalize_prompt_strategy_llm_result(_json_object_from_text(raw), base_prompt)
    if not result:
        raise RuntimeError("LLM returned malformed prompt-strategy JSON")
    result["cached"] = False
    _prompt_strategy_llm_cache_put(cache_key, result)
    return dict(result)


def _collect_minimax_h3_reference_inputs(
    workflow_name: str,
    wf: dict,
    field_values: dict,
) -> dict:
    """Collect reference images, video length, and end_image path for the H3
    director layer so it can build a fully grounded prompt rewrite.

    Returns a dict with:
      - first_frame_path / end_image_path / reference_image_paths
      - video_length_sec / video_length_field
      - dimensions (width, height)
      - extra_text (workflow prompt field if any, distinct from user_prompt)
    """
    info = {
        "first_frame_path": "",
        "end_image_path": "",
        "reference_image_paths": [],
        "reference_image_names": [],
        "reference_video_name": "",
        "reference_video_path": "",
        "reference_audio_name": "",
        "reference_audio_path": "",
        "audio_mode": str(_prompt_strategy_field_value(field_values, "__audio_mode", "native") or "native").strip() or "native",
        "mode": "T2VA",
        "video_length_sec": None,
        "video_length_field": "",
        "width": 0,
        "height": 0,
        "workflow_default_prompt": "",
    }
    image_keys: list[tuple[str, str]] = []  # (key, slot_label)
    length_in_frames: int | None = None
    fps = 24  # H3 is 24fps; the ComfyUI node's `length` field is total frames.
    selected_duration_sec: float | None = None
    selected_duration_field = ""
    unified_reference_images = _prompt_strategy_reference_list(
        _prompt_strategy_field_value(field_values, "__multi_reference_images", "")
    )
    endpoint_hint = _detect_minimax_h3_endpoint_hint(workflow_name, wf, field_values)
    info["mode"] = str(endpoint_hint.get("mode") or "T2VA")
    raw_selected_duration = _prompt_strategy_field_value(
        field_values, "__duration_seconds", ""
    )
    try:
        parsed_duration = float(raw_selected_duration)
        if parsed_duration > 0:
            max_seconds = (
                H3_ADD_GUIDE_MAX_SECONDS
                if os.path.basename(str(workflow_name or "")) in H3_ADD_GUIDE_WORKFLOW_NAMES
                else 15.0
            )
            selected_duration_sec = max(1.0, min(max_seconds, parsed_duration))
    except (TypeError, ValueError):
        selected_duration_sec = None
    for raw_key in (field_values or {}):
        key_text = str(raw_key)
        if key_text == "__duration_seconds" or key_text.endswith("::__duration_seconds"):
            selected_duration_field = key_text
            break
    info["reference_video_name"] = str(
        _prompt_strategy_field_value(field_values, "__reference_video", "") or ""
    ).strip()
    if info["reference_video_name"]:
        info["reference_video_path"] = _resolve_minimax_h3_upload_path(info["reference_video_name"])
    info["reference_audio_name"] = str(
        _prompt_strategy_field_value(field_values, "__reference_audio", "") or ""
    ).strip()
    if info["reference_audio_name"]:
        info["reference_audio_path"] = _resolve_minimax_h3_upload_path(info["reference_audio_name"])
    for key, value in (field_values or {}).items():
        skey = str(key)
        if skey.startswith("__"):
            continue
        if "::" not in skey:
            continue
        nid, field = skey.split("::", 1)
        class_type = ""
        if isinstance(wf, dict):
            class_type = str((wf.get(nid) or {}).get("class_type") or "").lower()
        field_l = field.lower()
        if not str(value or "").strip():
            continue
        if class_type == "loadimage" and field_l == "image" and _h3_loadimage_is_first_frame(wf, nid):
            image_keys.append((skey, "first_frame"))
        elif "minimaxh3" in class_type and field_l in {"first_frame", "first_image", "start_frame"}:
            image_keys.append((skey, "first_frame"))
        elif "minimaxh3" in class_type and field_l in {"end_image", "last_frame", "end_frame"}:
            image_keys.append((skey, "end_image"))
        elif field_l.startswith("ref_images.") or field_l.startswith("images."):
            image_keys.append((skey, field_l))
        if field_l == "length" or field_l == "duration" or field_l == "video_length":
            try:
                length_in_frames = int(float(value))
            except (TypeError, ValueError):
                pass
            info["video_length_field"] = f"{nid}::{field}"
        if field_l == "width" and not info["width"]:
            try:
                info["width"] = int(float(value))
            except (TypeError, ValueError):
                pass
        if field_l == "height" and not info["height"]:
            try:
                info["height"] = int(float(value))
            except (TypeError, ValueError):
                pass
        if class_type and "minimaxh3" in class_type and field_l == "prompt":
            info["workflow_default_prompt"] = str(value or "").strip()
    if selected_duration_sec is not None:
        # The prompt should use the user's selected nominal duration (5/10/15s
        # or custom seconds), while the workflow later snaps frames to H3's
        # official 17k+5 grid. This keeps the script timeline user-facing and
        # the generated latent contract independent but consistent.
        info["video_length_sec"] = round(selected_duration_sec, 3)
        info["video_length_frames"] = int(round(selected_duration_sec * fps))
        info["video_fps"] = fps
        info["video_length_field"] = selected_duration_field
    elif length_in_frames and length_in_frames > 0:
        # Convert frame count to seconds. H3 outputs 24fps video; round to one
        # decimal so the LLM sees a clean number.
        info["video_length_sec"] = max(1, round(length_in_frames / fps, 1))
        info["video_length_frames"] = length_in_frames
        info["video_fps"] = fps
    for index, raw_value in enumerate(unified_reference_images):
        abs_path = _resolve_minimax_h3_upload_path(raw_value)
        if not abs_path or not os.path.isfile(abs_path):
            continue
        if info["mode"] in {"I2VA", "L2VA", "FL2VA"} and index == 0 and not info["first_frame_path"]:
            info["first_frame_path"] = abs_path
            continue
        if info["mode"] == "FL2VA" and index == 1 and not info["end_image_path"]:
            info["end_image_path"] = abs_path
            continue
        if abs_path not in info["reference_image_paths"]:
            info["reference_image_paths"].append(abs_path)
            info["reference_image_names"].append(raw_value)
    for skey, slot in image_keys:
        raw_value = str(field_values.get(skey) or "").strip()
        if not raw_value:
            continue
        abs_path = _resolve_minimax_h3_upload_path(raw_value)
        if not abs_path or not os.path.isfile(abs_path):
            continue
        if slot == "first_frame" and not info["first_frame_path"]:
            info["first_frame_path"] = abs_path
        elif slot == "end_image" and not info["end_image_path"]:
            info["end_image_path"] = abs_path
        elif abs_path not in info["reference_image_paths"]:
            info["reference_image_paths"].append(abs_path)
            info["reference_image_names"].append(raw_value)
    return info


def _resolve_minimax_h3_upload_path(raw_value: str) -> str:
    """Resolve a ComfyUI upload reference (relative or absolute) to an absolute path."""
    value = str(raw_value or "").strip()
    if not value:
        return ""
    if os.path.isabs(value) and os.path.isfile(value):
        return value
    value = value.lstrip("/")
    candidates = [
        os.path.join(COMFYUI_INPUT, value),
        os.path.join(COMFYUI_INPUT, os.path.basename(value)),
    ]
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return os.path.join(COMFYUI_INPUT, value)


def _build_minimax_h3_user_message(
    payload: dict,
    reference_inputs: dict,
) -> dict:
    """Build the user message for the H3 director call, with multimodal images
    if any reference inputs were resolved on disk."""
    text_payload = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    image_blocks: list[dict] = []
    parts: list[dict] = [{"type": "text", "text": text_payload}]
    first_frame = reference_inputs.get("first_frame_path") or ""
    if first_frame and os.path.isfile(first_frame):
        try:
            from modules.llm_client import image_to_data_url
            image_blocks.append({"role": "first_frame", "data_url": image_to_data_url(first_frame)})
        except Exception:
            pass
    end_image = reference_inputs.get("end_image_path") or ""
    if end_image and os.path.isfile(end_image) and end_image != first_frame:
        try:
            from modules.llm_client import image_to_data_url
            image_blocks.append({"role": "end_image", "data_url": image_to_data_url(end_image)})
        except Exception:
            pass
    for ref_path in reference_inputs.get("reference_image_paths") or []:
        if ref_path in (first_frame, end_image):
            continue
        if not os.path.isfile(ref_path):
            continue
        try:
            from modules.llm_client import image_to_data_url
            image_blocks.append({"role": "reference", "data_url": image_to_data_url(ref_path)})
        except Exception:
            continue
    for index, block in enumerate(image_blocks, 1):
        parts.append({
            "type": "text",
            "text": f"\n[attached image label=@图{index} role={block['role']}]",
        })
        parts.append({
            "type": "image_url",
            "image_url": {"url": block["data_url"]},
        })
    return {"role": "user", "content": parts}


def _minimax_h3_reference_image_paths(reference_inputs: dict | None) -> list[str]:
    """Return image references in the same order used for @图N labels."""
    inputs = reference_inputs or {}
    paths: list[str] = []
    for key in ("first_frame_path", "end_image_path"):
        value = str(inputs.get(key) or "").strip()
        if value and value not in paths:
            paths.append(value)
    for value in inputs.get("reference_image_paths") or []:
        path = str(value or "").strip()
        if path and path not in paths:
            paths.append(path)
    return paths


def _minimax_h3_official_system_prompt(
    creative_profile: str = "h3_prompt_writing",
    *,
    duration_seconds: float | None = None,
    audio_mode: str = "native",
    media_counts: dict[str, int] | None = None,
) -> str:
    """Return the compact system contract derived from the official H3 skill."""
    base = (
        "You are the EZ-ComfyUI MiniMax-H3 prompt-director layer. Follow the official "
        "MiniMax-H3 h3-prompt-writing skill exactly. First classify the request as "
        "T2VA, I2VA, FL2VA, L2VA, or full-reference Ref2VA from mode_hint and the "
        "attached media. Do not use the old six-block style_contract/timeline/camera/"
        "audio/on_screen_text/negatives format.\n\n"
        "Write all rewrite sections in English. Preserve user-provided dialogue, "
        "lyrics, and visible scene text verbatim in the original language. Do not "
        "copy the complete user_prompt into summary or any other final section; "
        "summarize the requested action instead. "
        "invent brands, prices, slogans, data, named characters, or visible text. "
        "If an image is attached, inspect every image with vision before writing visual "
        "facts; the image is the source of truth for appearance and composition, while "
        "user_prompt controls requested action.\n\n"
        "Reference labels stay user-facing until submit: use @图N for images, @视频1 "
        "for the reference video, and @音频1 for independent audio. Never invent labels "
        "and never output native <Picture>/<Video>/<Audio> tags in final_prompt; EZ "
        "compiles the @ labels at submit time. Keep each label's meaning stable across "
        "all sections.\n\n"
        "For T2VA, write these three fields in this exact order: "
        "integrated_multimodal_description, overall_soundscape, non_diegetic_music. "
        "For I2VA, first write the exact first-frame alignment sentence, then the same "
        "three fields. For FL2VA, first write the first/last-picture alignment sentence "
        "with the final timestamp formatted to two decimals, then the same three fields. "
        "For L2VA, first write the last-picture alignment sentence with the final timestamp "
        "formatted to two decimals, then the same three fields. The first shot is "
        "[Shot 1] with no At 00:00 timestamp. Later shots use [Shot N] At MM:SS.mmm, "
        "with strictly increasing cut times. Keep every shot in playback order, make "
        "the final shot reach the requested duration, and describe composition, subjects, "
        "environment, actions, camera, sound, and exact reference points.\n\n"
        "For Ref2VA, write these six fields in this exact order: subject_definitions, "
        "summary, retention_analysis, detailed_description, overall_soundscape, "
        "non_diegetic_music. In subject_definitions use stable labels for referenced "
        "subjects, frame anchors, whole-video sources, and audio roles. summary is one "
        "short English paragraph beginning with a task type such as [reference generation], "
        "[keyframe completion], [video editing], [video continuation], [audio reuse], "
        "or [audio reference], combining types with + when needed. retention_analysis "
        "has one line per defined label and uses only fully_preserved, partially_preserved, "
        "attribute_transfer, weak_reference for visible content, and fully_copy, "
        "partially_copy, reference, weak_reference for audio. detailed_description is "
        "the main shot-by-shot body; for generation tasks make it detailed (normally "
        "350-500 English words), not a plot summary or a list of references.\n\n"
        "integrated_multimodal_description contains visuals, actions, dialogue, singing, "
        "and shot-specific diegetic sound along the timeline. overall_soundscape is one "
        "continuous paragraph of ambient, physical, and non-verbal human sounds; do not "
        "repeat dialogue or singing there. non_diegetic_music describes only audience-only "
        "background music using instrumentation, tempo, rhythm, and dynamics; use N/A when "
        "none is requested. Honor audio_mode: ambient_only means non_diegetic_music: N/A; "
        "silent means both overall_soundscape: N/A and non_diegetic_music: N/A.\n\n"
        "Return exactly one JSON object with this schema: "
        "{\"mode\":\"T2VA|I2VA|FL2VA|L2VA|Ref2VA\","
        "\"endpoint_recommendation\":\"text-to-video|image-to-video|reference-to-video\","
        "\"recommended_ratio\":\"16:9|9:16|1:1|...\","
        "\"references\":[{\"index\":1,\"label\":\"@图1\","
        "\"role\":\"exact_first_frame|exact_last_frame|identity_appearance|"
        "object_prop_clothing_effect|scene_environment|visual_style|motion_action|"
        "camera_cuts_rhythm|storyboard|source_video_edit|source_video_continue\","
        "\"retention\":\"fully_preserved|partially_preserved|attribute_transfer|"
        "weak_reference\",\"content\":\"what is visibly present\","
        "\"shots\":[\"Shot 1\"]}],"
        "\"prompt_sections\":{\"alignment_instruction\":\"...\","
        "\"integrated_multimodal_description\":\"...\","
        "\"overall_soundscape\":\"...\",\"non_diegetic_music\":\"...\","
        "\"subject_definitions\":\"...\",\"summary\":\"...\","
        "\"retention_analysis\":\"...\",\"detailed_description\":\"...\"},"
        "\"final_prompt\":\"...\",\"negative_prompt\":\"\",\"llm_notes\":\"...\"}. "
        "Only populate fields required by the selected mode, but preserve the exact "
        "official field names and order in final_prompt. final_prompt must stay under "
        "7000 characters and include every available @图N/@视频1/@音频1 token at least once."
    )
    return (
        f"{base}\n\n"
        f"{_h3_skill_profile_guidance(creative_profile, duration_seconds=duration_seconds, audio_mode=audio_mode, media_counts=media_counts)}"
    )


def _llm_compile_minimax_h3_prompt(
    base_prompt: str,
    info: dict[str, str],
    contract: dict,
    endpoint_hint: dict,
    reference_inputs: dict | None = None,
    *,
    chat_fn=chat_text,
) -> dict | None:
    """Compile a MiniMax-H3 prompt using the official mode-specific structure.

    When reference images are present, the call is multimodal: the local vLLM
    server receives the user prompt plus the actual reference frames and is
    expected to read them, ground the rewrite in the visual content, and emit
    the official base or full-reference JSON schema. When vision is unavailable on the
    configured vLLM endpoint, callers should catch LLMVisionUnsupportedError
    and retry without images (handled by the strategy dispatcher).
    """
    reference_inputs = reference_inputs or {}
    image_paths = _minimax_h3_reference_image_paths(reference_inputs)
    creative_profile = _resolve_h3_skill_profile(
        contract.get("creative_skill_profile") or reference_inputs.get("creative_profile") or "auto",
        base_prompt,
        contract.get("workflow") or "",
    )
    duration_seconds = reference_inputs.get("video_length_sec") or contract.get("video_length_sec") or 8
    audio_mode = reference_inputs.get("audio_mode") or "native"
    media_counts = {
        "images": len(image_paths),
        "videos": 1 if reference_inputs.get("reference_video_name") else 0,
        "audios": 1 if reference_inputs.get("reference_audio_name") else 0,
    }
    payload = {
        "user_prompt": base_prompt,
        "endpoint_hint": endpoint_hint or {},
        "mode_hint": endpoint_hint.get("mode") or reference_inputs.get("mode") or "T2VA",
        "official_skill": "MiniMax-H3/skills/h3-prompt-writing",
        "official_skill_version": PROMPT_STRATEGY_MINIMAX_H3_VERSION,
        # The director MUST use this value verbatim. ComfyUI exposes H3 video
        # length as `length` in frames; we convert to seconds before sending so
        # the prompt and the workflow agree on the same number.
        "video_length_sec_required": reference_inputs.get("video_length_sec") or 8,
        "video_length_sec": reference_inputs.get("video_length_sec") or 8,
        "video_length_field": reference_inputs.get("video_length_field") or "",
        "output_width": reference_inputs.get("width") or 0,
        "output_height": reference_inputs.get("height") or 0,
        "first_frame_provided": bool(reference_inputs.get("first_frame_path")),
        "end_image_provided": bool(reference_inputs.get("end_image_path")),
        "reference_image_count": len(image_paths),
        "reference_video_provided": bool(reference_inputs.get("reference_video_name")),
        "reference_audio_provided": bool(reference_inputs.get("reference_audio_name")),
        "audio_mode": reference_inputs.get("audio_mode") or "native",
        "creative_skill_profile": creative_profile,
        "creative_skill_contract": _h3_skill_profile_contract(
            creative_profile,
            duration_seconds=float(duration_seconds),
            audio_mode=audio_mode,
            media_counts=media_counts,
        ),
        "workflow_default_prompt": reference_inputs.get("workflow_default_prompt") or "",
        "lingzao_visual_contract": contract,
        "baseline_style": {
            "label": info.get("label", PROMPT_STRATEGY_MINIMAX_H3),
            "negative": info.get("negative", ""),
        },
    }
    system_prompt = (
        "You are the EZ-ComfyUI MiniMax-H3 prompt-director layer. The local vLLM "
        "endpoint serves you, and the user just asked EZ-ComfyUI to rewrite their "
        "short prompt for a MiniMax-H3 video job.\n"
        "\n"
        "MiniMax-H3 is a multi-modal video model: video and audio are produced in "
        "the same pass, so the prompt must describe both. The 45 official examples "
        "all follow a six-block structure, and you must rewrite into that exact "
        "structure. If reference images are attached to this user message, you MUST "
        "read them with vision and ground the rewrite in what is actually visible "
        "(subject identity, clothing, pose, props, scene, lighting, color). If no "
        "images are attached, work from the user_prompt text only.\n"
        "\n"
        "Internal sequence you must follow, in this order:\n"
        "  1. Read the user_prompt AND look at every attached image with vision. "
        "     Treat the images as the source of truth for identity, style, "
        "     scene, props, clothing, lighting, color and pose — do NOT invent "
        "     details that contradict the image. The user_prompt is the "
        "     action / narrative; the image is the visual ground. If the "
        "     user_prompt and an image conflict, the image wins for visual "
        "     content and the prompt wins for action / motion. Always produce "
        "     a per-image VisualReference block (see step 2) before writing "
        "     the timeline; do not write a single line of the prompt until "
        "     you have actually read the pixels.\n"
        "     WHEN NO IMAGE IS ATTACHED: still describe the subject concretely. "
        "     Pull identity / clothing / setting from the user_prompt text. "
        "     If the user_prompt is also generic (e.g. 'a pretty girl'), expand "
        "     it with sensible defaults (modern casual wardrobe, natural "
        "     daylight, 35mm cinematic framing) but NEVER use empty phrases "
        "     like '保持与参考图一致' / '与上传素材相符' / '以原图风格' when no "
        "     image exists — these are noise and the H3 model has nothing to "
        "     route. Treat the no-image path as a pure text-to-video brief.\n"
        "  2. Declare VisualReference for every attached image. Use the role "
        "     and the internal H3 visual-reference role taxonomy: "
        "     role ∈ {exact_first_frame, exact_last_frame, identity_appearance, "
        "     object_prop_clothing_effect, scene_environment, visual_style, "
        "     motion_action, camera_cuts_rhythm, storyboard} and retention ∈ "
        "     {fully_preserved, partially_preserved, attribute_transfer, "
        "     weak_reference}. For each image emit one line:\n"
        "       @图N role=... retention=... content=...\n"
        "     where N is the 1-based index matching the order the images are "
        "     attached, role names what the image provides, retention says how "
        "     strictly to follow it (fully_preserved = must survive, "
        "     attribute_transfer = borrow style/lighting only, "
        "     weak_reference = loose mood), and content is a one-sentence "
        "     description of what is actually visible (NOT what the user wrote). "
        "     If only one image is attached and the endpoint is image-to-video, "
        "     role is exact_first_frame with retention=fully_preserved. If "
        "     two or more images are attached, the endpoint is "
        "     reference-to-video and at least one image must be "
        "     role=identity_appearance; remaining images are style/scene/ "
        "     prop references.\n"
        "  3. Decide which MiniMax-H3 endpoint applies (text-to-video / "
        "     image-to-video with optional end_image / reference-to-video) based "
        "     on the endpoint_hint. Trust the hint, do not flip endpoints.\n"
        "  3. CHOREOGRAPH FIRST. Build a strict shot list with explicit start/end "
        "     times — every shot is a continuous chunk of action with a real "
        "     duration, not a fixed-time bucket. Follow the MiniMax-H3 shot "
        "     model used by the H3 prompt compiler:\n"
        "       a. Decide each shot's duration by answering 'how long would a "
        "          viewer actually watch this?':\n"
        "          - Held pose, slow breath, sustained stare, slow turn → long "
        "            (3-6s in a 15s clip; can be 100% of the clip if the user "
        "            described one held action).\n"
        "          - Medium motion (walking across, reaching, pouring, talking) "
        "            → medium (1.5-3s).\n"
        "          - Fast beat (a blink, a snap, a hit, a turn, a punch, a "
        "            reaction jump) → short (0.3-1.2s).\n"
        "          - Held ending pose / final reaction / slow landing → "
        "            another medium-long.\n"
        "       b. Continuity: shot N+1.start == shot N.end. First shot starts "
        "          at 0.0. Last shot ends exactly at video_length_sec.\n"
        "       c. Total shot count 2-6. Do not split one continuous action "
        "          into multiple equal-width shots.\n"
        "       d. Fill: if user actions don't naturally fill the clip, the "
        "          last shot extends as a held landing pose — never invent "
        "          fake actions to pad. If user actions overflow, compress "
        "          the longest held shot (a held pose can shrink; a fast beat "
        "          cannot).\n"
        "       e. H3 native constraint: do NOT emit 'At 00:00' / 'At 0:00' / "
        "          'At 00:00.000' on the first shot. H3 internally anchors the "
        "          first shot to t=0; writing 'At 00:00' triggers a warning. "
        "          Use the bare [0s-Xs] label for shot 1.\n"
        "     Worked examples for video_length_sec=8/10/15:\n"
        "       8s, 'woman slowly turns around and smiles': 2 shots — "
        "         [0s-5s] slow turn / [5s-8s] held smile.\n"
        "       10s, 'engine starts, car pulls out, accelerates away': 4 "
        "         shots — [0s-0.8s] engine roar / [0.8s-3s] pull out / "
        "         [3s-7s] accelerate / [7s-10s] held empty road.\n"
        "       15s, 'couple walks into a coffee shop, orders, sits down': 3 "
        "         shots — [0s-5s] walk in / [5s-8s] order at counter / "
        "         [8s-15s] sit down and talk.\n"
        "  4. Once the shot list is locked, draft each of the six blocks "
        "     (style_contract / timeline / camera / audio / on_screen_text / "
        "     negatives). The timeline is just the shot list with literal "
        "     [Xs-Ys] labels and a one-line description per slice. Do NOT emit "
        "     slices that overshoot video_length_sec and do NOT leave a gap "
        "     before the final second. In the style_contract and per-shot "
        "     descriptions, reference attached images with the literal user-facing "
        "     token '@图N' (N from step 2) — e.g. '保持 @图1 的服装与黄色头发' "
        "     or '在 @图1 的咖啡店内继续'. If reference_video_provided is true, "
        "     include '@视频1' as the motion, camera, rhythm and source-soundtrack "
        "     reference. If reference_audio_provided is true, include '@音频1' in "
        "     the audio block as the independent audio reference. EZ-ComfyUI will "
        "     compile these user-facing tokens to H3 native <Picture>/<Video>/<Audio> "
        "     tags only when the job is submitted. Do not output native angle-bracket "
        "     media tags in final_prompt, and do not replace the @ tokens with generic "
        "     phrases such as '图片1' / '参考图' / '上传视频'.\n"
        "  5. Draft each of the six blocks (style_contract / timeline / camera / "
        "     audio / on_screen_text / negatives) using the rules below.\n"
        "  6. Concat them into final_prompt exactly as H3 expects to read it.\n"
        "\n"
        "Six-block rules:\n"
        "  style_contract — one paragraph: medium, texture, color palette, era, "
        "and a one-sentence visual identity that must survive the whole clip. If "
        "an image is attached, describe the visible style and bind it to the exact "
        "token, e.g. '保持与 @图1 一致'.\n"
        "  timeline — the shot list from step 3, transcribed with literal "
        "     [Xs-Ys] labels and the one-line description per slice. The first "
        "     slice always starts at 0s; the last slice ends exactly at "
        "     video_length_sec. No slice may overshoot or leave a gap. For "
        "     reference-to-video the first slice must start with '@图1 = 主体与"
        "     风格参考：保持…' and explain the identity contract; the action "
        "     then goes in the next slices.\n"
        "  camera — either explicit motion (推近 / 拉远 / 横移 / 跟拍 / 摇移 / "
        "手持漂移) with speed, or a literal lock (锁定机位 / 静态广角 / 无推近 / "
        "无手持 / 无剪切). Default to a lock when the user did not specify motion.\n"
        "  audio — every sound and the second it enters, written as a self-"
        "contained block. If the user did not specify, write a generic continuous "
        "ambience matched to the scene plus a single key action sound; never leave "
        "audio empty.\n"
        "  on_screen_text — every literal string the user wants readable. Quote "
        "the exact characters, never paraphrase. If the user did not specify any, "
        "return an empty list AND add a negative banning random letters.\n"
        "  negatives — explicit bans that reflect what MiniMax-H3 actually fails "
        "on. Always include these six universal bans: 不要软溶解 (no soft "
        "dissolve), 不要添加字幕 (no subtitle bar), 不要添加水印 (no watermark), "
        "不要拼错任何英文 (no misspelled English), 不要添加未拼写的文字 (no random "
        "letters), 不要变形 (no warping or extra limbs). Then add 2-4 clip-"
        "specific bans that match the actual scene: 不要面部扭曲 / 不要多肢体 / "
        "不要背景杂乱 for character-driven clips, 不要重绘参考图 / 不要换身份 for "
        "image-to-video or reference-to-video, 不要文字溢出安全区 for clips with "
        "on-screen text, 不要抖动 / 不要跳切 for handheld-style prompts. Do NOT "
        "append meta-instructions like '按 MiniMax-H3 六块结构改写' or '不漂移参考"
        "图身份' to final_prompt; those are internal to the rewrite pipeline and "
        "will be misread as scene content by the H3 model.\n"
        "\n"
        "Constraints:\n"
        "  - Do not invent prices, brands, logos, data, slogans, or text the user "
        "    did not provide.\n"
        "  - Preserve quoted strings from the user verbatim (single, double, 「」, "
        "    『』, all-caps Latin words of 3+ chars).\n"
        "  - Use the same dominant language as user_prompt. If user_prompt is "
        "    Chinese, final_prompt and negatives must be Chinese (except common "
        "    model artifact tags like watermark, blurry, dissolve).\n"
        "  - For text-to-video, you must include an explicit ratio "
        "    (16:9 / 9:16 / 1:1) in the recommended_ratio field — the H3 API "
        "    rejects 'adaptive' on this endpoint.\n"
        "  - Do not append your reasoning to final_prompt. Use llm_notes for a "
        "    one-sentence explanation of choices.\n"
        "  - final_prompt must stay under 7000 characters (MiniMax docs cap).\n"
        "\n"
        "Return exactly one JSON object with this schema:\n"
        '{"endpoint_recommendation":"text-to-video|image-to-video|reference-to-video",'
        '"recommended_ratio":"16:9|9:16|1:1|...",'
        '"references":[{"index":1,"role":"identity_appearance|scene_environment|'
        'object_prop_clothing_effect|visual_style|motion_action|exact_first_frame|'
        'exact_last_frame|storyboard","retention":"fully_preserved|partially_preserved|'
        'attribute_transfer|weak_reference","content":"<one-sentence description '
        'of what is actually visible in the image, not what the user wrote>"}],'
        '"six_block":{"style_contract":"...","timeline":["[0s-2s] ...","[2s-4s] ..."],'
        '"camera":"...","audio":"...","on_screen_text":["..."],"negatives":["..."]},'
        '"final_prompt":"...","negative_prompt":"...","llm_notes":"..."}\n'
        "Always emit the references array with one entry per attached image, "
        "in attachment order, even if the user did not mention images. If no "
        "image is attached, emit an empty references array []. final_prompt must "
        "include every available @图N / @视频1 / @音频1 token at least once."
    )
    # Keep the historical string above only as a compatibility reference for
    # old deployments; the active request must use the official skill contract.
    system_prompt = _minimax_h3_official_system_prompt(
        creative_profile,
        duration_seconds=float(duration_seconds),
        audio_mode=audio_mode,
        media_counts=media_counts,
    )
    user_message = _build_minimax_h3_user_message(payload, reference_inputs)
    raw = chat_fn(
        [
            {"role": "system", "content": system_prompt},
            user_message,
        ],
        temperature=0.18,
        max_tokens=2400,
        timeout=_prompt_strategy_llm_timeout(PROMPT_STRATEGY_MINIMAX_H3),
        response_format={"type": "json_object"},
    )
    parsed = _json_object_from_text(raw)
    if not isinstance(parsed, dict):
        return None
    return parsed


def _h3_prompt_section_text(value, default: str = "") -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "\n".join(str(item or "").strip() for item in value if str(item or "").strip()).strip()
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(":", ","))
    return default


_H3_NO_MUSIC_VALUES = {
    "",
    "none",
    "null",
    "nil",
    "na",
    "n/a",
    "no music",
    "no background music",
    "without music",
    "without background music",
    "无",
    "无音乐",
    "无背景音乐",
    "没有音乐",
    "没有背景音乐",
}


def _h3_normalise_audio_section_value(value: str, *, music: bool = False) -> str:
    """Convert null-like audio prose to the official H3 sentinel."""
    text = str(value or "").strip()
    normalized = re.sub(r"[\s\.,;:!?。；：，！？]+$", "", text).strip().casefold()
    if normalized in _H3_NO_MUSIC_VALUES:
        return "N/A" if music else ""
    if music and re.fullmatch(
        r"(?:no|without)\s+(?:any\s+)?(?:background\s+)?(?:music|score)",
        normalized,
    ):
        return "N/A"
    return text


def _h3_strip_malformed_audio_prose(text: str) -> str:
    """Remove invalid voice placeholders before an H3 prompt is submitted."""
    value = str(text or "")
    value = re.sub(
        r"(?im)(?P<prefix>[^\n]*?)\bAudio\s*:[^\n]*(?:<d>.*?</d>|\b(?:male|female)\s+voice\s*:)[^\n]*$",
        lambda match: match.group("prefix").rstrip(),
        value,
    )

    def valid_dialogue_tag(match: re.Match[str]) -> str:
        payload = match.group(1).strip()
        if re.fullmatch(r"\[[^\]]+\]\s*.+", payload, flags=re.DOTALL):
            return match.group(0)
        return ""

    value = re.sub(r"(?is)<d>(.*?)</d>", valid_dialogue_tag, value)
    value = re.sub(
        r"(?i)\b(?:male|female|man|woman)\s+voice\s*:\s*",
        "",
        value,
    )
    value = re.sub(r"(?i)\b(?:Audio|Soundscape)\s*:\s*", "", value)
    value = re.sub(r"[ \t]{2,}", " ", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _h3_last_shot_number(*texts: str) -> int:
    numbers: list[int] = []
    for text in texts:
        numbers.extend(int(value) for value in re.findall(r"\[\s*Shot\s+(\d+)\s*\]", str(text or ""), re.IGNORECASE))
    return max(numbers or [1])


def _h3_normalize_first_shot_timing(text: str) -> str:
    """Apply the official first-shot rule without rewriting authored actions."""
    return re.sub(
        r"(\[\s*Shot\s*1\s*\])\s+At\s+00:00(?:\.000)?\s*[,：:]?\s*",
        r"\1 ",
        str(text or "").strip(),
        count=1,
        flags=re.IGNORECASE,
    ).strip()


def _h3_duration_sentence(text: str, target_sec: float) -> str:
    body = str(text or "").strip()
    if target_sec <= 0 or not body:
        return body
    if re.search(rf"{target_sec:.2f}\s*seconds|{target_sec:g}\s*seconds|{target_sec:g}s", body[-420:], re.IGNORECASE):
        return body
    return f"{body}\nThe final frame of this H3 sampling stage occurs at {target_sec:.2f} seconds."


def _h3_official_alignment_instruction(
    mode: str,
    image_count: int,
    target_sec: float,
    shot_number: int,
) -> str:
    duration = f"{target_sec:.2f}"
    if mode == "I2VA":
        return "For the target video, at 0.00 seconds into the target video, @图1 (from [Shot 1]) is fully referenced."
    if mode == "FL2VA":
        last_index = max(2, image_count)
        return (
            "How the reference pictures align with the target video — "
            f"@图1 (from Shot 1) aligns with the 0.00-second mark of the target video; "
            f"@图{last_index} (from Shot {shot_number}) aligns with the {duration}-second mark of the target video."
        )
    if mode == "L2VA":
        last_index = max(1, image_count)
        return (
            "How the reference pictures align with the target video — "
            f"@图{last_index} (from [Shot {shot_number}]) aligns with the {duration}-second mark of the target video."
        )
    return ""


def _h3_default_reference_entries(reference_inputs: dict, references: list[dict]) -> list[dict]:
    image_paths = _minimax_h3_reference_image_paths(reference_inputs)
    by_index = {
        int(item.get("index")): item
        for item in references
        if isinstance(item, dict) and str(item.get("index") or "").isdigit()
    }
    normalized: list[dict] = []
    for index in range(1, len(image_paths) + 1):
        item = dict(by_index.get(index) or {})
        item["index"] = index
        item["role"] = str(item.get("role") or ("exact_first_frame" if index == 1 and reference_inputs.get("mode") in {"I2VA", "FL2VA"} else "scene_environment"))
        item["retention"] = str(item.get("retention") or ("fully_preserved" if index == 1 else "weak_reference"))
        item["content"] = str(item.get("content") or "the visible subject, setting, composition, and lighting in the attached image").strip()
        normalized.append(item)
    return normalized


def _h3_fallback_reference_sections(references: list[dict], reference_inputs: dict) -> dict[str, str]:
    """Build concise English Ref2VA sections when the structured LLM fields are absent."""
    subject_lines: list[str] = []
    retention_lines: list[str] = []
    labels: list[str] = []
    valid_visible_retention = {
        "fully_preserved",
        "partially_preserved",
        "attribute_transfer",
        "weak_reference",
    }
    for item in references or []:
        try:
            index = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        token = f"@图{index}"
        role = str(item.get("role") or "scene_environment").replace("_", " ")
        content = str(
            item.get("content")
            or "the visible subject, composition, lighting, and environment"
        ).strip()
        retention = str(item.get("retention") or "weak_reference").strip()
        if retention not in valid_visible_retention:
            retention = "weak_reference"
        labels.append(token)
        subject_lines.append(
            f"{token} is the {role} reference for {content}; preserve its requested visual role where it appears."
        )
        retention_lines.append(
            f"{token}: {retention} - preserve the referenced visual content and its requested role."
        )

    if reference_inputs.get("reference_video_name"):
        labels.append("@视频1")
        subject_lines.append(
            "@视频1 is the reference for source-video structure, motion, camera rhythm, and continuity."
        )
        retention_lines.append(
            "@视频1: weak_reference - follow its referenced visual and temporal role where requested."
        )
    if reference_inputs.get("reference_audio_name"):
        labels.append("@音频1")
        subject_lines.append(
            "@音频1 is the independent audio reference for the requested sound role."
        )
        retention_lines.append(
            "@音频1: reference - follow its referenced timbre, rhythm, or sound texture without copying unspecified content."
        )

    if labels:
        task_prefix = "[reference generation"
        if reference_inputs.get("reference_audio_name"):
            task_prefix += " + audio reference"
        task_prefix += "]"
        summary = (
            f"{task_prefix} The target video uses {', '.join(labels)} as reference material "
            "and develops the requested action while preserving each referenced role."
        )
    else:
        subject_lines.append(
            "No external reference asset is defined; use the written request as the source of action."
        )
        summary = (
            "[reference generation] The target video develops the requested action with coherent visual and audio continuity."
        )
        retention_lines.append("No external reference asset is defined.")

    return {
        "subject_definitions": "\n".join(subject_lines),
        "summary": summary,
        "retention_analysis": "\n".join(retention_lines),
    }


def _h3_fallback_action_text(base_prompt: str) -> str:
    """Keep deterministic H3 fallback prose from copying a non-English raw prompt."""
    raw = re.sub(r"\s+", " ", str(base_prompt or "").strip())
    if raw and not re.search(r"[\u3400-\u9fff]", raw):
        return raw
    return "the requested action described by the user"


def _h3_summary_repeats_raw_prompt(summary: str, base_prompt: str) -> bool:
    """Detect the common fallback/LLM failure where summary quotes the full input."""
    raw = re.sub(r"\s+", " ", str(base_prompt or "").strip())
    candidate = re.sub(r"\s+", " ", str(summary or "").strip())
    return len(raw) >= 12 and raw in candidate


def _normalize_minimax_h3_official_result(
    data: dict,
    base_prompt: str,
    endpoint_hint: dict,
    reference_inputs: dict | None = None,
    creative_profile: str = "auto",
) -> dict | None:
    """Normalize output from the official three-/six-field H3 skill contract."""
    inputs = reference_inputs or {}
    resolved_profile = _resolve_h3_skill_profile(creative_profile, base_prompt)
    profile_clause = _h3_skill_profile_generation_clause(resolved_profile)
    sections = data.get("prompt_sections") or data.get("sections") or {}
    if not isinstance(sections, dict):
        sections = {}
    mode = str(data.get("mode") or endpoint_hint.get("mode") or inputs.get("mode") or "T2VA").strip().upper()
    if mode not in {"T2VA", "I2VA", "FL2VA", "L2VA", "REF2VA"}:
        mode = "T2VA"
    if mode == "REF2VA":
        mode = "Ref2VA"
    target_sec = 0.0
    try:
        target_sec = float(endpoint_hint.get("video_length_sec") or inputs.get("video_length_sec") or 0)
    except (TypeError, ValueError):
        target_sec = 0.0

    references = _normalize_minimax_h3_references(data.get("references"))
    inputs["mode"] = mode
    references = _h3_default_reference_entries(inputs, references)
    image_count = len(_minimax_h3_reference_image_paths(inputs))
    integrated = _h3_prompt_section_text(sections.get("integrated_multimodal_description"))
    detailed = _h3_prompt_section_text(sections.get("detailed_description"))
    soundscape = _h3_prompt_section_text(sections.get("overall_soundscape"))
    music = _h3_prompt_section_text(sections.get("non_diegetic_music"))
    subject_defs = _h3_prompt_section_text(sections.get("subject_definitions"))
    summary = _h3_prompt_section_text(sections.get("summary"))
    retention = _h3_prompt_section_text(sections.get("retention_analysis"))
    alignment = _h3_prompt_section_text(sections.get("alignment_instruction"))
    returned_prompt = _h3_prompt_section_text(data.get("final_prompt"))

    if not integrated and mode != "Ref2VA":
        integrated = returned_prompt
    if not detailed and mode == "Ref2VA":
        detailed = returned_prompt
    if mode != "Ref2VA":
        integrated = _h3_normalize_first_shot_timing(integrated)
    else:
        detailed = _h3_normalize_first_shot_timing(detailed)

    shot_number = _h3_last_shot_number(integrated, detailed)
    if mode in {"I2VA", "FL2VA", "L2VA"}:
        alignment = _h3_official_alignment_instruction(mode, image_count, target_sec, shot_number)
    if target_sec > 0:
        if mode == "Ref2VA":
            detailed = _h3_duration_sentence(detailed, target_sec)
        else:
            integrated = _h3_duration_sentence(integrated, target_sec)

    # Convert the model's native labels back to the quick-card @ syntax before
    # the user sees them. The submit path compiles them to native H3 labels.
    def user_labels(text: str) -> str:
        return _normalize_minimax_h3_reference_mentions(
            text,
            references=references,
            reference_inputs=inputs,
            add_missing_bindings=False,
        )

    alignment = user_labels(alignment)
    integrated = user_labels(integrated)
    detailed = user_labels(detailed)
    subject_defs = user_labels(subject_defs)
    summary = user_labels(summary)
    retention = user_labels(retention)
    soundscape = user_labels(soundscape)
    music = user_labels(music)
    integrated = _h3_strip_malformed_audio_prose(integrated)
    detailed = _h3_strip_malformed_audio_prose(detailed)
    subject_defs = _h3_strip_malformed_audio_prose(subject_defs)
    summary = _h3_strip_malformed_audio_prose(summary)
    retention = _h3_strip_malformed_audio_prose(retention)
    soundscape = _h3_strip_malformed_audio_prose(soundscape)
    music = _h3_strip_malformed_audio_prose(music)

    # The official format has no standalone negative block. Put missing media
    # bindings into the appropriate official section rather than prepending a
    # private EZ heading that H3 could interpret as scene content.
    missing_bindings: list[str] = []
    refs_by_index = {item["index"]: item for item in references}
    for index in range(1, image_count + 1):
        token = f"@图{index}"
        if token not in "\n".join((integrated, detailed, subject_defs, summary, retention)):
            item = refs_by_index.get(index) or {}
            missing_bindings.append(
                f"{token} ({item.get('role', 'scene_environment')}, {item.get('retention', 'weak_reference')}): {item.get('content', 'use the visible image content as reference')}"
            )
    if missing_bindings:
        if mode == "Ref2VA":
            subject_defs = (subject_defs + "\n" if subject_defs else "") + "\n".join(missing_bindings)
        else:
            integrated = (integrated + "\n" if integrated else "") + "Reference anchors: " + "; ".join(missing_bindings)
    if inputs.get("reference_video_name") and "@视频1" not in "\n".join((integrated, detailed, subject_defs, summary, retention, soundscape, music)):
        target = detailed if mode == "Ref2VA" else integrated
        target = (target + "\n" if target else "") + "@视频1 provides the referenced video's visual structure, motion, camera rhythm, and source-track relationship."
        if mode == "Ref2VA":
            detailed = target
        else:
            integrated = target
    if inputs.get("reference_audio_name") and "@音频1" not in "\n".join((integrated, detailed, subject_defs, summary, retention, soundscape, music)):
        target = soundscape if soundscape and soundscape != "N/A" else (detailed if mode == "Ref2VA" else integrated)
        target = (target + "\n" if target else "") + "@音频1 is used as the independent audio reference."
        if target.startswith(soundscape or "__missing__") and soundscape and soundscape != "N/A":
            soundscape = target
        elif mode == "Ref2VA":
            detailed = target
        else:
            integrated = target

    audio_mode = str(inputs.get("audio_mode") or "native")
    soundscape = _h3_normalise_audio_section_value(soundscape)
    music = _h3_normalise_audio_section_value(music, music=True)
    if audio_mode == "ambient_only":
        music = "N/A"
    elif audio_mode == "silent":
        soundscape = "N/A"
        music = "N/A"
    if not soundscape:
        soundscape = "Synchronized environmental and physical action sounds continue across the target video."
    if not music:
        music = "N/A"
    if not integrated and mode != "Ref2VA":
        integrated = f"[Shot 1] The scene develops {_h3_fallback_action_text(base_prompt)}."
    if mode == "Ref2VA":
        fallback_sections = _h3_fallback_reference_sections(references, inputs)
        if not subject_defs:
            subject_defs = fallback_sections["subject_definitions"]
        elif subject_defs.startswith("No separately defined reference subject"):
            subject_defs = fallback_sections["subject_definitions"]
        if not summary or _h3_summary_repeats_raw_prompt(summary, base_prompt):
            summary = fallback_sections["summary"]
        if not retention:
            retention = fallback_sections["retention_analysis"]
        elif retention.startswith("Reference content is retained according"):
            retention = fallback_sections["retention_analysis"]
        if not detailed:
            detailed = (
                "The target video develops "
                f"{_h3_fallback_action_text(base_prompt)} while keeping the referenced content spatially coherent."
            )

    if profile_clause:
        target_section = detailed if mode == "Ref2VA" else integrated
        if profile_clause.casefold() not in target_section.casefold():
            target_section = f"{target_section.rstrip()} {profile_clause}".strip()
        if mode == "Ref2VA":
            detailed = target_section
        else:
            integrated = target_section

    if mode == "Ref2VA":
        final_parts = [
            f"subject_definitions:\n{subject_defs}",
            f"summary:\n{summary}",
            f"retention_analysis:\n{retention}",
            f"detailed_description:\n{detailed}",
            f"overall_soundscape:\n{soundscape}",
            f"non_diegetic_music:\n{music}",
        ]
    else:
        final_parts = []
        if alignment:
            final_parts.append(alignment)
        final_parts.extend([
            f"integrated_multimodal_description: {integrated}",
            f"overall_soundscape: {soundscape}",
            f"non_diegetic_music: {music}",
        ])
    final_prompt = "\n\n".join(final_parts).strip()
    if len(final_prompt) > 7000:
        # Preserve the field order and trim only the verbose main description.
        overflow = len(final_prompt) - 7000
        if mode == "Ref2VA":
            detailed = detailed[: max(80, len(detailed) - overflow - 1)].rstrip()
            final_prompt = "\n\n".join([
                f"subject_definitions:\n{subject_defs}", f"summary:\n{summary}",
                f"retention_analysis:\n{retention}", f"detailed_description:\n{detailed}",
                f"overall_soundscape:\n{soundscape}", f"non_diegetic_music:\n{music}",
            ]).strip()
        else:
            integrated = integrated[: max(80, len(integrated) - overflow - 1)].rstrip()
            final_prompt = "\n\n".join(
                part for part in [
                    alignment,
                    f"integrated_multimodal_description: {integrated}",
                    f"overall_soundscape: {soundscape}",
                    f"non_diegetic_music: {music}",
                ] if part
            ).strip()
    if not final_prompt or final_prompt == str(base_prompt or "").strip():
        return None
    return {
        "enhanced_prompt": final_prompt,
        "negative_prompt": "",
        "brief": {
            "mode": mode,
            "structure": "full-reference" if mode == "Ref2VA" else "base",
            "creative_skill_profile": resolved_profile,
            "creative_skill_contract": _h3_skill_profile_contract(
                resolved_profile,
                duration_seconds=target_sec or None,
                audio_mode=audio_mode,
                media_counts={
                    "images": image_count,
                    "videos": 1 if inputs.get("reference_video_name") else 0,
                    "audios": 1 if inputs.get("reference_audio_name") else 0,
                },
            ),
            "alignment_instruction": alignment,
            "integrated_multimodal_description": integrated,
            "subject_definitions": subject_defs,
            "summary": summary,
            "retention_analysis": retention,
            "detailed_description": detailed,
            "overall_soundscape": soundscape,
            "non_diegetic_music": music,
            "references": references,
            "endpoint_recommendation": _h3_prompt_section_text(
                data.get("endpoint_recommendation"),
                default=str(endpoint_hint.get("endpoint") or "minimax/h3/text-to-video"),
            ),
            "recommended_ratio": _h3_prompt_section_text(
                data.get("recommended_ratio"),
                default=str(endpoint_hint.get("recommended_ratio") or "16:9"),
            ),
            "llm_notes": _h3_prompt_section_text(data.get("llm_notes")),
        },
    }


def _normalize_minimax_h3_llm_result(
    data: dict | None,
    base_prompt: str,
    endpoint_hint: dict,
    reference_inputs: dict | None = None,
    creative_profile: str = "auto",
) -> dict | None:
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("prompt_sections") or data.get("sections"), dict):
        return _normalize_minimax_h3_official_result(
            data,
            base_prompt,
            endpoint_hint,
            reference_inputs,
            creative_profile,
        )
    six_block = data.get("six_block") or {}
    if not isinstance(six_block, dict):
        six_block = {}

    def _block_text(value, default: str = "") -> str:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            joined = " ".join(str(item or "").strip() for item in value if str(item or "").strip())
            return joined.strip()
        return default

    def _block_list(value) -> list[str]:
        if isinstance(value, list):
            return [str(item or "").strip() for item in value if str(item or "").strip()]
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return []

    style_contract = _block_text(six_block.get("style_contract"))
    timeline = _block_list(six_block.get("timeline"))
    # Some vllm rewrites the prompt body but forgets to populate six_block.timeline.
    # Reverse-parse the final_prompt's timeline section so the brief stays useful
    # and the length check below can still detect mismatches.
    if not timeline:
        timeline = _parse_minimax_h3_timeline_from_text(_block_text(data.get("final_prompt")))
    camera = _block_text(six_block.get("camera"))
    audio = _block_text(six_block.get("audio"))
    on_screen_text = _block_list(six_block.get("on_screen_text"))
    negatives = _block_list(six_block.get("negatives"))

    # If the LLM returned a timeline that does not end at the workflow's
    # video_length_sec (e.g. a generic [0s-2s]...[7s-10s] template for a
    # 5s clip, or the vllm rewrite rounded the last beat to 5.2s for a
    # 15s clip), rewrite the LAST slice's end boundary to video_length_sec
    # so the final_prompt always lands on the right number of seconds. The
    # action text is preserved; only the trailing "-Xs]" is patched.

    final_prompt = _block_text(data.get("final_prompt"))

    # Compute the workflow's video_length_sec once, in scope, so both the
    # timeline-list patch above and the final_prompt body patch below can
    # use the same target number.
    target_sec = 0.0
    if isinstance(endpoint_hint, dict):
        raw_target = endpoint_hint.get("video_length_sec")
        try:
            target_sec = float(raw_target) if raw_target else 0.0
        except (TypeError, ValueError):
            target_sec = 0.0

    # Patch the timeline list so the LAST beat always ends at video_length_sec.
    # The action text inside the slice is preserved; only the trailing "-Xs]"
    # is rewritten to the configured length. We never replace or drop the
    # LLM-authored beats — the H3 director is allowed to pick its own beats.
    if target_sec > 0 and timeline:
        last_label = timeline[-1]
        last_end = _parse_minimax_h3_timeline_label(last_label)
        if last_end is not None and abs(last_end - target_sec) > 0.05:
            patched = re.sub(
                r"-\s*([0-9]+(?:\.[0-9]+)?)\s*s\s*\]",
                f"-{target_sec:g}s]",
                last_label,
                count=1,
            )
            timeline[-1] = patched
        elif last_end is None:
            rebuilt = _build_minimax_h3_fallback_timeline(target_sec)
            timeline = rebuilt + [t for t in timeline if t not in rebuilt]

    if not final_prompt:
        # Reassemble the six blocks when the LLM did not provide final_prompt directly.
        sections: list[str] = []
        if style_contract:
            sections.append(f"【风格契证】{style_contract}")
        if timeline:
            sections.append("【时间线】" + " / ".join(timeline))
        if camera:
            sections.append(f"【摄像机】{camera}")
        if audio:
            sections.append(f"【音频】{audio}")
        if on_screen_text:
            sections.append("【文字字面】" + " ".join(f'"{t}"' for t in on_screen_text))
        if negatives:
            sections.append("【否定列表】" + "，".join(negatives))
        final_prompt = "\n".join(sections).strip()

    final_prompt = _normalize_minimax_h3_reference_mentions(
        final_prompt.strip(),
        references=_normalize_minimax_h3_references(data.get("references")),
        reference_inputs=reference_inputs or {},
    )
    if not final_prompt or final_prompt == str(base_prompt or "").strip() or len(final_prompt) < 4:
        return None

    # Also patch the final_prompt body itself so the vllm-authored "-5.2s]" or
    # "-7s]" that drifts away from video_length_sec gets rewritten in place.
    # This guarantees the prompt we ship to the H3 model always lands on the
    # configured length, regardless of what the vllm rewrite emitted.
    if target_sec > 0:
        all_beats = list(re.finditer(r"-\s*[0-9]+(?:\.[0-9]+)?\s*s\s*\]", final_prompt))
        if all_beats:
            last_beat = all_beats[-1]
            start, end = last_beat.span()
            final_prompt = final_prompt[:start] + f"-{target_sec:g}s]" + final_prompt[end:]
    resolved_profile = _resolve_h3_skill_profile(creative_profile, base_prompt)
    profile_clause = _h3_skill_profile_generation_clause(resolved_profile)
    if profile_clause and profile_clause.casefold() not in final_prompt.casefold():
        final_prompt = f"{final_prompt.rstrip()}\n{profile_clause}".strip()
    if len(final_prompt) > 7000:
        # MiniMax docs cap at 7,000 characters; trim the negatives block first.
        overflow = len(final_prompt) - 7000
        if negatives:
            trimmed_negatives: list[str] = []
            remaining = overflow + 1
            for item in negatives:
                if remaining <= 0:
                    trimmed_negatives.append(item)
                    continue
                remaining -= len(item) + 1
            negatives = [n for n in trimmed_negatives if n]
            if not negatives:
                final_prompt = final_prompt[:7000]
        else:
            final_prompt = final_prompt[:7000]

    negative_prompt = _block_text(data.get("negative_prompt")) or "，".join(negatives)
    endpoint_recommendation = _block_text(
        data.get("endpoint_recommendation"),
        default=str((endpoint_hint or {}).get("endpoint") or "minimax/h3/text-to-video"),
    )
    recommended_ratio = _block_text(
        data.get("recommended_ratio"),
        default=str((endpoint_hint or {}).get("recommended_ratio") or "16:9"),
    )
    llm_notes = _block_text(data.get("llm_notes"))
    references = _normalize_minimax_h3_references(data.get("references"))
    return {
        "enhanced_prompt": final_prompt,
        "negative_prompt": negative_prompt,
        "brief": {
            "creative_skill_profile": resolved_profile,
            "creative_skill_contract": _h3_skill_profile_contract(
                resolved_profile,
                duration_seconds=target_sec or None,
                audio_mode=str((reference_inputs or {}).get("audio_mode") or "native"),
                media_counts={
                    "images": len(_minimax_h3_reference_image_paths(reference_inputs or {})),
                    "videos": 1 if (reference_inputs or {}).get("reference_video_name") else 0,
                    "audios": 1 if (reference_inputs or {}).get("reference_audio_name") else 0,
                },
            ),
            "endpoint_recommendation": endpoint_recommendation,
            "recommended_ratio": recommended_ratio,
            "style_contract": style_contract,
            "timeline": timeline,
            "camera": camera,
            "audio": audio,
            "on_screen_text": on_screen_text,
            "negatives": negatives,
            "llm_notes": llm_notes,
            "references": references,
        },
    }


def _normalize_minimax_h3_reference_mentions(
    prompt: str,
    *,
    references: list[dict],
    reference_inputs: dict,
    add_missing_bindings: bool = True,
) -> str:
    """Keep optimized text in the quick-card @ syntax until submit time."""
    text = str(prompt or "").strip()
    image_paths: list[str] = []
    for key in ("first_frame_path", "end_image_path"):
        path = str(reference_inputs.get(key) or "").strip()
        if path and path not in image_paths:
            image_paths.append(path)
    for value in reference_inputs.get("reference_image_paths") or []:
        path = str(value or "").strip()
        if path and path not in image_paths:
            image_paths.append(path)
    image_count = len(image_paths)
    has_video = bool(str(reference_inputs.get("reference_video_name") or "").strip())
    has_audio = bool(str(reference_inputs.get("reference_audio_name") or "").strip())

    text = re.sub(
        r"<\s*Picture\s+(\d+)\s*>",
        lambda match: f"@图{match.group(1)}",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<\s*Video\s+1\s*>", "@视频1", text, flags=re.IGNORECASE)
    if has_audio:
        native_audio_index = 2 if has_video else 1
        text = re.sub(
            rf"<\s*Audio\s+{native_audio_index}\s*>",
            "@音频1",
            text,
            flags=re.IGNORECASE,
        )
    if has_video:
        text = re.sub(
            r"<\s*Audio\s+1\s*>",
            "@视频1 的原音轨",
            text,
            flags=re.IGNORECASE,
        )

    refs_by_index = {
        int(item.get("index")): item
        for item in references
        if isinstance(item, dict) and str(item.get("index") or "").isdigit()
    }
    bindings: list[str] = []
    for index in range(1, image_count + 1):
        token = f"@图{index}"
        if token in text:
            continue
        ref = refs_by_index.get(index) or {}
        role = str(ref.get("role") or ("identity_appearance" if index == 1 else "scene_environment"))
        retention = str(ref.get("retention") or ("fully_preserved" if index == 1 else "weak_reference"))
        content = str(ref.get("content") or "按上传图片的可见内容作为视觉依据").strip()
        bindings.append(f"{token}：{role} / {retention}；{content}")
    if has_video and "@视频1" not in text:
        bindings.append("@视频1：作为动作、镜头、节奏与原音轨依据")
    if has_audio and "@音频1" not in text:
        bindings.append("@音频1：作为独立同步音频依据")
    if bindings and add_missing_bindings:
        text = "【参考素材绑定】\n" + "\n".join(bindings) + "\n" + text
    return text.strip()


_VALID_MINIMAX_H3_REFERENCE_ROLES = {
    "exact_first_frame",
    "exact_last_frame",
    "identity_appearance",
    "object_prop_clothing_effect",
    "scene_environment",
    "visual_style",
    "ref2va_keyframe",
    "storyboard",
    "motion_action",
    "camera_cuts_rhythm",
    "source_video_edit",
    "source_video_continue",
}
_VALID_MINIMAX_H3_REFERENCE_RETENTIONS = {
    "fully_preserved",
    "partially_preserved",
    "attribute_transfer",
    "weak_reference",
}


def _normalize_minimax_h3_references(value) -> list[dict]:
    """Parse the vllm-emitted references array and clamp to the spec taxonomy.

    Invalid role/retention strings are downgraded to safe defaults so a stray
    vllm output does not break downstream H3 routing.
    """
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        role = str(item.get("role") or "").strip()
        retention = str(item.get("retention") or "").strip()
        content = str(item.get("content") or "").strip()
        if role not in _VALID_MINIMAX_H3_REFERENCE_ROLES:
            role = "identity_appearance" if index == 1 else "scene_environment"
        if retention not in _VALID_MINIMAX_H3_REFERENCE_RETENTIONS:
            retention = "fully_preserved" if index == 1 else "weak_reference"
        out.append({
            "index": index,
            "role": role,
            "retention": retention,
            "content": content,
        })
    out.sort(key=lambda r: r["index"])
    return out


def _minimax_h3_model_reference_indexes(data: dict | None) -> list[int]:
    """Return the image indexes explicitly acknowledged by the model.

    ``_h3_default_reference_entries()`` fills missing entries for downstream
    prompt formatting. That is useful for deterministic rendering, but it must
    not be mistaken for evidence that the vision model actually inspected the
    image. Coverage checks therefore read the raw model response first.
    """
    if not isinstance(data, dict) or not isinstance(data.get("references"), list):
        return []
    indexes: set[int] = set()
    for item in data["references"]:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        if index > 0:
            indexes.add(index)
    return sorted(indexes)


def _parse_minimax_h3_timeline_label(label: str) -> float | None:
    """Extract the trailing seconds from a slice label like '[3s-5s] ...' → 5.0."""
    if not label:
        return None
    text = str(label).strip()
    m = re.search(r"-\s*([0-9]+(?:\.[0-9]+)?)\s*s\]", text)
    if not m:
        return None
    try:
        return float(m.group(1))
    except (TypeError, ValueError):
        return None


def _parse_minimax_h3_timeline_from_text(text: str) -> list[str]:
    """Pull every '[Xs-Ys] ...' beat out of a final_prompt timeline section.

    Used to recover timeline slices when the vllm rewrite filled final_prompt
    but left six_block.timeline empty (very common with strict JSON-mode outputs
    that prefer prose over the structured timeline list).
    """
    if not text:
        return []
    beat_re = re.compile(r"\[\s*([0-9]+(?:\.[0-9]+)?)\s*s\s*-\s*([0-9]+(?:\.[0-9]+)?)\s*s\][^\n]*")
    return [m.group(0).strip() for m in beat_re.finditer(str(text))]


def _build_minimax_h3_fallback_timeline(total_sec: float) -> list[str]:
    """Build a minimal fallback timeline for when the LLM is unavailable.

    The fallback intentionally emits only two coarse beats (a setup beat
    and a payoff beat) so the deterministic skeleton stays out of the LLM's
    way once it is back online. Real six-block slices with beat-by-beat
    breakdown should always come from the vllm rewrite.
    """
    total = max(1.0, float(total_sec or 8.0))
    if total <= 6:
        mid = round(total * 0.45, 1)
    elif total <= 11:
        mid = round(total * 0.55, 1)
    else:
        mid = round(total * 0.6, 1)
    return [
        f"[0s-{mid:g}s] 起手与建立：主体入画、空间关系与首拍节拍。",
        f"[{mid:g}s-{total:g}s] 推进与收束：主要动作完成，画面落入最终姿态。",
    ]


def _deterministic_minimax_h3_official_prompt(
    base_prompt: str,
    info: dict[str, str],
    endpoint_hint: dict,
    reference_inputs: dict | None = None,
) -> dict:
    """Offline fallback that still follows the official H3 field contract."""
    inputs = reference_inputs or {}
    mode = str((endpoint_hint or {}).get("mode") or inputs.get("mode") or "T2VA")
    target_sec = float((endpoint_hint or {}).get("video_length_sec") or inputs.get("video_length_sec") or 8.0)
    target_sec = max(1.0, target_sec)
    image_paths = _minimax_h3_reference_image_paths(inputs)
    image_count = max(len(image_paths), int((endpoint_hint or {}).get("reference_count") or 0))
    image_tokens = [f"@图{i}" for i in range(1, image_count + 1)]
    reference_lines = [
        f"{token} is a visual reference for the visible subject, composition, lighting, and environment; preserve the requested role."
        for token in image_tokens
    ]
    if inputs.get("reference_video_name"):
        reference_lines.append("@视频1 is the reference video's visual, motion, camera-rhythm, and source-track reference.")
    if inputs.get("reference_audio_name"):
        reference_lines.append("@音频1 is the independent audio reference.")
    action = _h3_fallback_action_text(base_prompt)
    shot_body = (
        f"[Shot 1] The target video begins with the requested subject and setting, then develops the action: {action}. "
        f"The camera and subjects remain spatially coherent through the final shot, which ends at the final frame of this H3 sampling stage at {target_sec:.2f} seconds."
    )
    if mode == "Ref2VA":
        fallback_references = [
            {
                "index": index,
                "role": "scene_environment",
                "retention": "fully_preserved",
                "content": "the visible subject, composition, lighting, and environment",
            }
            for index in range(1, image_count + 1)
        ]
        fallback_sections = _h3_fallback_reference_sections(fallback_references, inputs)
        subject_defs = fallback_sections["subject_definitions"]
        summary = fallback_sections["summary"]
        retention = fallback_sections["retention_analysis"]
        detailed = shot_body
        final_prompt = "\n\n".join([
            f"subject_definitions:\n{subject_defs}",
            f"summary:\n{summary}",
            f"retention_analysis:\n{retention}",
            f"detailed_description:\n{detailed}",
            "overall_soundscape:\nSynchronized environmental and physical action sounds continue across the target video.",
            "non_diegetic_music:\nN/A",
        ])
        brief = {
            "mode": mode,
            "structure": "full-reference",
            "subject_definitions": subject_defs,
            "summary": summary,
            "retention_analysis": retention,
            "detailed_description": detailed,
            "overall_soundscape": "Synchronized environmental and physical action sounds continue across the target video.",
            "non_diegetic_music": "N/A",
        }
    else:
        alignment = _h3_official_alignment_instruction(mode, image_count, target_sec, 1) if mode in {"I2VA", "FL2VA", "L2VA"} else ""
        integrated = shot_body
        if reference_lines:
            integrated += "\n" + " ".join(reference_lines)
        soundscape = "Synchronized environmental and physical action sounds continue across the target video."
        music = "N/A"
        if inputs.get("audio_mode") == "ambient_only":
            music = "N/A"
        elif inputs.get("audio_mode") == "silent":
            soundscape = "N/A"
            music = "N/A"
        final_prompt = "\n\n".join(
            part for part in [
                alignment,
                f"integrated_multimodal_description: {integrated}",
                f"overall_soundscape: {soundscape}",
                f"non_diegetic_music: {music}",
            ] if part
        )
        brief = {
            "mode": mode,
            "structure": "base",
            "alignment_instruction": alignment,
            "integrated_multimodal_description": integrated,
            "overall_soundscape": soundscape,
            "non_diegetic_music": music,
        }
    return {
        "enhanced_prompt": final_prompt,
        "negative_prompt": "",
        "brief": brief,
    }


def _deterministic_minimax_h3_prompt(
    base_prompt: str,
    info: dict[str, str],
    endpoint_hint: dict,
) -> dict:
    """Legacy six-block fallback kept only for older callers."""
    endpoint = str((endpoint_hint or {}).get("endpoint") or "minimax/h3/text-to-video")
    ratio = str((endpoint_hint or {}).get("recommended_ratio") or "16:9")
    has_first_frame = bool((endpoint_hint or {}).get("has_first_frame"))
    has_end_frame = bool((endpoint_hint or {}).get("has_end_frame"))
    image_count = int((endpoint_hint or {}).get("reference_count") or 0)
    video_length_sec = endpoint_hint.get("video_length_sec") if isinstance(endpoint_hint, dict) else None
    if not video_length_sec or video_length_sec <= 0:
        video_length_sec = 8.0

    style_contract = f"{base_prompt}；保持视觉语言一致、媒介质感、整体调色与镜头身份全程稳定"
    timeline = _build_minimax_h3_fallback_timeline(video_length_sec)
    if has_end_frame and image_count <= 1:
        last_a_label = timeline[-1].split("]")[0].lstrip("[")
        timeline[-1] = f"[{last_a_label}] 收束到目标 end_image 姿态，保持构图与光影一致。"
    camera = "锁定机位 / 静态广角，无推近，无手持，无剪切；如需运动则明确写出推、拉、摇、移的方向与速度"
    audio = (
        f"全程环境音（与画面同步生成，不后配）；关键动作音随时间线进入；"
        f"总时长 {video_length_sec:g}s，必要时一段对白，写明第几秒进入。不要配乐盖过环境音。"
    )
    negatives = [
        "不要软溶解",
        "不要添加字幕",
        "不要添加水印",
        "不要拼错任何英文",
        "不要添加未拼写的文字",
        "不要变形",
    ]
    if has_first_frame and image_count == 1:
        style_contract = "以第一帧为绝对基准，保持主体身份、构图、姿态、镜头角度与光影；不重绘背景与服装。" + style_contract
        negatives.extend(["不要换脸", "不要改变构图", "不要凭空添加物体"])
    if image_count >= 2:
        style_contract = "图像1 = 主体与风格参考：保持同一身份、同一画风、同一动作逻辑；" + style_contract
        negatives.extend(["不要换身份", "不要换比例", "不要添加其他角色"])
    sections = [
        f"【风格契证】{style_contract}",
        "【时间线】" + " / ".join(timeline),
        f"【摄像机】{camera}",
        f"【音频】{audio}",
        "【文字字面】(本镜头如无可读文字则忽略)",
        "【否定列表】" + "，".join(negatives),
    ]
    final_prompt = "\n".join(sections)
    return {
        "enhanced_prompt": final_prompt,
        "negative_prompt": "，".join(negatives),
        "brief": {
            "endpoint_recommendation": endpoint,
            "recommended_ratio": ratio,
            "style_contract": style_contract,
            "timeline": timeline,
            "camera": camera,
            "audio": audio,
            "on_screen_text": [],
            "negatives": negatives,
            "llm_notes": "deterministic fallback; MiniMax-H3 六块结构模板",
        },
    }


def _replace_prompt_fragment(value: str, original: str, enhanced: str) -> str:
    text = str(value or "")
    src = str(original or "").strip()
    dst = str(enhanced or "").strip()
    if not text.strip() or not dst:
        return text
    stripped = text.strip()
    try:
        data = json.loads(stripped)
    except Exception:
        data = None
    if isinstance(data, dict):
        prompt_value = data.get("prompt")
        if isinstance(prompt_value, str):
            if src and src in prompt_value:
                data["prompt"] = prompt_value.replace(src, dst, 1)
            elif src and prompt_value.strip() == src:
                data["prompt"] = dst
            else:
                data["prompt"] = _append_prompt_clause(prompt_value, dst)
            return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if isinstance(prompt_value, dict):
            for key in ("high_level_description", "description", "subject", "prompt"):
                nested = prompt_value.get(key)
                if not isinstance(nested, str) or not nested.strip():
                    continue
                if src and src in nested:
                    prompt_value[key] = nested.replace(src, dst, 1)
                elif src and nested.strip() == src:
                    prompt_value[key] = dst
                else:
                    prompt_value[key] = _append_prompt_clause(nested, dst)
                data["prompt"] = prompt_value
                return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if src and src in text:
        return text.replace(src, dst, 1)
    return _append_prompt_clause(text, dst)


def _character_card_plain_prompt_value(value) -> str:
    """Unwrap the generic UI style JSON before it reaches Qwen's text encoder."""
    text = str(value or "")
    try:
        payload = json.loads(text.strip())
    except Exception:
        return text
    if isinstance(payload, dict) and isinstance(payload.get("prompt"), str):
        return payload["prompt"]
    return text


def _minimax_h3_vision_failure_message(reference_inputs: dict, error: str = "") -> str:
    """Explain a grounded H3 optimization failure without claiming the model is offline."""
    count = len(_minimax_h3_reference_image_paths(reference_inputs))
    count_text = f"{count} 张参考图" if count else "参考素材"
    detail = str(error or "").strip()
    lower = detail.lower()
    if "timed out" in lower or "timeout" in lower:
        return (
            f"已收到 {count_text}，但视觉 LLM 请求超时（当前视觉请求上限 "
            f"{_prompt_strategy_llm_timeout(PROMPT_STRATEGY_MINIMAX_H3):g} 秒）；"
            "未生成未经视觉确认的脚本，请稍后重试或减少参考图。"
        )
    if detail:
        return f"已收到 {count_text}，但视觉 LLM 未返回可用结果（{detail[:160]}）；未生成未经视觉确认的脚本，请稍后重试。"
    return f"已收到 {count_text}，但视觉 LLM 未返回可用结果；未生成未经视觉确认的脚本，请稍后重试。"


def _apply_prompt_strategy_to_fields(
    wf: dict,
    field_values: dict,
    workflow_name: str = "",
    strategy: str | None = PROMPT_STRATEGY_NONE,
    *,
    allow_llm: bool = False,
    chat_fn=chat_text,
) -> dict:
    """Apply a creator strategy before workflow-specific prompt normalization."""
    fields = dict(field_values or {})
    requested = _normalize_prompt_strategy(strategy)
    auto_requested = requested == PROMPT_STRATEGY_AUTO or (
        requested == PROMPT_STRATEGY_NONE and _is_character_card_prompt_sheet_workflow(workflow_name)
    )
    resolved = _resolve_auto_prompt_strategy(workflow_name, wf, fields) if auto_requested else requested
    if resolved == PROMPT_STRATEGY_NONE:
        for meta_key in (
            "__prompt_strategy_id",
            "__prompt_strategy_label",
            "__prompt_strategy_requested",
            "__prompt_strategy_enhanced_prompt",
            "__prompt_strategy_engine",
            "__prompt_strategy_analysis_version",
            "__prompt_strategy_brief",
            "__prompt_strategy_negative_prompt",
            "__prompt_strategy_llm_error",
            "__h3_creative_profile",
        ):
            fields.pop(meta_key, None)
        return fields

    info = PROMPT_STRATEGIES.get(resolved) or PROMPT_STRATEGIES[PROMPT_STRATEGY_NONE]
    base_prompt = str(fields.get("__user_prompt") or text_prompt_from_fields(fields) or "").strip()
    if not base_prompt:
        return fields

    contract = _prompt_strategy_contract(resolved, workflow_name, wf, fields)
    h3_creative_profile = str(
        contract.get("creative_skill_profile") or "h3_prompt_writing"
    ) if resolved == PROMPT_STRATEGY_MINIMAX_H3 else ""
    llm_result = None
    llm_error = ""
    vision_unavailable = False
    vision_error_text = ""
    raw_reference_indexes: list[int] = []
    endpoint_hint = _detect_minimax_h3_endpoint_hint(workflow_name, wf, fields) if resolved == PROMPT_STRATEGY_MINIMAX_H3 else {}
    reference_inputs: dict = {}
    if resolved == PROMPT_STRATEGY_MINIMAX_H3:
        reference_inputs = _collect_minimax_h3_reference_inputs(workflow_name, wf, fields)
        reference_inputs["creative_profile"] = h3_creative_profile
        endpoint_hint = dict(endpoint_hint or {})
        if reference_inputs.get("video_length_sec"):
            endpoint_hint["video_length_sec"] = reference_inputs["video_length_sec"]
        if reference_inputs.get("width") and reference_inputs.get("height"):
            endpoint_hint["output_size"] = f"{reference_inputs['width']}x{reference_inputs['height']}"
        declared_visual_reference = bool(
            endpoint_hint.get("has_first_frame")
            or endpoint_hint.get("has_end_frame")
            or endpoint_hint.get("reference_count")
            or endpoint_hint.get("has_reference_video")
            or reference_inputs.get("reference_video_name")
        )
        resolved_visual_reference = bool(
            reference_inputs.get("first_frame_path")
            or reference_inputs.get("end_image_path")
            or reference_inputs.get("reference_image_paths")
        )
        if allow_llm and declared_visual_reference and not resolved_visual_reference:
            raise PromptStrategyVisionRequiredError(
                "参考素材已选择，但服务端没有解析到可读的图片或视频文件；请重新上传参考素材后再优化。"
            )
    if allow_llm and _prompt_strategy_llm_enabled():
        try:
            if resolved == PROMPT_STRATEGY_MINIMAX_H3:
                # Send the actual images and fail closed if the vision endpoint
                # cannot process them. A text-only rewrite would fabricate the
                # very visual facts this path is meant to ground.
                try:
                    llm_result = _llm_compile_minimax_h3_prompt(
                        base_prompt,
                        info,
                        contract,
                        endpoint_hint,
                        reference_inputs,
                        chat_fn=chat_fn,
                    )
                    raw_reference_indexes = _minimax_h3_model_reference_indexes(llm_result)
                except LLMVisionUnsupportedError as exc:
                    vision_unavailable = True
                    vision_error_text = str(exc)[:200]
                    add_log(
                        "warn",
                        "prompt_strategy",
                        "MiniMax-H3 vision path unavailable; refusing text-only rewrite for grounded references",
                        details=vision_error_text,
                    )
                    raise PromptStrategyVisionRequiredError(
                        _minimax_h3_vision_failure_message(reference_inputs, vision_error_text)
                    ) from exc
                except PromptStrategyVisionRequiredError:
                    raise
                except Exception as exc:
                    llm_error = str(exc)[:240]
                    add_log("warn", "prompt_strategy", f"LLM strategy compile fallback: {llm_error}")
                    raise PromptStrategyVisionRequiredError(
                        _minimax_h3_vision_failure_message(reference_inputs, llm_error)
                    ) from exc
                expected_reference_indexes = list(
                    range(1, len(_minimax_h3_reference_image_paths(reference_inputs)) + 1)
                )
                if expected_reference_indexes and raw_reference_indexes != expected_reference_indexes:
                    raise PromptStrategyVisionRequiredError(
                        f"已收到 {len(expected_reference_indexes)} 张参考图，但视觉 LLM 只确认了 "
                        f"{len(raw_reference_indexes)} 张；未生成未经完整视觉确认的脚本，请稍后重试。"
                    )
                normalized = _normalize_minimax_h3_llm_result(
                    llm_result,
                    base_prompt,
                    endpoint_hint,
                    reference_inputs,
                    h3_creative_profile,
                )
                llm_result = normalized
            else:
                llm_result = _llm_compile_prompt_strategy_prompt(
                    base_prompt,
                    resolved,
                    info,
                    contract,
                    chat_fn=chat_fn,
                )
        except (PromptStrategyVisionRequiredError, QwenImage21PromptSkillError):
            raise
        except Exception as exc:
            llm_error = str(exc)[:240]
            add_log("warn", "prompt_strategy", f"LLM strategy compile fallback: {llm_error}")

    if llm_result:
        enhanced_prompt = _harden_prompt_strategy_prompt(
            str(llm_result.get("enhanced_prompt") or "").strip(),
            resolved,
            base_prompt,
            contract,
        )
        if resolved == PROMPT_STRATEGY_CHARACTER_CARD:
            enhanced_prompt = _character_card_prompt_guard(enhanced_prompt, base_prompt, fields)
        negative_extra = str(llm_result.get("negative_prompt") or "").strip() or str(info.get("negative") or "").strip()
        if resolved == PROMPT_STRATEGY_CHARACTER_CARD:
            style = _character_card_style_context(fields)
            negative_extra = _append_prompt_clause(negative_extra, style.get("negative", ""))
        brief = _normalize_prompt_strategy_brief(llm_result.get("brief") or {})
        if resolved == PROMPT_STRATEGY_MINIMAX_H3:
            # The MiniMax-H3 brief already carries the official mode fields and the
            # endpoint hint; merge them in without losing them through the
            # generic normalizer.
            raw_brief = llm_result.get("brief") or {}
            if isinstance(raw_brief, dict):
                merged = dict(brief or {})
                for key, value in raw_brief.items():
                    if value not in (None, "", [], {}):
                        merged[key] = value
                if endpoint_hint and "endpoint_hint" not in merged:
                    merged["endpoint_hint"] = endpoint_hint
                if reference_inputs:
                    expected_image_count = (
                        (1 if reference_inputs.get("first_frame_path") else 0)
                        + (1 if reference_inputs.get("end_image_path") and reference_inputs.get("end_image_path") != reference_inputs.get("first_frame_path") else 0)
                        + len(reference_inputs.get("reference_image_paths") or [])
                    )
                    actual_refs = llm_result.get("brief", {}).get("references") or []
                    merged["reference_inputs"] = {
                        "first_frame_provided": bool(reference_inputs.get("first_frame_path")),
                        "end_image_provided": bool(reference_inputs.get("end_image_path")),
                        "reference_image_count": expected_image_count,
                        "vllm_referenced_image_count": len(raw_reference_indexes),
                        "video_length_sec": reference_inputs.get("video_length_sec"),
                        "output_size": (
                            f"{reference_inputs.get('width', 0)}x{reference_inputs.get('height', 0)}"
                            if reference_inputs.get("width") and reference_inputs.get("height")
                            else ""
                        ),
                        "vision_used": not vision_unavailable,
                        "vision_error": vision_error_text,
                        "reference_video_provided": bool(reference_inputs.get("reference_video_name")),
                        "reference_audio_provided": bool(reference_inputs.get("reference_audio_name")),
                        "references": actual_refs,
                        "references_mismatch": (
                            expected_image_count > 0
                            and len(raw_reference_indexes) != expected_image_count
                        ),
                    }
                brief = merged
        engine = "llm"
    else:
        if resolved == PROMPT_STRATEGY_QWEN_IMAGE_21 and allow_llm:
            if not _prompt_strategy_llm_enabled():
                raise QwenImage21PromptSkillError("提示词优化 LLM 未启用，无法运行 Qwen-Image 2.1 专属 Skill")
            raise QwenImage21PromptSkillError(
                "Qwen-Image 2.1 专属提示词优化未返回可用结果"
                + (f"：{llm_error}" if llm_error else "")
            )
        if resolved == PROMPT_STRATEGY_MINIMAX_H3:
            has_visual_reference = bool(
                reference_inputs.get("first_frame_path")
                or reference_inputs.get("end_image_path")
                or reference_inputs.get("reference_image_paths")
                or reference_inputs.get("reference_video_name")
            )
            if allow_llm and has_visual_reference:
                resolved_paths = bool(
                    reference_inputs.get("first_frame_path")
                    or reference_inputs.get("end_image_path")
                    or reference_inputs.get("reference_image_paths")
                )
                if not resolved_paths:
                    raise PromptStrategyVisionRequiredError(
                        "参考素材已选择，但服务端没有解析到可读的图片文件；请重新上传参考图后再优化。"
                    )
                raise PromptStrategyVisionRequiredError(
                    _minimax_h3_vision_failure_message(reference_inputs, llm_error)
                )
            fallback = _deterministic_minimax_h3_official_prompt(
                base_prompt,
                info,
                endpoint_hint,
                reference_inputs,
            )
            enhanced_prompt = _harden_prompt_strategy_prompt(
                fallback["enhanced_prompt"], resolved, base_prompt, contract
            )
            profile_clause = _h3_skill_profile_generation_clause(h3_creative_profile)
            if profile_clause and profile_clause.casefold() not in enhanced_prompt.casefold():
                enhanced_prompt = f"{enhanced_prompt.rstrip()}\n{profile_clause}".strip()
            enhanced_prompt = _normalize_minimax_h3_reference_mentions(
                enhanced_prompt,
                references=[],
                reference_inputs=reference_inputs,
                add_missing_bindings=False,
            )
            negative_extra = fallback["negative_prompt"]
            merged = _prompt_strategy_fallback_brief(base_prompt, resolved, contract, info)
            merged.update(fallback["brief"])
            if endpoint_hint:
                merged["endpoint_hint"] = endpoint_hint
            if reference_inputs:
                merged["reference_inputs"] = {
                    "first_frame_provided": bool(reference_inputs.get("first_frame_path")),
                    "end_image_provided": bool(reference_inputs.get("end_image_path")),
                    "reference_image_count": len(_minimax_h3_reference_image_paths(reference_inputs)),
                    "video_length_sec": reference_inputs.get("video_length_sec"),
                    "output_size": (
                        f"{reference_inputs.get('width', 0)}x{reference_inputs.get('height', 0)}"
                        if reference_inputs.get("width") and reference_inputs.get("height")
                        else ""
                    ),
                    "vision_used": False,
                    "vision_error": str(llm_error)[:200] if llm_error else "",
                    "reference_video_provided": bool(reference_inputs.get("reference_video_name")),
                    "reference_audio_provided": bool(reference_inputs.get("reference_audio_name")),
                }
            brief = merged
        else:
            enhanced_prompt = (
                _deterministic_minimax_music3_caption(base_prompt, contract)
                if resolved == PROMPT_STRATEGY_MINIMAX_MUSIC3
                else _compile_prompt_strategy_prompt(base_prompt, resolved, info)
            )
            negative_extra = str(info.get("negative") or "").strip()
            if resolved == PROMPT_STRATEGY_CHARACTER_CARD:
                enhanced_prompt = _character_card_prompt_guard(enhanced_prompt, base_prompt, fields)
                style = _character_card_style_context(fields)
                negative_extra = _append_prompt_clause(negative_extra, style.get("negative", ""))
            brief = _prompt_strategy_fallback_brief(base_prompt, resolved, contract, info)
        engine = "deterministic"

    if not enhanced_prompt or enhanced_prompt == base_prompt:
        return fields

    positive_keys = [
        key for key, value in fields.items()
        if not str(key).startswith("__") and _is_positive_prompt_field(wf, str(key), value, base_prompt)
    ]
    for key in positive_keys:
        if resolved in {PROMPT_STRATEGY_CHARACTER_CARD, PROMPT_STRATEGY_QWEN_IMAGE_21}:
            raw_value = str(fields.get(key) or "")
            try:
                payload = json.loads(raw_value.strip())
            except Exception:
                payload = None
            if isinstance(payload, dict) and isinstance(payload.get("prompt"), str):
                payload["prompt"] = enhanced_prompt
                fields[key] = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            else:
                # This workflow is a plain Qwen text encoder. Replace the
                # visible field instead of appending when the hidden/default
                # prompt differs from the user's current role description.
                fields[key] = enhanced_prompt
        else:
            fields[key] = _replace_prompt_fragment(str(fields.get(key) or ""), base_prompt, enhanced_prompt)

    if negative_extra:
        for key, value in list(fields.items()):
            if not _is_negative_prompt_field(wf, str(key)) or not isinstance(value, str):
                continue
            fields[key] = _append_prompt_clause(value, negative_extra)

    fields["__user_prompt_original"] = base_prompt
    fields["__user_prompt"] = enhanced_prompt
    fields["__prompt_strategy_requested"] = requested
    fields["__prompt_strategy_id"] = resolved
    fields["__prompt_strategy_label"] = info.get("label", resolved)
    fields["__prompt_strategy_enhanced_prompt"] = enhanced_prompt
    fields["__prompt_strategy_engine"] = engine
    fields["__prompt_strategy_analysis_version"] = (
        PROMPT_STRATEGY_MINIMAX_H3_VERSION
        if resolved == PROMPT_STRATEGY_MINIMAX_H3
        else
        PROMPT_STRATEGY_MINIMAX_MUSIC3_VERSION
        if resolved == PROMPT_STRATEGY_MINIMAX_MUSIC3
        else
        QWEN_IMAGE_21_PROMPT_SKILL_VERSION
        if resolved == PROMPT_STRATEGY_QWEN_IMAGE_21
        else PROMPT_STRATEGY_ANALYSIS_VERSION
    )
    if resolved == PROMPT_STRATEGY_MINIMAX_H3:
        fields["__h3_creative_profile"] = h3_creative_profile
    fields["__prompt_strategy_brief"] = json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
    fields["__prompt_strategy_negative_prompt"] = negative_extra
    if llm_error:
        fields["__prompt_strategy_llm_error"] = llm_error
    else:
        fields.pop("__prompt_strategy_llm_error", None)
    return fields


def _prompt_strategy_optimize_result(
    prompt: str,
    strategy: str | None,
    workflow_name: str = "",
    wf: dict | None = None,
    fields: dict | None = None,
    *,
    allow_llm: bool = True,
    chat_fn=chat_text,
) -> dict:
    base_prompt = str(prompt or "").strip()
    if not base_prompt:
        raise ValueError("Prompt is required")
    workflow = wf if isinstance(wf, dict) else {}
    field_values = dict(fields or {})
    field_values["__user_prompt"] = base_prompt
    requested = _normalize_prompt_strategy(strategy or PROMPT_STRATEGY_AUTO)
    optimized_fields = _apply_prompt_strategy_to_fields(
        workflow,
        field_values,
        workflow_name,
        requested,
        allow_llm=allow_llm,
        chat_fn=chat_fn,
    )
    resolved = str(optimized_fields.get("__prompt_strategy_id") or "")
    if not resolved:
        resolved = _resolve_auto_prompt_strategy(workflow_name, workflow, field_values) if requested == PROMPT_STRATEGY_AUTO else requested
    resolved = _normalize_prompt_strategy(resolved)
    info = PROMPT_STRATEGIES.get(resolved) or PROMPT_STRATEGIES[PROMPT_STRATEGY_NONE]
    optimized_prompt = str(
        optimized_fields.get("__prompt_strategy_enhanced_prompt")
        or optimized_fields.get("__user_prompt")
        or base_prompt
    ).strip()
    brief_raw = str(optimized_fields.get("__prompt_strategy_brief") or "").strip()
    try:
        brief = json.loads(brief_raw) if brief_raw else {}
    except Exception:
        brief = {}
    endpoint_hint = brief.get("endpoint_hint") if isinstance(brief.get("endpoint_hint"), dict) else {}
    if resolved == PROMPT_STRATEGY_MINIMAX_H3 and not endpoint_hint:
        endpoint_hint = _detect_minimax_h3_endpoint_hint(workflow_name, workflow, field_values)
    return {
        "prompt": optimized_prompt,
        "optimized_prompt": optimized_prompt,
        "original_prompt": base_prompt,
        "changed": optimized_prompt != base_prompt,
        "prompt_strategy": resolved,
        "prompt_strategy_requested": requested,
        "prompt_strategy_label": info.get("label", resolved),
        "prompt_strategy_engine": optimized_fields.get("__prompt_strategy_engine", ""),
        "prompt_strategy_analysis_version": optimized_fields.get("__prompt_strategy_analysis_version", ""),
        "prompt_strategy_minimax_h3_version": PROMPT_STRATEGY_MINIMAX_H3_VERSION if resolved == PROMPT_STRATEGY_MINIMAX_H3 else "",
        "prompt_strategy_minimax_music3_version": PROMPT_STRATEGY_MINIMAX_MUSIC3_VERSION if resolved == PROMPT_STRATEGY_MINIMAX_MUSIC3 else "",
        "prompt_strategy_qwen_image_21_version": QWEN_IMAGE_21_PROMPT_SKILL_VERSION if resolved == PROMPT_STRATEGY_QWEN_IMAGE_21 else "",
        "creative_skill_profile": brief.get("creative_skill_profile", "") if resolved == PROMPT_STRATEGY_MINIMAX_H3 else "",
        "endpoint_recommendation": brief.get("endpoint_recommendation", "") if resolved == PROMPT_STRATEGY_MINIMAX_H3 else "",
        "recommended_ratio": (
            brief.get("recommended_ratio", "")
            if resolved == PROMPT_STRATEGY_MINIMAX_H3
            else brief.get("wh_ratio", "")
            if resolved == PROMPT_STRATEGY_QWEN_IMAGE_21
            else ""
        ),
        "ratio_follow": brief.get("ratio_follow", "") if resolved == PROMPT_STRATEGY_QWEN_IMAGE_21 else "",
        "endpoint_hint": endpoint_hint,
        "negative_prompt": optimized_fields.get("__prompt_strategy_negative_prompt", ""),
        "visual_brief": brief,
        "llm_error": optimized_fields.get("__prompt_strategy_llm_error", ""),
    }


class PromptTranslateRequest(BaseModel):
    prompt: str
    target_language: str = ""
    max_new_tokens: int | None = None
    force_refresh: bool = False


_PROMPT_TRANSLATE_CACHE: OrderedDict[tuple[str, str], dict] = OrderedDict()
_PROMPT_TRANSLATE_CACHE_MAX = 160
_PROMPT_TRANSLATE_CACHE_TTL = 6 * 3600


def _prompt_translate_cache_key(prompt: str, target: str) -> tuple[str, str]:
    normalized = re.sub(r"\s+", " ", str(prompt or "").strip())
    return (target, normalized)


def _prompt_translate_cache_get(prompt: str, target: str) -> dict | None:
    key = _prompt_translate_cache_key(prompt, target)
    entry = _PROMPT_TRANSLATE_CACHE.get(key)
    if not entry:
        return None
    if time.time() - float(entry.get("ts", 0)) > _PROMPT_TRANSLATE_CACHE_TTL:
        _PROMPT_TRANSLATE_CACHE.pop(key, None)
        return None
    _PROMPT_TRANSLATE_CACHE.move_to_end(key)
    cached = dict(entry.get("data") or {})
    cached["cached"] = True
    cached["instance"] = cached.get("instance") or "cache"
    return cached


def _prompt_translate_cache_put(prompt: str, target: str, result: dict) -> None:
    translated = str((result or {}).get("translated_prompt") or "").strip()
    if not prompt or not target or not translated:
        return
    data = dict(result or {})
    data["cached"] = True
    _PROMPT_TRANSLATE_CACHE[_prompt_translate_cache_key(prompt, target)] = {"ts": time.time(), "data": data}
    _PROMPT_TRANSLATE_CACHE.move_to_end(_prompt_translate_cache_key(prompt, target))
    reverse_target = "zh" if target == "en" else "en"
    reverse = {
        "ok": True,
        "provider": "prompt-translate-cache",
        "original_prompt": translated,
        "target_language": reverse_target,
        "translated_prompt": str(prompt or "").strip(),
        "prompt_en": str(prompt or "").strip() if reverse_target == "en" else "",
        "prompt_zh": str(prompt or "").strip() if reverse_target == "zh" else "",
        "cached": True,
        "instance": "cache",
    }
    _PROMPT_TRANSLATE_CACHE[_prompt_translate_cache_key(translated, reverse_target)] = {"ts": time.time(), "data": reverse}
    _PROMPT_TRANSLATE_CACHE.move_to_end(_prompt_translate_cache_key(translated, reverse_target))
    while len(_PROMPT_TRANSLATE_CACHE) > _PROMPT_TRANSLATE_CACHE_MAX:
        _PROMPT_TRANSLATE_CACHE.popitem(last=False)


def _is_json_object_text(text: str) -> bool:
    try:
        return isinstance(json.loads(str(text or "").strip()), dict)
    except Exception:
        return False


def _consume_reverse_prompt_quality(result: dict, current_user: dict | None = None) -> dict:
    """Keep reverse-prompt scoring internal; do not expose it to prompt-result JSON."""
    if not isinstance(result, dict):
        return result
    quality = result.pop("reverse_prompt_quality", None)
    expert = result.get("expert_interrogate")
    if isinstance(expert, dict):
        expert.pop("quality", None)
    if isinstance(quality, dict):
        score = quality.get("score")
        target = quality.get("target_score")
        passed = quality.get("passed")
        issues = quality.get("issues") if isinstance(quality.get("issues"), list) else []
        issue_codes = ",".join(str(item.get("code") or "") for item in issues if isinstance(item, dict) and item.get("code"))
        level = "info" if passed else "warn"
        add_log(
            level,
            "prompt_interrogate_quality",
            f"Reverse prompt quality {score}/{target}",
            details=f"user={_user_id(current_user)} issues={issue_codes}",
        )
    return result


class PromptInterrogateRequest(BaseModel):
    image: str
    mode: str = "image"
    prompt_context: dict = Field(default_factory=dict)
    level: int | None = None
    expert: bool = False
    expert_team: bool = False
    # Backward-compatible no-op: model comparison was removed from the product UI.
    compare_models: bool = False


# ══════════════════════════════════════════════════════════════════════════
#  API: Page
# ══════════════════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = Path(__file__).parent / "static" / "index.html"
    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return (
        HTMLResponse(html_path.read_text("utf-8"), headers=headers)
        if html_path.is_file()
        else HTMLResponse("<h1>index.html missing</h1>", 500, headers=headers)
    )


@app.get("/h3-benchmark", response_class=HTMLResponse)
async def h3_benchmark_page():
    path = Path(__file__).parent / "static" / "h3-benchmark.html"
    if not path.is_file():
        raise HTTPException(404, "H3 benchmark page not found")
    return HTMLResponse(
        path.read_text("utf-8"),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/h3-benchmark")
def api_h3_benchmark(seed: int = 4242, current_user: dict = Depends(require_admin)):
    from modules.h3_benchmark_report import build_h3_benchmark_report

    if seed not in {4242, 92821}:
        raise HTTPException(400, "Unsupported benchmark seed")
    return build_h3_benchmark_report(Path(__file__).parent, seed=seed)


@app.get("/api/version")
def api_version():
    return {"version": APP_VERSION}


# ══════════════════════════════════════════════════════════════════════════
#  Provider Hub（MiniMax 多模态生成）
# ══════════════════════════════════════════════════════════════════════════


class ProviderConnectionCreateRequest(BaseModel):
    provider: str = "minimax"
    display_name: str = Field(min_length=1, max_length=80)
    # ``api_key`` remains for clients created before the dual-key contract.
    api_key: str | None = Field(default=None, min_length=8, max_length=512)
    payg_api_key: str | None = Field(default=None, min_length=8, max_length=512)
    token_plan_api_key: str | None = Field(default=None, min_length=8, max_length=512)
    asset_consent: bool = False


class ProviderConnectionPatchRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    api_key: str | None = Field(default=None, min_length=8, max_length=512)
    payg_api_key: str | None = Field(default=None, min_length=8, max_length=512)
    token_plan_api_key: str | None = Field(default=None, min_length=8, max_length=512)
    clear_payg: bool = False
    clear_token_plan: bool = False
    # New UI sends one key per connection. When a legacy dual-key row is
    # edited through that UI, explicitly replace the old credential slots
    # instead of silently leaving a second key attached to the card.
    replace_credentials: bool = False


class GenerationCardCreateRequest(BaseModel):
    connection_id: str
    model: str = MINIMAX_MODELS[0]
    display_name: str = ""


class GenerationCardPatchRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    enabled: bool | None = None


class CloudGenerationRequest(BaseModel):
    card_id: str
    inputs: dict = Field(default_factory=dict)
    client_request_id: str = ""
    cost_confirmation: dict = Field(default_factory=dict)


def _provider_conn_row(connection_id: str, current_user: dict) -> sqlite3.Row:
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    ensure_provider_tables(conn)
    row = conn.execute(
        "SELECT * FROM provider_connections WHERE id=? AND user_id=?",
        (str(connection_id), _user_id(current_user)),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "API 接入点不存在")
    return row


def _provider_card_row(card_id: str, current_user: dict) -> sqlite3.Row:
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    ensure_provider_tables(conn)
    row = conn.execute(
        "SELECT * FROM generation_cards WHERE id=? AND user_id=?",
        (str(card_id), _user_id(current_user)),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "API 卡片不存在")
    return row


def _provider_audit(user_id: str, event_type: str, *, connection_id: str = "", card_id: str = "", job_id: str = "", details: dict | None = None) -> None:
    conn = sqlite3.connect(AUTH_DB)
    try:
        ensure_provider_tables(conn)
        conn.execute(
            """INSERT INTO provider_audit_events
               (id,user_id,connection_id,card_id,job_id,event_type,details_json,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (create_provider_id("audit"), user_id, connection_id, card_id, job_id, event_type, _json_dumps_compact(details or {}), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()
    finally:
        conn.close()


def _provider_adapter_for_row(row: sqlite3.Row, auth_mode: str | None = None, *, capability: str = "") -> MiniMaxAdapter:
    if row["provider_type"] != "minimax":
        raise HTTPException(400, "当前仅支持 MiniMax Provider")
    mode = str(auth_mode or "").strip().lower() or select_minimax_auth_mode(capability, row)
    if not mode:
        if capability == "multimodal_video":
            raise HTTPException(409, "MiniMax H3 需要普通 API Key（按量计费），Token Plan/原 Coding Plan 暂不支持")
        raise HTTPException(409, "当前 MiniMax 接入点没有可用的 API Key")
    try:
        secret, base_url, region = decrypt_provider_key(row, mode)
    except ProviderError as exc:
        raise HTTPException(503, exc.message) from exc
    return MiniMaxAdapter(secret, base_url, region)


def _provider_slot_result(row: sqlite3.Row, auth_mode: str) -> dict:
    """Probe one configured credential slot and persist only metadata."""
    mode = str(auth_mode or "").strip().lower()
    try:
        adapter = _provider_adapter_for_row(row, mode)
        probe = adapter.validate_connection()
        endpoint_status = str(probe.get("endpoint_status") or probe.get("status") or "unknown")
        if endpoint_status == "error":
            status = "needs_attention"
            error_code = str(probe.get("provider_error") or "connection_invalid")
            error_message = str(probe.get("message") or "MiniMax API Key 无法匹配国内或海外接入地址")
        elif endpoint_status == "unknown":
            status = "unverified"
            error_code = "endpoint_unverified"
            error_message = str(probe.get("message") or "MiniMax 接入地址暂未完成探测，仍可提交并以远端结果为准")
        else:
            status = "available"
            error_code = ""
            error_message = ""
    except (ProviderError, HTTPException) as exc:
        if isinstance(exc, HTTPException):
            error_code = "connection_invalid"
            error_message = str(exc.detail)
        else:
            error_code = exc.code
            error_message = exc.message
        probe = {"status": "error", "source": "provider", "message": error_message, "provider_error": error_code}
        status = "needs_attention"
        adapter = None
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    base_url = str(probe.get("base_url") or (adapter.base_url if adapter else row["base_url"] or MINIMAX_API_BASE))
    region = str(probe.get("region") or (adapter.region if adapter else row["region"] or "cn"))
    key_kind = str(probe.get("key_kind") or (adapter.key_kind if adapter else mode))
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute(
            f"UPDATE provider_connections SET {mode}_base_url=?,{mode}_region=?,{mode}_status=?,{mode}_last_tested_at=?,{mode}_last_error_code=?,{mode}_last_error_message=?,updated_at=? WHERE id=?",
            (base_url, region, status, now, error_code, error_message, now, row["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "auth_mode": mode,
        "status": status,
        "probe": probe,
        "error_code": error_code,
        "error_message": error_message,
        "base_url": base_url,
        "region": region,
        "key_kind": key_kind,
    }


def _provider_test_connection(row: sqlite3.Row) -> dict:
    modes = configured_provider_key_modes(row)
    # A legacy row may be read before a process restart; auth_mode is still the
    # authoritative slot for its original single encrypted secret.
    if not modes and row["secret_ciphertext"]:
        modes = [str(row["auth_mode"] or "payg") if str(row["auth_mode"] or "") in {"payg", "token_plan"} else "payg"]
    results = {mode: _provider_slot_result(row, mode) for mode in modes}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    available = [item for item in results.values() if item["status"] == "available"]
    if available:
        overall_status = "available"
    elif results and all(item["status"] == "needs_attention" for item in results.values()):
        overall_status = "needs_attention"
    else:
        overall_status = "unverified"
    primary_mode = select_minimax_auth_mode("", row) or (modes[0] if modes else "unknown")
    primary = results.get(primary_mode) or next(iter(results.values()), {"probe": {}, "error_code": "", "error_message": ""})
    auth_mode = "dual" if len(modes) > 1 else (modes[0] if modes else "unknown")
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute(
            "UPDATE provider_connections SET base_url=?,region=?,auth_mode=?,status=?,last_tested_at=?,last_error_code=?,last_error_message=?,updated_at=? WHERE id=?",
            (
                primary.get("base_url") or row["base_url"] or MINIMAX_API_BASE,
                primary.get("region") or row["region"] or "cn",
                auth_mode,
                overall_status,
                now,
                "" if available else str(primary.get("error_code") or "endpoint_unverified"),
                "" if available else str(primary.get("error_message") or "MiniMax API Key 尚未完成探测"),
                now,
                row["id"],
            ),
        )
        conn.commit()
    finally:
        conn.close()
    details = {
        "status": overall_status,
        "keys": {mode: {"status": item["status"], "error_code": item["error_code"], "base_url": item["base_url"], "region": item["region"], "key_kind": item["key_kind"]} for mode, item in results.items()},
    }
    _provider_audit(row["user_id"], "provider_connection.tested", connection_id=row["id"], details=details)
    return {
        "status": overall_status,
        "auth_mode": auth_mode,
        "probe": primary.get("probe") or {},
        "probes": {mode: item.get("probe") or {} for mode, item in results.items()},
        "keys": results,
        "error_code": "" if available else primary.get("error_code", ""),
        "error_message": "" if available else primary.get("error_message", ""),
    }


@app.get("/api/provider-catalog")
def api_provider_catalog():
    return {"ok": True, "providers": [minimax_manifest()]}


@app.get("/api/me/provider-connections")
def api_provider_connections(current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        rows = conn.execute(
            "SELECT * FROM provider_connections WHERE user_id=? ORDER BY datetime(updated_at) DESC, id DESC",
            (_user_id(current_user),),
        ).fetchall()
        return {"ok": True, "items": [{**_provider_public_connection(row), "capabilities": minimax_manifest()["capabilities"]} for row in rows]}
    finally:
        conn.close()


def _provider_public_connection(row: sqlite3.Row) -> dict:
    def row_value(key: str, default: Any = "") -> Any:
        try:
            return row[key]
        except (KeyError, IndexError):
            return default

    configured_modes = configured_provider_key_modes(row)
    # Existing single-key records remain visible in the correct slot until
    # their next save, so users do not need to re-enter a working credential.
    if not configured_modes and row["secret_ciphertext"]:
        legacy_mode = str(row["auth_mode"] or "")
        configured_modes = [legacy_mode] if legacy_mode in {"payg", "token_plan"} else ["payg"]
    key_states = {}
    for mode in ("payg", "token_plan"):
        has_slot_secret = bool(row_value(f"{mode}_secret_ciphertext"))
        legacy_slot = mode in configured_modes and not has_slot_secret
        key_states[mode] = {
            "configured": mode in configured_modes,
            "hint": row_value(f"{mode}_secret_hint") or (row_value("secret_hint") if mode in configured_modes else ""),
            "status": row_value("status") if legacy_slot else (row_value(f"{mode}_status") if mode in configured_modes else "unconfigured"),
            "last_tested_at": row_value("last_tested_at") if legacy_slot else row_value(f"{mode}_last_tested_at"),
            "last_error_code": row_value("last_error_code") if legacy_slot else row_value(f"{mode}_last_error_code"),
            "last_error_message": row_value("last_error_message") if legacy_slot else row_value(f"{mode}_last_error_message"),
            "base_url": row_value("base_url") if legacy_slot else row_value(f"{mode}_base_url"),
            "region": row_value("region") if legacy_slot else row_value(f"{mode}_region"),
        }
    capability_status = _json_loads_safe(row_value("config_json"), {}).get("capability_status", {})
    if not isinstance(capability_status, dict):
        capability_status = {}
    public_capability_status = {
        str(capability): {
            "available": state.get("available") is not False,
            "code": str(state.get("code") or ""),
            "message": str(state.get("message") or ""),
            "updated_at": str(state.get("updated_at") or ""),
        }
        for capability, state in capability_status.items()
        if isinstance(state, dict)
    }
    return {
        "id": row["id"],
        "access_point_id": f"api:{row['id']}",
        "kind": "api",
        "provider": row["provider_type"],
        "display_name": row["display_name"],
        "region": row["region"] or "",
        "base_url": row["base_url"] or "",
        "auth_mode": row["auth_mode"] or "unknown",
        "auth_modes": configured_modes,
        "credentials": key_states,
        "capability_status": public_capability_status,
        "status": row["status"],
        "secret_hint": row["secret_hint"] or "",
        "last_tested_at": row["last_tested_at"] or "",
        "last_error_code": row["last_error_code"] or "",
        "last_error_message": row["last_error_message"] or "",
        "asset_consent": bool(row["asset_consent_at"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _provider_capability_denial(row: sqlite3.Row | dict, capability: str) -> dict:
    try:
        config = _json_loads_safe(row["config_json"], {})
    except (KeyError, IndexError):
        config = {}
    statuses = config.get("capability_status") if isinstance(config, dict) else {}
    denial = statuses.get(str(capability or "")) if isinstance(statuses, dict) else None
    return denial if isinstance(denial, dict) and denial.get("available") is False else {}


@app.post("/api/me/provider-connections")
def api_provider_connection_create(req: ProviderConnectionCreateRequest, current_user: dict = Depends(require_interactive_user)):
    if req.provider.strip().lower() != "minimax":
        raise HTTPException(400, "当前只支持 MiniMax Provider")
    if not req.asset_consent:
        raise HTTPException(400, "首次使用 API 前请确认参考素材会发送到 MiniMax")
    requested_keys: dict[str, str] = {}
    if req.payg_api_key:
        requested_keys["payg"] = req.payg_api_key.strip()
    if req.token_plan_api_key:
        requested_keys["token_plan"] = req.token_plan_api_key.strip()
    if req.api_key:
        legacy_mode = "token_plan" if minimax_key_kind(req.api_key.strip()) == "token_plan" else "payg"
        requested_keys.setdefault(legacy_mode, req.api_key.strip())
    if not requested_keys:
        raise HTTPException(400, "普通 API Key 和 Token Plan API Key 至少填写一个")
    try:
        encrypted: dict[str, tuple[bytes, bytes, int, str]] = {mode: encrypt_secret(value) for mode, value in requested_keys.items()}
    except RuntimeError as exc:
        raise HTTPException(503, "请先配置 EZ_PROVIDER_SECRET_KEY") from exc
    connection_id = create_provider_id("conn")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(AUTH_DB)
    try:
        ensure_provider_tables(conn)
        primary_mode = "payg" if "payg" in encrypted else "token_plan"
        primary = encrypted[primary_mode]
        columns = ["id", "user_id", "provider_type", "display_name", "base_url", "region", "auth_mode", "secret_ciphertext", "secret_nonce", "secret_version", "secret_hint", "status", "asset_consent_at", "created_at", "updated_at"]
        values: list[Any] = [connection_id, _user_id(current_user), "minimax", req.display_name.strip(), MINIMAX_API_BASE, "cn", "dual" if len(encrypted) > 1 else primary_mode, primary[0], primary[1], primary[2], primary[3], "unverified", now, now, now]
        for mode in ("payg", "token_plan"):
            columns.extend([f"{mode}_secret_ciphertext", f"{mode}_secret_nonce", f"{mode}_secret_version", f"{mode}_secret_hint"])
            item = encrypted.get(mode, (b"", b"", 1, ""))
            values.extend(item)
        placeholders = ",".join("?" for _ in columns)
        conn.execute(f"INSERT INTO provider_connections ({','.join(columns)}) VALUES ({placeholders})", values)
        conn.commit()
    finally:
        conn.close()
    row = _provider_conn_row(connection_id, current_user)
    test = _provider_test_connection(row)
    row = _provider_conn_row(connection_id, current_user)
    _provider_audit(_user_id(current_user), "provider_connection.created", connection_id=connection_id, details={"provider": "minimax"})
    return {"ok": True, "connection": _provider_public_connection(row), "test": test}


@app.get("/api/me/provider-connections/{connection_id}")
def api_provider_connection_get(connection_id: str, current_user: dict = Depends(require_interactive_user)):
    return {"ok": True, "connection": _provider_public_connection(_provider_conn_row(connection_id, current_user))}


@app.patch("/api/me/provider-connections/{connection_id}")
def api_provider_connection_update(connection_id: str, req: ProviderConnectionPatchRequest, current_user: dict = Depends(require_interactive_user)):
    row = _provider_conn_row(connection_id, current_user)
    fields: list[str] = []
    values: list[Any] = []
    if req.display_name is not None:
        fields.append("display_name=?")
        values.append(req.display_name.strip())
    requested_keys: dict[str, str] = {}
    if req.payg_api_key:
        requested_keys["payg"] = req.payg_api_key.strip()
    if req.token_plan_api_key:
        requested_keys["token_plan"] = req.token_plan_api_key.strip()
    if req.api_key:
        legacy_mode = "token_plan" if minimax_key_kind(req.api_key.strip()) == "token_plan" else "payg"
        requested_keys.setdefault(legacy_mode, req.api_key.strip())
    try:
        # The single-key editor is the canonical UX. Clear both mode-specific
        # slots first when it is intentionally replacing a legacy dual row.
        if req.replace_credentials and req.api_key:
            for mode in ("payg", "token_plan"):
                fields.extend([
                    f"{mode}_secret_ciphertext=?", f"{mode}_secret_nonce=?",
                    f"{mode}_secret_version=?", f"{mode}_secret_hint=?",
                    f"{mode}_status=?", f"{mode}_base_url=?",
                    f"{mode}_region=?", f"{mode}_last_tested_at=?",
                    f"{mode}_last_error_code=?", f"{mode}_last_error_message=?",
                ])
                values.extend([b"", b"", 1, "", "unconfigured", "", "", "", "", ""])
        for mode, value in requested_keys.items():
            ciphertext, nonce, secret_version, secret_hint = encrypt_secret(value)
            fields.extend([f"{mode}_secret_ciphertext=?", f"{mode}_secret_nonce=?", f"{mode}_secret_version=?", f"{mode}_secret_hint=?", f"{mode}_status=?"])
            values.extend([ciphertext, nonce, secret_version, secret_hint, "unverified"])
            # Keep the generic encrypted columns aligned with the one-key
            # editor. Existing workers and old rows still read these columns.
            if req.api_key and mode == ("token_plan" if minimax_key_kind(req.api_key.strip()) == "token_plan" else "payg"):
                fields.extend(["secret_ciphertext=?", "secret_nonce=?", "secret_version=?", "secret_hint=?", "auth_mode=?"])
                values.extend([ciphertext, nonce, secret_version, secret_hint, mode])
        for mode, should_clear in (("payg", req.clear_payg), ("token_plan", req.clear_token_plan)):
            if should_clear:
                fields.extend([f"{mode}_secret_ciphertext=?", f"{mode}_secret_nonce=?", f"{mode}_secret_version=?", f"{mode}_secret_hint=?", f"{mode}_status=?"])
                values.extend([b"", b"", 1, "", "unconfigured"])
                if str(row["auth_mode"] or "") == mode and not row[f"{mode}_secret_ciphertext"]:
                    fields.extend(["secret_ciphertext=?", "secret_nonce=?", "secret_version=?", "secret_hint=?"])
                    values.extend([b"", b"", 1, ""])
    except RuntimeError as exc:
        raise HTTPException(503, "请先配置 EZ_PROVIDER_SECRET_KEY") from exc
    if requested_keys or req.clear_payg or req.clear_token_plan:
        fields.append("status=?")
        values.append("unverified")
    if requested_keys:
        # A replacement key may belong to a grandfathered account. Clear
        # capability-specific refusals so the new credential can be tested.
        fields.append("config_json=?")
        values.append("{}")
    if not fields:
        return {"ok": True, "connection": _provider_public_connection(row)}
    fields.append("updated_at=?")
    values.extend([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), connection_id])
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute(f"UPDATE provider_connections SET {', '.join(fields)} WHERE id=? AND user_id=?", values + [_user_id(current_user)])
        conn.commit()
    finally:
        conn.close()
    row = _provider_conn_row(connection_id, current_user)
    test = _provider_test_connection(row)
    return {"ok": True, "connection": _provider_public_connection(_provider_conn_row(connection_id, current_user)), "test": test}


@app.post("/api/me/provider-connections/{connection_id}/test")
def api_provider_connection_test(connection_id: str, current_user: dict = Depends(require_interactive_user)):
    row = _provider_conn_row(connection_id, current_user)
    return {"ok": True, "connection": _provider_public_connection(_provider_conn_row(connection_id, current_user)), "test": _provider_test_connection(row)}


@app.get("/api/me/provider-connections/{connection_id}/capabilities")
def api_provider_connection_capabilities(connection_id: str, current_user: dict = Depends(require_interactive_user)):
    _provider_conn_row(connection_id, current_user)
    return {"ok": True, "capabilities": [minimax_manifest()]}


@app.get("/api/me/provider-connections/{connection_id}/usage")
def api_provider_connection_usage(connection_id: str, current_user: dict = Depends(require_interactive_user)):
    row = _provider_conn_row(connection_id, current_user)
    remote_by_auth_mode: dict[str, dict] = {}
    for auth_mode in configured_provider_key_modes(row):
        try:
            remote_by_auth_mode[auth_mode] = _provider_adapter_for_row(row, auth_mode).quota_probe()
        except HTTPException as exc:
            remote_by_auth_mode[auth_mode] = {"status": "unknown", "source": "local", "message": str(exc.detail), "provider_error": "connection_invalid"}
    primary_mode = select_minimax_auth_mode("", row)
    remote = remote_by_auth_mode.get(primary_mode or "") or {"status": "unknown", "source": "none", "message": "未配置可用的 API Key"}
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        totals = conn.execute(
            """SELECT state, COUNT(*) AS count FROM cloud_jobs
               WHERE user_id=? AND connection_id=? GROUP BY state""",
            (_user_id(current_user), connection_id),
        ).fetchall()
        by_capability = conn.execute(
            """SELECT COALESCE(c.capability,'unknown') AS capability, COUNT(*) AS count,
                      SUM(CASE WHEN j.state='done' THEN 1 ELSE 0 END) AS done,
                      SUM(CASE WHEN j.state='error' THEN 1 ELSE 0 END) AS error
               FROM cloud_jobs j LEFT JOIN generation_cards c ON c.id=j.card_id
               WHERE j.user_id=? AND j.connection_id=? GROUP BY COALESCE(c.capability,'unknown')""",
            (_user_id(current_user), connection_id),
        ).fetchall()
    finally:
        conn.close()
    state_counts = {item["state"]: int(item["count"] or 0) for item in totals}
    return {
        "ok": True,
        "remote": remote,
        "remote_by_auth_mode": remote_by_auth_mode,
        "auth_modes": configured_provider_key_modes(row),
        "local": {
            "total": sum(state_counts.values()), "done": state_counts.get("done", 0),
            "error": state_counts.get("error", 0),
            "active": sum(count for state, count in state_counts.items() if state not in {"done", "error"}),
            "by_capability": [{"capability": item["capability"], "total": int(item["count"] or 0), "done": int(item["done"] or 0), "error": int(item["error"] or 0)} for item in by_capability],
        },
        "billing_url": "https://platform.minimaxi.com/",
    }


@app.delete("/api/me/provider-connections/{connection_id}")
def api_provider_connection_delete(connection_id: str, current_user: dict = Depends(require_interactive_user)):
    row = _provider_conn_row(connection_id, current_user)
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute("DELETE FROM generation_cards WHERE connection_id=? AND user_id=?", (connection_id, _user_id(current_user)))
        conn.execute("DELETE FROM provider_assets WHERE connection_id=? AND user_id=?", (connection_id, _user_id(current_user)))
        conn.execute("DELETE FROM provider_connections WHERE id=? AND user_id=?", (connection_id, _user_id(current_user)))
        conn.commit()
    finally:
        conn.close()
    _provider_audit(_user_id(current_user), "provider_connection.deleted", connection_id=connection_id, details={"provider": row["provider_type"]})
    return {"ok": True, "deleted": True}


@app.get("/api/me/generation-cards")
def api_provider_cards(current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        rows = conn.execute(
            "SELECT c.*, p.display_name AS connection_name, p.status AS connection_status, p.provider_type AS connection_provider_type, p.auth_mode AS connection_auth_mode, p.region AS connection_region, p.config_json AS connection_config_json, p.secret_ciphertext AS connection_secret_ciphertext, p.payg_secret_ciphertext AS connection_payg_secret_ciphertext, p.token_plan_secret_ciphertext AS connection_token_plan_secret_ciphertext FROM generation_cards c JOIN provider_connections p ON p.id=c.connection_id WHERE c.user_id=? ORDER BY c.sort_order, datetime(c.updated_at) DESC",
            (_user_id(current_user),),
        ).fetchall()
        items = []
        for row in rows:
            connection_row = {
                "provider_type": row["connection_provider_type"],
                "auth_mode": row["connection_auth_mode"],
                "secret_ciphertext": row["connection_secret_ciphertext"],
                "payg_secret_ciphertext": row["connection_payg_secret_ciphertext"],
                "token_plan_secret_ciphertext": row["connection_token_plan_secret_ciphertext"],
                "config_json": row["connection_config_json"],
            }
            selected_mode = select_minimax_auth_mode(row["capability"], connection_row)
            available = bool(selected_mode)
            availability_reason = ""
            denial = _provider_capability_denial(connection_row, row["capability"])
            if denial:
                available = False
                availability_reason = str(denial.get("message") or "当前账号未获该 API 能力")
            if not available:
                availability_reason = availability_reason or ("需要普通 API Key" if row["capability"] == "multimodal_video" else "当前接入点的 Key 类型不支持此任务")
            item = {
                "id": row["id"], "user_id": row["user_id"], "access_point_id": row["access_point_id"],
                "connection_id": row["connection_id"], "provider": row["provider_type"], "model": row["model"],
                "capability": row["capability"], "media_type": row["media_type"], "display_name": row["display_name"],
                "manifest_version": row["manifest_version"], "schema": _json_loads_safe(row["schema_json"], {}),
                "executor": _json_loads_safe(row["executor_json"], {}), "enabled": bool(row["enabled"]),
                "available": available, "availability_reason": availability_reason, "auth_mode": selected_mode or "",
                "is_new": bool(row["is_new"]), "connection_name": row["connection_name"], "connection_status": row["connection_status"],
                "connection_auth_mode": row["connection_auth_mode"], "connection_region": row["connection_region"],
            }
            items.append(item)
        return {"ok": True, "items": items}
    finally:
        conn.close()


@app.post("/api/me/generation-cards")
def api_provider_card_create(req: GenerationCardCreateRequest, current_user: dict = Depends(require_interactive_user)):
    conn_row = _provider_conn_row(req.connection_id, current_user)
    requested_model = normalize_minimax_music_model(req.model)
    spec = minimax_card_spec(requested_model)
    if not spec:
        raise HTTPException(400, "不支持的 MiniMax 模型")
    denial = _provider_capability_denial(conn_row, spec["capability"])
    if denial:
        raise HTTPException(409, str(denial.get("message") or "当前账号未获该 API 能力"))
    selected_mode = select_minimax_auth_mode(spec["capability"], conn_row)
    if not selected_mode:
        if spec["capability"] == "multimodal_video":
            raise HTTPException(409, "MiniMax H3 只支持普通 API Key，请在该接入点填写普通 API Key")
        raise HTTPException(409, f"当前接入点的 Key 类型不能启用 {spec['display_name']}")
    manifest = minimax_manifest()
    user_id = _user_id(current_user)
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        existing = conn.execute(
            "SELECT id, enabled FROM generation_cards WHERE user_id=? AND connection_id=? AND model=? ORDER BY datetime(updated_at) DESC LIMIT 1",
            (user_id, req.connection_id, requested_model),
        ).fetchone()
        if existing:
            if not existing["enabled"]:
                conn.execute("UPDATE generation_cards SET enabled=1,updated_at=? WHERE id=?", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), existing["id"]))
                conn.commit()
            return {"ok": True, "card_id": existing["id"], "existing": True, "auth_mode": selected_mode}
    finally:
        conn.close()
    card_id = create_provider_id("card")
    executor_id = f"api:{req.connection_id}:{requested_model}"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    display = req.display_name.strip() or f"{spec['display_name']} · {conn_row['display_name']}"
    conn = sqlite3.connect(AUTH_DB)
    try:
        ensure_provider_tables(conn)
        conn.execute(
            """INSERT INTO generation_cards
               (id,user_id,access_point_id,connection_id,provider_type,model,capability,media_type,display_name,manifest_version,schema_json,executor_json,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (card_id, user_id, f"api:{req.connection_id}", req.connection_id, "minimax", requested_model, spec["capability"], spec["media_type"], display, manifest["manifest_version"], _json_dumps_compact(spec["fields"]), _json_dumps_compact({"id": executor_id, "type": "cloud_api", "provider": "minimax", "model": requested_model, "capability": spec["capability"], "auth_mode": selected_mode}), now, now),
        )
        conn.commit()
    finally:
        conn.close()
    _provider_audit(_user_id(current_user), "generation_card.enabled", connection_id=req.connection_id, card_id=card_id, details={"model": requested_model})
    return {"ok": True, "card_id": card_id}


@app.patch("/api/me/generation-cards/{card_id}")
def api_provider_card_update(card_id: str, req: GenerationCardPatchRequest, current_user: dict = Depends(require_interactive_user)):
    row = _provider_card_row(card_id, current_user)
    if req.enabled:
        conn_row = _provider_conn_row(row["connection_id"], current_user)
        denial = _provider_capability_denial(conn_row, row["capability"])
        if denial:
            raise HTTPException(409, str(denial.get("message") or "当前账号未获该 API 能力"))
        if not select_minimax_auth_mode(row["capability"], conn_row):
            if row["capability"] == "multimodal_video":
                raise HTTPException(409, "MiniMax H3 需要普通 API Key（按量计费），Token Plan/原 Coding Plan 暂不支持")
            raise HTTPException(409, "当前接入点的 Key 类型不能启用此卡片")
    updates: list[str] = []
    values: list[Any] = []
    if req.display_name is not None:
        updates.append("display_name=?")
        values.append(req.display_name.strip())
    if req.enabled is not None:
        updates.append("enabled=?")
        values.append(1 if req.enabled else 0)
    if updates:
        updates.append("updated_at=?")
        values.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        conn = sqlite3.connect(AUTH_DB)
        try:
            conn.execute(f"UPDATE generation_cards SET {', '.join(updates)} WHERE id=? AND user_id=?", values + [card_id, _user_id(current_user)])
            conn.commit()
        finally:
            conn.close()
    if req.enabled is not None:
        _provider_audit(
            _user_id(current_user),
            "generation_card.enabled" if req.enabled else "generation_card.disabled",
            connection_id=row["connection_id"],
            card_id=card_id,
            details={"model": row["model"]},
        )
    return {"ok": True}


@app.delete("/api/me/generation-cards/{card_id}")
def api_provider_card_delete(card_id: str, current_user: dict = Depends(require_interactive_user)):
    row = _provider_card_row(card_id, current_user)
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute("DELETE FROM generation_cards WHERE id=? AND user_id=?", (card_id, _user_id(current_user)))
        conn.commit()
    finally:
        conn.close()
    _provider_audit(_user_id(current_user), "generation_card.disabled", connection_id=row["connection_id"], card_id=card_id)
    return {"ok": True, "deleted": True}


@app.get("/api/generation-cards")
def api_generation_cards(current_user: dict = Depends(require_interactive_user)):
    # Phase 1 returns cloud cards; local workflows remain on /api/workflows and
    # are merged by the frontend only after the executor contract is stable.
    # The management endpoint keeps incompatible legacy cards visible so the
    # user can understand and replace them; the generation picker must not
    # expose a card whose connection cannot satisfy its credential family.
    payload = api_provider_cards(current_user)
    payload["items"] = [item for item in payload["items"] if item.get("enabled") is not False and item.get("available") is not False]
    return payload


def _cloud_job_public(row: sqlite3.Row | dict) -> dict:
    request = _json_loads_safe(row["request_json"], {})
    media_type = str(request.get("media_type") or "video")
    capability = str(request.get("capability") or "image_to_video")
    workflow_types = {"video": "云端视频", "image": "云端图片", "audio": "云端语音"}
    workflow_type = "云端音乐" if capability == "text_to_music" else workflow_types.get(media_type, "云端生成")
    workflow_names = {
        "image_to_video": "MiniMax Hailuo 2.3 · 图生视频",
        "multimodal_video": "MiniMax H3 · 多模态视频",
        "text_to_image": "MiniMax Image 01 · 图片生成",
        "text_to_speech": "MiniMax Speech 2.8 HD · 语音合成",
        "text_to_music": "MiniMax Music 3.0 · 音乐生成",
    }
    state = str(row["state"] or "")
    state_messages = {
        "queued": "云端任务排队中，尚未提交到 MiniMax",
        "paused": "云端任务已暂停，尚未提交到 MiniMax",
        "submitting": "正在提交到 MiniMax",
        "generating": "云端任务执行中",
        "downloading": "正在保存云端结果",
    }
    result_path = row["result_path"] or ""
    return {
        "id": row["id"], "job_id": row["id"], "status": row["state"], "state": row["state"],
        "workflow": f"__cloud_minimax_{capability}__", "workflow_name": workflow_names.get(capability, "MiniMax 云端生成"),
        "workflow_type": workflow_type, "media_type": media_type, "capability": capability,
        "card_id": row["card_id"], "executor_id": row["executor_id"], "executor_type": "cloud_api",
        "provider": "minimax", "provider_task_id": row["provider_task_id"] or "", "provider_status": row["provider_status"] or "",
        "auth_mode": request.get("auth_mode") or "",
        "message": row["error_message"] or state_messages.get(state, ""),
        "error_code": row["error_code"] or "", "prompt_preview": _history_prompt_preview(request.get("prompt", "")),
        "created_at": row["created_at"], "updated_at": row["updated_at"],
        # /api/jobs is consumed by PollManager as well as older clients. Keep
        # filename for compatibility and expose image as the canonical result.
        "image": result_path, "filename": result_path, "thumb": "",
        "estimated_cost": _json_loads_safe(row["estimate_json"], {}).get("amount"),
    }


@app.post("/api/me/generation-cards/{card_id}/estimate")
def api_provider_card_estimate(card_id: str, body: dict, current_user: dict = Depends(require_interactive_user)):
    card = _provider_card_row(card_id, current_user)
    conn_row = _provider_conn_row(card["connection_id"], current_user)
    probe = _provider_test_connection(conn_row)
    estimate_id = create_provider_id("estimate")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    status = str((probe.get("probe") or {}).get("status") or probe.get("status") or "unknown")
    conn = sqlite3.connect(AUTH_DB)
    try:
        ensure_provider_tables(conn)
        conn.execute(
            "INSERT INTO provider_cost_estimates(id,user_id,connection_id,card_id,request_json,amount,currency,status,provider_response_json,expires_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (estimate_id, _user_id(current_user), card["connection_id"], card_id, _json_dumps_compact(body or {}), None, "", status, _json_dumps_compact(probe), "", now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "estimate": {"id": estimate_id, "status": status, "amount": None, "currency": "", "message": "额度查询仅作提示，仍可提交任务"}}


@app.post("/api/generations")
def api_cloud_generation(req: CloudGenerationRequest, current_user: dict = Depends(require_interactive_user)):
    card = _provider_card_row(req.card_id, current_user)
    if not card["enabled"]:
        raise HTTPException(409, "API 卡片已停用")
    conn_row = _provider_conn_row(card["connection_id"], current_user)
    if not conn_row["asset_consent_at"]:
        raise HTTPException(409, "首次使用 API 前请确认参考素材会发送到 MiniMax")
    inputs = dict(req.inputs or {})
    prompt = str(inputs.get("prompt") or "").strip()
    asset_id = str(inputs.get("reference_asset_id") or "").strip()
    capability = str(card["capability"] or "")
    media_type = str(card["media_type"] or "")
    denial = _provider_capability_denial(conn_row, capability)
    if denial:
        raise HTTPException(409, str(denial.get("message") or "当前账号未获该 API 能力"))
    auth_mode = select_minimax_auth_mode(capability, conn_row)
    if not auth_mode:
        if capability == "multimodal_video":
            raise HTTPException(409, "MiniMax H3 需要普通 API Key（按量计费），Token Plan/原 Coding Plan 暂不支持")
        raise HTTPException(409, "当前卡片没有可用的 MiniMax API Key")
    if not prompt:
        raise HTTPException(400, "请输入生成内容")
    if capability == "image_to_video" and not asset_id:
        raise HTTPException(400, "MiniMax 图生视频需要一张参考图片")
    asset = None
    if asset_id:
        asset = _get_user_asset(asset_id, current_user)
        if asset["kind"] != "image":
            raise HTTPException(400, "参考素材必须是图片")
        image_path = _resolve_input_image_path(asset["filename"])
        if not image_path or not os.path.isfile(image_path):
            raise HTTPException(400, "参考图片运行副本不存在，请重新上传")
    h3_assets: list[dict[str, str]] = []
    video_mode = str(inputs.get("video_mode") or "text").strip()
    if capability == "multimodal_video":
        if video_mode not in {"text", "first_frame", "first_last", "reference"}:
            raise HTTPException(400, "不支持的 H3 视频输入模式")
        raw_assets = inputs.get("reference_assets") if isinstance(inputs.get("reference_assets"), dict) else {}
        role_kinds = {
            "first_frame": "image", "last_frame": "image", "reference_image": "image",
            "reference_video": "video", "reference_audio": "audio",
        }
        allowed_roles = {
            "text": set(),
            "first_frame": {"first_frame"},
            "first_last": {"first_frame", "last_frame"},
            "reference": {"reference_image", "reference_video", "reference_audio"},
        }[video_mode]
        supplied_roles = {role for role, value in raw_assets.items() if role in role_kinds and str(value or "").strip()}
        if supplied_roles - allowed_roles:
            raise HTTPException(400, "H3 首尾帧与多模态参考素材不能混用")
        if video_mode == "first_frame" and "first_frame" not in supplied_roles:
            raise HTTPException(400, "H3 首帧模式需要一张首帧图片")
        if video_mode == "first_last" and not {"first_frame", "last_frame"} <= supplied_roles:
            raise HTTPException(400, "H3 首尾帧模式需要首帧和尾帧图片")
        if video_mode == "reference" and not supplied_roles:
            raise HTTPException(400, "H3 多模态参考模式至少需要一种参考素材")
        for role in sorted(supplied_roles):
            ref_asset = _get_user_asset(str(raw_assets[role]), current_user)
            if ref_asset["kind"] != role_kinds[role]:
                raise HTTPException(400, f"{role} 素材类型不匹配")
            ref_path = _resolve_input_image_path(ref_asset["filename"])
            if not ref_path or not os.path.isfile(ref_path):
                raise HTTPException(400, "H3 参考素材运行副本不存在，请重新上传")
            h3_assets.append({
                "asset_id": ref_asset["id"], "filename": ref_asset["filename"],
                "media_type": ref_asset["media_type"], "kind": ref_asset["kind"], "role": role,
            })
    duration = int(inputs.get("duration") or (5 if capability == "multimodal_video" else 6))
    resolution = str(inputs.get("resolution") or "768P")
    ratio = str(inputs.get("ratio") or ("16:9" if video_mode == "text" else "adaptive"))
    if capability == "multimodal_video":
        if duration not in range(4, 16):
            raise HTTPException(400, "H3 时长必须是 4–15 秒")
        if resolution not in {"768P", "2K"}:
            raise HTTPException(400, "H3 分辨率仅支持 768P 或 2K")
        if video_mode in {"first_frame", "first_last"}:
            ratio = "adaptive"
        elif video_mode == "text" and ratio == "adaptive":
            raise HTTPException(400, "H3 文生视频需要选择明确的画面比例")
    lyrics = str(inputs.get("lyrics") or "").strip()
    lyrics_optimizer = bool(inputs.get("lyrics_optimizer", True))
    is_instrumental = bool(inputs.get("is_instrumental", False))
    if capability == "text_to_music" and not is_instrumental and not lyrics and not lyrics_optimizer:
        raise HTTPException(400, "请填写歌词，或启用自动作词")
    client_request_id = (req.client_request_id or str(uuid.uuid4())).strip()
    job_id = create_provider_id("cloudjob")
    request_json = {
        "prompt": prompt,
        "reference_asset_id": asset_id,
        "reference_filename": asset["filename"] if asset else "",
        "reference_media_type": asset["media_type"] if asset else "",
        "reference_assets": h3_assets,
        "model": str(card["model"] or MINIMAX_MODELS[0]),
        "capability": capability,
        "media_type": media_type,
        "auth_mode": auth_mode,
        "video_mode": video_mode,
        "duration": duration,
        "resolution": resolution,
        "ratio": ratio,
        "aspect_ratio": str(inputs.get("aspect_ratio") or "1:1"),
        "voice_id": str(inputs.get("voice_id") or "male-qn-qingse"),
        "emotion": str(inputs.get("emotion") or "neutral"),
        "speed": float(inputs.get("speed") or 1.0),
        "lyrics": lyrics,
        "lyrics_optimizer": lyrics_optimizer,
        "is_instrumental": is_instrumental,
    }
    estimate = dict(req.cost_confirmation or {})
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        existing = conn.execute(
            "SELECT * FROM cloud_jobs WHERE user_id=? AND connection_id=? AND client_request_id=?",
            (_user_id(current_user), card["connection_id"], client_request_id),
        ).fetchone()
        if existing:
            return {"ok": True, "job": _cloud_job_public(existing), "replayed": True}
        executor = _json_loads_safe(card["executor_json"], {})
        executor_id = str(executor.get("id") or f"api:{card['connection_id']}:{card['model']}")
        conn.execute(
            """INSERT INTO cloud_jobs
               (id,user_id,connection_id,card_id,executor_id,client_request_id,state,request_json,estimate_json,next_poll_at,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (job_id, _user_id(current_user), card["connection_id"], card["id"], executor_id, client_request_id, "queued", _json_dumps_compact(request_json), _json_dumps_compact(estimate), now, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM cloud_jobs WHERE id=?", (job_id,)).fetchone()
    finally:
        conn.close()
    _provider_audit(_user_id(current_user), "cloud_job.submitted", connection_id=card["connection_id"], card_id=card["id"], job_id=job_id, details={"client_request_id": client_request_id})
    return {"ok": True, "job": _cloud_job_public(row)}


@app.get("/api/me/cloud-jobs")
def api_cloud_jobs(limit: int = 50, current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        rows = conn.execute("SELECT * FROM cloud_jobs WHERE user_id=? ORDER BY datetime(created_at) DESC LIMIT ?", (_user_id(current_user), max(1, min(int(limit or 50), 200)))).fetchall()
        return {"ok": True, "items": [_cloud_job_public(row) for row in rows]}
    finally:
        conn.close()


@app.get("/api/me/cloud-jobs/{job_id}")
def api_cloud_job(job_id: str, current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        row = conn.execute("SELECT * FROM cloud_jobs WHERE id=? AND user_id=?", (job_id, _user_id(current_user))).fetchone()
        if not row:
            raise HTTPException(404, "云端任务不存在")
        return {"ok": True, "job": _cloud_job_public(row)}
    finally:
        conn.close()


def _cloud_job_control_row(conn: sqlite3.Connection, job_id: str, user_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM cloud_jobs WHERE id=? AND user_id=?",
        (job_id, user_id),
    ).fetchone()
    if not row:
        raise HTTPException(404, "云端任务不存在")
    return row


@app.post("/api/me/cloud-jobs/{job_id}/pause")
def api_cloud_job_pause(job_id: str, current_user: dict = Depends(require_interactive_user)):
    """Pause a queued cloud job before the worker leases or submits it."""
    user_id = _user_id(current_user)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(AUTH_DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = _cloud_job_control_row(conn, job_id, user_id)
        state = str(row["state"] or "")
        if state == "paused":
            result = row
        elif state != "queued":
            raise HTTPException(409, "只有尚未提交的云端排队任务可以暂停")
        elif row["provider_task_id"] or row["lease_owner"]:
            raise HTTPException(409, "云端任务已被 Worker 接管，无法再暂停")
        else:
            updated = conn.execute(
                """UPDATE cloud_jobs
                   SET state='paused', provider_status='paused', next_poll_at='',
                       lease_owner='', lease_until='', updated_at=?
                   WHERE id=? AND user_id=? AND state='queued'
                     AND COALESCE(provider_task_id,'')=''
                     AND COALESCE(lease_owner,'')=''""",
                (now, job_id, user_id),
            )
            if updated.rowcount != 1:
                raise HTTPException(409, "云端任务状态已变化，请刷新后重试")
            conn.commit()
            result = _cloud_job_control_row(conn, job_id, user_id)
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    _provider_audit(user_id, "cloud_job.paused", job_id=job_id, details={"state": result["state"]})
    return {"ok": True, "job": _cloud_job_public(result)}


@app.post("/api/me/cloud-jobs/{job_id}/resume")
def api_cloud_job_resume(job_id: str, current_user: dict = Depends(require_interactive_user)):
    """Requeue a paused cloud job without submitting it immediately."""
    user_id = _user_id(current_user)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(AUTH_DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = _cloud_job_control_row(conn, job_id, user_id)
        if str(row["state"] or "") != "paused":
            raise HTTPException(409, "只有已暂停的云端任务可以恢复")
        conn.execute(
            """UPDATE cloud_jobs
               SET state='queued', provider_status='', error_code='', error_message='',
                   next_poll_at=?, lease_owner='', lease_until='', updated_at=?
               WHERE id=? AND user_id=? AND state='paused'""",
            (now, now, job_id, user_id),
        )
        conn.commit()
        result = _cloud_job_control_row(conn, job_id, user_id)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    _provider_audit(user_id, "cloud_job.resumed", job_id=job_id, details={"state": result["state"]})
    return {"ok": True, "job": _cloud_job_public(result)}


@app.post("/api/me/cloud-jobs/{job_id}/retry")
def api_cloud_job_retry(job_id: str, current_user: dict = Depends(require_interactive_user)):
    """Retry a failed cloud job without resubmitting a known remote task."""
    user_id = _user_id(current_user)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(AUTH_DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = _cloud_job_control_row(conn, job_id, user_id)
        if str(row["state"] or "") != "error":
            raise HTTPException(409, "只有失败的云端任务可以重新尝试")
        remote_task_known = bool(str(row["provider_task_id"] or "").strip())
        retry_state = "generating" if remote_task_known else "queued"
        updated = conn.execute(
            """UPDATE cloud_jobs
               SET state=?, provider_status='retrying', error_code='', error_message='',
                   next_poll_at=?, lease_owner='', lease_until='', updated_at=?
               WHERE id=? AND user_id=? AND state='error'""",
            (retry_state, now, now, job_id, user_id),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "云端任务状态已变化，请刷新后重试")
        conn.commit()
        result = _cloud_job_control_row(conn, job_id, user_id)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    _provider_audit(
        user_id,
        "cloud_job.retried",
        job_id=job_id,
        details={"state": result["state"], "remote_task_known": remote_task_known},
    )
    return {"ok": True, "job": _cloud_job_public(result), "remote_task_reused": remote_task_known}


@app.delete("/api/me/cloud-jobs/{job_id}")
def api_cloud_job_delete(job_id: str, current_user: dict = Depends(require_interactive_user)):
    """Cancel/delete a cloud task without losing track of a remote request.

    Queued local jobs are removed directly. Active MiniMax-H3 jobs use the
    provider's DELETE endpoint first; other active providers remain protected
    until their cancellation contract is implemented.
    """
    user_id = _user_id(current_user)
    remote_cancel: tuple[str, str, str] | None = None
    conn = sqlite3.connect(AUTH_DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = _cloud_job_control_row(conn, job_id, user_id)
        state = str(row["state"] or "")
        provider_task_id = str(row["provider_task_id"] or "")
        lease_owner = str(row["lease_owner"] or "")
        active_states = {"submitting", "generating", "downloading"}
        request = _json_loads_safe(row["request_json"], {})
        capability = str(request.get("capability") or "")
        if state in active_states or (provider_task_id and state not in {"done", "error", "cancelled"}):
            if capability != "multimodal_video" or not provider_task_id:
                raise HTTPException(409, "任务已提交到 MiniMax，当前不能删除；请等待远端结果")
            if lease_owner:
                raise HTTPException(409, "任务正在被 Worker 接管，请稍后刷新")
            conn.execute(
                """UPDATE cloud_jobs
                   SET state='cancelling', provider_status='cancelling',
                       lease_owner='', lease_until='', next_poll_at='', updated_at=?
                   WHERE id=? AND user_id=? AND state IN ('submitting','generating','downloading')
                     AND provider_task_id=?""",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), job_id, user_id, provider_task_id),
            )
            conn.commit()
            remote_cancel = (str(row["connection_id"] or ""), provider_task_id, state)
        else:
            if lease_owner:
                raise HTTPException(409, "任务正在被 Worker 接管，请稍后刷新")
            conn.execute("DELETE FROM cloud_jobs WHERE id=? AND user_id=?", (job_id, user_id))
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    if remote_cancel:
        connection_id, provider_task_id, previous_state = remote_cancel
        try:
            connection_row = _provider_conn_row(connection_id, current_user)
            adapter = _provider_adapter_for_row(connection_row)
            remote = adapter.delete_h3_task(provider_task_id)
            action = str(remote.get("action") or remote.get("status") or "")
            if action not in {"cancelled", "deleted"}:
                raise ProviderError("provider_failed", "MiniMax 未确认取消云端任务", provider_response=remote)
        except (ProviderError, HTTPException) as exc:
            error_code = exc.code if isinstance(exc, ProviderError) else "provider_unavailable"
            error_message = exc.message if isinstance(exc, ProviderError) else str(exc.detail)
            restore = sqlite3.connect(AUTH_DB)
            try:
                restore.execute(
                    "UPDATE cloud_jobs SET state=?, provider_status='running', error_code=?, error_message=?, next_poll_at=?, updated_at=? WHERE id=? AND user_id=? AND state='cancelling'",
                    (previous_state, error_code, error_message, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), job_id, user_id),
                )
                restore.commit()
            finally:
                restore.close()
            raise HTTPException(502, error_message) from exc
        _provider_audit(user_id, "cloud_job.remote_cancelled", connection_id=connection_id, job_id=job_id, details={"action": action, "provider_task_id": provider_task_id})
        removed = sqlite3.connect(AUTH_DB)
        try:
            removed.execute("DELETE FROM cloud_jobs WHERE id=? AND user_id=? AND state='cancelling'", (job_id, user_id))
            removed.commit()
        finally:
            removed.close()
        return {"ok": True, "deleted": True, "cancelled_remote": True, "job_id": job_id, "action": action}
    _provider_audit(user_id, "cloud_job.deleted", job_id=job_id, details={"previous_state": state})
    return {"ok": True, "deleted": True, "job_id": job_id}


API_INTERFACE_CATALOG = [
    {
        "name": "接口目录",
        "kind": "list",
        "method": "GET",
        "path": "/api/interfaces",
        "auth": "none",
        "description": "返回可用提交、列表、详情、上传接口说明表。",
        "request": "query: kind=submit|list|detail|upload|control, auth=none|bootstrap|optional|user|admin",
        "response": "ok,total,endpoints[]",
    },
    {
        "name": "版本信息",
        "kind": "detail",
        "method": "GET",
        "path": "/api/version",
        "auth": "none",
        "description": "读取当前项目版本。",
        "request": "none",
        "response": "version",
    },
    {
        "name": "系统状态",
        "kind": "detail",
        "method": "GET",
        "path": "/api/status",
        "auth": "optional",
        "description": "读取队列、实例、运行状态摘要。",
        "request": "query: refresh=true 可强制刷新部分状态",
        "response": "ok,status,nodes,queue 等状态字段",
        "scopes": ["system:read"],
    },
    {
        "name": "Provider 目录",
        "kind": "list",
        "method": "GET",
        "path": "/api/provider-catalog",
        "auth": "none",
        "description": "返回已验证的公开 API Provider 与能力字段。",
        "request": "none",
        "response": "providers[]",
    },
    {
        "name": "云端生成任务",
        "kind": "submit",
        "method": "POST",
        "path": "/api/generations",
        "auth": "user",
        "description": "按用户私有 API 卡片提交 MiniMax 视频、图片或语音任务。",
        "request": "json: card_id, inputs.prompt，以及卡片 schema 声明的参考素材与生成参数",
        "response": "ok,job",
        "scopes": ["workflow:run", "asset:upload"],
    },
    {
        "name": "云端任务列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/me/cloud-jobs",
        "auth": "user",
        "description": "读取当前用户的云端任务与远端错误消息。",
        "request": "query: limit?",
        "response": "ok,items[]",
        "scopes": ["job:read"],
    },
    {
        "name": "暂停云端任务",
        "kind": "control",
        "method": "POST",
        "path": "/api/me/cloud-jobs/{job_id}/pause",
        "auth": "user",
        "description": "暂停尚未被 Worker 接管且尚未提交到 Provider 的云端排队任务。",
        "request": "path: job_id",
        "response": "ok,job",
        "scopes": ["job:control"],
    },
    {
        "name": "恢复云端任务",
        "kind": "control",
        "method": "POST",
        "path": "/api/me/cloud-jobs/{job_id}/resume",
        "auth": "user",
        "description": "恢复已暂停的云端排队任务。",
        "request": "path: job_id",
        "response": "ok,job",
        "scopes": ["job:control"],
    },
    {
        "name": "重试失败的云端任务",
        "kind": "control",
        "method": "POST",
        "path": "/api/me/cloud-jobs/{job_id}/retry",
        "auth": "user",
        "description": "重新处理失败任务；已有 Provider task id 时只继续查询或下载，不重复提交远端生成。",
        "request": "path: job_id",
        "response": "ok,job,remote_task_reused",
        "scopes": ["job:control"],
    },
    {
        "name": "取消或删除云端任务",
        "kind": "control",
        "method": "DELETE",
        "path": "/api/me/cloud-jobs/{job_id}",
        "auth": "user",
        "description": "删除本地未提交任务；H3 远端任务先向 MiniMax 请求取消，确认后再清理本地记录。",
        "request": "path: job_id",
        "response": "ok,deleted,cancelled_remote?,action?",
        "scopes": ["job:control"],
    },
    {
        "name": "工作流列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/workflows",
        "auth": "user",
        "description": "列出当前用户可见的工作流。",
        "request": "none",
        "response": "name,summary,model,field_count,dir,owner_id,shared",
        "scopes": ["workflow:read"],
    },
    {
        "name": "工作流元数据列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/workflows/meta",
        "auth": "optional",
        "description": "读取工作流展示名、类型、标签、排序、共享等元数据。",
        "request": "none",
        "response": "meta",
    },
    {
        "name": "工作流字段说明",
        "kind": "detail",
        "method": "GET",
        "path": "/api/workflows/{name}/fields",
        "auth": "user",
        "description": "读取某个工作流可提交字段，是调用生成接口前的字段契约。",
        "request": "path: name=工作流 json 文件名",
        "response": "summary,model,fields[]",
        "scopes": ["workflow:read"],
    },
    {
        "name": "工作流版本列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/workflows/{name}/versions",
        "auth": "none",
        "description": "列出某个工作流已上传版本和当前激活版本。",
        "request": "path: name=工作流 json 文件名",
        "response": "versions,active_version,base",
    },
    {
        "name": "提交生成任务",
        "kind": "submit",
        "method": "POST",
        "path": "/api/generate",
        "auth": "user",
        "description": "按工作流和字段提交一次生成任务。",
        "request": "json: workflow, fields, seed?, width?, height?, preferred_instance?, preferred_node_id?, prompt_strategy?",
        "response": "job_id,seed,prompt_preview,prompt_strategy",
        "scopes": ["workflow:run"],
        "headers": ["Authorization: Bearer ezk_live_...", "Idempotency-Key: stable-request-id"],
    },
    {
        "name": "任务列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/jobs",
        "auth": "user",
        "description": "列出当前用户可访问的运行中或排队任务。",
        "request": "none",
        "response": "jobs[]",
        "scopes": ["job:read"],
    },
    {
        "name": "任务详情",
        "kind": "detail",
        "method": "GET",
        "path": "/api/jobs/{job_id}",
        "auth": "user",
        "description": "读取单个任务状态、进度、输出等信息。",
        "request": "path: job_id",
        "response": "job",
        "scopes": ["job:read"],
    },
    {
        "name": "重试任务",
        "kind": "control",
        "method": "POST",
        "path": "/api/jobs/{job_id}/retry",
        "auth": "user",
        "description": "用当前工作流默认隐藏字段刷新后重试历史任务。",
        "request": "path: job_id",
        "response": "ok,job_id",
        "scopes": ["job:control", "workflow:run"],
    },
    {
        "name": "标准提示词优化",
        "kind": "submit",
        "method": "POST",
        "path": "/api/prompt/optimize",
        "auth": "user",
        "description": "提交文本到 LLM 做标准提示词或视频脚本优化。",
        "request": "json: prompt, mode?, max_new_tokens?, prompt_context?",
        "response": "optimized_prompt,provider 等字段",
    },
    {
        "name": "策略提示词优化",
        "kind": "submit",
        "method": "POST",
        "path": "/api/prompt/strategy-optimize",
        "auth": "user",
        "description": "按智能优化、小红书封面、产品海报、minimax-h3 视频优化等策略生成最终 prompt。minimax-h3 视频优化遵循官方 T2VA/I2VA/FL2VA/L2VA/Ref2VA 字段结构，并按素材与首尾帧语义分流；creative_profile 可显式选择上游 H3 创作 skill，默认按 brief 自动识别。",
        "request": "json: prompt, strategy?, workflow?, fields?, creative_profile?",
        "response": "final_prompt,negative_prompt,prompt_strategy_*,creative_skill_profile,endpoint_recommendation,recommended_ratio,endpoint_hint",
    },
    {
        "name": "图片反推",
        "kind": "submit",
        "method": "POST",
        "path": "/api/prompt/interrogate",
        "auth": "user",
        "description": "提交已上传图片，返回图片反推提示词或视频脚本基础描述。",
        "request": "json: image, mode?, level?, expert?, expert_team?, prompt_context?",
        "response": "prompt,prompt_zh,structured fields,source_image",
    },
    {
        "name": "语音转文字",
        "kind": "submit",
        "method": "POST",
        "path": "/api/speech/transcribe",
        "auth": "user",
        "description": "上传一段录音，调用 FunASR 常驻服务转写为提示词文本。",
        "request": "multipart/form-data: file",
        "response": "text,language,duration,elapsed,provider,model",
    },
    {
        "name": "WordHunter 语音转文字",
        "kind": "submit",
        "method": "POST",
        "path": "/api/wordhunter/speech/transcribe",
        "auth": "none",
        "description": "给 WordHunter 游戏使用的公开窄口径 ASR；上传短录音，返回转写文本。",
        "request": "multipart/form-data: file, target?",
        "response": "transcript,text,language,duration,elapsed,provider,model",
    },
    {
        "name": "上传图片",
        "kind": "upload",
        "method": "POST",
        "path": "/api/upload-image",
        "auth": "user",
        "description": "上传生成或反推使用的图片素材。",
        "request": "multipart/form-data: file",
        "response": "filename,url",
        "scopes": ["asset:upload"],
    },
    {
        "name": "上传视频",
        "kind": "upload",
        "method": "POST",
        "path": "/api/upload-video",
        "auth": "user",
        "description": "上传视频工作流使用的视频素材。",
        "request": "multipart/form-data: file",
        "response": "filename,url,metadata",
        "scopes": ["asset:upload"],
    },
    {
        "name": "上传音频",
        "kind": "upload",
        "method": "POST",
        "path": "/api/upload-audio",
        "auth": "user",
        "description": "上传音频驱动或音效工作流使用的音频素材。",
        "request": "multipart/form-data: file",
        "response": "filename,url",
        "scopes": ["asset:upload"],
    },
    {
        "name": "历史列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/history",
        "auth": "optional",
        "description": "分页读取可见生成历史；匿名仅公开分享，登录用户为本人任务与公开分享。",
        "request": "query: limit?, offset?, after_id?, status?, scope?, workflow_type?, compact?",
        "response": "ok,total,count,data[]",
        "scopes": ["result:read"],
    },
    {
        "name": "历史摘要",
        "kind": "list",
        "method": "GET",
        "path": "/api/history/summary",
        "auth": "optional",
        "description": "轻量读取可见历史签名和数量，用于轮询是否需要刷新。",
        "request": "query: limit?, offset?, status?, scope?, workflow_type?",
        "response": "ok,total,count,signature",
        "scopes": ["result:read"],
    },
    {
        "name": "生成结果文件",
        "kind": "detail",
        "method": "GET",
        "path": "/api/images/{filename:path}",
        "auth": "optional",
        "description": "读取有权查看的任务结果；匿名仅可读取公开分享记录。",
        "request": "path: filename; query: download?",
        "response": "binary media",
        "scopes": ["result:read"],
    },
    {
        "name": "生成结果缩略图",
        "kind": "detail",
        "method": "GET",
        "path": "/api/thumbs/{filename:path}",
        "auth": "optional",
        "description": "读取有权查看的任务缩略图；匿名仅可读取公开分享记录。",
        "request": "path: filename",
        "response": "image/jpeg",
        "scopes": ["result:read"],
    },
    {
        "name": "API key scope 列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/keys/scopes",
        "auth": "none",
        "description": "读取可分配给 Agent API key 的 scope 及默认值。",
        "request": "none",
        "response": "ok,scopes[]",
    },
    {
        "name": "Agent Skill",
        "kind": "detail",
        "method": "GET",
        "path": "/api/keys/agent-skill",
        "auth": "user",
        "description": "登录用户读取当前版本 Agent Skill 的 JSON 信息；内容不包含任何 API key。",
        "request": "interactive JWT or Cookie + CSRF",
        "response": "ok,skill_name,filename,url,content",
        "scopes": ["interactive_session"],
    },
    {
        "name": "Agent Skill Markdown",
        "kind": "detail",
        "method": "GET",
        "path": "/agent",
        "auth": "none",
        "description": "提供 Agent 直接读取的当前版本 Markdown Skill；不包含任何 API key。",
        "request": "none",
        "response": "text/markdown",
    },
    {
        "name": "创建 Agent 连接",
        "kind": "submit",
        "method": "POST",
        "path": "/api/agent/connections",
        "auth": "user",
        "description": "由浏览器登录会话创建带一次性 bootstrap 片段的 Skill 连接 URL；不会返回主 API key。",
        "request": "json: api_key_id?, name?; interactive JWT or Cookie + CSRF",
        "response": "connect_url,data,warning",
        "scopes": ["interactive_session"],
    },
    {
        "name": "交换 Agent 连接凭证",
        "kind": "submit",
        "method": "POST",
        "path": "/api/agent/exchange",
        "auth": "bootstrap",
        "description": "用 Skill URL fragment 中的一次性 bootstrap token 换取绑定用户的 ezk_agent_ 凭证；只返回一次。",
        "request": "json: bootstrap_token, agent_name?",
        "response": "agent_key,data,warning",
    },
    {
        "name": "Agent 连接列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/agent/connections",
        "auth": "user",
        "description": "读取当前账号的 Agent 连接元数据，不返回任何 bootstrap 或 Agent secret。",
        "request": "interactive JWT or Cookie + CSRF",
        "response": "ok,data[]",
        "scopes": ["interactive_session"],
    },
    {
        "name": "删除 Agent 连接",
        "kind": "control",
        "method": "DELETE",
        "path": "/api/agent/connections/{connection_id}",
        "auth": "user",
        "description": "永久删除 Agent 连接并立即使对应 ezk_agent_ 凭证失效。",
        "request": "path: connection_id",
        "response": "ok,id,deleted",
        "scopes": ["interactive_session"],
    },
    {
        "name": "创建 Agent API key",
        "kind": "submit",
        "method": "POST",
        "path": "/api/keys",
        "auth": "user",
        "description": "由浏览器登录会话创建 API key；原始 key 只在本次响应中返回。",
        "request": "json: name, scopes?, expires_at?; interactive JWT or Cookie + CSRF",
        "response": "key,data,warning",
        "scopes": ["interactive_session"],
    },
    {
        "name": "API key 列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/keys",
        "auth": "user",
        "description": "读取当前账号的 key 元数据，不返回原始 key。",
        "request": "interactive JWT or Cookie + CSRF",
        "response": "ok,data[]",
        "scopes": ["interactive_session"],
    },
    {
        "name": "轮换 API key",
        "kind": "control",
        "method": "POST",
        "path": "/api/keys/{key_id}/rotate",
        "auth": "user",
        "description": "永久删除旧 key 元数据并创建新 key，原始新 key 只返回一次。",
        "request": "path: key_id; json: name?, scopes?, expires_at?",
        "response": "key,data,deleted_key_id",
        "scopes": ["interactive_session"],
    },
    {
        "name": "删除 API key",
        "kind": "control",
        "method": "DELETE",
        "path": "/api/keys/{key_id}",
        "auth": "user",
        "description": "永久删除当前账号的一枚 API key 元数据，并立即使 key 失效。",
        "request": "path: key_id",
        "response": "ok,id,deleted",
        "scopes": ["interactive_session"],
    },
    {
        "name": "工作流预览图列表",
        "kind": "list",
        "method": "GET",
        "path": "/api/workflows/previews",
        "auth": "optional",
        "description": "按工作流返回当前访问者可见的最新预览产物和数量。",
        "request": "none",
        "response": "ok,data[],counts",
    },
    {
        "name": "上传工作流",
        "kind": "upload",
        "method": "POST",
        "path": "/api/workflows/upload",
        "auth": "user",
        "description": "上传新的工作流 JSON。",
        "request": "multipart/form-data: file",
        "response": "ok,name",
    },
    {
        "name": "上传工作流版本",
        "kind": "submit",
        "method": "POST",
        "path": "/api/workflows/{name}/upload-version",
        "auth": "admin",
        "description": "给已有工作流追加一个版本并设为激活版本。",
        "request": "path: name; multipart/form-data: file",
        "response": "ok,version,versions",
    },
    {
        "name": "激活工作流版本",
        "kind": "submit",
        "method": "POST",
        "path": "/api/workflows/{name}/activate-version",
        "auth": "admin",
        "description": "切换某个工作流的激活版本。",
        "request": "path: name; json: version",
        "response": "ok,version",
    },
]


def _api_interface_catalog(base_url: str, kind: str = "", auth: str = "") -> list[dict]:
    requested_kinds = {x.strip().lower() for x in str(kind or "").split(",") if x.strip()}
    requested_auth = {x.strip().lower() for x in str(auth or "").split(",") if x.strip()}
    base = str(base_url or "").rstrip("/")
    endpoints = []
    for item in API_INTERFACE_CATALOG:
        entry = dict(item)
        if requested_kinds and str(entry.get("kind", "")).lower() not in requested_kinds:
            continue
        if requested_auth and str(entry.get("auth", "")).lower() not in requested_auth:
            continue
        entry["url"] = f"{base}{entry['path']}" if base else entry["path"]
        endpoints.append(entry)
    return endpoints


@app.get("/api/interfaces")
def api_interfaces(
    request: Request,
    kind: str = "",
    auth: str = "",
    current_user: dict | None = Depends(get_current_user_optional),
):
    """Return a concise API address catalog for external callers."""
    base_url = _public_base_url(request)
    endpoints = _api_interface_catalog(base_url, kind=kind, auth=auth)
    return {
        "ok": True,
        "base_url": base_url,
        "version": APP_VERSION,
        "viewer_role": str((current_user or {}).get("role") or "anonymous"),
        "filters": {"kind": kind, "auth": auth},
        "total": len(endpoints),
        "endpoints": endpoints,
    }


# ══════════════════════════════════════════════════════════════════════════
#  API: Status & GPU
# ══════════════════════════════════════════════════════════════════════════

def _resource_zone_for_workflow(workflow: str, workflow_type: str = "") -> str:
    """Map a workflow to the user-facing LLM/P/A/V resource zone."""
    type_text = str(workflow_type or _workflow_primary_type(workflow) or "")
    workflow_name = os.path.basename(str(workflow or "")).lower()
    if "视频" in type_text or _is_video_job({"workflow": workflow_name, "workflow_type": type_text}):
        return "V"
    if (
        "音频" in type_text
        or "语音" in type_text
        or workflow_name.startswith(("tts", "audio"))
        or any(token in workflow_name for token in ("voxcpm", "indextts", "higgs_audio", "qwen_tts"))
    ):
        return "A"
    return "P"


def _resource_zone_state(zone: dict) -> tuple[str, str]:
    if zone.get("name") == "LLM" and int(zone.get("queue_running") or 0) > 0:
        return "调用中", "running"
    if int(zone.get("queue_running") or 0) > 0:
        progress = max(0, min(100, int(zone.get("progress") or 0)))
        return (f"{progress}%" if progress else "运行中"), "running"
    if int(zone.get("queue_pending") or 0) > 0:
        return "排队中", "pending"
    if zone.get("name") == "LLM":
        if zone.get("model_loaded"):
            return "已加载", "idle"
        return str(zone.get("llm_state_text") or "未配置"), "off"
    if zone.get("name") == "A" and zone.get("available") and not zone.get("up"):
        return "已释放", "idle"
    if zone.get("resident") and zone.get("available"):
        return "已加载", "idle"
    if zone.get("up") or (zone.get("on_demand") and zone.get("available")):
        return "待机", "idle"
    return ("未配置" if not zone.get("available") else "关闭"), "off"


def _build_resource_zones(instances: list[dict], telemetry: dict | None = None) -> list[dict]:
    """Build live product-level resources without leaking internal routing IDs."""
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    llm_runtime = telemetry.get("llm") if isinstance(telemetry.get("llm"), dict) else {}
    telemetry_nodes = telemetry.get("nodes") if isinstance(telemetry.get("nodes"), dict) else {}
    llm_available = bool(llm_runtime.get("configured"))
    try:
        llm_active_requests = max(0, int(llm_runtime.get("active_requests") or 0))
    except (TypeError, ValueError):
        llm_active_requests = 0
    video_instance_names = {"H3", "FASTH3", "FASTH3V2", "H3ADDGUIDE", "LTX25"}
    audio_instance_names = {"FIREREDTTS3"}
    audio_members = [item for item in instances if str(item.get("name") or "").upper() in audio_instance_names]
    image_members = [
        item for item in instances
        if str(item.get("name") or "").upper() not in video_instance_names | audio_instance_names
    ]
    video_members = [
        item for item in instances
        if str(item.get("name") or "").upper() in video_instance_names
    ]
    zones = {
        "LLM": {
            "name": "LLM", "display_name": "VLM", "label": "VLM", "description": "当前连接的视觉语言模型",
            "available": llm_available, "up": bool(llm_runtime.get("model_loaded")), "resident": bool(llm_runtime.get("model_loaded")),
            "on_demand": False, "queue": 0, "queue_running": llm_active_requests, "queue_pending": 0,
            "progress": 0, "service_count": 1 if llm_available else 0,
            "active_count": 1 if llm_runtime.get("model_loaded") else 0,
            "llm_active_requests": llm_active_requests,
            "profile": str(llm_runtime.get("profile_name") or ""),
            "model": str(llm_runtime.get("model") or ""),
            "endpoint": str(llm_runtime.get("base_url") or ""),
            "llm_state_text": str(llm_runtime.get("state_text") or "未配置"),
            "model_loaded": bool(llm_runtime.get("model_loaded")),
        },
        "P": {
            "name": "P", "label": "图片", "description": "图片生成资源",
            "available": bool(image_members), "up": any(bool(item.get("up")) for item in image_members),
            "resident": False, "on_demand": True, "queue": 0, "queue_running": 0, "queue_pending": 0,
            "progress": 0, "service_count": len(image_members),
            "active_count": sum(1 for item in image_members if item.get("up")),
        },
        "A": {
            "name": "A", "label": "音频", "description": "音频模型按任务启动，空闲自动释放",
            "available": bool(TTS_ON_DEMAND_SERVICES or audio_members), "up": False, "resident": False, "on_demand": True,
            "queue": 0, "queue_running": 0, "queue_pending": 0, "progress": 0,
            "service_count": len(TTS_ON_DEMAND_SERVICES) + len(audio_members), "active_count": 0,
        },
        "V": {
            "name": "V", "label": "视频", "description": "全部文生视频与图生视频工作流",
            "available": bool(instances), "up": any(bool(item.get("up")) for item in video_members),
            "resident": False, "on_demand": True, "queue": 0, "queue_running": 0, "queue_pending": 0,
            "progress": 0, "service_count": max(1, len(video_members)) if instances else 0,
            "active_count": sum(1 for item in video_members if item.get("up")),
        },
    }

    def _node_for_instance(item: dict) -> dict:
        return telemetry_nodes.get(str(item.get("node_id") or item.get("_node_id") or ""), {})

    def _sum_instance_vram(members: list[dict]) -> tuple[int | None, list[str]]:
        total = 0
        owners = []
        found = False
        for member in members:
            name = str(member.get("name") or "")
            node_data = _node_for_instance(member)
            memory = (node_data.get("instance_vram_mb") or {}).get(name)
            if memory is None:
                continue
            found = True
            total += int(memory or 0)
            owners.append(name)
        return (total if found else None), owners

    picture_vram, picture_owners = _sum_instance_vram(image_members)
    video_vram, video_owners = _sum_instance_vram(video_members)
    zones["P"].update({
        "vram_used_mb": picture_vram,
        "vram_scope": "process" if picture_vram is not None else "",
        "vram_source": "nvidia-smi 进程归属" if picture_vram is not None else "",
        "vram_message": "" if picture_vram is not None else "图片实例进程显存未获取",
        "resource_members": [str(item.get("name") or "") for item in image_members],
        "vram_members": picture_owners,
    })
    zones["V"].update({
        "vram_used_mb": video_vram,
        "vram_scope": "process" if video_vram is not None else "",
        "vram_source": "nvidia-smi 进程归属" if video_vram is not None else "",
        "vram_message": "" if video_vram is not None else "视频实例进程显存未获取",
        "resource_members": [str(item.get("name") or "") for item in video_members],
        "vram_members": video_owners,
    })

    llm_vram_values = [
        int(item.get("llm_vram_mb"))
        for item in telemetry_nodes.values()
        if llm_runtime.get("model_loaded") and item.get("llm_vram_mb") is not None
    ]
    zones["LLM"].update({
        "vram_used_mb": sum(llm_vram_values) if llm_vram_values else None,
        "vram_scope": "process" if llm_vram_values else "",
        "vram_source": "nvidia-smi 模型进程匹配" if llm_vram_values else "",
        "vram_message": "" if llm_vram_values else "VLM 进程显存未映射",
        "vram_process_count": sum(len(item.get("llm_pids") or []) for item in telemetry_nodes.values()),
    })

    active_audio_services: list[str] = []
    native_audio_vram, _ = _sum_instance_vram(audio_members)
    audio_vram = native_audio_vram or 0
    audio_vram_found = native_audio_vram is not None
    active_audio_services.extend(str(item.get("name")) for item in audio_members if item.get("up"))
    for node_data in telemetry_nodes.values():
        for service, active in (node_data.get("audio_services") or {}).items():
            if active:
                active_audio_services.append(service)
        for service, memory in (node_data.get("audio_vram_mb") or {}).items():
            audio_vram += int(memory or 0)
            audio_vram_found = True
    zones["A"].update({
        "up": bool(active_audio_services),
        "active_count": len(active_audio_services),
        "active_services": active_audio_services,
        "vram_used_mb": audio_vram if audio_vram_found else None,
        "vram_scope": "process" if audio_vram_found else "",
        "vram_source": "nvidia-smi 进程归属" if audio_vram_found else "",
        "vram_message": "" if audio_vram_found else ("音频服务未占用 GPU 进程" if active_audio_services else "当前无已启动音频服务"),
    })

    for job in jobs.values():
        if str(job.get("status") or "") not in ACTIVE_JOB_STATUSES:
            continue
        zone_name = _resource_zone_for_workflow(
            str(job.get("workflow") or ""), str(job.get("workflow_type") or "")
        )
        zone = zones[zone_name]
        status = str(job.get("status") or "")
        if status in {"queued", "dispatching", "starting_comfyui", "preparing"}:
            zone["queue_pending"] += 1
        else:
            zone["queue_running"] += 1
        zone["progress"] = max(int(zone.get("progress") or 0), _job_progress_pct(job))
        if not zone.get("current_workflow"):
            zone["current_workflow"] = str(job.get("workflow") or "").replace(".json", "")

    physical_counts = {name: {"running": 0, "pending": 0} for name in ("P", "A", "V")}
    for inst in instances:
        instance_name = str(inst.get("name") or "").upper()
        default_zone = "A" if instance_name in audio_instance_names else ("V" if instance_name in video_instance_names else "P")
        workflow = str(inst.get("current_workflow") or "")
        running_zone = _resource_zone_for_workflow(workflow) if workflow else default_zone
        physical_counts[running_zone]["running"] += int(inst.get("queue_running") or 0)
        pending_workflows = inst.get("pending_workflows") if isinstance(inst.get("pending_workflows"), list) else []
        if pending_workflows:
            for pending_workflow in pending_workflows:
                physical_counts[_resource_zone_for_workflow(str(pending_workflow))]["pending"] += 1
        else:
            physical_counts[default_zone]["pending"] += int(inst.get("queue_pending") or 0)

    for zone_name in ("P", "A", "V"):
        zone = zones[zone_name]
        zone["queue_running"] = max(int(zone["queue_running"]), physical_counts[zone_name]["running"])
        zone["queue_pending"] = max(int(zone["queue_pending"]), physical_counts[zone_name]["pending"])
    if int(zones["A"]["queue_running"]) > 0:
        zones["A"]["up"] = True
    zones["V"]["up"] = bool(zones["V"]["up"] or zones["V"]["queue_running"])

    result = []
    for name in ("LLM", "P", "A", "V"):
        zone = zones[name]
        zone["queue"] = int(zone["queue_running"]) + int(zone["queue_pending"])
        zone["state_text"], zone["state"] = _resource_zone_state(zone)
        result.append(zone)
    return result

@app.get("/api/status")
def api_status(
    target_node_id: str = "",
    target_instance: str = "",
    current_user: dict | None = Depends(get_current_user_optional),
):
    _require_api_scopes(current_user or {}, "system:read")
    instances = []
    visible_instances = _sort_instances_for_status(_get_enabled_instances_for_user(current_user))
    node_gpu = _gpu_stats_for_status_node(visible_instances, target_node_id, target_instance)
    for inst in visible_instances:
        node_id = inst.get("_node_id", "")
        name = inst["name"]
        remote_queue = _get_instance_queue_counts(inst["url"])
        is_active = comfyui_up(base_url=inst["url"])
        _finalize_interrupted_instance_jobs(name, is_active, remote_queue=remote_queue)
        grp = _instance_group.get(name, "")
        inst_jobs = _status_jobs_for_instance(name, is_active)
        local_run = len([j for j in inst_jobs if j["status"] in ("dispatching", "starting_comfyui", "submitting", "generating", "downloading")])
        local_pend = len([j for j in inst_jobs if j["status"] in ("queued", "preparing")])
        untracked_remote_ids = _cleanup_untracked_remote_prompts(inst, remote_queue)
        q_run = max(local_run, remote_queue["running"])
        q_pend = max(local_pend, remote_queue["pending"])
        q_size = max(remote_queue["total"], q_run + q_pend)
        current_job = _current_status_job_for_instance(name, is_active)
        remote_untracked_running = bool(untracked_remote_ids) and not current_job
        current_workflow = ""
        current_label = ""
        pending_workflows = []
        if current_job:
            current_workflow = (current_job.get("workflow") or "").replace(".json", "")
            prompt_preview = current_job.get("prompt_preview", "")
            current_label = prompt_preview[:60] if prompt_preview else current_workflow
        for job in inst_jobs:
            if job.get("status") in ("queued", "preparing", "starting_comfyui"):
                pending_workflow = (job.get("workflow") or "").replace(".json", "")
                if pending_workflow:
                    pending_workflows.append(pending_workflow)
        instances.append({
            "name": name,
            "port": inst.get("port"),
            "url": inst["url"],
            "node_id": inst.get("_node_id", ""),
            "node_name": inst.get("_node_name", ""),
            "node_connection": inst.get("_node_connection", "local"),
            "role": "generation",
            "up": is_active,
            "queue": q_size,
            "queue_running": q_run,
            "queue_pending": q_pend,
            "progress": _job_progress_pct(current_job),
            "progress_known": _job_has_live_progress(current_job),
            "remote_untracked_running": remote_untracked_running,
            "remote_running_prompt_ids": untracked_remote_ids or remote_queue.get("running_prompt_ids", []),
            "current_workflow": current_workflow,
            "pending_workflows": pending_workflows,
            "current_prompt": current_label,
            "loaded_group": grp,
            "gpu": node_gpu.get(node_id, _empty_gpu_stats("VRAM 未获取到")),
        })
    resource_zones = _build_resource_zones(
        instances,
        telemetry=_collect_resource_zone_telemetry(instances),
    )
    return {
        "version": APP_VERSION,
        "comfyui": any(i["up"] for i in instances),
        "instances": instances,
        "resource_zones": resource_zones,
        "comfyui_pid": comfyui_pid(),
        "vllm": vllm_running(),
        "workflows": sum(len(glob.glob(os.path.join(d, "**", "*.json"), recursive=True)) for d in _load_wf_dirs()),
        "gpu": get_gpu_stats(),
    }


@app.get("/api/gpu")
def api_gpu(current_user: dict = Depends(get_current_user)):
    return get_gpu_stats()


# ══════════════════════════════════════════════════════════════════════════
#  API: Service management
# ══════════════════════════════════════════════════════════════════════════

@app.post("/api/comfyui/{action}")
def api_comfyui(action: str, current_user: dict = Depends(require_admin)):
    if action == "start":
        results = []
        for inst in _get_enabled_instances():
            node = _get_node_by_id(inst.get("_node_id", ""))
            if node:
                _managed_instance_action(node, inst, "start", reason="api-comfyui")
            else:
                svc = f"comfyui-{inst['name'].lower()}"
                subprocess.run(["systemctl", "--user", "start", svc], capture_output=True, timeout=5, env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus", "XDG_RUNTIME_DIR": "/run/user/1000"})
            results.append(f"{inst['name']} 启动中")
        return {"ok": True, "msg": "; ".join(results)}
    elif action == "stop":
        results = []
        for inst in _get_enabled_instances():
            node = _get_node_by_id(inst.get("_node_id", ""))
            if node:
                _managed_instance_action(node, inst, "stop", reason="api-comfyui")
            else:
                svc = f"comfyui-{inst['name'].lower()}"
                subprocess.run(["systemctl", "--user", "stop", svc], capture_output=True, timeout=5)
            _instance_group[inst["name"]] = ""
            results.append(f"{inst['name']} 已停止")
            _finalize_instance_jobs(inst["name"], "实例已停止")
        _kick_queued_generation_jobs("实例停止后")
        return {"ok": True, "msg": "; ".join(results)}
    raise HTTPException(400)



@app.get("/api/gpu-processes")
def api_gpu_processes(current_user: dict = Depends(require_admin)):
    import subprocess as _sp
    result = []
    try:
        r = _sp.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory,name,process_name",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        for line in r.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 4:
                result.append({"pid": parts[0], "mem_mb": int(parts[1]), "name": parts[2], "process": parts[3]})
    except Exception as e:
        return {"error": str(e), "processes": []}
    known_pids = set()
    for inst in _get_enabled_instances():
        node = _get_node_by_id(inst.get("_node_id", ""))
        if node and node.get("connection") == "local":
            try:
                svc = f"comfyui-{inst['name'].lower()}"
                r2 = _sp.run(["systemctl", "--user", "show", svc, "--property=MainPID"],
                             capture_output=True, text=True, timeout=3)
                pid_val = r2.stdout.strip().split("=")[-1]
                if pid_val and pid_val != "0":
                    known_pids.add(int(pid_val))
            except Exception:
                pass
    skip = {"Xorg", "gnome-shell", "Xwayland"}
    filtered = []
    for p in result:
        if int(p["pid"]) in known_pids or p["name"] in skip:
            continue
        if any(s in p["process"].lower() for s in ["xorg", "gnome", "firefox", "xwayland"]):
            continue
        filtered.append(p)
    return {"processes": filtered, "comfyui_pids": list(known_pids)}

@app.post("/api/gpu-processes/kill")
def api_gpu_kill(req: dict, current_user: dict = Depends(require_admin)):
    import subprocess as _sp
    pid = str(req.get("pid", ""))
    if not pid.isdigit():
        raise HTTPException(400, "Invalid PID")
    try:
        _sp.run(["kill", pid], capture_output=True, timeout=3)
        return {"ok": True, "msg": f"PID {pid} terminated"}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.get("/api/comfyui/status")
def api_comfyui_status(current_user: dict | None = Depends(get_current_user_optional)):
    result = []
    visible_instances = _sort_instances_for_status(_get_enabled_instances_for_user(current_user))
    node_gpu = _gpu_stats_for_status_node(visible_instances)
    for inst in visible_instances:
        name = inst["name"]
        node_id = inst.get("_node_id", "")
        svc = f"comfyui-{name.lower()}"
        is_active = comfyui_up(base_url=inst["url"])
        remote_queue = _get_instance_queue_counts(inst["url"])
        _finalize_interrupted_instance_jobs(name, is_active, remote_queue=remote_queue)
        inst_jobs = _status_jobs_for_instance(name, is_active)
        local_running = len([j for j in inst_jobs if j["status"] in ("generating", "dispatching", "starting_comfyui", "downloading")])
        local_pending = len([j for j in inst_jobs if j["status"] in ("queued", "preparing")])
        queue_running = max(local_running, remote_queue["running"])
        queue_pending = max(local_pending, remote_queue["pending"])
        queue_total = max(remote_queue["total"], queue_running + queue_pending)
        grp = _instance_group.get(name, "")
        current_job = _current_status_job_for_instance(name, is_active)
        untracked_remote_ids = _cleanup_untracked_remote_prompts(inst, remote_queue)
        remote_untracked_running = bool(untracked_remote_ids) and not current_job
        current_label = ""
        current_workflow = ""
        pending_workflows = []
        if current_job:
            workflow_name = (current_job.get("workflow") or "").replace(".json", "")
            current_workflow = workflow_name
            prompt_preview = current_job.get("prompt_preview", "")
            current_label = prompt_preview[:60] if prompt_preview else workflow_name
        for j in inst_jobs:
            if j.get("status") in ("queued", "preparing", "starting_comfyui"):
                wf = (j.get("workflow") or "").replace(".json", "")
                if wf:
                    pending_workflows.append(wf)
        result.append({
            "name": name, "up": is_active, "service": svc,
            "node_id": inst.get("_node_id", ""),
            "node_name": inst.get("_node_name", ""),
            "node_connection": inst.get("_node_connection", "local"),
            "role": "generation",
            "queue": queue_total,
            "queue_running": queue_running, "queue_pending": queue_pending,
            "progress": _job_progress_pct(current_job),
            "progress_known": _job_has_live_progress(current_job),
            "remote_untracked_running": remote_untracked_running,
            "remote_running_prompt_ids": untracked_remote_ids or remote_queue.get("running_prompt_ids", []),
            "current_workflow": current_workflow,
            "pending_workflows": pending_workflows,
            "current_prompt": current_label, "loaded_group": grp,
            "port": inst["url"].split(":")[-1] if ":" in inst["url"] else "",
            "gpu": node_gpu.get(node_id, _empty_gpu_stats("VRAM 未获取到")),
        })
    return {
        "instances": result,
        "resource_zones": _build_resource_zones(
            result,
            telemetry=_collect_resource_zone_telemetry(result),
        ),
    }

@app.post("/api/comfyui/{instance}/{action}")
def api_comfyui_instance(instance: str, action: str, current_user: dict = Depends(require_admin)):
    """Start/stop a single ComfyUI instance (A or B)."""
    inst = next((i for i in _get_enabled_instances() if i["name"].upper() == instance.upper()), None)
    if not inst:
        raise HTTPException(404, f"Instance {instance} not found")
    node = _get_node_by_id(inst.get("_node_id", ""))
    if action == "start":
        if node:
            _managed_instance_action(node, inst, "start", reason="api-comfyui-instance")
        else:
            svc = f"comfyui-{inst['name'].lower()}"
            subprocess.run(["systemctl", "--user", "start", svc], capture_output=True, timeout=5, env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus", "XDG_RUNTIME_DIR": "/run/user/1000"})
        return {"ok": True, "msg": f"{inst['name']} 启动中"}
    elif action == "stop":
        if node:
            _managed_instance_action(node, inst, "stop", reason="api-comfyui-instance")
        else:
            svc = f"comfyui-{inst['name'].lower()}"
            subprocess.run(["systemctl", "--user", "stop", svc], capture_output=True, timeout=5)
        _instance_group[inst["name"]] = ""
        _finalize_instance_jobs(inst["name"], "实例已停止")
        _kick_queued_generation_jobs("实例停止后")
        return {"ok": True, "msg": f"{inst['name']} 已停止"}
    raise HTTPException(400)


@app.post("/api/vllm/{action}")
def api_vllm(action: str, current_user: dict = Depends(require_admin)):
    if not _legacy_vllm_management_enabled():
        raise HTTPException(410, "Legacy vLLM container management is disabled")
    if action == "start":
        start_vllm()
        return {"ok": True, "msg": "已启动"}
    elif action == "stop":
        stop_vllm()
        return {"ok": True, "msg": "已停止"}
    raise HTTPException(400)


# ══════════════════════════════════════════════════════════════════════════
#  API: Workflows
# ══════════════════════════════════════════════════════════════════════════

def _get_workflow_dirs() -> list[str]:
    """Collect workflow directories from all enabled nodes (node-level + instance-level) + legacy dirs."""
    dirs = []
    seen = set()

    def _append_dir(path: str):
        if not path:
            return
        if path in seen:
            return
        seen.add(path)
        dirs.append(path)

    for node in _load_nodes():
        if not node.get("enabled", True):
            continue
        # Node-level workflow_dirs
        for wd in node.get("workflow_dirs", []):
            _append_dir(wd)
        # Instance-level workflow_dirs
        for inst in node.get("instances", []):
            for wd in inst.get("workflow_dirs", []):
                _append_dir(wd)
    # Also include legacy WF_DIRS_FILE dirs
    legacy = _load_wf_dirs()
    for d in legacy:
        _append_dir(d)
    return dirs

@app.post("/api/workflows/sync")
async def api_sync_workflows(current_user: dict = Depends(require_admin)):
    """Manually trigger remote workflow sync."""
    try:
        result = await asyncio.to_thread(sync_remote_workflows)
        return {"ok": True, "data": result}
    except Exception as e:
        raise HTTPException(500, f"同步失败: {e}")


@app.get("/api/workflows")
def api_workflows(current_user: dict | None = Depends(get_current_user_optional)):
    _require_api_scopes(current_user or {}, "workflow:read")
    seen = {}
    meta = _load_wf_meta()
    for d in _get_workflow_dirs():
        for f in glob.glob(os.path.join(d, "**", "*.json"), recursive=True):
            name = os.path.basename(f)
            if name not in seen:
                seen[name] = f
    result = []
    for name in sorted(seen):
        entry = _normalize_wf_meta_entry(name, meta.get(name, {}))
        if not entry.get("enabled", True):
            continue
        if not _can_view_workflow(name, entry, current_user):
            continue
        info = parse_workflow(seen[name])
        result.append({
            "name": name,
            "summary": info["summary"],
            "model": info["model"],
            "field_count": len(info["fields"]),
            "dir": os.path.dirname(seen[name]),
            "owner_id": entry.get("owner_id", ""),
            "shared": bool(entry.get("shared", False)),
        })
    return result


@app.get("/api/workflows/find-closest")
def api_workflow_find_closest(workflow: str = "", wf_id: str = "", wf_tags: str = ""):
    """Find the best current workflow for an old history/job record."""
    meta = _load_wf_meta()
    candidates = {}
    for d in _get_workflow_dirs():
        for f in glob.glob(os.path.join(d, "**", "*.json"), recursive=True):
            name = os.path.basename(f)
            if name not in candidates:
                candidates[name] = f

    if workflow in candidates:
        return {"filename": workflow, "matched_by": "filename", "score": 100}

    try:
        requested_tags = set(json.loads(wf_tags)) if wf_tags else set()
    except Exception:
        requested_tags = set()
    requested_stem = os.path.splitext(os.path.basename(workflow or ""))[0].lower()

    # Workflow files can be retired or renamed while their history cards stay
    # valid.  Keep the alias deliberately narrow: these suffixes describe old
    # packaging variants, rather than being a general fuzzy match that could
    # select a different model family.
    requested_stem_aliases = {requested_stem}
    alias_stem = re.sub(
        r"(?:[_-](?:no[_-]?upscale|without[_-]?upscale))+$",
        "",
        requested_stem,
    )
    if alias_stem and alias_stem != requested_stem:
        requested_stem_aliases.add(alias_stem)

    best_name = ""
    best_score = 0
    best_reason = ""
    for name in candidates:
        entry = meta.get(name, {})
        score = 0
        reason = ""
        if wf_id and entry.get("id") == wf_id:
            return {"filename": name, "matched_by": "wf_id", "score": 100}

        display = str(entry.get("name", "")).lower()
        stem = os.path.splitext(name)[0].lower()
        if stem in requested_stem_aliases:
            score += 90 if stem != requested_stem else 100
            reason = "legacy_name" if stem != requested_stem else "name"
        elif requested_stem and requested_stem in (stem, display):
            score += 60
            reason = "name"
        elif requested_stem and (requested_stem in stem or requested_stem in display):
            score += 35
            reason = "partial_name"

        tags = set(entry.get("tags", []))
        tag_hits = len(tags & requested_tags)
        if tag_hits:
            score += tag_hits * 10
            reason = reason or "tags"

        if score > best_score:
            best_name, best_score, best_reason = name, score, reason

    if best_name and best_score >= 20:
        return {"filename": best_name, "matched_by": best_reason or "score", "score": best_score}
    raise HTTPException(404, "No matching workflow")


@app.get("/api/workflows/{name}/fields")
def api_workflow_fields(name: str, current_user: dict | None = Depends(get_current_user_optional)):
    _require_api_scopes(current_user or {}, "workflow:read")
    entry = _normalize_wf_meta_entry(name, _load_wf_meta().get(name, {}))
    if not _can_view_workflow(name, entry, current_user):
        raise HTTPException(403, "No permission for this workflow")
    path = _resolve_workflow(name, entry)
    if not path:
        raise HTTPException(404)
    return parse_workflow(path, wf_name=name)

@app.get("/api/workflows/{name}/analyze")
def api_workflow_analyze(name: str, current_user: dict | None = Depends(get_current_user_optional)):
    entry = _normalize_wf_meta_entry(name, _load_wf_meta().get(name, {}))
    if not _can_view_workflow(name, entry, current_user):
        raise HTTPException(403, "No permission for this workflow")
    path = _resolve_workflow(name, entry)
    if not path:
        raise HTTPException(404)
    return analyze_workflow(path)



@app.get("/api/workflows/{name}/download")
def api_workflow_download(name: str, current_user: dict | None = Depends(get_current_user_optional)):
    entry = _normalize_wf_meta_entry(name, _load_wf_meta().get(name, {}))
    if not _can_view_workflow(name, entry, current_user):
        raise HTTPException(403, "No permission for this workflow")
    path = _resolve_workflow(name, entry)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, media_type="application/json", filename=name)

@app.get("/api/workflows/{name}/config")
def api_workflow_config_get(name: str, current_user: dict | None = Depends(get_current_user_optional)):
    config = load_wf_config(name)
    if not config:
        raise HTTPException(404)
    return config


@app.put("/api/workflows/{name}/config")
def api_workflow_config_put(name: str, req: dict, current_user: dict = Depends(require_admin)):
    save_wf_config(name, req)
    return {"ok": True}


@app.delete("/api/workflows/{name}/config")
def api_workflow_config_delete(name: str, current_user: dict = Depends(require_admin)):
    _delete_wf_config(name)
    return {"ok": True}


@app.post("/api/workflows/upload")
async def api_workflow_upload(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    name = os.path.basename((file.filename or "").replace("\\", "/"))
    if not name or not name.endswith(".json"):
        raise HTTPException(400, "需要 .json 文件")
    content = await _read_upload_limited(file, _UPLOAD_WORKFLOW_MAX_BYTES, "Workflow")
    try:
        json.loads(content)
    except json.JSONDecodeError as e:
        raise HTTPException(400, f"无效 JSON: {e}")
    upload_dir = os.path.join(WORKFLOW_DIR, "ez-comfy")
    os.makedirs(upload_dir, exist_ok=True)
    dest = os.path.join(upload_dir, name)
    with open(dest, "wb") as f:
        f.write(content)
    meta = _load_wf_meta()
    if name not in meta:
        meta[name] = _mark_workflow_new({
            "name": name.replace(".json", ""),
            "tags": _auto_detect_tags(dest),
            "source": "ez-comfy",
            "source_path": dest,
            "owner_id": _user_id(current_user),
            "shared": False,
            "sort_order": _workflow_front_sort_order(meta),
        })
        _write_wf_meta_entry_to_db(name, meta[name])
        _export_wf_meta_json_from_db()
    else:
        meta[name]["source"] = "ez-comfy"
        meta[name]["source_path"] = dest
        meta[name]["owner_id"] = meta[name].get("owner_id") or _user_id(current_user)
        _mark_workflow_new(meta[name])
        _write_wf_meta_entry_to_db(name, meta[name])
        _export_wf_meta_json_from_db()
    return {"ok": True, "name": name}


# ── Workflow Directory Management ─────────────────────────────────────

@app.get("/api/workflow-dirs")
def api_workflow_dirs(current_user: dict = Depends(require_admin)):
    dirs = _load_wf_dirs()
    result = []
    for d in dirs:
        count = len(glob.glob(os.path.join(d, "**", "*.json"), recursive=True))
        result.append({"path": d, "exists": os.path.isdir(d), "count": count})
    return result


@app.post("/api/workflow-dirs")
def api_workflow_dir_add(req: dict, current_user: dict = Depends(require_admin)):
    d = req.get("path", "").strip()
    if not d:
        raise HTTPException(400, "path is required")
    d = os.path.expanduser(d)
    d = os.path.abspath(d)
    dirs = _load_wf_dirs()
    if d in dirs:
        raise HTTPException(409, "Directory already added")
    os.makedirs(d, exist_ok=True)
    dirs.append(d)
    _save_wf_dirs(dirs)
    return {"ok": True, "path": d}


@app.delete("/api/workflow-dirs")
def api_workflow_dir_remove(path: str, current_user: dict = Depends(require_admin)):
    d = path.strip()
    if not d:
        raise HTTPException(400, "path is required")
    dirs = _load_wf_dirs()
    if d not in dirs:
        raise HTTPException(404, "Directory not found")
    if len(dirs) <= 1:
        raise HTTPException(400, "Cannot remove the last directory")
    dirs.remove(d)
    _save_wf_dirs(dirs)
    return {"ok": True}


# ── Image Upload ────────────────────────────────────────────────────

_UPLOAD_PASSTHROUGH_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
_UPLOAD_NORMALIZE_IMAGE_EXTS = {".tif", ".tiff", ".gif", ".jfif", ".jpe", ".avif", ".heic", ".heif", ""}
_UPLOAD_ALLOWED_IMAGE_EXTS = _UPLOAD_PASSTHROUGH_IMAGE_EXTS | _UPLOAD_NORMALIZE_IMAGE_EXTS
_UPLOAD_ALLOWED_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v"}
_UPLOAD_ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".webm", ".weba"}
_UPLOAD_FORMAT_EXTS = {
    "PNG": {".png"},
    "JPEG": {".jpg", ".jpeg"},
    "WEBP": {".webp"},
    "BMP": {".bmp"},
}
_UPLOAD_SAFE_PASSTHROUGH_MODES = {"RGB", "RGBA", "L", "LA", "P"}
_UPLOAD_IMAGE_MAX_BYTES = int(os.environ.get("EZ_UPLOAD_IMAGE_MAX_BYTES", str(50 * 1024 * 1024)))
_UPLOAD_VIDEO_MAX_BYTES = int(os.environ.get("EZ_UPLOAD_VIDEO_MAX_BYTES", str(512 * 1024 * 1024)))
_UPLOAD_AUDIO_MAX_BYTES = int(os.environ.get("EZ_UPLOAD_AUDIO_MAX_BYTES", str(128 * 1024 * 1024)))
ASR_SERVICE_URL = os.environ.get("EZ_ASR_SERVICE_URL", "http://10.10.10.75:18211/asr/transcribe").strip()
ASR_SERVICE_TIMEOUT = float(os.environ.get("EZ_ASR_SERVICE_TIMEOUT", "45") or 45)
WORDHUNTER_ASR_MAX_SECONDS = float(os.environ.get("EZ_WORDHUNTER_ASR_MAX_SECONDS", "8") or 8)
WORDHUNTER_ASR_MAX_BYTES = int(os.environ.get("EZ_WORDHUNTER_ASR_MAX_BYTES", str(8 * 1024 * 1024)))
WORDHUNTER_ASR_RATE_LIMIT_WINDOW_SEC = int(os.environ.get("EZ_WORDHUNTER_ASR_RATE_LIMIT_WINDOW_SEC", "60") or 60)
WORDHUNTER_ASR_RATE_LIMIT_MAX = int(os.environ.get("EZ_WORDHUNTER_ASR_RATE_LIMIT_MAX", "20") or 20)
WORDHUNTER_ASR_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "EZ_WORDHUNTER_ASR_ALLOWED_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,https://imdjj.cn:1313",
    ).split(",")
    if origin.strip()
]
_wordhunter_asr_attempts: dict[str, list[float]] = {}
_UPLOAD_WORKFLOW_MAX_BYTES = int(os.environ.get("EZ_UPLOAD_WORKFLOW_MAX_BYTES", str(10 * 1024 * 1024)))
_UPLOAD_READ_CHUNK_BYTES = 1024 * 1024


async def _read_upload_limited(file: UploadFile, max_bytes: int, label: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_UPLOAD_READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(413, f"{label} file is too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _register_optional_image_openers() -> None:
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except Exception:
        pass


def _decode_uploaded_image(content: bytes):
    try:
        from PIL import Image, ImageOps
    except Exception as e:
        raise HTTPException(400, f"Image validation unavailable: {e}") from e
    _register_optional_image_openers()
    try:
        with Image.open(BytesIO(content)) as img:
            source_format = str(img.format or "").upper()
            try:
                img.seek(0)
            except Exception:
                pass
            img.load()
            img = ImageOps.exif_transpose(img)
            return img.copy(), source_format
    except Exception as e:
        raise HTTPException(400, f"Invalid image file: {e}") from e


def _png_bytes_from_image(img) -> bytes:
    if img.mode == "P":
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")
    elif img.mode == "LA":
        img = img.convert("RGBA")
    elif img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _normalize_uploaded_image_content(filename: str, content: bytes) -> tuple[str, bytes]:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in _UPLOAD_ALLOWED_IMAGE_EXTS:
        raise HTTPException(400, f"Unsupported image format: {ext}")
    img, source_format = _decode_uploaded_image(content)
    expected_exts = _UPLOAD_FORMAT_EXTS.get(source_format, set())
    can_passthrough = (
        ext in _UPLOAD_PASSTHROUGH_IMAGE_EXTS
        and ext in expected_exts
        and img.mode in _UPLOAD_SAFE_PASSTHROUGH_MODES
    )
    if can_passthrough:
        return ext, content
    return ".png", _png_bytes_from_image(img)


_ASSET_WRITE_LOCK = threading.Lock()


def _asset_media_type(kind: str, filename: str) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if kind == "image":
        return {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp"}.get(ext, "image/*")
    if kind == "video":
        return {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".m4v": "video/x-m4v"}.get(ext, "video/*")
    return {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg"}.get(ext, "audio/*")


def _asset_user_folder(user_id: str) -> str:
    return hashlib.sha256(str(user_id or "anonymous").encode("utf-8")).hexdigest()[:16]


def _asset_tables_ready(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL,
            original_sha256 TEXT NOT NULL, filename TEXT NOT NULL,
            display_name TEXT NOT NULL, media_type TEXT NOT NULL DEFAULT 'application/octet-stream',
            size_bytes INTEGER NOT NULL DEFAULT 0, metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            last_used_at DATETIME DEFAULT (datetime('now','localtime')), deleted_at TEXT DEFAULT '',
            UNIQUE(user_id, kind, original_sha256)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_user_created ON assets(user_id, datetime(created_at) DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_user_kind_created ON assets(user_id, kind, datetime(created_at) DESC)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS asset_aliases (
            asset_id TEXT NOT NULL, alias TEXT NOT NULL,
            created_at DATETIME DEFAULT (datetime('now','localtime')),
            PRIMARY KEY(asset_id, alias)
        )
    """)


def _asset_public_record(row: sqlite3.Row | dict, *, deduplicated: bool = False) -> dict:
    record = {
        "id": row["id"],
        "asset_id": row["id"],
        "kind": row["kind"],
        "filename": row["filename"],
        "name": row["display_name"],
        "media_type": row["media_type"],
        "size_bytes": int(row["size_bytes"] or 0),
        "created_at": row["created_at"] or "",
        "last_used_at": row["last_used_at"] or "",
        "metadata": _json_loads_safe(row["metadata_json"], {}),
        "preview_url": f"/api/assets/{row['id']}/content",
        "content_url": f"/api/assets/{row['id']}/content",
    }
    if deduplicated:
        record["deduplicated"] = True
    return record


def _store_uploaded_asset(
    *,
    kind: str,
    original_filename: str,
    content: bytes,
    current_user: dict,
    metadata: dict | None = None,
) -> dict:
    """Store one user-owned runtime asset and reuse the existing blob on an exact match."""
    if kind not in {"image", "video", "audio"}:
        raise HTTPException(400, "Unsupported asset type")
    user_id = _user_id(current_user) or "anonymous"
    display_name = os.path.basename(original_filename or f"{kind}")[:255] or kind
    ext = os.path.splitext(original_filename or "")[1].lower() or {"image": ".png", "video": ".mp4", "audio": ".wav"}[kind]
    digest = hashlib.sha256(content).hexdigest()
    metadata_json = _json_dumps_compact(metadata or {})
    with _ASSET_WRITE_LOCK:
        conn = sqlite3.connect(AUTH_DB)
        conn.row_factory = sqlite3.Row
        try:
            _asset_tables_ready(conn)
            existing = conn.execute(
                "SELECT * FROM assets WHERE user_id=? AND kind=? AND original_sha256=?",
                (user_id, kind, digest),
            ).fetchone()
            if existing:
                # The asset row is durable metadata, while COMFYUI_INPUT can be
                # rebuilt or cleared independently (including a service restart).
                # Repair a missing runtime replica from the verified same-hash
                # upload instead of returning a filename that no longer exists.
                existing_path = _resolve_input_image_path(existing["filename"])
                if not existing_path:
                    dest = _safe_rel_path(COMFYUI_INPUT, existing["filename"])
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    temp = f"{dest}.uploading-{uuid.uuid4().hex}"
                    try:
                        with open(temp, "wb") as fh:
                            fh.write(content)
                        os.replace(temp, dest)
                    finally:
                        if os.path.exists(temp):
                            os.remove(temp)
                conn.execute(
                    "INSERT OR IGNORE INTO asset_aliases(asset_id, alias) VALUES (?, ?)",
                    (existing["id"], display_name),
                )
                conn.execute("UPDATE assets SET last_used_at=datetime('now','localtime') WHERE id=?", (existing["id"],))
                conn.commit()
                return _asset_public_record(existing, deduplicated=True)

            asset_id = f"asset_{uuid.uuid4().hex}"
            rel_name = f"ez-assets/{_asset_user_folder(user_id)}/{asset_id}{ext}"
            dest = _safe_rel_path(COMFYUI_INPUT, rel_name)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            temp = f"{dest}.uploading-{uuid.uuid4().hex}"
            try:
                with open(temp, "wb") as fh:
                    fh.write(content)
                os.replace(temp, dest)
            finally:
                if os.path.exists(temp):
                    os.remove(temp)
            conn.execute(
                """INSERT INTO assets(id, user_id, kind, original_sha256, filename, display_name, media_type, size_bytes, metadata_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (asset_id, user_id, kind, digest, rel_name, display_name, _asset_media_type(kind, rel_name), len(content), metadata_json),
            )
            conn.execute("INSERT OR IGNORE INTO asset_aliases(asset_id, alias) VALUES (?, ?)", (asset_id, display_name))
            conn.commit()
            row = conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
            return _asset_public_record(row)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(500, "Asset upload failed") from exc
        finally:
            conn.close()


def _get_user_asset(asset_id: str, current_user: dict, *, include_deleted: bool = False) -> sqlite3.Row:
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        _asset_tables_ready(conn)
        query = "SELECT * FROM assets WHERE id=? AND user_id=?"
        values: list[str] = [asset_id, _user_id(current_user) or "anonymous"]
        if not include_deleted:
            query += " AND COALESCE(deleted_at, '')=''"
        row = conn.execute(query, values).fetchone()
        if not row:
            raise HTTPException(404, "Asset not found")
        return row
    finally:
        conn.close()


@app.get("/api/assets")
def api_assets_list(
    kind: str = "",
    q: str = "",
    limit: int = 80,
    current_user: dict = Depends(require_scopes("asset:upload")),
):
    _require_api_scopes(current_user, "asset:upload")
    kind = str(kind or "").strip().lower()
    if kind and kind not in {"image", "video", "audio"}:
        raise HTTPException(400, "Unsupported asset type")
    limit = max(1, min(int(limit or 80), 120))
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        _asset_tables_ready(conn)
        clauses = ["user_id=?", "COALESCE(deleted_at, '')='' "]
        values: list[object] = [_user_id(current_user) or "anonymous"]
        if kind:
            clauses.append("kind=?")
            values.append(kind)
        if q.strip():
            clauses.append("(display_name LIKE ? OR id IN (SELECT asset_id FROM asset_aliases WHERE alias LIKE ?))")
            needle = f"%{q.strip()}%"
            values.extend([needle, needle])
        rows = conn.execute(
            "SELECT * FROM assets WHERE " + " AND ".join(clauses) + " ORDER BY datetime(created_at) DESC, id DESC LIMIT ?",
            [*values, limit],
        ).fetchall()
        return {"ok": True, "items": [_asset_public_record(row) for row in rows]}
    finally:
        conn.close()


@app.get("/api/assets/{asset_id}")
def api_asset_detail(asset_id: str, current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    return {"ok": True, "asset": _asset_public_record(_get_user_asset(asset_id, current_user))}


@app.get("/api/assets/{asset_id}/content")
def api_asset_content(asset_id: str, current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    asset = _get_user_asset(asset_id, current_user)
    path = _resolve_input_image_path(asset["filename"])
    if not path:
        raise HTTPException(404, "Asset file is unavailable")
    return FileResponse(path, media_type=asset["media_type"] or "application/octet-stream", filename=asset["display_name"])


@app.delete("/api/assets/{asset_id}")
def api_asset_delete(asset_id: str, current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    asset = _get_user_asset(asset_id, current_user)
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute("UPDATE assets SET deleted_at=datetime('now','localtime') WHERE id=?", (asset["id"],))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "asset_id": asset["id"]}


@app.post("/api/assets/{asset_id}/restore")
def api_asset_restore(asset_id: str, current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    asset = _get_user_asset(asset_id, current_user, include_deleted=True)
    conn = sqlite3.connect(AUTH_DB)
    try:
        conn.execute("UPDATE assets SET deleted_at='' WHERE id=?", (asset["id"],))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "asset_id": asset["id"]}


@app.post("/api/upload-image")
async def api_upload_image(file: UploadFile = File(...), current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    _check_api_key_rate_limit(current_user, "upload")
    content = await _read_upload_limited(file, _UPLOAD_IMAGE_MAX_BYTES, "Image")
    if not content:
        raise HTTPException(400, "Empty file")
    ext, content = _normalize_uploaded_image_content(file.filename or "", content)
    asset = _store_uploaded_asset(
        kind="image",
        original_filename=os.path.splitext(file.filename or "image")[0] + ext,
        content=content,
        current_user=current_user,
    )
    return {
        "ok": True,
        "filename": asset["filename"],
        "asset_id": asset["asset_id"],
        "deduplicated": bool(asset.get("deduplicated")),
        "path": _resolve_input_image_path(asset["filename"]),  # legacy compatibility only
    }


@app.post("/api/upload-video")
async def api_upload_video(file: UploadFile = File(...), current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    _check_api_key_rate_limit(current_user, "upload")
    content = await _read_upload_limited(file, _UPLOAD_VIDEO_MAX_BYTES, "Video")
    if not content:
        raise HTTPException(400, "Empty file")
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in _UPLOAD_ALLOWED_VIDEO_EXTS:
        raise HTTPException(400, f"Unsupported video format: {ext}")
    asset = _store_uploaded_asset(
        kind="video",
        original_filename=file.filename or f"video{ext}",
        content=content,
        current_user=current_user,
    )
    path = _resolve_input_image_path(asset["filename"])
    return {
        "ok": True,
        "filename": asset["filename"],
        "asset_id": asset["asset_id"],
        "deduplicated": bool(asset.get("deduplicated")),
        "path": path,  # legacy compatibility only
        **_probe_uploaded_video_metadata(path),
    }


def _normalize_uploaded_audio_content(filename: str, content: bytes) -> bytes:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in _UPLOAD_ALLOWED_AUDIO_EXTS:
        raise HTTPException(400, f"Unsupported audio format: {ext}")
    ffmpeg = _project_ffmpeg_bin()
    if not ffmpeg:
        raise HTTPException(500, "ffmpeg is not configured")
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                "pipe:0",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                "pipe:1",
            ],
            input=content,
            capture_output=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as e:
        raise HTTPException(400, "Audio conversion timed out") from e
    except Exception as e:
        raise HTTPException(500, f"Audio conversion failed: {e}") from e
    if result.returncode != 0 or not result.stdout:
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
        raise HTTPException(400, f"Invalid audio file: {detail or 'ffmpeg conversion failed'}")
    return result.stdout


def _transcribe_audio_bytes(content: bytes, filename: str = "speech.wav") -> dict:
    if not ASR_SERVICE_URL:
        raise HTTPException(503, "ASR service is not configured")
    req = urllib.request.Request(
        ASR_SERVICE_URL,
        data=content,
        method="POST",
        headers={
            "Content-Type": "audio/wav",
            "X-Filename": os.path.basename(filename or "speech.wav"),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=ASR_SERVICE_TIMEOUT) as resp:
            raw = resp.read(2 * 1024 * 1024)
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode("utf-8", "ignore").strip()
        raise HTTPException(exc.code or 502, detail or "ASR service rejected audio") from exc
    except Exception as exc:
        raise HTTPException(503, f"ASR service unavailable: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(502, "ASR service returned invalid JSON") from exc
    if status >= 400 or data.get("ok") is False:
        raise HTTPException(status if status >= 400 else 502, data.get("detail") or data.get("error") or "ASR failed")
    text = str(data.get("text") or data.get("transcript") or "").strip()
    return {
        "ok": True,
        "text": text,
        "language": data.get("language", ""),
        "duration": data.get("duration", data.get("duration_s", 0)),
        "elapsed": data.get("elapsed", data.get("elapsed_s", 0)),
        "provider": data.get("provider", "funasr"),
        "model": data.get("model", ""),
    }


def _wordhunter_asr_cors_headers(request: Request) -> dict[str, str]:
    origin = (request.headers.get("origin") or "").strip()
    if not origin:
        return {}
    if "*" not in WORDHUNTER_ASR_ALLOWED_ORIGINS and origin not in WORDHUNTER_ASR_ALLOWED_ORIGINS:
        return {}
    return {
        "Access-Control-Allow-Origin": "*" if "*" in WORDHUNTER_ASR_ALLOWED_ORIGINS else origin,
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Max-Age": "86400",
        "Vary": "Origin",
    }


def _wordhunter_asr_json(request: Request, payload: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=_wordhunter_asr_cors_headers(request))


def _wordhunter_asr_client_key(request: Request) -> str:
    forwarded_for = (request.headers.get("x-forwarded-for") or "").split(",", 1)[0].strip()
    if forwarded_for:
        return forwarded_for
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _check_wordhunter_asr_rate_limit(request: Request) -> None:
    if WORDHUNTER_ASR_RATE_LIMIT_MAX <= 0:
        return
    now = time.time()
    key = _wordhunter_asr_client_key(request)
    cutoff = now - WORDHUNTER_ASR_RATE_LIMIT_WINDOW_SEC
    attempts = [ts for ts in _wordhunter_asr_attempts.get(key, []) if ts >= cutoff]
    if len(attempts) >= WORDHUNTER_ASR_RATE_LIMIT_MAX:
        _wordhunter_asr_attempts[key] = attempts
        raise HTTPException(429, "Too many pronunciation attempts")
    attempts.append(now)
    _wordhunter_asr_attempts[key] = attempts


def _estimate_wav_pcm_duration_seconds(content: bytes) -> float:
    if not content:
        return 0.0
    sample_rate = 16000
    channels = 1
    bits_per_sample = 16
    fmt_idx = content.find(b"fmt ")
    if fmt_idx >= 0 and len(content) >= fmt_idx + 24:
        chunk_size = int.from_bytes(content[fmt_idx + 4:fmt_idx + 8], "little", signed=False)
        fmt_end = min(len(content), fmt_idx + 8 + chunk_size)
        if fmt_end >= fmt_idx + 24:
            channels = max(1, int.from_bytes(content[fmt_idx + 10:fmt_idx + 12], "little", signed=False) or 1)
            sample_rate = max(1, int.from_bytes(content[fmt_idx + 12:fmt_idx + 16], "little", signed=False) or 16000)
            bits_per_sample = max(1, int.from_bytes(content[fmt_idx + 22:fmt_idx + 24], "little", signed=False) or 16)
    data_idx = content.find(b"data")
    data_start = data_idx + 8 if data_idx >= 0 and len(content) >= data_idx + 8 else 44
    pcm_bytes = max(0, len(content) - data_start)
    bytes_per_second = sample_rate * channels * max(1, bits_per_sample // 8)
    return round(pcm_bytes / bytes_per_second, 4) if bytes_per_second else 0.0


@app.post("/api/speech/transcribe")
async def api_speech_transcribe(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    content = await _read_upload_limited(file, _UPLOAD_AUDIO_MAX_BYTES, "Audio")
    if not content:
        raise HTTPException(400, "Empty file")
    wav_content = _normalize_uploaded_audio_content(file.filename or "speech.webm", content)
    started = time.perf_counter()
    result = _transcribe_audio_bytes(wav_content, "speech.wav")
    result["elapsed_proxy_s"] = round(time.perf_counter() - started, 4)
    add_log("info", "speech_asr", f"Speech transcribed by {result.get('provider', 'funasr')}", details=f"user={_user_id(current_user)}")
    return result


@app.options("/api/wordhunter/speech/transcribe")
async def api_wordhunter_speech_transcribe_options(request: Request):
    return Response(status_code=204, headers=_wordhunter_asr_cors_headers(request))


@app.post("/api/wordhunter/speech/transcribe")
async def api_wordhunter_speech_transcribe(
    request: Request,
    file: UploadFile = File(...),
    target: str = Form(""),
):
    try:
        _check_wordhunter_asr_rate_limit(request)
        content = await _read_upload_limited(file, WORDHUNTER_ASR_MAX_BYTES, "Audio")
        if not content:
            raise HTTPException(400, "Empty file")
        wav_content = _normalize_uploaded_audio_content(file.filename or "speech.webm", content)
        duration_s = _estimate_wav_pcm_duration_seconds(wav_content)
        if WORDHUNTER_ASR_MAX_SECONDS > 0 and duration_s > WORDHUNTER_ASR_MAX_SECONDS:
            raise HTTPException(413, "Audio is too long for a pronunciation attempt")
        started = time.perf_counter()
        result = _transcribe_audio_bytes(wav_content, "wordhunter.wav")
        result["elapsed_proxy_s"] = round(time.perf_counter() - started, 4)
        transcript = str(result.get("text") or result.get("transcript") or "").strip()
        add_log("info", "wordhunter_asr", f"WordHunter speech transcribed by {result.get('provider', 'funasr')}")
        return _wordhunter_asr_json(
            request,
            {
                "ok": True,
                "transcript": transcript,
                "text": transcript,
                "target": str(target or "").strip(),
                "language": result.get("language", ""),
                "duration": duration_s,
                "elapsed": result.get("elapsed", 0),
                "elapsed_proxy_s": result.get("elapsed_proxy_s", 0),
                "provider": result.get("provider", "funasr"),
                "model": result.get("model", ""),
            },
        )
    except HTTPException as exc:
        return _wordhunter_asr_json(request, {"ok": False, "detail": exc.detail}, exc.status_code)


@app.post("/api/upload-audio")
async def api_upload_audio(file: UploadFile = File(...), current_user: dict = Depends(require_scopes("asset:upload"))):
    _require_api_scopes(current_user, "asset:upload")
    _check_api_key_rate_limit(current_user, "upload")
    content = await _read_upload_limited(file, _UPLOAD_AUDIO_MAX_BYTES, "Audio")
    if not content:
        raise HTTPException(400, "Empty file")
    content = _normalize_uploaded_audio_content(file.filename or "", content)
    asset = _store_uploaded_asset(
        kind="audio",
        original_filename=os.path.splitext(file.filename or "audio")[0] + ".wav",
        content=content,
        current_user=current_user,
    )
    return {
        "ok": True,
        "filename": asset["filename"],
        "asset_id": asset["asset_id"],
        "deduplicated": bool(asset.get("deduplicated")),
        "path": _resolve_input_image_path(asset["filename"]),  # legacy compatibility only
    }


@app.get("/api/input-image/{filename:path}")
def api_input_image(filename: str, current_user: dict = Depends(get_current_user)):
    safe = filename.replace("\\", "/").lstrip("/")
    path = _resolve_input_image_path(safe)
    if not path:
        raise HTTPException(404)
    ext = os.path.splitext(path)[1].lower()
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp"}.get(ext, "application/octet-stream")
    return FileResponse(path, media_type=media)


@app.get("/api/input-video/{filename:path}")
def api_input_video(filename: str, current_user: dict = Depends(get_current_user)):
    safe = filename.replace("\\", "/").lstrip("/")
    path = _resolve_input_image_path(safe)
    if not path:
        raise HTTPException(404)
    ext = os.path.splitext(path)[1].lower()
    media = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".m4v": "video/x-m4v",
    }.get(ext, "application/octet-stream")
    return FileResponse(path, media_type=media)


@app.get("/api/input-video-metadata/{filename:path}")
def api_input_video_metadata(filename: str, current_user: dict = Depends(get_current_user)):
    safe = filename.replace("\\", "/").lstrip("/")
    path = _resolve_input_image_path(safe)
    if not path:
        raise HTTPException(404)
    return {"ok": True, "filename": safe, **_probe_uploaded_video_metadata(path)}


@app.get("/api/input-audio/{filename:path}")
def api_input_audio(filename: str, current_user: dict = Depends(get_current_user)):
    safe = filename.replace("\\", "/").lstrip("/")
    path = _resolve_input_image_path(safe)
    if not path:
        raise HTTPException(404)
    ext = os.path.splitext(path)[1].lower()
    media = {
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
    }.get(ext, "application/octet-stream")
    return FileResponse(path, media_type=media)


def _resolve_input_image_path(filename: str) -> str:
    safe = filename.replace("\\", "/").lstrip("/")
    input_root = os.path.abspath(COMFYUI_INPUT)
    path = os.path.abspath(os.path.join(input_root, safe))
    if os.path.commonpath([input_root, path]) != input_root:
        raise HTTPException(400, "Invalid image path")
    if os.path.isfile(path):
        return path
    return ""


# ── Workflow Metadata ─────────────────────────────────────────────────

def _load_wf_meta() -> dict:
    try:
        conn = _db_connect()
        rows = conn.execute("SELECT * FROM workflow_meta ORDER BY filename").fetchall()
        conn.close()
        result = {}
        for row in rows:
            entry = _workflow_meta_row_to_entry(row)
            if entry is not None:
                result[row["filename"]] = _refresh_workflow_new_state(row["filename"], entry)
        return result
    except Exception as e:
        add_log("warn", "wf_meta", f"Failed to load workflow_meta table: {e}")
        if os.path.isfile(WF_META_FILE):
            try:
                with open(WF_META_FILE) as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    return {k: _refresh_workflow_new_state(k, v) for k, v in raw.items()}
            except Exception as json_err:
                add_log("warn", "wf_meta", f"Failed to load wf_meta.json fallback: {json_err}")
        return {}

def _save_wf_meta(meta: dict):
    normalized = {k: _refresh_workflow_new_state(k, v) for k, v in meta.items()}
    conn = _db_connect()
    try:
        conn.execute("DELETE FROM workflow_meta")
        for filename, entry in normalized.items():
            _write_wf_meta_entry_to_db(filename, entry, conn=conn)
        conn.commit()
    finally:
        conn.close()
    with open(WF_META_FILE, "w") as f:
        json.dump(normalized, f, ensure_ascii=False, indent=2)


def _load_wf_dirs() -> list[str]:
    if os.path.isfile(WF_DIRS_FILE):
        with open(WF_DIRS_FILE) as f:
            dirs = json.load(f)
        if isinstance(dirs, list) and dirs:
            return dirs
    dirs = [WORKFLOW_DIR]
    os.makedirs(os.path.dirname(WF_DIRS_FILE), exist_ok=True)
    with open(WF_DIRS_FILE, "w") as f:
        json.dump(dirs, f, indent=2)
    return dirs


def _save_wf_dirs(dirs: list[str]):
    os.makedirs(os.path.dirname(WF_DIRS_FILE), exist_ok=True)
    with open(WF_DIRS_FILE, "w") as f:
        json.dump(dirs, f, ensure_ascii=False, indent=2)


def _resolve_workflow(name: str, entry: dict | None = None) -> str | None:
    """Resolve a workflow file by filename, preferring the metadata-pinned source path.

    This avoids reading the wrong file when multiple workflow directories contain the
    same basename (for example local cache plus synced remote copies).
    """
    normalized = _normalize_wf_meta_entry(name, entry or _load_wf_meta().get(name, {}))
    source_path = str(normalized.get("source_path") or "").strip()
    if source_path:
        preferred = os.path.abspath(os.path.expanduser(source_path))
        if os.path.basename(preferred) == name and os.path.isfile(preferred):
            return preferred

    candidates = []
    for d in _get_workflow_dirs():
        p = os.path.join(d, name)
        if os.path.isfile(p):
            candidates.append(os.path.abspath(p))
        candidates.extend(
            os.path.abspath(m)
            for m in glob.glob(os.path.join(d, "**", name), recursive=True)
            if os.path.isfile(m)
        )
    if candidates:
        # Deterministic fallback for names without pinned metadata.
        return sorted(set(candidates))[0]
    return None


def _auto_detect_tags(workflow_path: str) -> list[str]:
    tags = []
    if is_music3_workflow(workflow_path):
        return ["音乐", "音频", "ComfyUI", "MiniMax-Music3"]
    try:
        with open(workflow_path) as f:
            wf = json.load(f)
        has_image_input = False
        class_types = []
        max_width = 0
        max_height = 0
        for nid, node in wf.items():
            if not isinstance(node, dict):
                continue
            cls = node.get("class_type", "")
            class_types.append(str(cls or ""))
            inputs = node.get("inputs", {})
            if cls in ("LoadImage", "LoadImageFromPath"):
                has_image_input = True
            if "image" in inputs and isinstance(inputs["image"], str) and inputs["image"].startswith("http"):
                has_image_input = True
            if "width" in inputs:
                try:
                    max_width = max(max_width, int(inputs["width"]))
                except (TypeError, ValueError):
                    pass
            if "height" in inputs:
                try:
                    max_height = max(max_height, int(inputs["height"]))
                except (TypeError, ValueError):
                    pass
        video_category = _workflow_video_category(
            os.path.basename(workflow_path),
            workflow_path=workflow_path,
            class_types=class_types,
        )
        if video_category:
            tags.append(video_category)
        elif has_image_input:
            tags.append("图生图")
        else:
            tags.append("文生图")
        max_dim = max(max_width, max_height)
        if max_dim >= 3840:
            tags.append("4K")
        elif max_dim >= 1920:
            tags.append("2K")
    except Exception:
        tags.append("文生图")
    return tags


@app.get("/api/workflows/meta")
def api_workflows_meta(current_user: dict | None = Depends(get_current_user_optional)):
    meta = _load_wf_meta()
    dirty = False
    seen = {}
    for d in _get_workflow_dirs():
        for f in glob.glob(os.path.join(d, "**", "*.json"), recursive=True):
            name = os.path.basename(f)
            if name not in seen:
                seen[name] = f
    result = {}
    for fname in sorted(seen):
        f = seen[fname]
        raw_entry = meta.get(fname, {})
        entry = _normalize_wf_meta_entry(fname, raw_entry)
        if fname not in meta:
            entry["sort_order"] = _workflow_front_sort_order(meta)
            _mark_workflow_new(entry)
            meta[fname] = entry
            dirty = True
        if "tags" not in raw_entry:
            entry["tags"] = _auto_detect_tags(f)
            meta[fname] = entry
            dirty = True
        canonical_tags = _canonical_video_tags(
            fname,
            entry.get("tags"),
            workflow_path=f,
        )
        if canonical_tags != entry.get("tags"):
            entry["tags"] = canonical_tags
            meta[fname] = entry
            dirty = True
        if "name" not in raw_entry:
            entry["name"] = fname.replace(".json", "")
            meta[fname] = entry
            dirty = True
        if not entry.get("enabled", True):
            continue
        if not _can_view_workflow(fname, entry, current_user):
            continue
        result[fname] = entry
    if dirty:
        _save_wf_meta(meta)
    return result


@app.post("/api/workflows/meta/sort")
def api_sort_wf_meta(body: dict, current_user: dict = Depends(get_current_user)):
    if not isinstance(body, dict):
        raise HTTPException(400, "Sort payload must be an object")
    meta = _load_wf_meta()
    seen = set()
    for d in _get_workflow_dirs():
        for f in glob.glob(os.path.join(d, "**", "*.json"), recursive=True):
            seen.add(os.path.basename(f))
    updates: list[tuple[str, int]] = []
    for filename, order in body.items():
        filename = os.path.basename(str(filename or ""))
        if not filename or filename not in seen:
            raise HTTPException(404, f"Workflow not found: {filename}")
        entry = _normalize_wf_meta_entry(filename, meta.get(filename, {}))
        if not _can_manage_workflow(filename, entry, current_user):
            raise HTTPException(403, f"No permission for workflow: {filename}")
        try:
            updates.append((filename, int(order)))
        except (TypeError, ValueError):
            raise HTTPException(400, f"Invalid sort order for workflow: {filename}")
    for filename, order in updates:
        entry = _normalize_wf_meta_entry(filename, meta.get(filename, {}))
        entry["sort_order"] = order
        meta[filename] = entry
        _write_wf_meta_entry_to_db(filename, entry)
    _export_wf_meta_json_from_db()
    return {"ok": True, "meta": api_workflows_meta(current_user)}


@app.put("/api/workflows/meta/{filename}")
def api_update_wf_meta(filename: str, body: dict, current_user: dict = Depends(get_current_user)):
    meta = _load_wf_meta()
    meta[filename] = _normalize_wf_meta_entry(filename, meta.get(filename, {}))
    if not _can_manage_workflow(filename, meta[filename], current_user):
        raise HTTPException(403, "No permission for this workflow")
    if "name" in body:
        meta[filename]["name"] = body["name"]
    if "tags" in body:
        meta[filename]["tags"] = body["tags"]
    if "is_new" in body:
        if body["is_new"]:
            _mark_workflow_new(meta[filename])
        else:
            meta[filename].pop("is_new", None)
            meta[filename].pop("new_since", None)
    elif any(key in body for key in ("name", "tags", "shared")):
        _mark_workflow_new(meta[filename])
    if "shared" in body and not _is_admin_user(current_user):
        raise HTTPException(403, "Admin permission required to share workflows")
    if "shared" in body:
        meta[filename]["shared"] = bool(body["shared"])
        add_log(
            "info",
            "workflow",
            f"Workflow {filename} shared={meta[filename]['shared']} by {_user_id(current_user)}",
        )
    _write_wf_meta_entry_to_db(filename, meta[filename])
    _export_wf_meta_json_from_db()
    saved = _normalize_wf_meta_entry(filename, _load_wf_meta().get(filename, {}))
    return saved


@app.delete("/api/workflows/meta/{filename}")
def api_delete_wf_meta(filename: str, current_user: dict = Depends(get_current_user)):
    meta = _load_wf_meta()
    entry = _normalize_wf_meta_entry(filename, meta.get(filename, {}))
    if filename in meta and _can_manage_workflow(filename, entry, current_user):
        _delete_wf_meta_entry(filename)
        _export_wf_meta_json_from_db()
    elif filename in meta:
        raise HTTPException(403, "No permission for this workflow")
    return {"ok": True}


@app.post("/api/workflows/meta/thumbnail")
async def api_upload_wf_thumbnail(filename: str = Form(...), file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    ext = os.path.splitext(file.filename or "")[1].lower() or ".jpg"
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        raise HTTPException(400, f"Unsupported image format: {ext}")
    content = await _read_upload_limited(file, _UPLOAD_IMAGE_MAX_BYTES, "Thumbnail")
    if not content:
        raise HTTPException(400, "Empty file")
    meta = _load_wf_meta()
    meta[filename] = _normalize_wf_meta_entry(filename, meta.get(filename, {}))
    if not _can_manage_workflow(filename, meta[filename], current_user):
        raise HTTPException(403, "No permission for this workflow")
    thumb_path, rel_thumb = _workflow_thumbnail_path(filename, meta[filename], ext)
    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    with open(thumb_path, "wb") as f:
        f.write(content)
    meta[filename]["thumbnail"] = rel_thumb
    _write_wf_meta_entry_to_db(filename, meta[filename])
    _export_wf_meta_json_from_db()
    return {"ok": True, "thumbnail": rel_thumb}


@app.get("/api/workflows/thumbnail/{name:path}")
def api_get_wf_thumbnail(name: str):
    path = _safe_rel_path(WORKFLOW_DIR, name)
    if not os.path.isfile(path):
        raise HTTPException(404)
    ext = os.path.splitext(path)[1].lower()
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp"}.get(ext, "application/octet-stream")
    return FileResponse(
        path,
        media_type=media,
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.put("/api/workflows/{filename}/rename")
def api_rename_workflow(filename: str, body: dict, current_user: dict = Depends(get_current_user)):
    meta = _load_wf_meta()
    meta[filename] = _normalize_wf_meta_entry(filename, meta.get(filename, {}))
    if not _can_manage_workflow(filename, meta[filename], current_user):
        raise HTTPException(403, "No permission for this workflow")
    meta[filename]["name"] = body.get("name", filename.replace(".json", ""))
    _write_wf_meta_entry_to_db(filename, meta[filename])
    _export_wf_meta_json_from_db()
    return meta[filename]


# ── Catch-all workflow delete (MUST be last) ─────────────────────────

@app.delete("/api/workflows/{name}")
def api_workflow_delete(name: str, current_user: dict = Depends(get_current_user)):
    meta = _load_wf_meta()
    entry = _normalize_wf_meta_entry(name, meta.get(name, {}))
    if not _can_manage_workflow(name, entry, current_user):
        raise HTTPException(403, "No permission for this workflow")
    path = _resolve_workflow(name, entry)
    if not path:
        raise HTTPException(404)
    os.remove(path)
    if name in meta:
        _delete_wf_meta_entry(name)
        _export_wf_meta_json_from_db()
    return {"ok": True}


# ══════════════════════════════════════════════════════════════════════════
#  API: Generation
# ══════════════════════════════════════════════════════════════════════════

@app.post("/api/prompt/strategy-optimize")
def api_prompt_strategy_optimize(req: PromptStrategyOptimizeRequest, current_user: dict = Depends(get_current_user)):
    prompt = str(req.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Prompt is required")
    wf: dict = {}
    workflow_name = os.path.basename(str(req.workflow or "").strip())
    if workflow_name:
        meta = _load_wf_meta()
        entry = _normalize_wf_meta_entry(workflow_name, meta.get(workflow_name, {}))
        if not _can_view_workflow(workflow_name, entry, current_user):
            raise HTTPException(403, "No permission for this workflow")
        path = _resolve_workflow(workflow_name, entry)
        if not path:
            raise HTTPException(404, "Workflow not found")
        try:
            with open(path) as f:
                wf = json.load(f)
        except Exception as exc:
            raise HTTPException(400, f"工作流读取失败: {exc}") from exc
    try:
        vlm_chat_fn, vlm_model, vlm_route = _vlm_chat_route_for_current_load()
    except RuntimeError as exc:
        add_log("error", "prompt_strategy", str(exc), details=f"user={_user_id(current_user)}")
        raise HTTPException(503, f"视觉模型资源分配失败: {exc}") from exc
    try:
        strategy_fields = dict(req.fields or {})
        if str(req.creative_profile or "auto").strip().lower() not in {"", "auto"}:
            strategy_fields["__h3_creative_profile"] = req.creative_profile
        result = _prompt_strategy_optimize_result(
            prompt,
            req.strategy,
            workflow_name,
            wf,
            strategy_fields,
            allow_llm=True,
            chat_fn=vlm_chat_fn,
        )
    except PromptStrategyVisionRequiredError as exc:
        add_log("warn", "prompt_strategy", str(exc), details=f"user={_user_id(current_user)} workflow={workflow_name or '-'}")
        raise HTTPException(503, str(exc)) from exc
    except QwenImage21PromptSkillError as exc:
        add_log("warn", "prompt_strategy", str(exc), details=f"user={_user_id(current_user)} workflow={workflow_name or '-'}")
        status = 400 if "先上传参考图" in str(exc) else 503
        raise HTTPException(status, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        add_log("error", "prompt_strategy", str(exc), details=f"user={_user_id(current_user)}")
        raise HTTPException(500, f"出图优化失败: {exc}") from exc
    add_log(
        "info",
        "prompt_strategy",
        f"Prompt strategy optimized: {result.get('prompt_strategy_label', '')}",
        details=f"user={_user_id(current_user)} workflow={workflow_name or '-'} engine={result.get('prompt_strategy_engine', '')} route={vlm_route}",
    )
    result["vlm_route"] = vlm_route
    return result


@app.post("/api/prompt/optimize")
def api_prompt_optimize(req: PromptOptimizeRequest, current_user: dict = Depends(get_current_user)):
    prompt = str(req.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Prompt is required")
    prompt_mode = "video_script" if str(req.mode or "").lower() in {"video", "video_script", "script"} else "image"
    action_label = "视频脚本优化" if prompt_mode == "video_script" else "提示词优化"
    try:
        vlm_chat_fn, vlm_model, vlm_route = _vlm_chat_route_for_current_load()
        result = run_llm_prompt_optimizer(
            prompt,
            chat_fn=vlm_chat_fn,
            timeout=300,
            max_new_tokens=req.max_new_tokens,
            prompt_mode=prompt_mode,
            prompt_context=req.prompt_context if prompt_mode == "video_script" else {},
            model=vlm_model,
        )
    except TimeoutError as e:
        add_log("error", "prompt_optimize", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(504, f"{action_label}超时: {e}") from e
    except VLMResourceAllocationError as e:
        add_log("error", "prompt_optimize", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(503, f"视觉模型资源分配失败: {e}") from e
    except RuntimeError as e:
        add_log("error", "prompt_optimize", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(500, f"{action_label}失败: {e}") from e
    except Exception as e:
        add_log("error", "prompt_optimize", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(500, f"{action_label}失败: {e}") from e
    result["instance"] = "LLM"
    result["vlm_route"] = vlm_route
    add_log("info", "prompt_optimize", f"{action_label} by {result.get('provider', 'unknown')}", details=f"user={_user_id(current_user)}")
    return result


@app.post("/api/prompt/translate")
def api_prompt_translate(req: PromptTranslateRequest, current_user: dict = Depends(get_current_user)):
    prompt = str(req.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Prompt is required")
    target = str(req.target_language or "").strip().lower()
    if target not in ("zh", "en"):
        target = "en" if re.search(r"[\u4e00-\u9fff]", prompt) else "zh"
    if not req.force_refresh:
        cached = _prompt_translate_cache_get(prompt, target)
        if cached:
            add_log("info", "prompt_translate", f"Prompt translation cache hit to {target}", details=f"user={_user_id(current_user)}")
            return cached
    try:
        vlm_chat_fn, vlm_model, vlm_route = _vlm_chat_route_for_current_load()
        result = run_llm_prompt_language_switcher(
            prompt,
            target,
            chat_fn=vlm_chat_fn,
            timeout=180,
            max_new_tokens=req.max_new_tokens,
            model=vlm_model,
        )
    except TimeoutError as e:
        add_log("error", "prompt_translate", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(504, f"提示词翻译超时: {e}") from e
    except VLMResourceAllocationError as e:
        add_log("error", "prompt_translate", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(503, f"视觉模型资源分配失败: {e}") from e
    except RuntimeError as e:
        add_log("error", "prompt_translate", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(500, f"提示词翻译失败: {e}") from e
    except Exception as e:
        add_log("error", "prompt_translate", str(e), details=f"user={_user_id(current_user)}")
        raise HTTPException(500, f"提示词翻译失败: {e}") from e
    result["instance"] = "LLM"
    result["vlm_route"] = vlm_route
    result["cached"] = False
    if _is_json_object_text(result.get("translated_prompt", "")):
        result["format"] = "json"
    _prompt_translate_cache_put(prompt, target, result)
    add_log("info", "prompt_translate", f"Prompt translated to {result.get('target_language', target)}", details=f"user={_user_id(current_user)}")
    return result


@app.post("/api/prompt/interrogate")
def api_prompt_interrogate(req: PromptInterrogateRequest, current_user: dict = Depends(get_current_user)):
    image = str(req.image or "").replace("\\", "/").lstrip("/")
    if not image:
        raise HTTPException(400, "Image is required")
    resolved_image_path = _resolve_input_image_path(image)
    if not resolved_image_path:
        raise HTTPException(404, "Image not found")
    prepared_image = prepare_interrogate_image(image, COMFYUI_INPUT)
    image_for_interrogate = prepared_image.get("filename") or image
    prepared_image_path = _resolve_input_image_path(image_for_interrogate) or resolved_image_path
    prompt_mode = "video_script" if str(req.mode or "").lower() in {"video", "video_script", "script"} else "image"
    try:
        vlm_chat_fn, vlm_model, vlm_route = _vlm_chat_route_for_current_load()
    except RuntimeError as exc:
        add_log("error", "prompt_interrogate", str(exc), details=f"user={_user_id(current_user)}")
        raise HTTPException(503, f"视觉模型资源分配失败: {exc}") from exc
    try:
        reverse_level = int(req.level) if req.level is not None else (2 if req.expert_team else (1 if req.expert else 0))
    except (TypeError, ValueError):
        reverse_level = 0
    reverse_level = max(0, min(2, reverse_level))
    expert_mode = reverse_level > 0 and prompt_mode == "image"
    started_at = time.monotonic()

    def _attach_interrogate_timing(result: dict) -> dict:
        if isinstance(result, dict):
            result["interrogate_elapsed_seconds"] = round(max(0.0, time.monotonic() - started_at), 3)
        return result

    def _apply_video_script_interrogate(result: dict) -> dict:
        if prompt_mode != "video_script":
            return result
        source_prompt = str(result.get("prompt_zh") or result.get("prompt") or result.get("promptgen") or "").strip()
        if not source_prompt:
            return result
        try:
            optimized = run_llm_prompt_optimizer(
                source_prompt,
                chat_fn=vlm_chat_fn,
                timeout=180,
                max_new_tokens=768,
                prompt_mode="video_script",
                prompt_context=req.prompt_context or {},
                model=vlm_model,
            )
        except Exception as video_error:
            add_log("warn", "prompt_interrogate", f"Video script optimization skipped: {video_error}", details=f"user={_user_id(current_user)}")
            return result
        script = str(optimized.get("optimized_prompt") or optimized.get("cleaned_prompt") or "").strip()
        if not script:
            return result
        result["image_prompt"] = result.get("prompt") or source_prompt
        if result.get("prompt_zh"):
            result["image_prompt_zh"] = result.get("prompt_zh")
        result["prompt"] = script
        result["prompt_zh"] = script
        result["prompt_mode"] = "video_script"
        result["video_script_provider"] = optimized.get("provider", "")
        if optimized.get("cleaned_prompt"):
            result["video_script_source_prompt"] = optimized.get("cleaned_prompt")
        return result

    if expert_mode:
        try:
            team_mode = reverse_level >= 2
            result = run_llm_expert_image_interrogator(
                prepared_image_path,
                chat_fn=vlm_chat_fn,
                timeout=None,
                max_new_tokens=6144 if team_mode else 4096,
                model=vlm_model,
                single_pass=True,
                review_enabled=team_mode,
                expert_team=team_mode,
                include_quality=True,
            )
            result = _consume_reverse_prompt_quality(result, current_user)
            result = _attach_interrogate_timing(result)
            result["image_preprocess"] = prepared_image
            result["instance"] = "LLM"
            result["vlm_route"] = vlm_route
            result["source_image"] = image
            result["reverse_level"] = reverse_level
            result["reverse_mode"] = "expert" if team_mode else "advanced"
            result["reverse_mode_label"] = "专家" if team_mode else "加强"
            add_log("info", "prompt_interrogate", f"Expert image interrogated by {result.get('provider', 'unknown')}", details=f"user={_user_id(current_user)} elapsed={result.get('interrogate_elapsed_seconds')}")
            return result
        except TimeoutError as e:
            add_log("error", "prompt_interrogate", str(e), details=f"user={_user_id(current_user)}")
            raise HTTPException(504, f"{'专家' if team_mode else '加强'}图片反推超时: {e}") from e
        except LLMVisionUnsupportedError as e:
            add_log("error", "prompt_interrogate", str(e), details=f"user={_user_id(current_user)}")
            raise HTTPException(503, f"{'专家' if team_mode else '加强'}图片反推失败: {e}") from e
        except Exception as e:
            add_log("error", "prompt_interrogate", str(e), details=f"user={_user_id(current_user)}")
            raise HTTPException(500, f"{'专家' if team_mode else '加强'}图片反推失败: {e}") from e

    try:
        result = run_llm_image_interrogator(
            prepared_image_path,
            chat_fn=vlm_chat_fn,
            timeout=None,
            max_new_tokens=1024,
            compact=True,
            include_quality=True,
            model=vlm_model,
        )
        result = _consume_reverse_prompt_quality(result, current_user)
        result = _apply_video_script_interrogate(result)
        result = _attach_interrogate_timing(result)
        result["image_preprocess"] = prepared_image
        result["instance"] = "LLM"
        result["vlm_route"] = vlm_route
        result["source_image"] = image
        add_log("info", "prompt_interrogate", f"Image interrogated by {result.get('provider', 'unknown')}", details=f"user={_user_id(current_user)} elapsed={result.get('interrogate_elapsed_seconds')}")
        return result
    except LLMVisionUnsupportedError as llm_error:
        add_log("error", "prompt_interrogate", str(llm_error), details=f"user={_user_id(current_user)}")
        raise HTTPException(503, f"图片反推失败: {llm_error}") from llm_error
    except Exception as llm_error:
        add_log("error", "prompt_interrogate", str(llm_error), details=f"user={_user_id(current_user)}")
        raise HTTPException(500, f"图片反推失败: {llm_error}") from llm_error


@app.post("/api/generate")
def api_generate(
    req: GenerateRequest,
    bg: BackgroundTasks,
    request: Request = None,
    current_user: dict = Depends(require_scopes("workflow:run")),
):
    _require_api_scopes(current_user, "workflow:run")
    idempotency_key = _idempotency_key_from_request(request)
    request_hash = _generate_request_hash(req) if idempotency_key else ""
    if idempotency_key:
        replay = _load_idempotency_response(current_user.get("sub", ""), idempotency_key, request_hash)
        if replay is not None:
            return replay
    _check_api_key_rate_limit(current_user, "generate")
    meta = _load_wf_meta()
    entry = _normalize_wf_meta_entry(req.workflow, meta.get(req.workflow, {}))
    if not _can_view_workflow(req.workflow, entry, current_user):
        raise HTTPException(403, "No permission for this workflow")
    path = _resolve_workflow(req.workflow, entry)
    if not path:
        raise HTTPException(404, "Workflow not found")

    user_id = current_user.get("sub", "")
    job_id = f"job_{int(time.time()*1000)}_{random.randint(1000,9999)}"
    random_seed_requested = req.seed is None
    seed = normalize_comfy_seed(
        req.seed if req.seed is not None else random.randint(0, COMFYUI_SEED_MAX)
    )
    vllm_was = False

    try:
        with open(path) as f:
            wf_check = json.load(f)
        strategy_fields = _apply_prompt_strategy_to_fields(
            wf_check,
            req.fields,
            req.workflow,
            req.prompt_strategy,
            allow_llm=True,
        )
        normalized_fields = _normalize_workflow_field_values(wf_check, strategy_fields, req.workflow, allow_llm=True)
        if random_seed_requested:
            _apply_generated_seed_to_seed_fields(wf_check, normalized_fields, seed)
        if is_tela_workflow(req.workflow):
            # Validate the Tela request here and do not run ComfyUI prompt checks.
            # The queued job is still local; JobRunner routes it to tela serve.
            tela_spec = build_job_spec(normalized_fields, seed)
            normalized_fields["1::width"] = tela_spec.width
            normalized_fields["1::height"] = tela_spec.height
            normalized_fields["1::length"] = tela_spec.frames
            auto_w, auto_h = tela_spec.width, tela_spec.height
        else:
            if is_music3_workflow(req.workflow):
                prepare_minimax_music3_comfy_workflow(wf_check, normalized_fields, seed)
            normalized_fields = _maybe_generate_character_card_title(wf_check, normalized_fields, req.workflow)
            for key, val in normalized_fields.items():
                if "::" not in key:
                    continue
                nid, field = key.split("::", 1)
                if field.startswith("__"):
                    continue
                if nid in wf_check and "inputs" in wf_check[nid]:
                    if is_music3_workflow(req.workflow) and field not in wf_check[nid]["inputs"]:
                        continue
                    wf_check[nid]["inputs"][field] = val
            for nid, v in wf_check.items():
                if not isinstance(v, dict):
                    continue
                class_type = str(v.get("class_type") or "")
                inputs = v.get("inputs") or {}
                for field_name in ("seed", "noise_seed"):
                    if field_name not in inputs:
                        continue
                    if _seed_limits_for_field(class_type, field_name) is not None:
                        inputs[field_name] = seed
            # Keep preflight in the same order as JobRunner: inject ordinary node
            # fields first, then let mode/media mutators remove incompatible inputs
            # and add the exact reference graph that will be submitted.
            apply_multi_reference_image_mode_to_workflow(wf_check, normalized_fields, req.workflow)
            validate_h3_multishot_total_duration(wf_check, normalized_fields, req.workflow)
            auto_w, auto_h = _sync_minimax_h3_dimensions(req.workflow, wf_check, normalized_fields)
            if not (auto_w and auto_h):
                auto_w, auto_h = _sync_i2i_reference_dimensions(req.workflow, wf_check, normalized_fields)
            apply_h3_duration_to_frames(wf_check, normalized_fields, req.workflow)
            apply_h3_audio_mode(wf_check, normalized_fields)
            apply_h3_latent_upscale_scale(wf_check, normalized_fields, req.workflow)
            apply_bernini_mixed_mode_to_workflow(wf_check, normalized_fields, req.workflow)
            apply_scail2_model_variant_to_workflow(wf_check, normalized_fields)
            apply_scail2_audio_mux_to_workflow(wf_check, normalized_fields, req.workflow)
            finalize_minimax_h3_promptor_all_in_one(wf_check, normalized_fields, req.workflow)
            finalize_minimax_h3_ez_director(wf_check, normalized_fields, req.workflow)
            finalize_minimax_h3_multishot(wf_check, normalized_fields, req.workflow)
            issues = validate_api_prompt(wf_check)
            if issues:
                detail = describe_api_prompt_issues(issues)
                add_log("error", "workflow", detail)
                raise HTTPException(400, detail)
    except HTTPException:
        raise
    except TelaError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:
        raise HTTPException(400, f"工作流校验失败: {e}") from e

    workflow_type = _workflow_primary_type(req.workflow)
    prompt_preview = infer_generation_label(
        req.workflow,
        normalized_fields,
        workflow_type,
        _workflow_custom_display_name(req.workflow),
    )[:200]
    response_payload = {
        "job_id": job_id,
        "seed": seed,
        "prompt_preview": prompt_preview,
        "prompt_strategy": normalized_fields.get("__prompt_strategy_id", PROMPT_STRATEGY_NONE),
        "prompt_strategy_label": normalized_fields.get("__prompt_strategy_label", ""),
        "prompt_strategy_engine": normalized_fields.get("__prompt_strategy_engine", ""),
    }
    if idempotency_key:
        replay = _claim_idempotency_response(
            user_id,
            idempotency_key,
            request_hash,
            job_id,
            response_payload,
        )
        if replay is not None:
            return replay
    now_ts = time.time()
    jobs[job_id] = {
        "id": job_id, "status": "queued", "message": "任务排队中...",
        "workflow": req.workflow, "seed": str(seed),
        "workflow_type": workflow_type,
        "prompt_preview": prompt_preview,
        "width": auto_w or req.width, "height": auto_h or req.height,
        "fields": normalized_fields,
        "preferred_instance": req.preferred_instance or "",
        "preferred_node_id": req.preferred_node_id or "",
        "queued_at": datetime.now().strftime("%H:%M:%S"),
        "created_at_ts": now_ts,
        "last_update": now_ts,
        "user_id": user_id,
        "agent_connection_id": current_user.get("agent_connection_id", ""),
    }
    if is_tela_workflow(req.workflow):
        jobs[job_id]["engine"] = "tela"
        jobs[job_id]["instance"] = ""
        jobs[job_id]["prompt_id"] = ""
    jobs[job_id].update({
        k: v for k, v in _job_with_time_estimate(jobs[job_id]).items()
        if k.startswith("estimated_")
    })
    add_log("info", "queue", f"Job queued: {req.workflow}", job_id)
    save_jobs()

    _job_queue.put_nowait((
        job_id, path, normalized_fields, seed, vllm_was, auto_w or req.width, auto_h or req.height, user_id,
        req.preferred_instance or "", req.preferred_node_id or ""
    ))
    return response_payload


@app.get("/api/jobs")
def api_all_jobs(current_user: dict = Depends(require_scopes("job:read"))):
    _require_api_scopes(current_user, "job:read")
    snapshot = list(jobs.values())
    result = [_job_with_time_estimate(j) for j in snapshot if _can_access_job(j, current_user)]
    # Cloud jobs are durable SQLite records owned by the independent worker.
    # Keep the legacy endpoint useful to clients that only know /api/jobs.
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    try:
        ensure_provider_tables(conn)
        rows = conn.execute(
            "SELECT * FROM cloud_jobs WHERE user_id=? ORDER BY datetime(created_at) DESC LIMIT 200",
            (_user_id(current_user),),
        ).fetchall()
        result.extend(_cloud_job_public(row) for row in rows)
    finally:
        conn.close()
    return result


@app.get("/api/jobs/{job_id}")
def api_job_status(job_id: str, current_user: dict = Depends(require_scopes("job:read"))):
    _require_api_scopes(current_user, "job:read")
    if job_id not in jobs:
        conn = sqlite3.connect(AUTH_DB)
        conn.row_factory = sqlite3.Row
        try:
            ensure_provider_tables(conn)
            row = conn.execute(
                "SELECT * FROM cloud_jobs WHERE id=? AND user_id=?",
                (job_id, _user_id(current_user)),
            ).fetchone()
            if row:
                return _cloud_job_public(row)
        finally:
            conn.close()
        raise HTTPException(404)
    if not _can_access_job(jobs[job_id], current_user):
        raise HTTPException(403, "无权访问他人的任务")
    return _job_with_time_estimate(jobs[job_id])


def _can_pause_job(job: dict) -> bool:
    status = str(job.get("status") or "")
    if status == "paused":
        return True
    if status not in {"queued", "dispatching"}:
        return False
    if job.get("prompt_id") or job.get("sem_acquired"):
        return False
    return True


@app.post("/api/jobs/{job_id}/pause")
async def api_pause_job(job_id: str, current_user: dict = Depends(require_scopes("job:control"))):
    _require_api_scopes(current_user, "job:control")
    if job_id not in jobs:
        raise HTTPException(404)
    job = jobs[job_id]
    if not _can_access_job(job, current_user):
        raise HTTPException(403, "只能暂停自己的任务")
    if not _can_pause_job(job):
        raise HTTPException(400, "只能暂停还未开始出图的排队任务")
    if job.get("status") != "paused":
        task = _job_tasks.get(job_id)
        if task and not task.done():
            task.cancel()
        now = time.time()
        job["pause_epoch"] = _job_pause_epoch(job) + 1
        job["status"] = "paused"
        job["message"] = "任务暂停，等待恢复"
        job["paused_at"] = now
        job["last_update"] = now
        job["progress"] = {"pct": 0}
        job["sem_acquired"] = False
        save_jobs()
        add_log("info", "queue", "任务已暂停，跳过出队", job_id)
        await broadcast({"type": "job_update", "job": job})
    return {"ok": True, "job": _job_with_time_estimate(job)}


@app.post("/api/jobs/{job_id}/resume")
async def api_resume_job(job_id: str, current_user: dict = Depends(require_scopes("job:control"))):
    _require_api_scopes(current_user, "job:control")
    if job_id not in jobs:
        raise HTTPException(404)
    job = jobs[job_id]
    if not _can_access_job(job, current_user):
        raise HTTPException(403, "只能恢复自己的任务")
    if str(job.get("status") or "") != "paused":
        raise HTTPException(400, "只能恢复已暂停的任务")
    if job.get("prompt_id"):
        raise HTTPException(400, "该任务已提交到出图实例，不能作为队列暂停任务恢复")
    path = _resolve_workflow(str(job.get("workflow") or ""))
    if not path:
        raise HTTPException(404, "Workflow not found")
    now = time.time()
    job["status"] = "queued"
    job["message"] = "任务排队中..."
    job["last_update"] = now
    job["resumed_at"] = now
    job["progress"] = {"pct": 0}
    job.pop("paused_at", None)
    _enqueue_generation_job_from_record(job_id, path, job)
    save_jobs()
    add_log("info", "queue", "已恢复排队任务", job_id)
    await broadcast({"type": "job_update", "job": job})
    return {"ok": True, "job": _job_with_time_estimate(job)}


@app.delete("/api/jobs/{job_id}")
async def api_cancel_job(job_id: str, current_user: dict = Depends(require_scopes("job:control"))):
    _require_api_scopes(current_user, "job:control")
    if job_id not in jobs:
        raise HTTPException(404)
    job = jobs[job_id]
    if not _can_access_job(job, current_user):
        raise HTTPException(403, "只能取消自己的任务")
    if is_tela_job(job):
        cancel_tela_video(str(job.get("tela_base_url") or ""), str(job.get("tela_video_id") or ""))
        task = _job_tasks.get(job_id)
        if task and not task.done():
            task.cancel()
        _job_tasks.pop(job_id, None)
        job["cancelled"] = True
        job["status"] = "cancelled"
        job["message"] = "任务已取消"
        job["last_update"] = time.time()
        job["sem_acquired"] = False
        removed_job = dict(job)
        jobs.pop(job_id, None)
        save_jobs()
        _kick_queued_generation_jobs("取消后")
        removed_job["deleted"] = True
        await broadcast({"type": "job_update", "job": removed_job})
        return {"ok": True}
    prompt_id = str(job.get("prompt_id") or "")
    inst_url = None
    inst_name = str(job.get("instance") or "")
    if prompt_id:
        _mark_remote_prompt_cancelled(inst_name, prompt_id)
    if prompt_id or job.get("status") == "generating":
        try:
            for inst in _get_enabled_instances():
                if inst.get("name") == inst_name:
                    inst_url = inst.get("url")
                    break
            if prompt_id:
                comfyui_post("/queue", {"delete": [prompt_id]}, base_url=inst_url)
        except Exception:
            pass
        try:
            comfyui_post("/interrupt", {}, base_url=inst_url)
        except Exception:
            pass
    task = _job_tasks.get(job_id)
    if task and not task.done():
        task.cancel()
    _job_tasks.pop(job_id, None)
    job["cancelled"] = True
    job["status"] = "cancelled"
    job["message"] = "任务已取消"
    job["last_update"] = time.time()
    job["sem_acquired"] = False
    removed_job = dict(job)
    jobs.pop(job_id, None)
    save_jobs()
    _kick_queued_generation_jobs("取消后")
    removed_job["deleted"] = True
    await broadcast({"type": "job_update", "job": removed_job})
    return {"ok": True}


@app.delete("/api/jobs/{job_id}/dismiss")
def api_dismiss_job(job_id: str, current_user: dict = Depends(require_scopes("job:control"))):
    _require_api_scopes(current_user, "job:control")
    if job_id not in jobs:
        raise HTTPException(404)
    job = jobs[job_id]
    if not _can_access_job(job, current_user):
        raise HTTPException(403, "只能删除自己的任务")
    if job.get("status") not in ("error", "retrying"):
        raise HTTPException(400, "只能丢弃失败或重试中的任务")
    del jobs[job_id]
    save_jobs()
    return {"ok": True}


@app.post("/api/jobs/{job_id}/retry")
def api_retry_job(
    job_id: str,
    bg: BackgroundTasks,
    current_user: dict = Depends(require_scopes("job:control", "workflow:run")),
):
    _require_api_scopes(current_user, "job:control", "workflow:run")
    if job_id not in jobs:
        raise HTTPException(404)
    old = jobs[job_id]
    if old["status"] not in ("error",):
        raise HTTPException(400, "只能重试失败的任务")

    user_id = current_user.get("sub", "")
    if old.get("user_id") != user_id:
        raise HTTPException(403, "只能重试自己的任务")

    wf = old.get("workflow", "")
    fields = old.get("fields", {})
    seed = random.randint(0, COMFYUI_SEED_MAX)
    width = old.get("width", 0)
    height = old.get("height", 0)
    preferred_instance = old.get("preferred_instance", "")
    preferred_node_id = old.get("preferred_node_id", "")

    meta = _load_wf_meta()
    entry = _normalize_wf_meta_entry(wf, meta.get(wf, {}))
    if not _can_view_workflow(wf, entry, current_user):
        raise HTTPException(403, "No permission for this workflow")
    path = _resolve_workflow(wf, entry)
    if not path:
        raise HTTPException(404, "Workflow not found")
    try:
        with open(path) as f:
            wf_check = json.load(f)
        fields = _normalize_workflow_field_values(wf_check, fields, wf, allow_llm=True)
        fields = _maybe_generate_character_card_title(wf_check, fields, wf)
        _apply_generated_seed_to_seed_fields(wf_check, fields, seed)
        if is_tela_workflow(wf):
            spec = build_job_spec(fields, seed)
            fields["1::width"] = spec.width
            fields["1::height"] = spec.height
            fields["1::length"] = spec.frames
            width, height = spec.width, spec.height
        else:
            apply_multi_reference_image_mode_to_workflow(wf_check, fields, wf)
            validate_h3_multishot_total_duration(wf_check, fields, wf)
            finalize_minimax_h3_promptor_all_in_one(wf_check, fields, wf)
            finalize_minimax_h3_ez_director(wf_check, fields, wf)
            finalize_minimax_h3_multishot(wf_check, fields, wf)
            auto_w, auto_h = _sync_minimax_h3_dimensions(wf, wf_check, fields)
            if not (auto_w and auto_h):
                auto_w, auto_h = _sync_i2i_reference_dimensions(wf, wf_check, fields)
            if auto_w and auto_h:
                width, height = auto_w, auto_h
    except TelaError as e:
        raise HTTPException(400, str(e)) from e
    except Exception:
        pass

    new_id = f"job_{int(time.time()*1000)}_{random.randint(1000,9999)}"
    vllm_was = False

    prompt_preview = infer_generation_label(
        wf,
        fields,
        _workflow_primary_type(wf),
        _workflow_custom_display_name(wf),
    )[:200]

    jobs[new_id] = {
        "id": new_id, "status": "queued", "message": "任务排队中...",
        "workflow": wf, "seed": str(seed),
        "workflow_type": _workflow_primary_type(wf),
        "prompt_preview": prompt_preview,
        "user_id": user_id,
        "width": width, "height": height,
        "fields": fields,
        "preferred_instance": preferred_instance,
        "preferred_node_id": preferred_node_id,
        "retry_of": job_id,
        "queued_at": datetime.now().strftime("%H:%M:%S"),
        "created_at_ts": time.time(),
    }
    if is_tela_workflow(wf):
        jobs[new_id]["engine"] = "tela"
        jobs[new_id]["instance"] = ""
        jobs[new_id]["prompt_id"] = ""
    jobs[new_id].update({
        k: v for k, v in _job_with_time_estimate(jobs[new_id]).items()
        if k.startswith("estimated_")
    })
    jobs.pop(job_id, None)
    save_jobs()

    _job_queue.put_nowait((
        new_id, path, fields, seed, vllm_was, width, height, user_id,
        preferred_instance, preferred_node_id
    ))
    return {"job_id": new_id, "seed": seed, "dismissed_job_id": job_id}


# ══════════════════════════════════════════════════════════════════════════
#  API: History
# ══════════════════════════════════════════════════════════════════════════

def _history_where_params(scope: str, status: str, current_user: dict | None) -> tuple[str, list]:
    uid = _user_id(current_user or {})
    trash_mode = scope == "trash"
    hidden_mode = scope == "hidden"
    if trash_mode and not current_user:
        raise HTTPException(401, "Not authenticated")
    if hidden_mode and not current_user:
        raise HTTPException(401, "Not authenticated")
    if current_user and (trash_mode or hidden_mode) and _is_admin_user(current_user):
        conditions = []
        params = []
    elif current_user and (trash_mode or hidden_mode):
        conditions = ["user_id = ?"]
        params = [uid]
    elif current_user and scope == "mine":
        conditions = ["user_id = ?"]
        params = [uid]
    elif current_user and _is_admin_user(current_user):
        conditions = [] if scope == "all" else ["(user_id = ? OR is_public = 1)"]
        params = [] if scope == "all" else [uid]
    elif current_user:
        if scope == "mine":
            conditions = ["user_id = ?"]
            params = [uid]
        else:
            conditions = ["(user_id = ? OR is_public = 1)"]
            params = [uid]
    else:
        conditions = ["is_public = 1"]
        params = []
    if status:
        conditions.append("status = ?")
        params.append(status)
    if trash_mode:
        conditions.append("COALESCE(deleted_at, '') != ''")
    else:
        conditions.append("COALESCE(deleted_at, '') = ''")
        if hidden_mode:
            conditions.append("COALESCE(is_hidden, 0) = 1")
        else:
            conditions.append("COALESCE(is_hidden, 0) = 0")
        conditions.append("COALESCE(protection_status, 'safe') != ?")
        params.append(IMAGE_PROTECTION_PENDING)
    where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    return where_clause, params


def _history_workflow_type_clause(
    conn: sqlite3.Connection,
    where_clause: str,
    params: list,
    workflow_type: str,
    workflow_meta: dict | None = None,
) -> tuple[str, list]:
    requested = str(workflow_type or "").strip()
    if not requested:
        return "", []
    prefix = " AND " if where_clause else " WHERE "
    rows = conn.execute(
        "SELECT DISTINCT workflow FROM generations" + where_clause,
        params,
    ).fetchall()
    workflows = [
        str(row["workflow"] if isinstance(row, sqlite3.Row) else row[0])
        for row in rows
        if _workflow_primary_type(
            str(row["workflow"] if isinstance(row, sqlite3.Row) else row[0]),
            workflow_meta,
        ) == requested
    ]
    if not workflows:
        return prefix + "1=0", []
    return prefix + "workflow IN (" + ",".join("?" for _ in workflows) + ")", workflows


def _history_signature(rows: list[dict], total: int) -> str:
    parts = [f"total:{int(total or 0)}"]
    for row in rows:
        parts.append(":".join([
            str(row.get("id", "")),
            str(row.get("image_path", "")),
            str(row.get("thumb_path", "")),
            "1" if row.get("is_public") else "0",
            "1" if row.get("is_hidden") else "0",
            str(row.get("hidden_at", "") or ""),
            str(row.get("deleted_at", "") or ""),
            str(row.get("protection_status", "") or ""),
            str(row.get("protection_score", "") or ""),
            str(row.get("protection_source", "") or ""),
            str(row.get("protection_checked_at", "") or ""),
            str(row.get("history_rowid", "") or ""),
        ]))
    return "|".join(parts)


@app.get("/api/history/summary")
def api_history_summary(limit: int = 80, offset: int = 0, status: str = "", scope: str = "gallery", workflow_type: str = "", current_user: dict | None = Depends(get_current_user_optional)):
    """Lightweight history signature for polling; does not touch media files."""
    _require_api_scopes(current_user or {}, "result:read")
    safe_limit = max(1, min(int(limit or 80), 5000))
    safe_offset = max(0, int(offset or 0))
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    where_clause, params = _history_where_params(scope, status, current_user)
    workflow_meta = _load_wf_meta() if workflow_type else None
    type_clause, type_params = _history_workflow_type_clause(
        conn,
        where_clause,
        params,
        workflow_type,
        workflow_meta,
    )
    where_clause += type_clause
    params += type_params
    rows = [
        dict(r) for r in conn.execute(
            "SELECT id, image_path, thumb_path, is_public, is_hidden, hidden_at, deleted_at, protection_status, "
            "protection_score, protection_source, protection_checked_at, generations.rowid AS history_rowid "
            "FROM generations" +
            where_clause +
            " ORDER BY datetime(created_at) DESC, history_rowid DESC LIMIT ? OFFSET ?",
            params + [safe_limit, safe_offset],
        ).fetchall()
    ]
    total = conn.execute(
        "SELECT COUNT(*) FROM generations" + where_clause,
        params,
    ).fetchone()[0]
    conn.close()
    return {"ok": True, "total": total, "count": len(rows), "signature": _history_signature(rows, total)}


@app.get("/api/workflows/previews")
def api_workflow_previews(current_user: dict | None = Depends(get_current_user_optional)):
    """Return the latest preview per workflow for the current user using lightweight DB rows."""
    _require_api_scopes(current_user or {}, "result:read")
    workflow_meta = _load_wf_meta()
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    if current_user:
        conditions = ["user_id = ?"]
        params = [_user_id(current_user)]
    else:
        conditions = ["is_public = 1"]
        params = []
    conditions.extend([
        "COALESCE(deleted_at, '') = ''",
        "COALESCE(is_hidden, 0) = 0",
        "COALESCE(protection_status, 'safe') != ?",
    ])
    params.append(IMAGE_PROTECTION_PENDING)
    where_clause = " WHERE " + " AND ".join(conditions)
    count_rows = conn.execute(
        "SELECT workflow, COUNT(*) AS workflow_count FROM generations" +
        where_clause +
        " AND COALESCE(workflow, '') != '' GROUP BY workflow",
        params,
    ).fetchall()
    counts: dict[str, int] = {
        str(row["workflow"]): int(row["workflow_count"])
        for row in count_rows
    }
    preview_where_clause = (
        where_clause +
        " AND COALESCE(workflow, '') != ''"
        " AND (COALESCE(thumb_path, '') != '' OR COALESCE(image_path, '') != '')"
    )
    latest_rows = [
        dict(r) for r in conn.execute(
            "SELECT * FROM ("
            "SELECT generations.*, generations.rowid AS history_rowid, "
            "ROW_NUMBER() OVER (PARTITION BY workflow "
            "ORDER BY datetime(created_at) DESC, generations.rowid DESC) AS workflow_rank "
            "FROM generations" +
            preview_where_clause +
            ") WHERE workflow_rank = 1 "
            "ORDER BY datetime(created_at) DESC, history_rowid DESC",
            params,
        ).fetchall()
    ]
    conn.close()
    latest: dict[str, dict] = {}
    for row in latest_rows:
        workflow = row.get("workflow", "") or ""
        record = _gen_db_to_record(row, workflow_meta=workflow_meta)
        record["workflow_count"] = counts.get(workflow, 0)
        latest[workflow] = record
    for workflow, record in latest.items():
        record["workflow_count"] = counts.get(workflow, 0)
    return {"ok": True, "data": list(latest.values()), "counts": counts}


@app.get("/api/history")
def api_history(limit: int = 50, offset: int = 0, after_id: str = "", status: str = "", scope: str = "gallery", workflow_type: str = "", compact: bool = False, current_user: dict | None = Depends(get_current_user_optional)):
    """Query generation history from SQLite with pagination."""
    _require_api_scopes(current_user or {}, "result:read")
    safe_limit = max(1, min(int(limit or 50), 5000))
    safe_offset = max(0, int(offset or 0))
    cursor_id = str(after_id or "").strip()
    compact_mode = bool(compact)
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    where_clause, params = _history_where_params(scope, status, current_user)
    workflow_meta = _load_wf_meta()
    type_clause, type_params = _history_workflow_type_clause(
        conn,
        where_clause,
        params,
        workflow_type,
        workflow_meta,
    )
    where_clause += type_clause
    params += type_params
    page_where_clause = where_clause
    page_params = list(params)
    use_offset = True
    if cursor_id:
        cursor_row = conn.execute(
            "SELECT datetime(created_at) AS cursor_created, generations.rowid AS history_rowid FROM generations" +
            where_clause +
            " AND id = ?",
            params + [cursor_id],
        ).fetchone()
        if cursor_row:
            page_where_clause += (
                " AND (datetime(created_at) < ? OR "
                "(datetime(created_at) = ? AND generations.rowid < ?))"
            )
            page_params.extend([
                cursor_row["cursor_created"],
                cursor_row["cursor_created"],
                cursor_row["history_rowid"],
            ])
            use_offset = False
    rows = [
        dict(r) for r in conn.execute(
            "SELECT generations.*, generations.rowid AS history_rowid FROM generations" +
            page_where_clause +
            " ORDER BY datetime(created_at) DESC, history_rowid DESC LIMIT ? OFFSET ?",
            page_params + [safe_limit, safe_offset if use_offset else 0],
        ).fetchall()
    ]
    thumb_updates = []
    dimension_updates = []
    if not compact_mode:
        for row in rows:
            if not row.get("image_path"):
                continue
            if not row.get("thumb_path"):
                thumb = make_thumbnail(row.get("image_path", "")) or ""
                if thumb:
                    row["thumb_path"] = thumb
                    thumb_updates.append((thumb, row.get("id", "")))
            media_type = str(row.get("media_type", "") or output_media_type(row.get("image_path", ""))).lower()
            if media_type == "video":
                w, h = get_video_size(row.get("image_path", ""))
                if w and h and (row.get("width") != w or row.get("height") != h):
                    row["width"] = w
                    row["height"] = h
                    dimension_updates.append((w, h, row.get("id", "")))
            if not row.get("width") or not row.get("height"):
                w, h = get_media_size(row.get("image_path", ""), media_type, row.get("thumb_path", ""))
                if w and h:
                    row["width"] = w
                    row["height"] = h
                    dimension_updates.append((w, h, row.get("id", "")))
    if thumb_updates:
        conn.executemany("UPDATE generations SET thumb_path=? WHERE id=?", thumb_updates)
    if dimension_updates:
        conn.executemany("UPDATE generations SET width=?, height=? WHERE id=?", dimension_updates)
    if thumb_updates or dimension_updates:
        conn.commit()
    total = conn.execute(
        "SELECT COUNT(*) FROM generations" + where_clause,
        params,
    ).fetchone()[0]
    conn.close()
    usernames = _history_username_map([r.get("user_id", "") for r in rows])
    for row in rows:
        row["username"] = usernames.get(row.get("user_id", ""), "")
    return {
        "ok": True,
        "data": [
            _gen_db_to_record(r, compact=compact_mode, workflow_meta=workflow_meta)
            for r in rows
        ],
        "total": total,
    }


@app.post("/api/history")
def api_history_create(req: dict, current_user: dict = Depends(get_current_user)):
    """Insert a generation record into SQLite."""
    elapsed = req.get("duration_sec", req.get("elapsed", 0))
    _insert_generation(req, elapsed, user_id=_user_id(current_user))
    return {"ok": True}


@app.get("/api/history/user-counts")
def api_history_user_counts(current_user: dict = Depends(require_admin)):
    """Return lightweight visible generation counts grouped by user."""
    conn = sqlite3.connect(GEN_DB)
    where_clause, params = _history_where_params("all", "", current_user)
    rows = conn.execute(
        "SELECT user_id, COUNT(*) FROM generations" + where_clause + " GROUP BY user_id",
        params,
    ).fetchall()
    conn.close()
    return {"ok": True, "counts": {str(uid or ""): int(count or 0) for uid, count in rows if uid}}


def _history_detail_visible(row: dict, current_user: dict | None) -> bool:
    uid = _user_id(current_user or {})
    is_owner = bool(uid and row.get("user_id") == uid)
    is_admin = _is_admin_user(current_user)
    is_deleted = bool(row.get("deleted_at"))
    is_hidden = bool(row.get("is_hidden"))
    if str(row.get("protection_status") or IMAGE_PROTECTION_SAFE) == IMAGE_PROTECTION_PENDING:
        return is_owner or is_admin
    if is_deleted:
        return is_owner or is_admin
    if is_hidden and not (is_owner or is_admin):
        return False
    if is_owner or is_admin:
        return True
    return bool(row.get("is_public"))


@app.get("/api/history/{item_id}")
def api_history_detail(item_id: str, current_user: dict | None = Depends(get_current_user_optional)):
    """Return a single full history record for reuse/lightbox details."""
    _require_api_scopes(current_user or {}, "result:read")
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    row_obj = conn.execute(
        "SELECT generations.*, generations.rowid AS history_rowid FROM generations WHERE id=?",
        (item_id,),
    ).fetchone()
    if not row_obj:
        conn.close()
        raise HTTPException(404, "Record not found")
    row = dict(row_obj)
    if not _history_detail_visible(row, current_user):
        conn.close()
        raise HTTPException(403, "无权查看该记录")
    row["username"] = _history_username_map([row.get("user_id", "")]).get(row.get("user_id", ""), "")
    conn.close()
    return {"ok": True, "data": _gen_db_to_record(row, compact=False)}


@app.delete("/api/history/{item_id}")
def api_history_delete(item_id: str, current_user: dict = Depends(get_current_user)):
    """Soft-delete a generation record while keeping image files untouched."""
    deleted_at = _soft_delete_history_item(item_id, current_user)
    _notify_history_update("delete", [item_id], current_user, deleted_at=deleted_at)
    return {"ok": True, "deleted": True, "deleted_at": deleted_at}


def _soft_delete_history_item(item_id: str, current_user: dict) -> str:
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    _history_owner_check(conn, item_id, current_user, allow_deleted=True)
    deleted_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE generations SET deleted_at=?, deleted_by=? WHERE id=?",
        (deleted_at, current_user.get("sub", ""), item_id),
    )
    conn.commit()
    conn.close()
    global history
    item = next((h for h in history if h["id"] == item_id), None)
    if item:
        item["is_deleted"] = True
        item["deleted_at"] = deleted_at
        item["deleted_by"] = current_user.get("sub", "")
        save_history()
    return deleted_at


@app.post("/api/history/{item_id}/video-frame")
def api_history_video_frame(item_id: str, body: dict, current_user: dict = Depends(get_current_user)):
    """Extract a video frame for preview reuse, card cover, or workflow import."""
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    try:
        row = _history_owner_check(conn, item_id, current_user)
        video_rel = row["image_path"]
        prompt = row["prompt"] or ""
    finally:
        conn.close()
    media_type = output_media_type(video_rel)
    if media_type != "video":
        raise HTTPException(400, "History item is not a video")
    time_sec = body.get("time", 0) if isinstance(body, dict) else 0
    set_cover = bool(body.get("set_cover")) if isinstance(body, dict) else False
    import_input = bool(body.get("import_input")) if isinstance(body, dict) else False
    data = _extract_history_video_frame(
        video_rel,
        item_id,
        time_sec,
        current_user,
        copy_to_input=import_input,
    )
    if set_cover:
        _update_generation_thumb(item_id, data["frame"])
        protection = _scan_generation_cover_thumb(item_id, data["frame"], prompt)
        data["thumb"] = data["frame"]
        data.update({
            "protection_status": protection.status,
            "protection_score": protection.score,
            "protection_reason": protection.reason,
            "protection_source": protection.source,
            "protection_checked_at": getattr(protection, "checked_at", ""),
        })
    return data


def _history_owner_check(conn, item_id: str, current_user: dict, allow_deleted: bool = False):
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT id, image_path, thumb_path, media_type, user_id, deleted_at, is_hidden, hidden_at, params, prompt FROM generations WHERE id=?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Record not found")
    if not _is_admin_user(current_user) and row["user_id"] != current_user.get("sub"):
        raise HTTPException(403, "无权操作他人的记录")
    if not allow_deleted and row["deleted_at"]:
        raise HTTPException(404, "Record deleted")
    return row


def _history_row_value(row, key: str, default=""):
    if not row:
        return default
    try:
        if key in row.keys():
            return row[key]
    except AttributeError:
        if isinstance(row, dict):
            return row.get(key, default)
    return default


def _history_input_image_refs(row) -> set[str]:
    params = _history_row_value(row, "params", "")
    if isinstance(params, str):
        params = _json_loads_safe(params, {})
    if not isinstance(params, dict):
        return set()
    refs: set[str] = set()
    media_exts = (
        ".png", ".jpg", ".jpeg", ".webp", ".bmp",
        ".mp4", ".webm", ".mov", ".m4v",
        ".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus",
    )
    for key, value in params.items():
        if not isinstance(value, str):
            continue
        field = str(key).split("::", 1)[-1].lower()
        if not (
            field.startswith("image")
            or field.startswith("video")
            or field.startswith("audio")
            or field in {"upload", "file"}
        ):
            continue
        rel = value.replace("\\", "/").lstrip("/")
        if rel.lower().endswith(media_exts):
            refs.add(rel)
    return refs


def _history_input_ref_path(rel_path: str, user_id: str) -> str:
    safe = (rel_path or "").replace("\\", "/").lstrip("/")
    if not safe:
        return ""
    parts = safe.split("/")
    owner = user_id or "anonymous"
    if len(parts) < 3 or parts[0] != owner or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[1]):
        return ""
    root = os.path.abspath(COMFYUI_INPUT)
    path = os.path.abspath(os.path.join(root, safe))
    if os.path.commonpath([root, path]) != root:
        raise HTTPException(400, "Invalid image path")
    return path


def _history_input_ref_in_use(conn, rel_path: str, item_id: str, excluding_ids: set[str] | None = None) -> bool:
    if not conn or not rel_path:
        return False
    target = rel_path.replace("\\", "/").lstrip("/")
    excluded = {str(item_id)}
    if excluding_ids:
        excluded.update(str(x) for x in excluding_ids)
    rows = conn.execute("SELECT id, params FROM generations").fetchall()
    for other in rows:
        if str(_history_row_value(other, "id", "")) in excluded:
            continue
        if target in _history_input_image_refs(other):
            return True
    return False


def _delete_history_files(row, conn=None, excluding_ids: set[str] | None = None) -> None:
    image_path = _history_row_value(row, "image_path", "")
    thumb_path = _history_row_value(row, "thumb_path", "")
    item_id = _history_row_value(row, "id", "")
    user_id = _history_row_value(row, "user_id", "")
    candidates = []
    if image_path:
        candidates.append(_safe_rel_path(OUTPUT_DIR, image_path))
        thumb_guess = image_path.rsplit(".", 1)[0] + "_thumb.jpg"
        candidates.append(_safe_rel_path(OUTPUT_DIR, thumb_guess))
    if thumb_path:
        candidates.append(_safe_rel_path(OUTPUT_DIR, thumb_path))
    for rel in _history_input_image_refs(row):
        if _history_input_ref_in_use(conn, rel, item_id, excluding_ids):
            continue
        candidates.append(_history_input_ref_path(rel, user_id))
    seen = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        if os.path.isfile(path):
            os.remove(path)


def _purge_history_record(conn, item_id: str, current_user: dict) -> bool:
    row = _history_owner_check(conn, item_id, current_user, allow_deleted=True)
    _delete_history_files(row, conn)
    conn.execute("DELETE FROM generations WHERE id=?", (item_id,))
    global history
    history = [h for h in history if h.get("id") != item_id]
    return True


@app.post("/api/history/{item_id}/restore")
def api_history_restore(item_id: str, current_user: dict = Depends(get_current_user)):
    """Restore a soft-deleted generation record."""
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    _history_owner_check(conn, item_id, current_user, allow_deleted=True)
    conn.execute("UPDATE generations SET deleted_at='', deleted_by='' WHERE id=?", (item_id,))
    conn.commit()
    conn.close()
    item = next((h for h in history if h.get("id") == item_id), None)
    if item:
        item["is_deleted"] = False
        item["deleted_at"] = ""
        item["deleted_by"] = ""
        save_history()
    _notify_history_update("restore", [item_id], current_user)
    return {"ok": True, "restored": True}


@app.post("/api/history/{item_id}/permanent-delete")
def api_history_permanent_delete(item_id: str, current_user: dict = Depends(get_current_user)):
    """Permanently delete a generation record and its files."""
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    _purge_history_record(conn, item_id, current_user)
    conn.commit()
    conn.close()
    save_history()
    _notify_history_update("permanent_delete", [item_id], current_user)
    return {"ok": True, "deleted": True}


@app.post("/api/history/batch-restore")
def api_history_batch_restore(body: dict, current_user: dict = Depends(get_current_user)):
    ids = [str(x) for x in body.get("ids", []) if str(x)]
    if not ids:
        raise HTTPException(400, "ids required")
    restored = 0
    for item_id in ids:
        try:
            api_history_restore(item_id, current_user)
            restored += 1
        except HTTPException as e:
            if e.status_code in (403, 404):
                continue
            raise
    return {"ok": True, "restored": restored}


@app.post("/api/history/batch-permanent-delete")
def api_history_batch_permanent_delete(body: dict, current_user: dict = Depends(get_current_user)):
    ids = [str(x) for x in body.get("ids", []) if str(x)]
    if not ids:
        raise HTTPException(400, "ids required")
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    deleted = 0
    deleted_ids = []
    for item_id in ids:
        try:
            _purge_history_record(conn, item_id, current_user)
            deleted += 1
            deleted_ids.append(item_id)
        except HTTPException as e:
            if e.status_code in (403, 404):
                continue
            raise
    conn.commit()
    conn.close()
    save_history()
    _notify_history_update("permanent_delete", deleted_ids, current_user)
    return {"ok": True, "deleted": deleted}


@app.post("/api/history/trash/clear")
def api_history_clear_trash(current_user: dict = Depends(get_current_user)):
    """Permanently delete every deleted record the current user can manage."""
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    if _is_admin_user(current_user):
        rows = conn.execute("SELECT id, image_path, thumb_path, user_id, deleted_at, params FROM generations WHERE COALESCE(deleted_at, '') != ''").fetchall()
    else:
        rows = conn.execute(
            "SELECT id, image_path, thumb_path, user_id, deleted_at, params FROM generations WHERE user_id=? AND COALESCE(deleted_at, '') != ''",
            (current_user.get("sub", ""),),
        ).fetchall()
    deleted_ids = [row["id"] for row in rows]
    for row in rows:
        _delete_history_files(row, conn, set(deleted_ids))
    if deleted_ids:
        placeholders = ",".join("?" for _ in deleted_ids)
        conn.execute(f"DELETE FROM generations WHERE id IN ({placeholders})", deleted_ids)
    conn.commit()
    conn.close()
    if deleted_ids:
        global history
        deleted_set = set(deleted_ids)
        history = [h for h in history if h.get("id") not in deleted_set]
        save_history()
        _notify_history_update("permanent_delete", deleted_ids, current_user)
    return {"ok": True, "deleted": len(deleted_ids)}


@app.post("/api/history/{item_id}/share")
def api_history_share(item_id: str, body: dict, current_user: dict = Depends(get_current_user)):
    is_public = 1 if body.get("is_public", True) else 0
    conn = sqlite3.connect(GEN_DB)
    _history_owner_check(conn, item_id, current_user)
    conn.execute("UPDATE generations SET is_public=? WHERE id=?", (is_public, item_id))
    conn.commit()
    conn.close()
    return {"ok": True, "is_public": bool(is_public)}


@app.post("/api/history/{item_id}/hide")
def api_history_hide(item_id: str, body: dict, current_user: dict = Depends(get_current_user)):
    is_hidden = 1 if body.get("is_hidden", True) else 0
    hidden_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if is_hidden else ""
    hidden_by = current_user.get("sub", "") if is_hidden else ""
    conn = sqlite3.connect(GEN_DB)
    _history_owner_check(conn, item_id, current_user)
    conn.execute(
        "UPDATE generations SET is_hidden=?, hidden_at=?, hidden_by=? WHERE id=?",
        (is_hidden, hidden_at, hidden_by, item_id),
    )
    conn.commit()
    conn.close()
    item = next((h for h in history if h.get("id") == item_id), None)
    if item:
        item["is_hidden"] = bool(is_hidden)
        item["hidden_at"] = hidden_at
        item["hidden_by"] = hidden_by
        save_history()
    _notify_history_update("hide" if is_hidden else "unhide", [item_id], current_user, hidden_at=hidden_at)
    return {"ok": True, "is_hidden": bool(is_hidden), "hidden_at": hidden_at}


@app.post("/api/history/{item_id}/protection")
def api_history_protection(item_id: str, body: dict, current_user: dict = Depends(require_admin)):
    if current_user.get("role") != "admin" and _get_user_role(current_user.get("sub", "")) != "admin":
        raise HTTPException(403, "Admin permission required")
    status = str(body.get("protection_status") or "").strip().lower()
    if not status:
        status = IMAGE_PROTECTION_PROTECTED if body.get("protected") else IMAGE_PROTECTION_SAFE
    if status not in {IMAGE_PROTECTION_SAFE, IMAGE_PROTECTION_PROTECTED}:
        raise HTTPException(400, "protection_status must be safe or protected")
    score = 1.0 if status == IMAGE_PROTECTION_PROTECTED else 0.0
    reason = str(body.get("reason") or "").strip()
    if not reason:
        reason = "admin manual protected" if status == IMAGE_PROTECTION_PROTECTED else "admin manual safe"
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(GEN_DB)
    _history_owner_check(conn, item_id, current_user)
    conn.close()
    _update_generation_protection(item_id, status, score, reason, "manual-admin", checked_at)
    _notify_history_update(
        "protection",
        [item_id],
        current_user,
        protection_status=status,
        protection_score=score,
        protection_reason=reason,
        protection_source="manual-admin",
        protection_checked_at=checked_at,
    )
    return {
        "ok": True,
        "protection_status": status,
        "protection_score": score,
        "protection_reason": reason,
        "protection_source": "manual-admin",
        "protection_checked_at": checked_at,
    }


@app.post("/api/history/batch-delete")
def api_history_batch_delete(body: dict, current_user: dict = Depends(get_current_user)):
    ids = [str(x) for x in body.get("ids", []) if str(x)]
    if not ids:
        raise HTTPException(400, "ids required")
    deleted = 0
    deleted_ids = []
    deleted_at = ""
    for item_id in ids:
        try:
            deleted_at = _soft_delete_history_item(item_id, current_user)
            deleted += 1
            deleted_ids.append(item_id)
        except HTTPException as e:
            if e.status_code in (403, 404):
                continue
            raise
    _notify_history_update("delete", deleted_ids, current_user, deleted_at=deleted_at)
    return {"ok": True, "deleted": deleted}


@app.post("/api/history/batch-download")
def api_history_batch_download(body: dict, current_user: dict = Depends(get_current_user)):
    ids = [str(x) for x in body.get("ids", []) if str(x)]
    if not ids:
        raise HTTPException(400, "ids required")
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    rows = []
    for item_id in ids:
        try:
            rows.append(_history_owner_check(conn, item_id, current_user))
        except HTTPException:
            pass
    conn.close()
    if not rows:
        raise HTTPException(404, "No downloadable records")
    zip_name = f"ez_comfyui_history_{int(time.time())}.zip"
    zip_path = os.path.join("/private/tmp", zip_name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for row in rows:
            rel = row["image_path"]
            p = _safe_rel_path(OUTPUT_DIR, rel)
            if os.path.isfile(p):
                zf.write(p, arcname=os.path.basename(rel))
    return FileResponse(zip_path, media_type="application/zip", filename=zip_name)


@app.delete("/api/history")
def api_history_clear(current_user: dict = Depends(get_current_user)):
    """Move all generation records for the current user to trash."""
    user_id = current_user.get("sub", "")
    deleted_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(GEN_DB)
    conn.execute(
        "UPDATE generations SET deleted_at=?, deleted_by=? WHERE user_id=? AND COALESCE(deleted_at, '') = ''",
        (deleted_at, user_id, user_id),
    )
    conn.commit()
    conn.close()
    changed = False
    for item in history:
        if item.get("user_id") == user_id and not item.get("deleted_at"):
            item["is_deleted"] = True
            item["deleted_at"] = deleted_at
            item["deleted_by"] = user_id
            changed = True
    if changed:
        save_history()
    return {"ok": True, "deleted": True, "deleted_at": deleted_at}


def _history_media_row_for_path(rel_path: str) -> dict | None:
    """Find the generation row that owns an output media or thumbnail path."""
    safe = (rel_path or "").replace("\\", "/").lstrip("/")
    if not safe:
        return None
    conn = sqlite3.connect(GEN_DB)
    conn.row_factory = sqlite3.Row
    try:
        row_obj = conn.execute(
            "SELECT generations.*, generations.rowid AS history_rowid FROM generations "
            "WHERE image_path=? OR thumb_path=? "
            "ORDER BY history_rowid DESC LIMIT 1",
            (safe, safe),
        ).fetchone()
        return dict(row_obj) if row_obj else None
    finally:
        conn.close()


def _assert_history_media_visible(rel_path: str, current_user: dict | None):
    row = _history_media_row_for_path(rel_path)
    if not row:
        raise HTTPException(404)
    if not _history_detail_visible(row, current_user):
        raise HTTPException(403, "无权查看该媒体")


@app.get("/api/images/{filename:path}")
def api_image(
    filename: str,
    download: bool = False,
    current_user: dict | None = Depends(get_current_user_optional),
):
    """Serve generated media when the owning history record is visible."""
    _require_api_scopes(current_user or {}, "result:read")
    safe = (filename or "").replace("\\", "/").lstrip("/")
    path = _safe_rel_path(OUTPUT_DIR, safe)
    if os.path.isfile(path):
        _assert_history_media_visible(safe, current_user)
        if download:
            return FileResponse(
                path,
                media_type=_image_media_type(path, "image/png"),
                filename=os.path.basename(path),
            )
        return FileResponse(path, media_type=_image_media_type(path, "image/png"))
    raise HTTPException(404)


@app.get("/api/thumbs/{filename:path}")
def api_thumb(filename: str, current_user: dict | None = Depends(get_current_user_optional)):
    """Serve thumbnails when the owning history record is visible."""
    _require_api_scopes(current_user or {}, "result:read")
    safe = (filename or "").replace("\\", "/").lstrip("/")
    path = _safe_rel_path(OUTPUT_DIR, safe)
    if os.path.isfile(path):
        _assert_history_media_visible(safe, current_user)
        return FileResponse(path, media_type=_image_media_type(path, "image/jpeg"))
    raise HTTPException(404)


# ══════════════════════════════════════════════════════════════════════════
#  Auth Routes
# ══════════════════════════════════════════════════════════════════════════


class AuthRequest(BaseModel):
    username: str
    password: str


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class APIKeyCreateRequest(BaseModel):
    name: str
    scopes: list[str] = Field(default_factory=lambda: list(API_KEY_DEFAULT_SCOPES))
    expires_at: Optional[str] = None


class APIKeyRotateRequest(BaseModel):
    name: Optional[str] = None
    scopes: Optional[list[str]] = None
    expires_at: Optional[str] = None


class AgentConnectionCreateRequest(BaseModel):
    api_key_id: Optional[str] = None
    name: Optional[str] = None


class AgentExchangeRequest(BaseModel):
    bootstrap_token: str
    agent_name: Optional[str] = None


class AdminUserUpdateRequest(BaseModel):
    role: Optional[str] = None
    disabled: Optional[bool] = None
    new_password: Optional[str] = None


class AdminUserCreateRequest(BaseModel):
    username: str
    password: str
    role: str = "user"


class SiteNotificationCreateRequest(BaseModel):
    title: str
    content: str


class SiteNotificationUpdateRequest(BaseModel):
    title: str
    content: str


class SiteNotificationDismissRequest(BaseModel):
    notification_id: Optional[int] = None


class PushDeviceRegistrationRequest(BaseModel):
    installation_id: str
    device_token: str
    environment: str
    bundle_id: str = APNS_BUNDLE_ID
    task_enabled: bool = True
    site_enabled: bool = True


class PushDeviceDisableRequest(BaseModel):
    installation_id: str


def _site_notification_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "created_by": row["created_by"] or "",
        "created_by_username": row["created_by_username"] or "",
        "created_at": row["created_at"],
    }


def _validate_site_notification_payload(title: str, content: str) -> tuple[str, str]:
    title = (title or "").strip()
    content = (content or "").strip()
    if len(title) < 1:
        raise HTTPException(400, "Notification title is required")
    if len(content) < 1:
        raise HTTPException(400, "Notification content is required")
    if len(title) > 120:
        raise HTTPException(400, "Notification title is too long")
    if len(content) > 4000:
        raise HTTPException(400, "Notification content is too long")
    return title, content


def _fetch_site_notification(conn: sqlite3.Connection, notification_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT n.id, n.title, n.content, n.created_by, n.created_at,
               COALESCE(u.username, '') AS created_by_username
          FROM site_notifications n
          LEFT JOIN users u ON u.id = n.created_by
         WHERE n.id=?
        """,
        (notification_id,),
    ).fetchone()


@app.post("/auth/register")
def auth_register(req: AuthRequest, response: Response, request: Request):
    username = req.username.strip()
    password = req.password
    _check_auth_rate_limit(request, "register", username)
    if len(username) < 2 or len(password) < 6:
        raise HTTPException(400, "Username (min 2) or password (min 6) too short")
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    user_id = str(uuid.uuid4())[:8]
    conn = sqlite3.connect(AUTH_DB)
    try:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        role = "admin" if user_count == 0 else "user"
        conn.execute("INSERT INTO users (id, username, password_hash, role) VALUES (?, ?, ?, ?)",
                     (user_id, username, hashed, role))
        conn.commit()
        token = _create_token(user_id, username)
        _set_auth_cookie(response, token, request)
        _clear_auth_rate_limit(request, "register", username)
        conn.close()
        return {"id": user_id, "username": username, "role": role, "token": token}
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(409, "Username already exists")


@app.post("/auth/login")
def auth_login(req: AuthRequest, response: Response, request: Request):
    username = req.username.strip()
    password = req.password
    _check_auth_rate_limit(request, "login", username)
    if not username:
        raise HTTPException(400, "Username is required")
    if not password:
        raise HTTPException(400, "Password is required")
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Username does not exist")
    if row and row["disabled"]:
        raise HTTPException(403, "User disabled")
    if not bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        raise HTTPException(401, "Incorrect password")
    token = _create_token(row["id"], row["username"])
    _set_auth_cookie(response, token, request)
    _clear_auth_rate_limit(request, "login", username)
    return {"id": row["id"], "username": row["username"], "role": row["role"], "token": token}


@app.post("/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/auth/me")
def auth_me(current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT id, username, role, disabled, avatar, created_at FROM users WHERE id=?",
                       (current_user["sub"],)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "User not found")
    return {"id": row["id"], "username": row["username"], "role": row["role"],
            "disabled": bool(row["disabled"]),
            "avatar": row["avatar"], "created_at": row["created_at"]}


@app.get("/api/keys/scopes")
def api_key_scopes():
    return {
        "ok": True,
        "scopes": [
            {"name": name, "description": description, "default": name in API_KEY_DEFAULT_SCOPES}
            for name, description in API_KEY_SCOPE_DESCRIPTIONS.items()
        ],
    }


@app.get("/api/keys/agent-skill")
def api_key_agent_skill(current_user: dict = Depends(require_interactive_user)):
    skill_path = _agent_skill_path()
    if not skill_path.is_file():
        raise HTTPException(404, "Agent skill not found")
    return {
        "ok": True,
        "skill_name": "ez-comfyui-agent-api",
        "filename": "SKILL.md",
        "url": "/agent",
        "content": skill_path.read_text("utf-8"),
    }


def _agent_skill_path() -> Path:
    return Path(__file__).parent / "skills" / "ez-comfyui-agent-api" / "SKILL.md"


@app.get("/agent", include_in_schema=True)
@app.get("/agent/", include_in_schema=False)
@app.get("/api/keys/agent-skill.md", include_in_schema=True)
def api_key_agent_skill_raw():
    """Serve the current Agent Skill from the public Agent onboarding path."""
    skill_path = _agent_skill_path()
    if not skill_path.is_file():
        raise HTTPException(404, "Agent skill not found")
    return Response(
        content=skill_path.read_text("utf-8"),
        media_type="text/markdown",
        headers={"Cache-Control": "no-cache"},
    )


@app.post("/api/agent/connections")
def agent_connection_create(
    req: AgentConnectionCreateRequest,
    request: Request,
    current_user: dict = Depends(require_interactive_user),
):
    conn = sqlite3.connect(AUTH_DB)
    try:
        parent = _agent_connection_parent(
            conn,
            current_user.get("sub", ""),
            req.api_key_id,
        )
        name = _normalize_agent_connection_name(req.name, f"{parent['name']} Agent")
        data, connect_url = _create_agent_connection(
            conn,
            parent,
            name,
            _public_base_url(request),
        )
        conn.commit()
        return {
            "ok": True,
            "connect_url": connect_url,
            "data": data,
            "warning": "The URL contains a one-time bootstrap token. Share it only with the intended Agent.",
        }
    finally:
        conn.close()


@app.post("/api/agent/exchange")
def agent_exchange(req: AgentExchangeRequest):
    raw_agent_key, data = _exchange_agent_bootstrap(req.bootstrap_token, req.agent_name)
    return {
        "ok": True,
        "agent_key": raw_agent_key,
        "data": data,
        "warning": "Save this Agent key in the Agent secret store. It will not be shown again.",
    }


@app.get("/api/agent/connections")
def agent_connection_list(current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT * FROM agent_connections
         WHERE user_id=? AND COALESCE(revoked_at, '') = ''
         ORDER BY datetime(created_at) DESC, rowid DESC
        """,
        (current_user.get("sub", ""),),
    ).fetchall()
    conn.close()
    return {"ok": True, "data": [_agent_connection_public_record(row) for row in rows]}


@app.delete("/api/agent/connections/{connection_id}")
def agent_connection_delete(
    connection_id: str,
    current_user: dict = Depends(require_interactive_user),
):
    conn = sqlite3.connect(AUTH_DB)
    cur = conn.execute(
        "DELETE FROM agent_connections WHERE id=? AND user_id=?",
        (connection_id, current_user.get("sub", "")),
    )
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(404, "Agent connection not found")
    conn.commit()
    conn.close()
    _forget_api_key_runtime_state(f"agent:{connection_id}")
    return {"ok": True, "id": connection_id, "deleted": True, "changed": True}


@app.post("/api/keys")
def api_key_create(req: APIKeyCreateRequest, current_user: dict = Depends(require_interactive_user)):
    name = _normalize_api_key_name(req.name)
    scopes = _normalize_api_key_scopes(req.scopes)
    expires_at = _normalize_api_key_expiry(req.expires_at)
    conn = sqlite3.connect(AUTH_DB)
    try:
        raw_key, public_record = _insert_api_key(
            conn,
            current_user.get("sub", ""),
            name,
            scopes,
            expires_at,
        )
        conn.commit()
        return {
            "ok": True,
            "key": raw_key,
            "data": public_record,
            "warning": "Save this key now. It will not be shown again.",
        }
    finally:
        conn.close()


@app.get("/api/keys")
def api_key_list(current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM api_keys WHERE user_id=? AND COALESCE(revoked_at, '') = '' ORDER BY datetime(created_at) DESC, rowid DESC",
        (current_user.get("sub", ""),),
    ).fetchall()
    conn.close()
    return {"ok": True, "data": [_api_key_public_record(row) for row in rows]}


@app.post("/api/keys/{key_id}/rotate")
def api_key_rotate(
    key_id: str,
    req: APIKeyRotateRequest,
    current_user: dict = Depends(require_interactive_user),
):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    old = conn.execute(
        "SELECT * FROM api_keys WHERE id=? AND user_id=?",
        (key_id, current_user.get("sub", "")),
    ).fetchone()
    if not old:
        conn.close()
        raise HTTPException(404, "API key not found")
    try:
        name = _normalize_api_key_name(req.name if req.name is not None else old["name"])
        old_scopes = _api_key_scopes_from_row(old)
        scopes = _normalize_api_key_scopes(req.scopes if req.scopes is not None else old_scopes)
        expires_at = _normalize_api_key_expiry(req.expires_at if req.expires_at is not None else old["expires_at"])
        agent_connection_ids = [
            row[0] for row in conn.execute(
                "SELECT id FROM agent_connections WHERE api_key_id=? AND user_id=?",
                (key_id, current_user.get("sub", "")),
            ).fetchall()
        ]
        conn.execute(
            "DELETE FROM agent_connections WHERE api_key_id=? AND user_id=?",
            (key_id, current_user.get("sub", "")),
        )
        conn.execute(
            "DELETE FROM api_keys WHERE id=? AND user_id=?",
            (key_id, current_user.get("sub", "")),
        )
        raw_key, public_record = _insert_api_key(
            conn,
            current_user.get("sub", ""),
            name,
            scopes,
            expires_at,
        )
        conn.commit()
        _forget_api_key_runtime_state(key_id)
        for connection_id in agent_connection_ids:
            _forget_api_key_runtime_state(f"agent:{connection_id}")
        return {
            "ok": True,
            "key": raw_key,
            "data": public_record,
            "deleted_key_id": key_id,
            "warning": "Save this key now. It will not be shown again.",
        }
    finally:
        conn.close()


@app.delete("/api/keys/{key_id}")
def api_key_revoke(key_id: str, current_user: dict = Depends(require_interactive_user)):
    conn = sqlite3.connect(AUTH_DB)
    agent_connection_ids = [
        row[0] for row in conn.execute(
            "SELECT id FROM agent_connections WHERE api_key_id=? AND user_id=?",
            (key_id, current_user.get("sub", "")),
        ).fetchall()
    ]
    conn.execute(
        "DELETE FROM agent_connections WHERE api_key_id=? AND user_id=?",
        (key_id, current_user.get("sub", "")),
    )
    cur = conn.execute(
        "DELETE FROM api_keys WHERE id=? AND user_id=?",
        (key_id, current_user.get("sub", "")),
    )
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(404, "API key not found")
    conn.commit()
    conn.close()
    _forget_api_key_runtime_state(key_id)
    for connection_id in agent_connection_ids:
        _forget_api_key_runtime_state(f"agent:{connection_id}")
    return {"ok": True, "id": key_id, "deleted": True, "changed": True}


@app.post("/auth/change-password")
def auth_change_password(req: PasswordChangeRequest, current_user: dict = Depends(get_current_user)):
    if len(req.new_password) < 6:
        raise HTTPException(400, "New password too short")
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT password_hash FROM users WHERE id=?", (current_user["sub"],)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "User not found")
    if not bcrypt.checkpw(req.current_password.encode(), row["password_hash"].encode()):
        conn.close()
        raise HTTPException(403, "Current password is incorrect")
    hashed = bcrypt.hashpw(req.new_password.encode(), bcrypt.gensalt()).decode()
    conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hashed, current_user["sub"]))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/users")
def api_users_list(current_user: dict = Depends(require_admin)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, username, role, disabled, avatar, created_at FROM users ORDER BY created_at ASC"
    ).fetchall()

    gen_conn = sqlite3.connect(GEN_DB)
    gen_conn.row_factory = sqlite3.Row
    counts = {
        r["user_id"] or "": int(r["gen_count"] or 0)
        for r in gen_conn.execute(
            "SELECT user_id, COUNT(*) AS gen_count FROM generations GROUP BY user_id"
        ).fetchall()
    }
    gen_conn.close()

    conn.close()
    return {"ok": True, "data": [
        {"id": r["id"], "username": r["username"], "role": r["role"],
         "disabled": bool(r["disabled"]), "avatar": r["avatar"], "created_at": r["created_at"],
         "generation_count": counts.get(r["id"], 0)}
        for r in rows
    ]}


@app.post("/api/users")
def api_user_create(req: AdminUserCreateRequest, current_user: dict = Depends(require_admin)):
    username = req.username.strip()
    password = req.password or ""
    role = req.role if req.role in ("admin", "user") else "user"
    if len(username) < 2:
        raise HTTPException(400, "Username too short")
    if len(password) < 6:
        raise HTTPException(400, "Password too short")
    conn = sqlite3.connect(AUTH_DB)
    try:
        user_id = uuid.uuid4().hex[:8]
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        conn.execute(
            "INSERT INTO users (id, username, password_hash, role, disabled) VALUES (?, ?, ?, ?, 0)",
            (user_id, username, hashed, role),
        )
        conn.commit()
        return {"ok": True, "data": {"id": user_id, "username": username, "role": role, "disabled": False}}
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Username already exists")
    finally:
        conn.close()


@app.put("/api/users/{user_id}")
def api_user_update(user_id: str, req: AdminUserUpdateRequest, current_user: dict = Depends(require_admin)):
    updates = []
    params = []
    if req.role is not None:
        if req.role not in ("admin", "user"):
            raise HTTPException(400, "Invalid role")
        updates.append("role=?")
        params.append(req.role)
    if req.disabled is not None:
        if user_id == current_user.get("sub") and req.disabled:
            raise HTTPException(400, "Cannot disable yourself")
        updates.append("disabled=?")
        params.append(1 if req.disabled else 0)
    if req.new_password:
        if len(req.new_password) < 6:
            raise HTTPException(400, "Password too short")
        updates.append("password_hash=?")
        params.append(bcrypt.hashpw(req.new_password.encode(), bcrypt.gensalt()).decode())
    if not updates:
        return {"ok": True}
    params.append(user_id)
    conn = sqlite3.connect(AUTH_DB)
    cur = conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE id=?", params)
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "User not found")
    return {"ok": True}


@app.delete("/api/users/{user_id}")
def api_user_delete(user_id: str, current_user: dict = Depends(require_admin)):
    if user_id == current_user.get("sub"):
        raise HTTPException(400, "Cannot delete yourself")
    conn = sqlite3.connect(AUTH_DB)
    cur = conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "User not found")
    return {"ok": True}


@app.get("/api/system-settings")
def api_system_settings_get(current_user: dict = Depends(require_admin)):
    return {"ok": True, "data": _load_system_settings()}


@app.put("/api/system-settings")
def api_system_settings_put(req: dict, current_user: dict = Depends(require_admin)):
    return {"ok": True, "data": _update_system_settings(req)}


@app.post("/api/system-settings/llm/test")
def api_llm_api_test(req: dict, current_user: dict = Depends(require_admin)):
    raw = req.get("llm_api") if isinstance(req, dict) and isinstance(req.get("llm_api"), dict) else {}
    cfg = configure_llm_client(_restore_llm_test_secret(raw), include_api_key=True)
    try:
        response = chat_completion(
            [{"role": "user", "content": "Reply with pong only."}],
            base_url=cfg.get("base_url"),
            model=cfg.get("model"),
            api_key=cfg.get("api_key"),
            temperature=0,
            max_tokens=16,
            timeout=cfg.get("timeout"),
        )
    except Exception as e:
        raise HTTPException(502, f"LLM API 测试失败: {e}") from e
    content = ""
    try:
        content = str(response["choices"][0]["message"]["content"] or "").strip()
    except Exception:
        content = ""
    return {
        "ok": True,
        "provider": llm_provider_name(str(cfg.get("model") or "")),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "reply": content,
    }


@app.get("/api/site-notifications")
def api_site_notifications(current_user: dict | None = Depends(get_current_user_optional)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    latest_row = conn.execute("SELECT COALESCE(MAX(id), 0) AS latest_id FROM site_notifications").fetchone()
    latest_id = int(latest_row["latest_id"] or 0)
    suppressed_until_id = 0
    user_id = (current_user or {}).get("sub", "")
    if user_id:
        state = conn.execute(
            "SELECT suppressed_until_id FROM site_notification_state WHERE user_id=?",
            (user_id,),
        ).fetchone()
        suppressed_until_id = int((state and state["suppressed_until_id"]) or 0)
    rows = conn.execute(
        """
        SELECT n.id, n.title, n.content, n.created_by, n.created_at,
               COALESCE(u.username, '') AS created_by_username
          FROM site_notifications n
          LEFT JOIN users u ON u.id = n.created_by
         WHERE n.id > ?
         ORDER BY n.id ASC
        """,
        (suppressed_until_id,),
    ).fetchall()
    conn.close()
    return {
        "ok": True,
        "data": [_site_notification_row(row) for row in rows],
        "latest_id": latest_id,
        "suppressed_until_id": suppressed_until_id,
    }


@app.get("/api/site-notifications/admin")
def api_site_notifications_admin(current_user: dict = Depends(require_admin)):
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT n.id, n.title, n.content, n.created_by, n.created_at,
               COALESCE(u.username, '') AS created_by_username
          FROM site_notifications n
          LEFT JOIN users u ON u.id = n.created_by
         ORDER BY n.id DESC
         LIMIT 100
        """
    ).fetchall()
    conn.close()
    return {"ok": True, "data": [_site_notification_row(row) for row in rows]}


@app.post("/api/site-notifications")
def api_site_notification_create(req: SiteNotificationCreateRequest, current_user: dict = Depends(require_admin)):
    title, content = _validate_site_notification_payload(req.title, req.content)
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "INSERT INTO site_notifications (title, content, created_by) VALUES (?, ?, ?)",
        (title, content, current_user.get("sub", "")),
    )
    conn.commit()
    row = _fetch_site_notification(conn, int(cur.lastrowid))
    conn.close()
    payload = _site_notification_row(row)
    try:
        enqueue_broadcast_notification(
            AUTH_DB,
            event_key=f"site-notification:{payload['id']}",
            title=payload["title"],
            body=payload["content"],
            deep_link=f"?ez_push=site&notification_id={payload['id']}",
            data={"notification_id": payload["id"]},
        )
    except Exception as exc:
        add_log("warn", "push", "系统通知推送入队失败", details=str(exc)[:300])
    return {"ok": True, "data": payload}


@app.put("/api/site-notifications/{notification_id}")
def api_site_notification_update(
    notification_id: int,
    req: SiteNotificationUpdateRequest,
    current_user: dict = Depends(require_admin),
):
    title, content = _validate_site_notification_payload(req.title, req.content)
    conn = sqlite3.connect(AUTH_DB)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "UPDATE site_notifications SET title=?, content=? WHERE id=?",
        (title, content, notification_id),
    )
    conn.commit()
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(404, "Notification not found")
    row = _fetch_site_notification(conn, notification_id)
    conn.close()
    return {"ok": True, "data": _site_notification_row(row)}


@app.delete("/api/site-notifications/{notification_id}")
def api_site_notification_delete(notification_id: int, current_user: dict = Depends(require_admin)):
    conn = sqlite3.connect(AUTH_DB)
    cur = conn.execute("DELETE FROM site_notifications WHERE id=?", (notification_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "Notification not found")
    return {"ok": True, "id": notification_id}


@app.post("/api/site-notifications/dismiss")
def api_site_notification_dismiss(req: SiteNotificationDismissRequest, current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect(AUTH_DB)
    latest_row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM site_notifications").fetchone()
    latest_id = int((latest_row and latest_row[0]) or 0)
    target_id = int(req.notification_id or latest_id or 0)
    target_id = max(0, min(target_id, latest_id))
    conn.execute(
        """
        INSERT INTO site_notification_state (user_id, suppressed_until_id, updated_at)
        VALUES (?, ?, datetime('now','localtime'))
        ON CONFLICT(user_id) DO UPDATE SET
          suppressed_until_id=max(site_notification_state.suppressed_until_id, excluded.suppressed_until_id),
          updated_at=datetime('now','localtime')
        """,
        (current_user.get("sub", ""), target_id),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "suppressed_until_id": target_id}


@app.get("/api/push/status")
def api_push_status(current_user: dict = Depends(get_current_user)):
    devices = list_user_devices(AUTH_DB, _user_id(current_user))
    return {
        "ok": True,
        "server_configured": apns_configured(),
        "active_devices": sum(1 for device in devices if device.get("active")),
        "devices": devices,
    }


@app.post("/api/push/devices")
def api_push_device_register(
    req: PushDeviceRegistrationRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        device = register_push_device(
            AUTH_DB,
            user_id=_user_id(current_user),
            installation_id=req.installation_id,
            device_token=req.device_token,
            environment=req.environment,
            bundle_id=req.bundle_id,
            task_enabled=req.task_enabled,
            site_enabled=req.site_enabled,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "server_configured": apns_configured(), "device": device}


@app.delete("/api/push/devices")
def api_push_device_disable(
    req: PushDeviceDisableRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        disabled = disable_push_device(
            AUTH_DB,
            user_id=_user_id(current_user),
            installation_id=req.installation_id,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "disabled": disabled}


# ══════════════════════════════════════════════════════════════════════════
#  WebSocket
# ══════════════════════════════════════════════════════════════════════════

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    ws_user = _get_user_from_token(
        ws.cookies.get(AUTH_COOKIE_NAME) or ws.query_params.get("token")
    )
    await ws.accept()
    ws_clients.append(ws)
    ws_client_users[ws] = ws_user or {}
    try:
        while True:
            data = await ws.receive_text()
            if data == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        if ws in ws_clients:
            ws_clients.remove(ws)
        ws_client_users.pop(ws, None)


# ══════════════════════════════════════════════════════════════════════════
#  API: NODES
# ══════════════════════════════════════════════════════════════════════════

def _check_node_http(node: dict) -> bool:
    """Check if any instance on the node is reachable via HTTP."""
    for inst in node.get("instances", []):
        url = _instance_api_url(node, inst)
        if comfyui_up(base_url=url):
            return True
    return False


def _check_node_ssh(node: dict) -> bool:
    """Check SSH connectivity."""
    if node.get("connection") not in ("local", "remote-ssh"):
        return False
    if node.get("connection") == "local":
        return True
    try:
        ssh = _resolve_ssh_config(node.get("ssh_config", {}))
        if ssh.get("auth") == "password" and ssh.get("password"):
            cmd = ["sshpass", "-p", ssh["password"], "ssh",
                   "-p", str(ssh.get("port", 22)),
                   "-o", "ConnectTimeout=5",
                   f"{ssh.get('user', 'root')}@{node['host']}",
                   "echo", "ok"]
        else:
            cmd = ["ssh", "-p", str(ssh.get("port", 22)),
                   "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
                   f"{ssh.get('user', 'root')}@{node['host']}",
                   "echo", "ok"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() == "ok"
    except Exception:
        return False


def _check_node_systemd(node: dict) -> bool:
    """Check if systemd services for node instances are active."""
    for inst in node.get("instances", []):
        if _check_service_active(node, inst):
            return True
    return False


def _get_instance_status(node: dict, instance: dict) -> dict:
    """Get status for a single instance."""
    url = _instance_api_url(node, instance)
    http_up = comfyui_up(base_url=url)
    q_size = _get_instance_queue_size(url)
    conn = node.get("connection", "local")

    if http_up and q_size > 0:
        status = "running"
    elif http_up and q_size == 0:
        status = "idle"
    elif conn in ("local", "remote-ssh") and _check_service_active(node, instance) and not http_up:
        status = "dead"
    elif conn in ("local", "remote-ssh") and not _check_service_active(node, instance) and not http_up:
        status = "offline"
    elif conn == "remote-http" and not http_up:
        status = "unreachable"
    else:
        status = "unknown"

    return {
        "id": instance.get("id", ""),
        "name": instance["name"],
        "port": instance["port"],
        "status": status,
        "http_up": http_up,
        "queue": q_size,
        "service": instance.get("service", f"comfyui-{instance['name'].lower()}"),
    }


@app.get("/api/nodes")
def api_nodes_list(current_user: dict = Depends(get_current_user)):
    """List all enabled nodes with real-time status."""
    nodes = [_normalize_node(n) for n in _load_nodes() if n.get("enabled", True)]
    result = []
    for node in nodes:
        if not _can_view_node(node, current_user):
            continue
        visible_node_instances = [
            inst for inst in node.get("instances", [])
            if _can_view_instance(inst, current_user)
        ]
        inst_statuses = [_get_instance_status(node, inst) for inst in visible_node_instances]
        http_up = any(s["http_up"] for s in inst_statuses)
        ssh_ok = _check_node_ssh(node)

        # Overall node status
        running = sum(1 for s in inst_statuses if s["status"] == "running")
        idle = sum(1 for s in inst_statuses if s["status"] == "idle")
        dead = sum(1 for s in inst_statuses if s["status"] == "dead")
        offline = sum(1 for s in inst_statuses if s["status"] == "offline")

        result.append({
            "id": node["id"],
            "name": node["name"],
            "host": node["host"],
            "connection": node.get("connection", "local"),
            "enabled": node.get("enabled", True),
            "access": node.get("access"),
            "labels": node.get("labels", []),
            "sort_order": node.get("sort_order", 0),
            "owner_id": node.get("owner_id", ""),
            "shared": bool(node.get("shared", False)),
            "can_manage": _can_manage_node(node, current_user),
            "can_share": _is_admin_user(current_user),
            "http_up": http_up,
            "ssh_ok": ssh_ok,
            "connected": _is_node_connected(node["id"]),
            "instances": inst_statuses,
            "stats": {
                "total": len(inst_statuses),
                "running": running,
                "idle": idle,
                "dead": dead,
                "offline": offline,
            },
        })
    return {"ok": True, "data": result}


@app.get("/api/nodes/{nid}")
def api_node_get(nid: str, current_user: dict = Depends(get_current_user)):
    """Get single node detail with password mask."""
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=True)
    # Mask password
    result = dict(node)
    if "ssh_config" in result and result["ssh_config"].get("password"):
        result["ssh_config"]["password"] = "__MASKED__"
    return {"ok": True, "data": result}


class NodeCreateRequest(BaseModel):
    name: str
    host: str = "127.0.0.1"
    connection: str = "local"
    labels: list[str] = []
    ssh_config: dict = {}
    scan_ports: dict = {}
    instances: list[dict] = []
    sort_order: int = 0
    shared: bool = False


@app.post("/api/nodes")
def api_node_create(req: NodeCreateRequest, current_user: dict = Depends(get_current_user)):
    """Create a new node."""
    nodes = _load_nodes()
    new_node = {
        "id": uuid.uuid4().hex[:12],
        "name": req.name,
        "host": req.host,
        "connection": req.connection,
        "enabled": True,
        "labels": req.labels,
        "ssh_config": req.ssh_config or {"auth": "password", "user": "", "port": 22, "password": ""},
        "scan_ports": req.scan_ports or {"range": "8188-8195", "extra": []},
        "instances": req.instances or [],
        "sort_order": req.sort_order or len(nodes),
        "owner_id": _user_id(current_user),
        "shared": bool(req.shared) if _is_admin_user(current_user) else False,
    }
    nodes.append(new_node)
    _save_nodes(nodes)
    return {"ok": True, "data": new_node}


class NodeUpdateRequest(BaseModel):
    name: Optional[str] = None
    host: Optional[str] = None
    connection: Optional[str] = None
    enabled: Optional[bool] = None
    labels: Optional[list[str]] = None
    ssh_config: Optional[dict] = None
    scan_ports: Optional[dict] = None
    instances: Optional[list[dict]] = None
    sort_order: Optional[int] = None
    shared: Optional[bool] = None


class NodeReorderRequest(BaseModel):
    order: list[dict]

@app.put("/api/nodes/reorder")
def api_node_reorder(req: NodeReorderRequest, current_user: dict = Depends(require_admin)):
    """Reorder nodes."""
    nodes = _load_nodes()
    order_map = {item["id"]: item.get("sort_order", 0) for item in req.order}
    for node in nodes:
        if node["id"] in order_map:
            node["sort_order"] = order_map[node["id"]]
    # Sort nodes list by sort_order
    nodes.sort(key=lambda n: n.get("sort_order", 0))
    _save_nodes(nodes)
    return {"ok": True}
@app.put("/api/nodes/{nid}")
def api_node_update(nid: str, req: NodeUpdateRequest, current_user: dict = Depends(get_current_user)):
    """Update a node (partial merge)."""
    nodes = _load_nodes()
    node = next((n for n in nodes if n["id"] == nid), None)
    node = _ensure_node_access(node, current_user, require_manage=True)

    update_data = {k: v for k, v in req.model_dump(exclude_unset=True).items() if v is not None}
    if "shared" in update_data and not _is_admin_user(current_user):
        del update_data["shared"]
    # Password: __MASKED__ means skip
    if "ssh_config" in update_data and isinstance(update_data["ssh_config"], dict):
        if update_data["ssh_config"].get("password") == "__MASKED__":
            del update_data["ssh_config"]["password"]
            merged_ssh = dict(node.get("ssh_config", {}))
            merged_ssh.update(update_data["ssh_config"])
            update_data["ssh_config"] = merged_ssh
    node.update(update_data)
    _save_nodes(nodes)
    return {"ok": True, "data": node}


@app.delete("/api/nodes/{nid}")
def api_node_delete(nid: str, current_user: dict = Depends(get_current_user)):
    """Delete a node. Must keep at least 1 node."""
    nodes = _load_nodes()
    visible_nodes = [n for n in nodes if _can_manage_node(_normalize_node(n), current_user)]
    if len(nodes) <= 1 or len(visible_nodes) <= 1:
        raise HTTPException(400, "Cannot delete the last node")
    node = next((n for n in nodes if n["id"] == nid), None)
    node = _ensure_node_access(node, current_user, require_manage=True)
    nodes.remove(node)
    _save_nodes(nodes)
    return {"ok": True}


@app.post("/api/nodes/{nid}/instances/{iid}/start")
def api_node_instance_start(nid: str, iid: str, current_user: dict = Depends(get_current_user)):
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=False)
    inst = next((x for x in node.get("instances", []) if x["id"] == iid), None)
    if not inst:
        raise HTTPException(404, "Instance not found")
    if comfyui_up(base_url=_instance_api_url(node, inst)):
        return {"ok": True}
    if node.get("connection") == "remote-http":
        raise HTTPException(400, "Cannot start instance via remote-http")
    if _managed_instance_action(node, inst, "start", reason="node-api"):
        return {"ok": True}
    raise HTTPException(500, "Failed to start instance")


@app.post("/api/nodes/{nid}/instances/{iid}/stop")
def api_node_instance_stop(nid: str, iid: str, current_user: dict = Depends(get_current_user)):
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=True)
    inst = next((x for x in node.get("instances", []) if x["id"] == iid), None)
    if not inst:
        raise HTTPException(404, "Instance not found")
    if node.get("connection") == "remote-http":
        raise HTTPException(400, "Cannot stop instance via remote-http")
    if _managed_instance_action(node, inst, "stop", reason="node-api"):
        _instance_group[inst["name"]] = ""
        _finalize_instance_jobs(inst["name"], "实例已停止")
        _kick_queued_generation_jobs("实例停止后")
        return {"ok": True}
    raise HTTPException(500, "Failed to stop instance")


@app.post("/api/nodes/{nid}/instances/{iid}/restart")
def api_node_instance_restart(nid: str, iid: str, current_user: dict = Depends(get_current_user)):
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=True)
    inst = next((x for x in node.get("instances", []) if x["id"] == iid), None)
    if not inst:
        raise HTTPException(404, "Instance not found")
    if node.get("connection") == "remote-http":
        raise HTTPException(400, "Cannot restart instance via remote-http")
    if _managed_instance_action(node, inst, "restart", reason="node-api"):
        return {"ok": True}
    raise HTTPException(500, "Failed to restart instance")

@app.post("/api/nodes/{nid}/instances/{iid}/force-restart")
def api_node_instance_force_restart(nid: str, iid: str, current_user: dict = Depends(get_current_user)):
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=True)
    inst = next((x for x in node.get("instances", []) if x["id"] == iid), None)
    if not inst:
        raise HTTPException(404, "Instance not found")
    if node.get("connection") == "remote-http":
        raise HTTPException(400, "Cannot force-restart instance via remote-http")
    if _managed_instance_action(node, inst, "force-restart", reason="node-api"):
        return {"ok": True}
    raise HTTPException(500, "Failed to force-restart instance")


@app.post("/api/nodes/{nid}/discover")
def api_node_discover(nid: str, current_user: dict = Depends(get_current_user)):
    """Port scan to discover ComfyUI instances on a node."""
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=True)

    scan_ports = node.get("scan_ports", {})
    port_range = scan_ports.get("range", "8188-8195")
    extra = scan_ports.get("extra", [])

    # Parse port range
    ports = set()
    try:
        if "-" in port_range:
            lo, hi = map(int, port_range.split("-", 1))
            ports.update(range(lo, hi + 1))
        else:
            ports.add(int(port_range))
    except (ValueError, TypeError):
        pass
    for p in extra:
        try:
            ports.add(int(p))
        except (ValueError, TypeError):
            pass

    detected = []
    for port in sorted(ports):
        probe_inst = {"port": port}
        url = _instance_api_url(node, probe_inst)
        try:
            with urllib.request.urlopen(url + "/system_stats", timeout=3) as r:
                is_comfyui = r.status == 200
                q_size = 0
                if is_comfyui:
                    try:
                        q = comfyui_get("/queue", base_url=url)
                        q_size = len(q.get("queue_running", [])) + len(q.get("queue_pending", []))
                    except Exception:
                        pass
                detected.append({"port": port, "comfyui": is_comfyui, "queue": q_size})
        except Exception:
            detected.append({"port": port, "comfyui": False, "queue": 0})

    # Compare with registered instances
    registered_ports = {inst.get("port") for inst in node.get("instances", []) if inst.get("port")}
    new_ports = [d for d in detected if d["comfyui"] and d["port"] not in registered_ports]
    missing_ports = [d for d in detected if d["comfyui"] and d["port"] in registered_ports]

    return {
        "ok": True,
        "data": {
            "detected": detected,
            "new": new_ports,
            "missing": missing_ports,
        }
    }






@app.post("/api/nodes/{nid}/test")
def api_node_test(nid: str, current_user: dict = Depends(get_current_user)):
    """Test connectivity for a node."""
    node = _ensure_node_access(_get_node_by_id(nid), current_user, require_manage=False)
    return {
        "ok": True,
        "data": {
            "http": _check_node_http(node),
            "ssh": _check_node_ssh(node),
            "systemd": _check_node_systemd(node),
        }
    }


# ══════════════════════════════════════════════════════════════════════════
#  API: Nodes - Apply Scan Results
# ══════════════════════════════════════════════════════════════════════════

class ApplyScanRequest(BaseModel):
    selected: list[dict]


@app.post("/api/nodes/{nid}/apply-scan")
def api_node_apply_scan(nid: str, req: ApplyScanRequest, current_user: dict = Depends(get_current_user)):
    """Apply scan results: add new instances to node."""
    nodes = _load_nodes(force=True)
    found = None
    for n in nodes:
        if n["id"] == nid:
            found = n
            break
    found = _ensure_node_access(found, current_user, require_manage=True)
    added = []
    for sel in req.selected:
        port = sel.get("port")
        if not port:
            continue
        existing = [inst for inst in found.get("instances", []) if inst.get("port") == port]
        if existing:
            continue
        idx = len(found.get("instances", [])) + len(added)
        name = chr(65 + idx) if idx < 26 else f"inst-{idx}"
        new_inst = {
            "id": uuid.uuid4().hex[:8],
            "name": name,
            "port": port,
            "service": f"comfyui-{name.lower()}",
            "enabled": True,
            "workflow_dirs": [],
        }
        found["instances"].append(new_inst)
        added.append(new_inst)
    _save_nodes(nodes)
    return {"ok": True, "data": {"added": len(added)}}


# ══════════════════════════════════════════════════════════════════════════
#  Workflow Version Management
# ══════════════════════════════════════════════════════════════════════════

MAX_WORKFLOW_SIZE = 1 * 1024 * 1024

@app.get("/api/workflows/{name}/versions")
def api_workflow_versions(name: str):
    meta = _load_wf_meta()
    entry = meta.get(name, {})
    versions = entry.get("versions", {})
    base = name.replace(".json", "")
    vdir = os.path.join(WORKFLOW_DIR, "__versions", base)
    if os.path.isdir(vdir):
        for vf in sorted(os.listdir(vdir)):
            if vf.endswith(".json"):
                vname = vf.replace(".json", "")
                if vname not in versions:
                    versions[vname] = os.path.join(vdir, vf)
        if versions != entry.get("versions", {}):
            entry["versions"] = versions
            meta[name] = entry
            _write_wf_meta_entry_to_db(name, entry)
            _export_wf_meta_json_from_db()
    return {"versions": versions, "active_version": entry.get("active_version", ""),
            "base": {"filename": name, "path": _resolve_workflow(name) or ""}}

@app.get("/api/workflows/{name}/version-download")
def api_workflow_version_download(name: str, version: str = "v1"):
    meta = _load_wf_meta()
    entry = meta.get(name, {})
    versions = entry.get("versions", {})
    if version == "v1" or version == "base":
        path = _resolve_workflow(name)
        if path: return FileResponse(path, media_type="application/json", filename=f"{name}")
        raise HTTPException(404)
    vpath = versions.get(version, "")
    if not vpath or not os.path.isfile(vpath):
        raise HTTPException(404, f"Version {version} not found")
    base_name = name.replace(".json", "")
    return FileResponse(vpath, media_type="application/json", filename=f"{base_name}_{version}.json")

@app.post("/api/workflows/{name}/upload-version")
async def api_upload_workflow_version(name: str, file: UploadFile = File(...), current_user: dict = Depends(require_admin)):
    content = await _read_upload_limited(file, MAX_WORKFLOW_SIZE, "Workflow")
    try:
        json.loads(content)
    except json.JSONDecodeError as e:
        raise HTTPException(400, f"Invalid JSON: {e}")
    meta = _load_wf_meta()
    if name not in meta:
        raise HTTPException(404, f"Workflow {name} not found")
    entry = meta[name]
    versions = entry.get("versions", {})
    existing_vnums = []
    for k in versions:
        m = re.match(r'v(\d+)', k)
        if m:
            existing_vnums.append(int(m.group(1)))
    next_v = max(existing_vnums, default=0) + 1
    vname = f"v{next_v}"
    base = name.replace(".json", "")
    vdir = os.path.join(WORKFLOW_DIR, "__versions", base)
    os.makedirs(vdir, exist_ok=True)
    vpath = os.path.join(vdir, f"{vname}.json")
    with open(vpath, "wb") as f:
        f.write(content)
    current_path = _resolve_workflow(name)
    if current_path and not versions:
        v1_path = os.path.join(vdir, "v1.json")
        if not os.path.isfile(v1_path):
            import shutil
            shutil.copy2(current_path, v1_path)
            versions["v1"] = v1_path
    versions[vname] = vpath
    entry["versions"] = versions
    entry["active_version"] = vname
    _mark_workflow_new(entry)
    _write_wf_meta_entry_to_db(name, entry)
    _export_wf_meta_json_from_db()
    return {"ok": True, "version": vname, "versions": versions}


@app.post("/api/workflows/{name}/activate-version")
def api_activate_workflow_version(name: str, body: dict, current_user: dict = Depends(require_admin)):
    version = body.get("version", "")
    if not version:
        raise HTTPException(400, "version required")
    meta = _load_wf_meta()
    entry = meta.get(name, {})
    versions = entry.get("versions", {})
    if version not in versions:
        raise HTTPException(404, f"Version {version} not found")
    vpath = versions[version]
    if not os.path.isfile(vpath):
        raise HTTPException(404, f"Version file not found")
    current_path = _resolve_workflow(name)
    if current_path:
        import shutil
        shutil.copy2(vpath, current_path)
    entry["active_version"] = version
    _mark_workflow_new(entry)
    _write_wf_meta_entry_to_db(name, entry)
    _export_wf_meta_json_from_db()
    return {"ok": True, "version": version}


@app.delete("/api/workflows/{name}/versions/{version}")
def api_delete_workflow_version(name: str, version: str, current_user: dict = Depends(require_admin)):
    if version == "v1" or version == "base":
        raise HTTPException(400, "Cannot delete base version")
    meta = _load_wf_meta()
    entry = meta.get(name, {})
    versions = entry.get("versions", {})
    vpath = versions.get(version, "")
    if not vpath:
        raise HTTPException(404, f"Version {version} not found")
    if os.path.isfile(vpath):
        os.remove(vpath)
    del versions[version]
    if entry.get("active_version") == version:
        entry["active_version"] = "v1"
    entry["versions"] = versions
    _write_wf_meta_entry_to_db(name, entry)
    _export_wf_meta_json_from_db()
    return {"ok": True, "deleted": version}

if __name__ == "__main__":
    load_history()
    os.makedirs(HISTORY_DIR, exist_ok=True)
    print(f"🎨 ComfyUI Web v3: http://0.0.0.0:{PORT}")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
