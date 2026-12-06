"""APNs device registration, durable outbox, and delivery transport."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable


DEFAULT_BUNDLE_ID = "cn.imdjj.ezcomfyui.companion"
FINAL_PUSH_STATES = {"sent", "failed"}
INVALID_TOKEN_REASONS = {"BadDeviceToken", "DeviceTokenNotForTopic", "Unregistered"}
_JWT_MAX_AGE_SECONDS = 50 * 60


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_push_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS push_devices (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            installation_id TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            device_token TEXT NOT NULL,
            environment TEXT NOT NULL,
            bundle_id TEXT NOT NULL,
            task_enabled INTEGER NOT NULL DEFAULT 1,
            site_enabled INTEGER NOT NULL DEFAULT 1,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            UNIQUE(user_id, installation_id),
            UNIQUE(bundle_id, environment, token_hash)
        );
        CREATE INDEX IF NOT EXISTS idx_push_devices_user
            ON push_devices(user_id, active);

        CREATE TABLE IF NOT EXISTS push_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_key TEXT NOT NULL,
            device_id TEXT NOT NULL,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            deep_link TEXT DEFAULT '',
            data_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TEXT NOT NULL,
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            sent_at TEXT DEFAULT '',
            UNIQUE(event_key, device_id)
        );
        CREATE INDEX IF NOT EXISTS idx_push_outbox_due
            ON push_outbox(status, next_attempt_at, id);
        """
    )
    conn.commit()


def normalize_device_token(value: str) -> str:
    token = "".join(str(value or "").split()).lower()
    if not 32 <= len(token) <= 256 or any(ch not in "0123456789abcdef" for ch in token):
        raise ValueError("Invalid APNs device token")
    return token


def normalize_environment(value: str) -> str:
    environment = str(value or "").strip().lower()
    if environment not in {"sandbox", "production"}:
        raise ValueError("APNs environment must be sandbox or production")
    return environment


def normalize_installation_id(value: str) -> str:
    installation_id = str(value or "").strip()
    if not 8 <= len(installation_id) <= 128:
        raise ValueError("Invalid installation id")
    if any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in installation_id):
        raise ValueError("Invalid installation id")
    return installation_id


def _device_id(bundle_id: str, environment: str, token: str) -> str:
    digest = hashlib.sha256(f"{bundle_id}:{environment}:{token}".encode("utf-8")).hexdigest()
    return f"ios_{digest[:24]}"


def register_device(
    db_path: str,
    *,
    user_id: str,
    installation_id: str,
    device_token: str,
    environment: str,
    bundle_id: str = DEFAULT_BUNDLE_ID,
    task_enabled: bool = True,
    site_enabled: bool = True,
) -> dict[str, Any]:
    user_id = str(user_id or "").strip()
    if not user_id:
        raise ValueError("User id is required")
    installation_id = normalize_installation_id(installation_id)
    device_token = normalize_device_token(device_token)
    environment = normalize_environment(environment)
    bundle_id = str(bundle_id or DEFAULT_BUNDLE_ID).strip()
    expected_bundle_id = os.environ.get("EZ_APNS_BUNDLE_ID", DEFAULT_BUNDLE_ID).strip() or DEFAULT_BUNDLE_ID
    if bundle_id != expected_bundle_id:
        raise ValueError("Unexpected APNs bundle id")

    device_id = _device_id(bundle_id, environment, device_token)
    token_hash = hashlib.sha256(device_token.encode("ascii")).hexdigest()
    now = _now()
    conn = sqlite3.connect(db_path)
    try:
        ensure_push_tables(conn)
        conn.execute(
            "DELETE FROM push_devices WHERE user_id=? AND installation_id=? AND id<>?",
            (user_id, installation_id, device_id),
        )
        conn.execute(
            """
            INSERT INTO push_devices
                (id,user_id,installation_id,token_hash,device_token,environment,bundle_id,
                 task_enabled,site_enabled,active,created_at,updated_at,last_seen_at)
            VALUES (?,?,?,?,?,?,?,?,?,1,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                user_id=excluded.user_id,
                installation_id=excluded.installation_id,
                device_token=excluded.device_token,
                task_enabled=excluded.task_enabled,
                site_enabled=excluded.site_enabled,
                active=1,
                updated_at=excluded.updated_at,
                last_seen_at=excluded.last_seen_at
            """,
            (
                device_id,
                user_id,
                installation_id,
                token_hash,
                device_token,
                environment,
                bundle_id,
                int(bool(task_enabled)),
                int(bool(site_enabled)),
                now,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "id": device_id,
        "installation_id": installation_id,
        "environment": environment,
        "bundle_id": bundle_id,
        "task_enabled": bool(task_enabled),
        "site_enabled": bool(site_enabled),
        "active": True,
    }


def disable_device(db_path: str, *, user_id: str, installation_id: str) -> bool:
    installation_id = normalize_installation_id(installation_id)
    conn = sqlite3.connect(db_path)
    try:
        ensure_push_tables(conn)
        cur = conn.execute(
            "UPDATE push_devices SET active=0,updated_at=? WHERE user_id=? AND installation_id=?",
            (_now(), str(user_id or ""), installation_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_user_devices(db_path: str, user_id: str) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        ensure_push_tables(conn)
        rows = conn.execute(
            """SELECT id,installation_id,environment,bundle_id,task_enabled,site_enabled,
                      active,created_at,updated_at,last_seen_at
                 FROM push_devices WHERE user_id=? ORDER BY datetime(updated_at) DESC""",
            (str(user_id or ""),),
        ).fetchall()
        return [
            {
                **dict(row),
                "task_enabled": bool(row["task_enabled"]),
                "site_enabled": bool(row["site_enabled"]),
                "active": bool(row["active"]),
            }
            for row in rows
        ]
    finally:
        conn.close()


def _notification_values(
    *, title: str, body: str, deep_link: str, data: dict[str, Any] | None
) -> tuple[str, str, str, str]:
    clean_title = str(title or "").strip()[:100]
    clean_body = str(body or "").strip()[:320]
    clean_link = str(deep_link or "").strip()[:500]
    clean_data = json.dumps(data or {}, ensure_ascii=False, separators=(",", ":"))
    if not clean_title or not clean_body:
        raise ValueError("Push title and body are required")
    return clean_title, clean_body, clean_link, clean_data


def enqueue_user_notification(
    db_path: str,
    *,
    user_id: str,
    event_key: str,
    category: str,
    title: str,
    body: str,
    deep_link: str = "",
    data: dict[str, Any] | None = None,
) -> int:
    category = str(category or "").strip()
    if category not in {"task", "site"}:
        raise ValueError("Unsupported push category")
    title, body, deep_link, data_json = _notification_values(
        title=title, body=body, deep_link=deep_link, data=data
    )
    enabled_column = "task_enabled" if category == "task" else "site_enabled"
    now = _now()
    conn = sqlite3.connect(db_path)
    try:
        ensure_push_tables(conn)
        device_rows = conn.execute(
            f"SELECT id FROM push_devices WHERE user_id=? AND active=1 AND {enabled_column}=1",
            (str(user_id or ""),),
        ).fetchall()
        inserted = 0
        for (device_id,) in device_rows:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO push_outbox
                    (event_key,device_id,category,title,body,deep_link,data_json,status,
                     attempts,next_attempt_at,last_error,created_at,sent_at)
                VALUES (?,?,?,?,?,?,?,'pending',0,?,'',?,'')
                """,
                (str(event_key), device_id, category, title, body, deep_link, data_json, now, now),
            )
            inserted += max(0, cur.rowcount)
        conn.commit()
        return inserted
    finally:
        conn.close()


def enqueue_broadcast_notification(
    db_path: str,
    *,
    event_key: str,
    title: str,
    body: str,
    deep_link: str = "",
    data: dict[str, Any] | None = None,
) -> int:
    title, body, deep_link, data_json = _notification_values(
        title=title, body=body, deep_link=deep_link, data=data
    )
    now = _now()
    conn = sqlite3.connect(db_path)
    try:
        ensure_push_tables(conn)
        device_rows = conn.execute(
            "SELECT id FROM push_devices WHERE active=1 AND site_enabled=1"
        ).fetchall()
        inserted = 0
        for (device_id,) in device_rows:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO push_outbox
                    (event_key,device_id,category,title,body,deep_link,data_json,status,
                     attempts,next_attempt_at,last_error,created_at,sent_at)
                VALUES (?,?,? ,?,?,?,?, 'pending',0,?,'',?,'')
                """,
                (str(event_key), device_id, "site", title, body, deep_link, data_json, now, now),
            )
            inserted += max(0, cur.rowcount)
        conn.commit()
        return inserted
    finally:
        conn.close()


@dataclass(frozen=True)
class APNsResult:
    status: int
    reason: str = ""
    apns_id: str = ""


@dataclass(frozen=True)
class APNsConfig:
    key_file: str
    key_id: str
    team_id: str
    bundle_id: str

    @classmethod
    def from_env(cls) -> "APNsConfig":
        default_key = Path.home() / ".config" / "ez-comfyui-showcase" / "apns-auth-key.p8"
        return cls(
            key_file=os.environ.get("EZ_APNS_KEY_FILE", str(default_key)).strip(),
            key_id=os.environ.get("EZ_APNS_KEY_ID", "").strip(),
            team_id=os.environ.get("EZ_APNS_TEAM_ID", "").strip(),
            bundle_id=os.environ.get("EZ_APNS_BUNDLE_ID", DEFAULT_BUNDLE_ID).strip() or DEFAULT_BUNDLE_ID,
        )

    @property
    def configured(self) -> bool:
        return bool(self.key_id and self.team_id and self.bundle_id and Path(self.key_file).is_file())


class APNsClient:
    def __init__(self, config: APNsConfig | None = None) -> None:
        self.config = config or APNsConfig.from_env()
        self._provider_token = ""
        self._provider_token_at = 0.0
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return self.config.configured

    def _token(self) -> str:
        with self._lock:
            if self._provider_token and time.time() - self._provider_token_at < _JWT_MAX_AGE_SECONDS:
                return self._provider_token
            from jose import jwt

            private_key = Path(self.config.key_file).read_text("utf-8")
            issued_at = int(time.time())
            self._provider_token = jwt.encode(
                {"iss": self.config.team_id, "iat": issued_at},
                private_key,
                algorithm="ES256",
                headers={"kid": self.config.key_id},
            )
            self._provider_token_at = float(issued_at)
            return self._provider_token

    def send(self, device: dict[str, Any], payload: dict[str, Any], collapse_id: str) -> APNsResult:
        if not self.configured:
            raise RuntimeError("APNs is not configured")
        environment = normalize_environment(device.get("environment", ""))
        host = "api.sandbox.push.apple.com" if environment == "sandbox" else "api.push.apple.com"
        token = normalize_device_token(device.get("device_token", ""))
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload_json) > 4096:
            raise ValueError("APNs payload exceeds 4096 bytes")

        with tempfile.TemporaryDirectory(prefix="ez-apns-") as temp_dir:
            temp_root = Path(temp_dir)
            payload_path = temp_root / "payload.json"
            response_path = temp_root / "response.json"
            config_path = temp_root / "curl.conf"
            payload_path.write_bytes(payload_json)
            provider_token = self._token()
            config_path.write_text(
                "\n".join(
                    [
                        "silent",
                        "show-error",
                        "http2",
                        "max-time = 15",
                        f'output = "{response_path}"',
                        'write-out = "%{http_code}"',
                        'request = "POST"',
                        f'header = "authorization: bearer {provider_token}"',
                        f'header = "apns-topic: {self.config.bundle_id}"',
                        'header = "apns-push-type: alert"',
                        'header = "apns-priority: 10"',
                        'header = "apns-expiration: 0"',
                        f'header = "apns-collapse-id: {str(collapse_id or "")[:64]}"',
                        f'data-binary = "@{payload_path}"',
                        f'url = "https://{host}/3/device/{token}"',
                    ]
                ),
                encoding="utf-8",
            )
            os.chmod(config_path, 0o600)
            completed = subprocess.run(
                ["curl", "--config", str(config_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            if completed.returncode != 0:
                raise RuntimeError((completed.stderr or "APNs curl request failed").strip()[:300])
            try:
                status = int((completed.stdout or "0").strip()[-3:])
            except ValueError:
                status = 0
            response: dict[str, Any] = {}
            if response_path.is_file() and response_path.stat().st_size:
                try:
                    response = json.loads(response_path.read_text("utf-8"))
                except (OSError, ValueError, json.JSONDecodeError):
                    response = {}
            return APNsResult(
                status=status,
                reason=str(response.get("reason") or ""),
                apns_id=str(response.get("apns-id") or ""),
            )


_default_client = APNsClient()


def apns_configured() -> bool:
    return APNsConfig.from_env().configured


def _push_payload(row: sqlite3.Row) -> dict[str, Any]:
    try:
        extra = json.loads(row["data_json"] or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        extra = {}
    return {
        "aps": {
            "alert": {"title": row["title"], "body": row["body"]},
            "sound": "default",
            "thread-id": f"ez-{row['category']}",
        },
        "ez": {
            "category": row["category"],
            "deep_link": row["deep_link"] or "",
            **(extra if isinstance(extra, dict) else {}),
        },
    }


def dispatch_due_notifications(
    db_path: str,
    *,
    limit: int = 50,
    sender: Callable[[dict[str, Any], dict[str, Any], str], APNsResult] | None = None,
) -> dict[str, int | bool]:
    client = _default_client
    if sender is None and not client.configured:
        return {"configured": False, "processed": 0, "sent": 0, "failed": 0, "retried": 0}
    sender = sender or client.send
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    processed = sent = failed = retried = 0
    try:
        ensure_push_tables(conn)
        rows = conn.execute(
            """
            SELECT o.*,d.device_token,d.environment,d.bundle_id,d.active
              FROM push_outbox o JOIN push_devices d ON d.id=o.device_id
             WHERE o.status='pending' AND o.next_attempt_at<=? AND d.active=1
             ORDER BY o.id ASC LIMIT ?
            """,
            (_now(), max(1, min(int(limit or 50), 200))),
        ).fetchall()
        for row in rows:
            processed += 1
            try:
                result = sender(dict(row), _push_payload(row), row["event_key"])
            except Exception as exc:
                result = APNsResult(0, str(exc)[:300])

            attempts = int(row["attempts"] or 0) + 1
            if result.status == 200:
                conn.execute(
                    "UPDATE push_outbox SET status='sent',attempts=?,last_error='',sent_at=? WHERE id=?",
                    (attempts, _now(), row["id"]),
                )
                sent += 1
                continue

            error = result.reason or f"HTTP {result.status or 0}"
            invalid_token = result.status == 410 or result.reason in INVALID_TOKEN_REASONS
            if invalid_token:
                conn.execute("UPDATE push_devices SET active=0,updated_at=? WHERE id=?", (_now(), row["device_id"]))
            if invalid_token or attempts >= 5 or (400 <= result.status < 500 and result.status != 429):
                conn.execute(
                    "UPDATE push_outbox SET status='failed',attempts=?,last_error=? WHERE id=?",
                    (attempts, error[:300], row["id"]),
                )
                failed += 1
            else:
                delay = min(15 * 60, 15 * (2 ** max(0, attempts - 1)))
                next_attempt = (datetime.now() + timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    "UPDATE push_outbox SET attempts=?,last_error=?,next_attempt_at=? WHERE id=?",
                    (attempts, error[:300], next_attempt, row["id"]),
                )
                retried += 1
        conn.commit()
    finally:
        conn.close()
    return {
        "configured": True,
        "processed": processed,
        "sent": sent,
        "failed": failed,
        "retried": retried,
    }
