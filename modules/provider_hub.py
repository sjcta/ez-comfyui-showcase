"""Provider Hub domain primitives and the public MiniMax video adapter.

The module deliberately does not import ``app``.  It owns only provider-side
storage, credential encryption, manifest validation and the MiniMax HTTP
contract so the API process and the standalone cloud worker can share it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


PROVIDER_SECRET_ENV = "EZ_PROVIDER_SECRET_KEY"
PROVIDER_SECRET_FILE_ENV = "EZ_PROVIDER_SECRET_FILE"
PROVIDER_SECRET_VERSION_ENV = "EZ_PROVIDER_SECRET_VERSION"
MINIMAX_API_BASE = "https://api.minimaxi.com"
MINIMAX_GLOBAL_API_BASE = "https://api.minimax.io"
MINIMAX_API_BASES = {
    "cn": MINIMAX_API_BASE,
    "global": MINIMAX_GLOBAL_API_BASE,
}
MINIMAX_TOKEN_PLAN_REMAINS_BY_REGION = {
    "cn": "https://www.minimaxi.com/v1/token_plan/remains",
    "global": "https://www.minimax.io/v1/token_plan/remains",
}
# Kept as a compatibility constant for callers that only support the CN
# endpoint. New connections use the region-specific map above.
MINIMAX_TOKEN_PLAN_REMAINS = MINIMAX_TOKEN_PLAN_REMAINS_BY_REGION["cn"]
MINIMAX_ALLOWED_HOSTS = {
    "api.minimaxi.com",
    "api.minimax.io",
    "www.minimaxi.com",
    "www.minimax.io",
    "filecdn.minimax.chat",
    "cdn.hailuoai.com",
    "video-product.cdn.minimax.io",
    # Hailuo may return a signed Alibaba OSS URL for completed videos.
    "public-cdn-video-data-algeng.oss-cn-wulanchabu.aliyuncs.com",
    # MiniMax H3 CN may return the completed video from this exact OSS bucket.
    "algeng-video-infer.oss-cn-shanghai.aliyuncs.com",
}
MINIMAX_VIDEO_MODELS = ("MiniMax-Hailuo-2.3",)
MINIMAX_H3_MODELS = ("MiniMax-H3",)
MINIMAX_IMAGE_MODELS = ("image-01",)
MINIMAX_SPEECH_MODELS = ("speech-2.8-hd",)
MINIMAX_MUSIC_MODELS = ("music-3.0",)
# A short-lived local migration used music-2.6 before MiniMax's current docs
# were refreshed. Keep those cards/jobs readable, but submit the documented
# recommended model.
MINIMAX_LEGACY_MUSIC_MODELS = {"music-2.6": "music-3.0"}
MINIMAX_MODELS = MINIMAX_H3_MODELS + MINIMAX_VIDEO_MODELS + MINIMAX_IMAGE_MODELS + MINIMAX_SPEECH_MODELS + MINIMAX_MUSIC_MODELS
MINIMAX_IMAGE_MAX_BYTES = 20 * 1024 * 1024
MINIMAX_POLL_INTERVAL_SECONDS = 8
# Media generation endpoints (especially music) can spend longer than a
# normal metadata request before returning their synchronous result. Keep a
# bounded but practical timeout so a slow provider response is not mistaken
# for a generation failure.
MINIMAX_HTTP_TIMEOUT_SECONDS = 120
MINIMAX_AUTH_MODES = ("payg", "token_plan")
MINIMAX_CAPABILITY_AUTH_PREFERENCE = {
    # H3 is excluded from the current Token Plan resource scope.
    "multimodal_video": ("payg",),
    # Hailuo is available only when the Token Plan account actually returns a
    # video entitlement. Image and speech are in the current plan scope.
    "image_to_video": ("token_plan", "payg"),
    "text_to_image": ("token_plan", "payg"),
    "text_to_speech": ("token_plan", "payg"),
    # Music is grandfathered account access after 2026-08-20. Either key
    # family may belong to an eligible old account; provider error 2153 is the
    # authoritative denial and is persisted per connection.
    "text_to_music": ("token_plan", "payg"),
    "text_to_text": ("token_plan", "payg"),
    "chat": ("token_plan", "payg"),
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def ensure_provider_tables(conn: sqlite3.Connection) -> None:
    """Create provider tables in the existing auth database."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS provider_connections (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            provider_type TEXT NOT NULL,
            display_name TEXT NOT NULL,
            region TEXT DEFAULT '',
            base_url TEXT DEFAULT '',
            auth_mode TEXT DEFAULT 'unknown',
            workspace_id TEXT DEFAULT '',
            project_id TEXT DEFAULT '',
            secret_ciphertext BLOB NOT NULL,
            secret_nonce BLOB NOT NULL,
            secret_version INTEGER NOT NULL DEFAULT 1,
            secret_hint TEXT DEFAULT '',
            payg_secret_ciphertext BLOB DEFAULT '',
            payg_secret_nonce BLOB DEFAULT '',
            payg_secret_version INTEGER DEFAULT 1,
            payg_secret_hint TEXT DEFAULT '',
            payg_base_url TEXT DEFAULT '',
            payg_region TEXT DEFAULT '',
            payg_status TEXT DEFAULT 'unverified',
            payg_last_tested_at TEXT DEFAULT '',
            payg_last_error_code TEXT DEFAULT '',
            payg_last_error_message TEXT DEFAULT '',
            token_plan_secret_ciphertext BLOB DEFAULT '',
            token_plan_secret_nonce BLOB DEFAULT '',
            token_plan_secret_version INTEGER DEFAULT 1,
            token_plan_secret_hint TEXT DEFAULT '',
            token_plan_base_url TEXT DEFAULT '',
            token_plan_region TEXT DEFAULT '',
            token_plan_status TEXT DEFAULT 'unverified',
            token_plan_last_tested_at TEXT DEFAULT '',
            token_plan_last_error_code TEXT DEFAULT '',
            token_plan_last_error_message TEXT DEFAULT '',
            config_json TEXT DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'unverified',
            last_tested_at TEXT DEFAULT '',
            last_error_code TEXT DEFAULT '',
            last_error_message TEXT DEFAULT '',
            asset_consent_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_provider_connections_user
            ON provider_connections(user_id, provider_type, updated_at DESC);

        CREATE TABLE IF NOT EXISTS generation_cards (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            access_point_id TEXT DEFAULT '',
            connection_id TEXT DEFAULT '',
            provider_type TEXT DEFAULT '',
            model TEXT DEFAULT '',
            capability TEXT NOT NULL,
            media_type TEXT NOT NULL,
            display_name TEXT NOT NULL,
            manifest_version TEXT DEFAULT '',
            schema_json TEXT DEFAULT '{}',
            executor_json TEXT DEFAULT '{}',
            enabled INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_new INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_generation_cards_user
            ON generation_cards(user_id, enabled, sort_order, updated_at DESC);

        CREATE TABLE IF NOT EXISTS cloud_jobs (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            connection_id TEXT NOT NULL,
            card_id TEXT NOT NULL,
            executor_id TEXT NOT NULL,
            client_request_id TEXT NOT NULL,
            provider_task_id TEXT DEFAULT '',
            state TEXT NOT NULL DEFAULT 'queued',
            request_json TEXT NOT NULL DEFAULT '{}',
            provider_status TEXT DEFAULT '',
            provider_response_json TEXT DEFAULT '{}',
            result_file_id TEXT DEFAULT '',
            result_url TEXT DEFAULT '',
            result_path TEXT DEFAULT '',
            estimate_json TEXT DEFAULT '{}',
            error_code TEXT DEFAULT '',
            error_message TEXT DEFAULT '',
            attempt INTEGER NOT NULL DEFAULT 0,
            lease_owner TEXT DEFAULT '',
            lease_until TEXT DEFAULT '',
            next_poll_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(user_id, connection_id, client_request_id)
        );
        CREATE INDEX IF NOT EXISTS idx_cloud_jobs_due
            ON cloud_jobs(state, next_poll_at, lease_until);
        CREATE INDEX IF NOT EXISTS idx_cloud_jobs_user
            ON cloud_jobs(user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS provider_assets (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            connection_id TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            provider_file_id TEXT DEFAULT '',
            provider_url TEXT DEFAULT '',
            state TEXT NOT NULL DEFAULT 'ready',
            expires_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(connection_id, asset_id, content_sha256)
        );

        CREATE TABLE IF NOT EXISTS provider_cost_estimates (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            connection_id TEXT NOT NULL,
            card_id TEXT NOT NULL,
            request_json TEXT NOT NULL DEFAULT '{}',
            amount REAL,
            currency TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'unknown',
            provider_response_json TEXT DEFAULT '{}',
            expires_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_provider_cost_estimates_user
            ON provider_cost_estimates(user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS provider_audit_events (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            connection_id TEXT DEFAULT '',
            card_id TEXT DEFAULT '',
            job_id TEXT DEFAULT '',
            event_type TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_provider_audit_events_created
            ON provider_audit_events(created_at DESC);
        """
    )
    # Existing installations are migrated in place; SQLite CREATE TABLE does
    # not add columns when the table already exists.
    for table, column, definition in (
        ("provider_connections", "asset_consent_at", "TEXT DEFAULT ''"),
        ("provider_connections", "auth_mode", "TEXT DEFAULT 'unknown'"),
        ("provider_connections", "payg_secret_ciphertext", "BLOB DEFAULT ''"),
        ("provider_connections", "payg_secret_nonce", "BLOB DEFAULT ''"),
        ("provider_connections", "payg_secret_version", "INTEGER DEFAULT 1"),
        ("provider_connections", "payg_secret_hint", "TEXT DEFAULT ''"),
        ("provider_connections", "payg_base_url", "TEXT DEFAULT ''"),
        ("provider_connections", "payg_region", "TEXT DEFAULT ''"),
        ("provider_connections", "payg_status", "TEXT DEFAULT 'unverified'"),
        ("provider_connections", "payg_last_tested_at", "TEXT DEFAULT ''"),
        ("provider_connections", "payg_last_error_code", "TEXT DEFAULT ''"),
        ("provider_connections", "payg_last_error_message", "TEXT DEFAULT ''"),
        ("provider_connections", "token_plan_secret_ciphertext", "BLOB DEFAULT ''"),
        ("provider_connections", "token_plan_secret_nonce", "BLOB DEFAULT ''"),
        ("provider_connections", "token_plan_secret_version", "INTEGER DEFAULT 1"),
        ("provider_connections", "token_plan_secret_hint", "TEXT DEFAULT ''"),
        ("provider_connections", "token_plan_base_url", "TEXT DEFAULT ''"),
        ("provider_connections", "token_plan_region", "TEXT DEFAULT ''"),
        ("provider_connections", "token_plan_status", "TEXT DEFAULT 'unverified'"),
        ("provider_connections", "token_plan_last_tested_at", "TEXT DEFAULT ''"),
        ("provider_connections", "token_plan_last_error_code", "TEXT DEFAULT ''"),
        ("provider_connections", "token_plan_last_error_message", "TEXT DEFAULT ''"),
    ):
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    # Keep card ids/history stable after the provisional music-2.6 migration.
    # MiniMax's current documentation recommends music-3.0; account-level
    # access is handled separately through capability status.
    legacy_cards = conn.execute(
        """SELECT id, display_name, executor_json FROM generation_cards
           WHERE provider_type='minimax' AND capability='text_to_music' AND model='music-2.6'"""
    ).fetchall()
    for card_id, display_name, executor_json in legacy_cards:
        try:
            executor = json.loads(executor_json or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            executor = {}
        if isinstance(executor, dict):
            executor["model"] = "music-3.0"
            executor_id = str(executor.get("id") or "")
            if executor_id.endswith(":music-2.6"):
                executor["id"] = executor_id[:-len("music-2.6")] + "music-3.0"
        conn.execute(
            """UPDATE generation_cards
               SET model='music-3.0', display_name=?, manifest_version=?, executor_json=?, updated_at=?
               WHERE id=?""",
            (
                str(display_name or "").replace("Music 2.6", "Music 3.0"),
                "2026-08-music-access-v2",
                _json(executor),
                _now(),
                card_id,
            ),
        )
    if legacy_cards:
        conn.commit()

    # Capability refusals are connection-scoped facts. Keep the card/history
    # row, but stop exposing a card that the provider already rejected.
    denied_cards_changed = False
    for connection_id, config_json in conn.execute(
        "SELECT id, config_json FROM provider_connections WHERE provider_type='minimax'"
    ).fetchall():
        try:
            config = json.loads(config_json or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        statuses = config.get("capability_status") if isinstance(config, dict) else None
        if not isinstance(statuses, dict):
            continue
        for capability, state in statuses.items():
            if not isinstance(state, dict) or state.get("available") is not False:
                continue
            changed = conn.execute(
                """UPDATE generation_cards SET enabled=0,updated_at=?
                   WHERE connection_id=? AND capability=? AND enabled<>0""",
                (_now(), connection_id, str(capability)),
            ).rowcount
            denied_cards_changed = denied_cards_changed or bool(changed)

    # Old Token Plan rows could retain an enabled H3 card from before the key
    # families were separated. Disable it in place; changing to a normal API
    # key lets the user explicitly re-enable the same card later.
    changed = conn.execute(
        """UPDATE generation_cards SET enabled=0,updated_at=?
           WHERE capability='multimodal_video' AND enabled<>0
             AND connection_id IN (
               SELECT id FROM provider_connections
               WHERE provider_type='minimax' AND auth_mode='token_plan'
                 AND length(COALESCE(payg_secret_ciphertext, X''))=0
             )""",
        (_now(),),
    ).rowcount
    # The UPDATE above opens a SQLite transaction even when it matches zero
    # rows. Finish this schema/sync boundary so callers can safely start their
    # own BEGIN IMMEDIATE transaction for pause, retry, or delete controls.
    conn.commit()


def _secret_key() -> tuple[bytes, int]:
    raw = os.environ.get(PROVIDER_SECRET_ENV, "").strip()
    if not raw:
        secret_file = os.environ.get(PROVIDER_SECRET_FILE_ENV, "").strip()
        if secret_file:
            try:
                raw = Path(secret_file).expanduser().read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                raw = ""
    if not raw:
        raise RuntimeError(f"{PROVIDER_SECRET_ENV} is not configured")
    # Accept a 64-character hex key, base64url, or a passphrase-like value.
    key: bytes
    try:
        if len(raw) == 64:
            key = bytes.fromhex(raw)
        else:
            key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (ValueError, TypeError):
        key = b""
    if len(key) != 32:
        key = hashlib.sha256(raw.encode("utf-8")).digest()
    try:
        version = int(os.environ.get(PROVIDER_SECRET_VERSION_ENV, "1"))
    except ValueError:
        version = 1
    return key, max(1, version)


def encrypt_secret(secret: str) -> tuple[bytes, bytes, int, str]:
    key, version = _secret_key()
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, secret.encode("utf-8"), str(version).encode())
    hint = (secret[:3] + "****" + secret[-4:]) if len(secret) >= 8 else "****"
    return ciphertext, nonce, version, hint


def decrypt_secret(ciphertext: bytes, nonce: bytes, version: int) -> str:
    key, _current_version = _secret_key()
    plain = AESGCM(key).decrypt(nonce, ciphertext, str(int(version)).encode())
    return plain.decode("utf-8")


def _row_value(row: sqlite3.Row | dict[str, Any], key: str, default: Any = "") -> Any:
    """Read a possibly-migrated SQLite row without assuming every column exists."""
    try:
        return row[key]
    except (KeyError, IndexError):
        return default


def provider_key_configured(row: sqlite3.Row | dict[str, Any], auth_mode: str) -> bool:
    mode = str(auth_mode or "").strip().lower()
    if mode not in MINIMAX_AUTH_MODES:
        return False
    ciphertext = _row_value(row, f"{mode}_secret_ciphertext", b"")
    if ciphertext:
        return True
    # Existing installations have one encrypted secret. Keep it usable and
    # infer its slot from the persisted legacy auth_mode. Rows created before
    # the dual-slot schema used ``unknown`` until the first probe; retain the
    # old PAYG-compatible behavior for those rows rather than making them
    # unusable after the UI returns to one key per card.
    if not _row_value(row, "secret_ciphertext", b""):
        return False
    legacy_mode = str(_row_value(row, "auth_mode", "") or "").strip().lower()
    if legacy_mode in MINIMAX_AUTH_MODES:
        return legacy_mode == mode
    return mode == "payg" and not any(_row_value(row, f"{item}_secret_ciphertext", b"") for item in MINIMAX_AUTH_MODES)


def configured_provider_key_modes(row: sqlite3.Row | dict[str, Any]) -> list[str]:
    return [mode for mode in MINIMAX_AUTH_MODES if provider_key_configured(row, mode)]


def select_minimax_auth_mode(capability: str, row: sqlite3.Row | dict[str, Any]) -> str | None:
    """Pick the credential family for a capability without exposing secrets."""
    capability = str(capability or "").strip().lower()
    preference = MINIMAX_CAPABILITY_AUTH_PREFERENCE.get(capability, ("token_plan", "payg"))
    configured = set(configured_provider_key_modes(row))
    return next((mode for mode in preference if mode in configured), None)


def decrypt_provider_key(row: sqlite3.Row | dict[str, Any], auth_mode: str) -> tuple[str, str, str]:
    """Decrypt one credential slot and return ``(api_key, base_url, region)``."""
    mode = str(auth_mode or "").strip().lower()
    if mode not in MINIMAX_AUTH_MODES or not provider_key_configured(row, mode):
        raise ProviderError("connection_invalid", f"MiniMax {mode or 'unknown'} API Key 未配置")
    ciphertext = _row_value(row, f"{mode}_secret_ciphertext", b"")
    nonce = _row_value(row, f"{mode}_secret_nonce", b"")
    version = _row_value(row, f"{mode}_secret_version", 1)
    if not ciphertext:
        ciphertext = _row_value(row, "secret_ciphertext", b"")
        nonce = _row_value(row, "secret_nonce", b"")
        version = _row_value(row, "secret_version", 1)
    try:
        api_key = decrypt_secret(ciphertext, nonce, int(version or 1))
    except Exception as exc:
        raise ProviderError("connection_invalid", f"MiniMax {mode} API Key 无法解密") from exc
    base_url = str(_row_value(row, f"{mode}_base_url", "") or _row_value(row, "base_url", "") or MINIMAX_API_BASE)
    region = str(_row_value(row, f"{mode}_region", "") or _row_value(row, "region", ""))
    return api_key, base_url, region


def _public_connection(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "access_point_id": f"api:{row['id']}",
        "kind": "api",
        "provider": row["provider_type"],
        "display_name": row["display_name"],
        "region": row["region"] or "",
        "base_url": row["base_url"] or "",
        "auth_mode": row["auth_mode"] or "unknown",
        "status": row["status"],
        "secret_hint": row["secret_hint"],
        "last_tested_at": row["last_tested_at"] or "",
        "last_error_code": row["last_error_code"] or "",
        "last_error_message": row["last_error_message"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _public_card(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    def parse(name: str, default: Any) -> Any:
        try:
            return json.loads(row[name] or "")
        except (TypeError, ValueError, json.JSONDecodeError):
            return default

    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "access_point_id": row["access_point_id"],
        "connection_id": row["connection_id"],
        "provider": row["provider_type"],
        "model": row["model"],
        "capability": row["capability"],
        "media_type": row["media_type"],
        "display_name": row["display_name"],
        "manifest_version": row["manifest_version"],
        "schema": parse("schema_json", {}),
        "executor": parse("executor_json", {}),
        "enabled": bool(row["enabled"]),
        "is_new": bool(row["is_new"]),
        "sort_order": row["sort_order"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def minimax_manifest() -> dict[str, Any]:
    cards = [
        {
            "model": "MiniMax-H3", "capability": "multimodal_video", "media_type": "video",
            "display_name": "MiniMax H3 · 多模态视频", "summary": "文生 / 首尾帧 / 图视频音频参考 · 4–15 秒 · 768P/2K · 仅普通 API",
            "auth_modes": ["payg"],
            "fields": {
                "prompt": {"type": "string", "required": True, "max_length": 7000, "label": "视频提示词"},
                "video_mode": {"type": "enum", "values": ["text", "first_frame", "first_last", "reference"], "default": "text"},
                "reference_assets": {"type": "assets", "kinds": ["image", "video", "audio"], "max": 3},
                "duration": {"type": "integer", "min": 4, "max": 15, "default": 5},
                "resolution": {"type": "enum", "values": ["768P", "2K"], "default": "768P"},
                "ratio": {"type": "enum", "values": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"], "default": "16:9"},
            },
        },
        {
            "model": "MiniMax-Hailuo-2.3", "capability": "image_to_video", "media_type": "video",
            "display_name": "Hailuo 2.3 · 图生视频", "summary": "1 张参考图 · 6/10 秒 · 768P/1080P · Token Plan 需视频权益",
            "auth_modes": ["token_plan", "payg"], "token_plan_quota_model": "video",
            "fields": {
                "prompt": {"type": "string", "required": True, "max_length": 2000, "label": "视频提示词"},
                "reference_asset_id": {"type": "asset", "kind": "image", "required": True, "max": 1},
                "duration": {"type": "enum", "values": [6, 10], "default": 6},
                "resolution": {"type": "enum", "values": ["768P", "1080P"], "default": "768P"},
            },
        },
        {
            "model": "image-01", "capability": "text_to_image", "media_type": "image",
            "display_name": "Image 01 · 图片生成", "summary": "文生图 · 可选人物参考 · 8 种比例",
            "auth_modes": ["token_plan", "payg"],
            "fields": {
                "prompt": {"type": "string", "required": True, "max_length": 1500, "label": "图片提示词"},
                "reference_asset_id": {"type": "asset", "kind": "image", "required": False, "max": 1},
                "aspect_ratio": {"type": "enum", "values": ["1:1", "16:9", "4:3", "3:2", "2:3", "3:4", "9:16", "21:9"], "default": "1:1"},
            },
        },
        {
            "model": "speech-2.8-hd", "capability": "text_to_speech", "media_type": "audio",
            "display_name": "Speech 2.8 HD · 语音合成", "summary": "文字转语音 · 情绪与语速控制 · MP3",
            "auth_modes": ["token_plan", "payg"],
            "fields": {
                "prompt": {"type": "string", "required": True, "max_length": 10000, "label": "朗读文本"},
                "voice_id": {"type": "enum", "values": ["male-qn-qingse", "female-shaonv", "female-yujie", "presenter_male"], "default": "male-qn-qingse"},
                "emotion": {"type": "enum", "values": ["neutral", "happy", "sad", "angry", "fearful", "disgusted", "surprised"], "default": "neutral"},
                "speed": {"type": "number", "min": 0.5, "max": 2.0, "default": 1.0},
            },
        },
        {
            "model": "music-3.0", "capability": "text_to_music", "media_type": "audio",
            "display_name": "Music 3.0 · 音乐生成", "summary": "仅限 2026-08-20 前已有付费 API 权限的账号 · MP3",
            "auth_modes": ["token_plan", "payg"], "conditional_entitlement": "historical_paid_music_api",
            "fields": {
                "prompt": {"type": "string", "required": True, "max_length": 2000, "label": "音乐描述"},
                "lyrics": {"type": "string", "required": False, "max_length": 3500, "label": "歌词"},
                "lyrics_optimizer": {"type": "boolean", "default": True},
                "is_instrumental": {"type": "boolean", "default": False},
            },
        },
    ]
    return {
        "provider": "minimax",
        "display_name": "MiniMax",
        "manifest_version": "2026-08-capability-coverage-v3",
        "allowed_hosts": sorted(MINIMAX_ALLOWED_HOSTS),
        "endpoint_strategy": "auto_detect_v1_models",
        "regions": ["cn", "global"],
        "auth_schema": {"type": "bearer_api_key", "fields": ["api_key"]},
        "capabilities": [card["capability"] for card in cards],
        "models": list(MINIMAX_MODELS),
        "cards": cards,
        "asset_strategy": "inline_data_url_when_required",
        "test_cost": "unknown",
        "fields": cards[0]["fields"],
    }


def minimax_card_spec(model: str) -> dict[str, Any] | None:
    normalized = normalize_minimax_music_model(model)
    return next((card for card in minimax_manifest()["cards"] if card["model"] == normalized), None)


def normalize_minimax_music_model(model: str) -> str:
    value = str(model or "").strip()
    return MINIMAX_LEGACY_MUSIC_MODELS.get(value, value)


class ProviderError(RuntimeError):
    def __init__(self, code: str, message: str, *, status_code: int = 0, provider_response: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.provider_response = provider_response or {}


def _provider_error(payload: Any, status_code: int = 0) -> ProviderError:
    body = payload if isinstance(payload, dict) else {}
    base = body.get("base_resp") if isinstance(body.get("base_resp"), dict) else {}
    nested = body.get("error") if isinstance(body.get("error"), dict) else {}
    remote_code = str(base.get("status_code") or nested.get("code") or body.get("code") or status_code or "provider_error")
    remote_message = str(base.get("status_msg") or nested.get("message") or body.get("message") or body.get("msg") or "Provider request failed")
    mapped = {
        "1002": "rate_limited",
        "1004": "connection_invalid",
        "1008": "insufficient_balance",
        "1026": "content_rejected",
        "1027": "content_rejected",
        "1033": "provider_failed",
        "2056": "quota_exceeded",
        "2153": "capability_unavailable",
        "402": "insufficient_balance",
        "429": "rate_limited",
    }.get(remote_code, "provider_failed")
    if remote_code == "2153":
        remote_message = (
            "Music API 自 2026-08-20 起不再向新用户开放；MiniMax 未给当前账号开放音乐 API。"
            "需使用此前已有付费 Music API 权限的账号，或改用 MiniMax Audio / 开源 MiniMax Music 3"
        )
    return ProviderError(mapped, f"MiniMax {remote_code}: {remote_message}", status_code=status_code, provider_response=body)


def _request_json(url: str, *, method: str = "GET", api_key: str, payload: dict[str, Any] | None = None, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any]:
    data = None
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    if payload is not None:
        data = _json(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=MINIMAX_HTTP_TIMEOUT_SECONDS) as response:
            raw = response.read(max_bytes)
            body = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(body, dict):
                raise ProviderError("provider_failed", "MiniMax returned an invalid JSON response", status_code=response.status)
            if response.status >= 400:
                raise _provider_error(body, response.status)
            base = body.get("base_resp")
            if isinstance(base, dict) and str(base.get("status_code") or "0") not in {"0", "200"}:
                raise _provider_error(body, response.status)
            return body
    except ProviderError:
        raise
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read(2 * 1024 * 1024).decode("utf-8"))
        except Exception:
            body = {"message": str(exc)}
        raise _provider_error(body, exc.code) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ProviderError("provider_unreachable", f"MiniMax connection failed: {exc}") from exc
    except (ValueError, json.JSONDecodeError) as exc:
        raise ProviderError("provider_failed", "MiniMax returned invalid JSON") from exc


def minimax_key_kind(api_key: str) -> str:
    """Classify the public MiniMax key family without persisting the key.

    MiniMax documents ``sk-cp`` for Token Plan and ``sk-api`` for
    pay-as-you-go keys. The prefix is useful for quota behavior, but it does
    not identify CN vs global; endpoint selection still uses the zero-cost
    ``GET /v1/models`` probe below.
    """
    value = str(api_key or "").strip().lower()
    if value.startswith("sk-cp"):
        return "token_plan"
    if value.startswith("sk-api"):
        return "payg"
    return "unknown"


def minimax_region_for_base_url(base_url: str) -> str:
    host = (urllib.parse.urlparse(str(base_url or "")).hostname or "").lower()
    return "global" if host == "api.minimax.io" else "cn"


def _minimax_endpoint_candidates(preferred_base_url: str = "") -> list[tuple[str, str]]:
    preferred = str(preferred_base_url or "").strip().rstrip("/")
    ordered: list[tuple[str, str]] = []
    if preferred:
        region = minimax_region_for_base_url(preferred)
        if preferred in MINIMAX_API_BASES.values():
            ordered.append((region, preferred))
    for region, base_url in MINIMAX_API_BASES.items():
        item = (region, base_url)
        if item not in ordered:
            ordered.append(item)
    return ordered


def detect_minimax_endpoint(api_key: str, preferred_base_url: str = "") -> dict[str, Any]:
    """Find the CN/global API host using a non-billable model-list request.

    A key prefix cannot distinguish domestic from international accounts. We
    therefore probe both official hosts, preferring the previously selected
    host on subsequent tests. Failure is reported as ``unknown`` so quota or
    network problems do not prevent a connection from being saved.
    """
    key_kind = minimax_key_kind(api_key)
    attempts: list[dict[str, Any]] = []
    last_error: ProviderError | None = None
    for region, base_url in _minimax_endpoint_candidates(preferred_base_url):
        try:
            payload = _request_json(f"{base_url}/v1/models", api_key=api_key)
            return {
                "status": "available",
                "source": "models",
                "region": region,
                "base_url": base_url,
                "key_kind": key_kind,
                "models_count": len(payload.get("data") or []) if isinstance(payload, dict) else 0,
                "attempts": attempts,
            }
        except ProviderError as exc:
            last_error = exc
            attempts.append({"region": region, "base_url": base_url, "provider_error": exc.code, "message": exc.message})
    error_codes = {str(item.get("provider_error") or "") for item in attempts}
    status = "error" if error_codes and error_codes <= {"connection_invalid", "provider_failed"} else "unknown"
    return {
        "status": status,
        "source": "models",
        "region": minimax_region_for_base_url(preferred_base_url or MINIMAX_API_BASE),
        "base_url": str(preferred_base_url or MINIMAX_API_BASE).rstrip("/"),
        "key_kind": key_kind,
        "attempts": attempts,
        "provider_error": last_error.code if last_error else "provider_unreachable",
        "message": last_error.message if last_error else "MiniMax endpoint probe did not complete",
    }


@dataclass
class MiniMaxAdapter:
    api_key: str
    base_url: str = MINIMAX_API_BASE
    region: str = ""

    def __post_init__(self) -> None:
        self.base_url = str(self.base_url or MINIMAX_API_BASE).strip().rstrip("/")
        self.region = str(self.region or minimax_region_for_base_url(self.base_url)).strip().lower()
        if self.region not in MINIMAX_API_BASES:
            self.region = minimax_region_for_base_url(self.base_url)

    @property
    def key_kind(self) -> str:
        return minimax_key_kind(self.api_key)

    def validate_connection(self) -> dict[str, Any]:
        endpoint = detect_minimax_endpoint(self.api_key, self.base_url)
        if endpoint.get("status") == "available":
            self.base_url = str(endpoint.get("base_url") or self.base_url).rstrip("/")
            self.region = str(endpoint.get("region") or self.region)
        # Quota remains best-effort and never blocks a valid key from submit.
        quota = self.quota_probe()
        return {
            **endpoint,
            "endpoint_status": endpoint.get("status", "unknown"),
            "base_url": self.base_url,
            "region": self.region,
            "key_kind": self.key_kind,
            "quota": quota,
        }

    def quota_probe(self) -> dict[str, Any]:
        result: dict[str, Any] = {"status": "unknown", "source": "none", "message": "额度接口不可用或未返回余额"}
        if self.key_kind == "payg":
            result.update({"source": "payg_balance", "message": "按量计费余额不通过 Token Plan 额度接口查询；提交结果以 MiniMax 返回为准"})
            return result
        try:
            remains_url = MINIMAX_TOKEN_PLAN_REMAINS_BY_REGION.get(self.region, MINIMAX_TOKEN_PLAN_REMAINS)
            payload = _request_json(remains_url, api_key=self.api_key)
            items = []
            for item in payload.get("model_remains") or []:
                if not isinstance(item, dict):
                    continue
                total = int(item.get("current_interval_total_count") or 0)
                used = int(item.get("current_interval_usage_count") or 0)
                items.append({
                    "model": str(item.get("model_name") or "unknown"), "total": total, "used": used,
                    "remaining": max(0, total - used), "remaining_percent": int(item.get("current_interval_remaining_percent") or 0),
                    "reset_at": int(item.get("end_time") or 0),
                    "weekly_total": int(item.get("current_weekly_total_count") or 0),
                    "weekly_used": int(item.get("current_weekly_usage_count") or 0),
                })
            result.update({"status": "available", "source": "token_plan", "items": items, "message": "额度查询成功", "region": self.region})
        except ProviderError as exc:
            # A normal pay-as-you-go key can legitimately be unable to query
            # Token Plan quota; keep that as unknown and let generation proceed.
            result.update({"status": "unknown", "source": "token_plan", "message": exc.message, "provider_error": exc.code, "region": self.region})
        return result

    def create_task(self, *, prompt: str, image_data_url: str, model: str = "MiniMax-Hailuo-2.3", duration: int = 6, resolution: str = "768P") -> dict[str, Any]:
        if model not in MINIMAX_VIDEO_MODELS:
            raise ProviderError("unsupported_input", f"Unsupported MiniMax model: {model}")
        if duration not in (6, 10):
            raise ProviderError("unsupported_input", "MiniMax Hailuo 2.3 duration must be 6 or 10 seconds")
        if resolution not in ("768P", "1080P"):
            raise ProviderError("unsupported_input", "MiniMax Hailuo 2.3 resolution must be 768P or 1080P")
        if not prompt.strip() or len(prompt) > 2000:
            raise ProviderError("unsupported_input", "Prompt is required and must be at most 2000 characters")
        return _request_json(
            f"{self.base_url.rstrip('/')}/v1/video_generation",
            method="POST",
            api_key=self.api_key,
            payload={
                "model": model,
                "prompt": prompt,
                "first_frame_image": image_data_url,
                "duration": duration,
                "resolution": resolution,
            },
        )

    def create_h3_task(
        self,
        *,
        prompt: str,
        content: list[dict[str, Any]] | None = None,
        model: str = "MiniMax-H3",
        duration: int = 5,
        resolution: str = "768P",
        ratio: str = "16:9",
    ) -> dict[str, Any]:
        if model not in MINIMAX_H3_MODELS:
            raise ProviderError("unsupported_input", f"Unsupported MiniMax H3 model: {model}")
        if not prompt.strip() or len(prompt) > 7000:
            raise ProviderError("unsupported_input", "H3 prompt is required and must be at most 7000 characters")
        if duration not in range(4, 16):
            raise ProviderError("unsupported_input", "MiniMax H3 duration must be between 4 and 15 seconds")
        if resolution not in {"768P", "2K"}:
            raise ProviderError("unsupported_input", "MiniMax H3 resolution must be 768P or 2K")
        if ratio not in {"adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}:
            raise ProviderError("unsupported_input", "Unsupported MiniMax H3 ratio")
        items = [{"type": "text", "text": prompt}]
        items.extend(content or [])
        return _request_json(
            f"{self.base_url.rstrip('/')}/v2/video_generation",
            method="POST",
            api_key=self.api_key,
            payload={"model": model, "content": items, "resolution": resolution, "duration": duration, "ratio": ratio},
        )

    def generate_image(self, *, prompt: str, model: str = "image-01", aspect_ratio: str = "1:1", image_data_url: str = "") -> dict[str, Any]:
        if model not in MINIMAX_IMAGE_MODELS:
            raise ProviderError("unsupported_input", f"Unsupported MiniMax image model: {model}")
        if not prompt.strip() or len(prompt) > 1500:
            raise ProviderError("unsupported_input", "Image prompt is required and must be at most 1500 characters")
        if aspect_ratio not in {"1:1", "16:9", "4:3", "3:2", "2:3", "3:4", "9:16", "21:9"}:
            raise ProviderError("unsupported_input", "Unsupported MiniMax image aspect ratio")
        payload: dict[str, Any] = {
            "model": model, "prompt": prompt, "aspect_ratio": aspect_ratio,
            "response_format": "base64", "n": 1, "prompt_optimizer": True,
        }
        if image_data_url:
            payload["subject_reference"] = [{"type": "character", "image_file": image_data_url}]
        return _request_json(
            f"{self.base_url.rstrip('/')}/v1/image_generation", method="POST", api_key=self.api_key,
            payload=payload, max_bytes=32 * 1024 * 1024,
        )

    def generate_speech(self, *, text: str, model: str = "speech-2.8-hd", voice_id: str = "male-qn-qingse", emotion: str = "neutral", speed: float = 1.0) -> dict[str, Any]:
        if model not in MINIMAX_SPEECH_MODELS:
            raise ProviderError("unsupported_input", f"Unsupported MiniMax speech model: {model}")
        if not text.strip() or len(text) >= 10000:
            raise ProviderError("unsupported_input", "Speech text is required and must be shorter than 10000 characters")
        if not 0.5 <= float(speed) <= 2.0:
            raise ProviderError("unsupported_input", "Speech speed must be between 0.5 and 2.0")
        return _request_json(
            f"{self.base_url.rstrip('/')}/v1/t2a_v2", method="POST", api_key=self.api_key,
            payload={
                "model": model, "text": text, "stream": False, "output_format": "hex",
                "voice_setting": {"voice_id": voice_id, "speed": float(speed), "vol": 1, "pitch": 0, "emotion": emotion},
                "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3", "channel": 1},
            },
            max_bytes=64 * 1024 * 1024,
        )

    def generate_music(
        self,
        *,
        prompt: str,
        lyrics: str = "",
        model: str = "music-3.0",
        lyrics_optimizer: bool = True,
        is_instrumental: bool = False,
    ) -> dict[str, Any]:
        model = normalize_minimax_music_model(model)
        if model not in MINIMAX_MUSIC_MODELS:
            raise ProviderError("unsupported_input", f"Unsupported MiniMax music model: {model}")
        prompt = str(prompt or "").strip()
        lyrics = str(lyrics or "").strip()
        if not prompt or len(prompt) > 2000:
            raise ProviderError("unsupported_input", "Music prompt is required and must be at most 2000 characters")
        if len(lyrics) > 3500:
            raise ProviderError("unsupported_input", "Music lyrics must be at most 3500 characters")
        if not is_instrumental and not lyrics and not lyrics_optimizer:
            raise ProviderError("unsupported_input", "Lyrics are required unless automatic lyrics or instrumental mode is enabled")
        return _request_json(
            f"{self.base_url.rstrip('/')}/v1/music_generation",
            method="POST",
            api_key=self.api_key,
            payload={
                "model": model,
                "prompt": prompt,
                "lyrics": lyrics,
                "stream": False,
                "output_format": "hex",
                "lyrics_optimizer": bool(lyrics_optimizer),
                "is_instrumental": bool(is_instrumental),
                "audio_setting": {"sample_rate": 44100, "bitrate": 256000, "format": "mp3"},
            },
            max_bytes=128 * 1024 * 1024,
        )

    def query_task(self, task_id: str) -> dict[str, Any]:
        return _request_json(
            f"{self.base_url.rstrip('/')}/v1/query/video_generation?task_id={urllib.parse.quote(str(task_id))}",
            api_key=self.api_key,
        )

    def query_h3_task(self, task_id: str) -> dict[str, Any]:
        return _request_json(
            f"{self.base_url.rstrip('/')}/v2/query/video_generation/{urllib.parse.quote(str(task_id), safe='')}",
            api_key=self.api_key,
        )

    def delete_h3_task(self, task_id: str) -> dict[str, Any]:
        """Cancel a queued H3 task or delete a completed/failed remote record."""
        return _request_json(
            f"{self.base_url.rstrip('/')}/v2/video_generation/{urllib.parse.quote(str(task_id), safe='')}",
            method="DELETE",
            api_key=self.api_key,
        )

    def retrieve_file(self, file_id: str) -> dict[str, Any]:
        return _request_json(
            f"{self.base_url.rstrip('/')}/v1/files/retrieve?file_id={urllib.parse.quote(str(file_id))}",
            api_key=self.api_key,
        )


def asset_to_data_url(path: str, media_type: str = "image/png", *, max_bytes: int = MINIMAX_IMAGE_MAX_BYTES, label: str = "Reference asset") -> str:
    data = Path(path).read_bytes()
    if len(data) > max_bytes:
        raise ProviderError("unsupported_input", f"{label} exceeds MiniMax {max_bytes // (1024 * 1024)}MB limit")
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{media_type or mimetypes.guess_type(path)[0] or 'image/png'};base64,{encoded}"


def create_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _safe_result_url(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in MINIMAX_ALLOWED_HOSTS:
        raise ProviderError("result_download_failed", "MiniMax result URL is outside the approved host list")
    return url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _safe_result_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_result(url: str, destination: str, *, api_key: str, max_bytes: int = 1024 * 1024 * 1024) -> int:
    """Download a MiniMax result with host, redirect and size checks."""
    safe_url = _safe_result_url(url)
    request = urllib.request.Request(safe_url, headers={"Authorization": f"Bearer {api_key}"})
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    total = 0
    temp = f"{destination}.part-{uuid.uuid4().hex}"
    try:
        with opener.open(request, timeout=MINIMAX_HTTP_TIMEOUT_SECONDS) as response, open(temp, "wb") as output:
            content_length = int(response.headers.get("Content-Length") or 0)
            if content_length > max_bytes:
                raise ProviderError("result_download_failed", "MiniMax result exceeds the local size limit")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ProviderError("result_download_failed", "MiniMax result exceeds the local size limit")
                output.write(chunk)
        os.replace(temp, destination)
        return total
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError("result_download_failed", f"MiniMax result download failed: {exc}") from exc
    finally:
        if os.path.exists(temp):
            try:
                os.remove(temp)
            except OSError:
                pass
