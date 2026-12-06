#!/usr/bin/env python3
"""Durable Provider Hub worker.

Run this as a separate service alongside ``app.py``.  It owns no browser
state and can be restarted safely: cloud jobs are leased in SQLite and a
submission with a known provider task id is only polled, never recreated.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.provider_hub import (  # noqa: E402
    MiniMaxAdapter,
    ProviderError,
    asset_to_data_url,
    decrypt_provider_key,
    download_result,
    ensure_provider_tables,
    normalize_minimax_music_model,
    select_minimax_auth_mode,
)
from modules.apns_push import enqueue_user_notification  # noqa: E402


AUTH_DB = os.environ.get("EZ_AUTH_DB", str(PROJECT_ROOT / "data" / "auth.db"))
GEN_DB = os.environ.get("EZ_GEN_DB", str(PROJECT_ROOT / "data" / "generation.db"))
INPUT_ROOT = Path(os.environ.get("COMFYUI_INPUT", str(PROJECT_ROOT / "data" / "input")))
OUTPUT_ROOT = Path(os.environ.get("OUTPUT_DIR", str(PROJECT_ROOT / "data" / "outputs")))
LEASE_SECONDS = int(os.environ.get("EZ_CLOUD_WORKER_LEASE_SECONDS", "120"))
POLL_SECONDS = int(os.environ.get("EZ_CLOUD_WORKER_INTERVAL_SECONDS", "8"))


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _json(value, default=None):
    try:
        return json.loads(value or "")
    except (TypeError, ValueError, json.JSONDecodeError):
        return default if default is not None else {}


def _mark_capability_unavailable(conn: sqlite3.Connection, job: sqlite3.Row, capability: str, message: str) -> None:
    row = conn.execute("SELECT config_json FROM provider_connections WHERE id=?", (job["connection_id"],)).fetchone()
    config = _json((row and row[0]) or "{}", {})
    if not isinstance(config, dict):
        config = {}
    statuses = config.get("capability_status")
    if not isinstance(statuses, dict):
        statuses = {}
    statuses[str(capability)] = {
        "available": False,
        "code": "capability_unavailable",
        "message": str(message or "当前账号未获该 API 能力"),
        "updated_at": _now(),
    }
    config["capability_status"] = statuses
    conn.execute(
        "UPDATE provider_connections SET config_json=?,updated_at=? WHERE id=?",
        (json.dumps(config, ensure_ascii=False), _now(), job["connection_id"]),
    )
    conn.execute(
        """UPDATE generation_cards SET enabled=0,updated_at=?
           WHERE connection_id=? AND capability=? AND enabled<>0""",
        (_now(), job["connection_id"], str(capability)),
    )
    conn.commit()


def _input_path(filename: str) -> Path:
    root = INPUT_ROOT.resolve()
    candidate = (root / str(filename or "")).resolve()
    if root != candidate and root not in candidate.parents:
        raise ProviderError("unsupported_input", "Reference asset path escapes the input directory")
    return candidate


def _lease_job(conn: sqlite3.Connection, worker_id: str) -> sqlite3.Row | None:
    conn.row_factory = sqlite3.Row
    now = _now()
    lease_until = (datetime.now() + timedelta(seconds=LEASE_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
    row = conn.execute(
        """SELECT * FROM cloud_jobs
           WHERE state IN ('queued','submitting','generating','downloading')
             AND (COALESCE(lease_until,'')='' OR lease_until < ?)
             AND (COALESCE(next_poll_at,'')='' OR next_poll_at <= ?)
           ORDER BY datetime(created_at) ASC LIMIT 1""",
        (now, now),
    ).fetchone()
    if not row:
        return None
    conn.execute(
        "UPDATE cloud_jobs SET lease_owner=?,lease_until=?,attempt=attempt+1,updated_at=? WHERE id=?",
        (worker_id, lease_until, now, row["id"]),
    )
    conn.commit()
    return conn.execute("SELECT * FROM cloud_jobs WHERE id=?", (row["id"],)).fetchone()


def _update_job(conn: sqlite3.Connection, job_id: str, **fields) -> None:
    fields["updated_at"] = _now()
    state = str(fields.get("state") or "")
    if state in {"done", "error"}:
        fields.setdefault("lease_owner", "")
        fields.setdefault("lease_until", "")
    else:
        fields.setdefault("lease_until", (datetime.now() + timedelta(seconds=LEASE_SECONDS)).strftime("%Y-%m-%d %H:%M:%S"))
    assignments = ",".join(f"{key}=?" for key in fields)
    conn.execute(f"UPDATE cloud_jobs SET {assignments} WHERE id=?", [*fields.values(), job_id])
    conn.commit()
    if state in {"done", "error"}:
        row = conn.execute("SELECT user_id FROM cloud_jobs WHERE id=?", (job_id,)).fetchone()
        user_id = str((row and row[0]) or "")
        if user_id:
            failed = state == "error"
            try:
                enqueue_user_notification(
                    AUTH_DB,
                    user_id=user_id,
                    event_key=f"cloud-job:{job_id}:{state}",
                    category="task",
                    title="EZ ComfyUI 云端任务失败" if failed else "EZ ComfyUI 云端任务完成",
                    body="云端任务失败，点击查看原因" if failed else "云端生成结果已准备好，点击查看",
                    deep_link=f"?ez_push=job&job_id={job_id}",
                    data={"job_id": job_id, "status": state, "cloud": True},
                )
            except Exception as exc:
                print(f"[cloud-worker] push enqueue failed for {job_id}: {str(exc)[:200]}")


def _connection_adapter(conn: sqlite3.Connection, row: sqlite3.Row) -> tuple[MiniMaxAdapter, str]:
    connection = conn.execute("SELECT * FROM provider_connections WHERE id=? AND user_id=?", (row["connection_id"], row["user_id"])).fetchone()
    if not connection:
        raise ProviderError("connection_invalid", "API 接入点已删除")
    try:
        request = _json(row["request_json"], {})
        capability = str(request.get("capability") or "")
        auth_mode = str(request.get("auth_mode") or select_minimax_auth_mode(capability, connection) or "")
        api_key, base_url, region = decrypt_provider_key(connection, auth_mode)
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError("connection_invalid", "API 接入点密钥无法解密") from exc
    return MiniMaxAdapter(api_key, base_url, region), connection["display_name"]


def _ensure_generation_columns(conn: sqlite3.Connection) -> None:
    columns = {
        "card_id": "TEXT DEFAULT ''", "executor_id": "TEXT DEFAULT ''", "executor_type": "TEXT DEFAULT ''",
        "access_point_id": "TEXT DEFAULT ''", "provider_type": "TEXT DEFAULT ''", "provider_model": "TEXT DEFAULT ''",
        "connection_alias": "TEXT DEFAULT ''", "provider_task_id": "TEXT DEFAULT ''", "estimated_cost": "REAL",
        "actual_cost": "REAL", "cost_currency": "TEXT DEFAULT ''", "usage_json": "TEXT DEFAULT '{}'", "remote_result_url": "TEXT DEFAULT ''",
    }
    for name, definition in columns.items():
        try:
            conn.execute(f"ALTER TABLE generations ADD COLUMN {name} {definition}")
        except sqlite3.OperationalError:
            pass


def _write_generation(job: sqlite3.Row, request: dict, output_rel: str, result_url: str, connection_alias: str, usage: dict | None = None) -> None:
    conn = sqlite3.connect(GEN_DB)
    try:
        media_type = str(request.get("media_type") or "video")
        capability = str(request.get("capability") or "image_to_video")
        names = {
            "image_to_video": "MiniMax Hailuo 2.3 · 图生视频",
            "multimodal_video": "MiniMax H3 · 多模态视频",
            "text_to_image": "MiniMax Image 01 · 图片生成",
            "text_to_speech": "MiniMax Speech 2.8 HD · 语音合成",
            "text_to_music": "MiniMax Music 3.0 · 音乐生成",
        }
        conn.execute(
            """CREATE TABLE IF NOT EXISTS generations (
               id TEXT PRIMARY KEY, workflow TEXT NOT NULL, workflow_name TEXT DEFAULT '', status TEXT DEFAULT 'done', media_type TEXT DEFAULT 'image',
               image_path TEXT DEFAULT '', thumb_path TEXT DEFAULT '', created_at DATETIME DEFAULT (datetime('now','localtime')),
               completed_at DATETIME, duration_sec INTEGER DEFAULT 0, params TEXT DEFAULT '{}', prompt TEXT DEFAULT '',
               width INTEGER DEFAULT 0, height INTEGER DEFAULT 0, seed INTEGER DEFAULT 0, user_id TEXT DEFAULT '')"""
        )
        _ensure_generation_columns(conn)
        now = _now()
        conn.execute(
            """INSERT OR IGNORE INTO generations
               (id,workflow,workflow_name,status,media_type,image_path,created_at,completed_at,params,prompt,user_id,
                card_id,executor_id,executor_type,access_point_id,provider_type,provider_model,connection_alias,provider_task_id,
                estimated_cost,actual_cost,cost_currency,usage_json,remote_result_url)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (job["id"], f"__cloud_minimax_{capability}__", names.get(capability, "MiniMax 云端生成"), "done", media_type, output_rel,
             now, now, json.dumps(request, ensure_ascii=False), request.get("prompt", ""), job["user_id"], job["card_id"],
             job["executor_id"], "cloud_api", f"api:{job['connection_id']}", "minimax", request.get("model", ""), connection_alias,
             job["provider_task_id"], _json(job["estimate_json"]).get("amount"), None, _json(job["estimate_json"]).get("currency", ""),
             json.dumps(usage or {}, ensure_ascii=False), result_url),
        )
        conn.commit()
    finally:
        conn.close()


def process_job(job: sqlite3.Row) -> None:
    auth = sqlite3.connect(AUTH_DB)
    auth.row_factory = sqlite3.Row
    ensure_provider_tables(auth)
    try:
        adapter, connection_alias = _connection_adapter(auth, job)
        request = _json(job["request_json"])
        capability = str(request.get("capability") or "image_to_video")
        asset_path = None
        if request.get("reference_filename"):
            asset_path = _input_path(request.get("reference_filename", ""))
            if not asset_path.is_file():
                raise ProviderError("unsupported_input", "参考图片运行副本不存在，请重新上传")
        if capability == "text_to_image":
            # The provider call is synchronous and can take tens of seconds;
            # expose that work as execution instead of leaving the card in
            # the generic preparation state for the whole request.
            _update_job(auth, job["id"], state="generating", error_code="", error_message="", provider_status="processing")
            image_url = asset_to_data_url(str(asset_path), request.get("reference_media_type") or "image/png") if asset_path else ""
            generated = adapter.generate_image(
                prompt=request.get("prompt", ""), model=request.get("model", "image-01"),
                aspect_ratio=request.get("aspect_ratio", "1:1"), image_data_url=image_url,
            )
            data = generated.get("data") if isinstance(generated.get("data"), dict) else {}
            images = data.get("image_base64") if isinstance(data.get("image_base64"), list) else []
            if not images:
                raise ProviderError("provider_failed", "MiniMax image response did not return image data", provider_response={"base_resp": generated.get("base_resp", {})})
            output_name = f"cloud/minimax_{job['id']}.jpg"
            destination = OUTPUT_ROOT / output_name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(base64.b64decode(images[0], validate=True))
            usage = generated.get("metadata") if isinstance(generated.get("metadata"), dict) else {}
            _write_generation(job, request, output_name, "", connection_alias, usage)
            _update_job(auth, job["id"], state="done", provider_status="Success", provider_task_id=str(generated.get("id") or ""), result_path=output_name, provider_response_json=json.dumps({"id": generated.get("id"), "metadata": usage, "base_resp": generated.get("base_resp", {})}, ensure_ascii=False), next_poll_at="")
            return
        if capability == "text_to_speech":
            _update_job(auth, job["id"], state="generating", error_code="", error_message="", provider_status="processing")
            generated = adapter.generate_speech(
                text=request.get("prompt", ""), model=request.get("model", "speech-2.8-hd"),
                voice_id=request.get("voice_id", "male-qn-qingse"), emotion=request.get("emotion", "neutral"), speed=float(request.get("speed") or 1.0),
            )
            data = generated.get("data") if isinstance(generated.get("data"), dict) else {}
            audio_hex = str(data.get("audio") or "")
            if not audio_hex:
                raise ProviderError("provider_failed", "MiniMax speech response did not return audio data", provider_response={"base_resp": generated.get("base_resp", {})})
            output_name = f"cloud/minimax_{job['id']}.mp3"
            destination = OUTPUT_ROOT / output_name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(bytes.fromhex(audio_hex))
            usage = generated.get("extra_info") if isinstance(generated.get("extra_info"), dict) else {}
            _write_generation(job, request, output_name, "", connection_alias, usage)
            _update_job(auth, job["id"], state="done", provider_status="Success", provider_task_id=str(generated.get("trace_id") or ""), result_path=output_name, provider_response_json=json.dumps({"trace_id": generated.get("trace_id"), "extra_info": usage, "base_resp": generated.get("base_resp", {})}, ensure_ascii=False), next_poll_at="")
            return
        if capability == "text_to_music":
            music_model = normalize_minimax_music_model(request.get("model", "music-3.0"))
            request["model"] = music_model
            _update_job(
                auth,
                job["id"],
                state="generating",
                error_code="",
                error_message="",
                provider_status="processing",
                request_json=json.dumps(request, ensure_ascii=False),
            )
            generated = adapter.generate_music(
                prompt=request.get("prompt", ""), lyrics=request.get("lyrics", ""),
                model=music_model,
                lyrics_optimizer=bool(request.get("lyrics_optimizer", True)),
                is_instrumental=bool(request.get("is_instrumental", False)),
            )
            data = generated.get("data") if isinstance(generated.get("data"), dict) else {}
            audio_hex = str(data.get("audio") or "")
            if not audio_hex:
                raise ProviderError("provider_failed", "MiniMax music response did not return audio data", provider_response={"base_resp": generated.get("base_resp", {})})
            output_name = f"cloud/minimax_{job['id']}.mp3"
            destination = OUTPUT_ROOT / output_name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(bytes.fromhex(audio_hex))
            usage = generated.get("extra_info") if isinstance(generated.get("extra_info"), dict) else {}
            _write_generation(job, request, output_name, "", connection_alias, usage)
            _update_job(auth, job["id"], state="done", provider_status="succeeded", provider_task_id=str(generated.get("trace_id") or ""), result_path=output_name, provider_response_json=json.dumps({"trace_id": generated.get("trace_id"), "extra_info": usage, "base_resp": generated.get("base_resp", {})}, ensure_ascii=False), next_poll_at="")
            return
        if capability == "multimodal_video":
            if not job["provider_task_id"]:
                _update_job(auth, job["id"], state="submitting", error_code="", error_message="", provider_status="submitting")
                content = []
                total_inline_bytes = 0
                limits = {"image": 30 * 1024 * 1024, "video": 45 * 1024 * 1024, "audio": 15 * 1024 * 1024}
                for item in request.get("reference_assets") or []:
                    if not isinstance(item, dict):
                        continue
                    kind = str(item.get("kind") or "")
                    role = str(item.get("role") or "")
                    ref_path = _input_path(item.get("filename", ""))
                    if kind not in limits or not ref_path.is_file():
                        raise ProviderError("unsupported_input", "H3 参考素材不存在或类型不受支持")
                    total_inline_bytes += ref_path.stat().st_size
                    if total_inline_bytes > 45 * 1024 * 1024:
                        raise ProviderError("unsupported_input", "H3 本地参考素材合计不能超过 45MB（Base64 请求体限制）")
                    data_url = asset_to_data_url(
                        str(ref_path), item.get("media_type") or mimetypes.guess_type(str(ref_path))[0] or "application/octet-stream",
                        max_bytes=limits[kind], label=f"H3 reference {kind}",
                    )
                    content.append({"type": f"{kind}_url", f"{kind}_url": {"url": data_url}, "role": role})
                created = adapter.create_h3_task(
                    prompt=request.get("prompt", ""), content=content, model=request.get("model", "MiniMax-H3"),
                    duration=int(request.get("duration") or 5), resolution=request.get("resolution") or "768P",
                    ratio=request.get("ratio") or "16:9",
                )
                task_id = str(created.get("task_id") or "")
                if not task_id:
                    raise ProviderError("provider_failed", "MiniMax H3 did not return task_id", provider_response=created)
                _update_job(auth, job["id"], provider_task_id=task_id, provider_response_json=json.dumps(created, ensure_ascii=False), state="generating", provider_status="queued", next_poll_at=_now())
                job = auth.execute("SELECT * FROM cloud_jobs WHERE id=?", (job["id"],)).fetchone()
            queried = adapter.query_h3_task(job["provider_task_id"])
            task = queried.get("task") if isinstance(queried.get("task"), dict) else {}
            status = str(task.get("status") or "")
            if status in {"failed", "cancelled"}:
                error = task.get("error") if isinstance(task.get("error"), dict) else {}
                raise ProviderError("provider_failed", str(error.get("message") or f"MiniMax H3 task {status}"), provider_response=queried)
            if status != "succeeded":
                _update_job(auth, job["id"], state="generating", provider_status=status or "running", provider_response_json=json.dumps(queried, ensure_ascii=False), next_poll_at=datetime.fromtimestamp(time.time() + POLL_SECONDS).strftime("%Y-%m-%d %H:%M:%S"))
                return
            content_result = task.get("content") if isinstance(task.get("content"), dict) else {}
            result_url = str(content_result.get("url") or "")
            if not result_url:
                raise ProviderError("provider_failed", "MiniMax H3 success response did not return a video URL", provider_response=queried)
            _update_job(auth, job["id"], state="downloading", provider_status="succeeded", result_url=result_url, provider_response_json=json.dumps(queried, ensure_ascii=False), next_poll_at=_now())
            output_name = f"cloud/minimax_{job['id']}.mp4"
            destination = OUTPUT_ROOT / output_name
            download_result(result_url, str(destination), api_key=adapter.api_key)
            _write_generation(job, request, output_name, result_url, connection_alias, task.get("usage") if isinstance(task.get("usage"), dict) else {})
            _update_job(auth, job["id"], state="done", provider_status="succeeded", result_path=output_name, result_url=result_url, next_poll_at="")
            return
        if capability != "image_to_video":
            raise ProviderError("unsupported_input", f"Unsupported MiniMax capability: {capability}")
        if not asset_path:
            raise ProviderError("unsupported_input", "MiniMax 图生视频需要一张参考图片")
        if not job["provider_task_id"]:
            _update_job(auth, job["id"], state="submitting", error_code="", error_message="", provider_status="submitting")
            image_url = asset_to_data_url(str(asset_path), request.get("reference_media_type") or mimetypes.guess_type(str(asset_path))[0] or "image/png")
            created = adapter.create_task(
                prompt=request.get("prompt", ""), image_data_url=image_url, model=request.get("model", "MiniMax-Hailuo-2.3"),
                duration=int(request.get("duration") or 6), resolution=request.get("resolution") or "768P",
            )
            task_id = str(created.get("task_id") or "")
            if not task_id:
                raise ProviderError("provider_failed", "MiniMax did not return task_id", provider_response=created)
            _update_job(auth, job["id"], provider_task_id=task_id, provider_response_json=json.dumps(created, ensure_ascii=False), state="generating", provider_status="Preparing", next_poll_at=_now())
            job = auth.execute("SELECT * FROM cloud_jobs WHERE id=?", (job["id"],)).fetchone()
        queried = adapter.query_task(job["provider_task_id"])
        status = str(queried.get("status") or "")
        if status in {"Fail", "Failed", "Error"}:
            raise ProviderError("provider_failed", str((queried.get("base_resp") or {}).get("status_msg") or "MiniMax generation failed"), provider_response=queried)
        if status not in {"Success", "Succeeded", "success", "SUCCESS"}:
            _update_job(auth, job["id"], state="generating", provider_status=status or "Processing", provider_response_json=json.dumps(queried, ensure_ascii=False), next_poll_at=datetime.fromtimestamp(time.time() + POLL_SECONDS).strftime("%Y-%m-%d %H:%M:%S"))
            return
        file_id = str(queried.get("file_id") or "")
        if not file_id:
            raise ProviderError("provider_failed", "MiniMax success response did not return file_id", provider_response=queried)
        retrieved = adapter.retrieve_file(file_id)
        file_info = retrieved.get("file") if isinstance(retrieved.get("file"), dict) else {}
        result_url = str(file_info.get("download_url") or "")
        if not result_url:
            raise ProviderError("result_download_failed", "MiniMax file response did not return download_url", provider_response=retrieved)
        _update_job(auth, job["id"], state="downloading", provider_status="Success", result_file_id=file_id, result_url=result_url, provider_response_json=json.dumps(retrieved, ensure_ascii=False), next_poll_at=_now())
        output_name = f"cloud/minimax_{job['id']}.mp4"
        destination = OUTPUT_ROOT / output_name
        download_result(result_url, str(destination), api_key=adapter.api_key)
        request = _json(job["request_json"])
        _write_generation(job, request, output_name, result_url, connection_alias)
        _update_job(auth, job["id"], state="done", provider_status="Success", result_file_id=file_id, result_path=output_name, result_url=result_url, next_poll_at="")
    except ProviderError as exc:
        if exc.code == "capability_unavailable":
            _mark_capability_unavailable(auth, job, capability, exc.message)
        _update_job(auth, job["id"], state="error", error_code=exc.code, error_message=exc.message, provider_status="Fail", provider_response_json=json.dumps(exc.provider_response or {}, ensure_ascii=False), next_poll_at="")
    except Exception as exc:  # pragma: no cover - defensive worker boundary
        _update_job(auth, job["id"], state="error", error_code="worker_failed", error_message=str(exc)[:500], provider_status="Fail", next_poll_at="")
    finally:
        auth.close()


def run_once(worker_id: str | None = None) -> bool:
    worker_id = worker_id or f"worker-{uuid.uuid4().hex[:10]}"
    conn = sqlite3.connect(AUTH_DB)
    ensure_provider_tables(conn)
    job = _lease_job(conn, worker_id)
    conn.close()
    if not job:
        return False
    process_job(job)
    return True


def main() -> None:
    oneshot = os.environ.get("EZ_CLOUD_WORKER_ONESHOT", "0") == "1"
    worker_id = os.environ.get("EZ_CLOUD_WORKER_ID") or f"worker-{uuid.uuid4().hex[:10]}"
    while True:
        worked = run_once(worker_id)
        if oneshot:
            return
        if not worked:
            time.sleep(max(1, POLL_SECONDS))


if __name__ == "__main__":
    main()
