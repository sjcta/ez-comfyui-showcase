from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[4]
LOCAL_ROOT = ROOT / ".local"
DB_PATH = LOCAL_ROOT / "vision_lab.sqlite3"
SESSION_COOKIE = "vision_lab_session"
SESSION_COOKIE_PATH = os.environ.get("VISIONLAB_COOKIE_PATH", "/") or "/"
SESSION_TTL_SECONDS = 30 * 24 * 3600
PBKDF2_ITERATIONS = 210_000


def init_auth_store() -> None:
    LOCAL_ROOT.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                run_count INTEGER NOT NULL DEFAULT 0,
                plan TEXT NOT NULL DEFAULT 'free',
                project_count INTEGER NOT NULL DEFAULT 0,
                credits_remaining INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        ensure_user_columns(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")


def public_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "username": str(row["username"]),
        "email": str(row["email"]),
        "created_at": int(row["created_at"] or 0),
        "run_count": int(row["run_count"] or 0),
        "plan": str(row["plan"] or "free"),
        "project_count": int(row["project_count"] or 0),
        "credits_remaining": int(row["credits_remaining"] or 0),
    }


def ensure_user_columns(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    migrations = {
        "plan": "ALTER TABLE users ADD COLUMN plan TEXT NOT NULL DEFAULT 'free'",
        "project_count": "ALTER TABLE users ADD COLUMN project_count INTEGER NOT NULL DEFAULT 0",
        "credits_remaining": "ALTER TABLE users ADD COLUMN credits_remaining INTEGER NOT NULL DEFAULT 0",
    }
    for column, statement in migrations.items():
        if column not in columns:
            conn.execute(statement)


def register_user(username: str, email: str, password: str) -> tuple[dict[str, Any] | None, dict | None, int]:
    init_auth_store()
    username = normalize_username(username)
    email = normalize_email(email)
    if not username:
        return None, {"ok": False, "error": "invalid_username", "detail": "用户名需要 2-24 位，可包含中文、字母、数字、下划线或短横线"}, 400
    if not email:
        return None, {"ok": False, "error": "invalid_email", "detail": "请输入有效邮箱"}, 400
    if len(password or "") < 6:
        return None, {"ok": False, "error": "weak_password", "detail": "密码至少 6 位"}, 400
    user_id = secrets.token_hex(8)
    now = int(time.time())
    try:
        with db() as conn:
            conn.execute(
                "INSERT INTO users (id, username, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, username, email, hash_password(password), now),
            )
            row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    except sqlite3.IntegrityError:
        return None, {"ok": False, "error": "account_exists", "detail": "用户名或邮箱已被注册"}, 409
    return public_user(row), None, 200


def authenticate_user(identifier: str, password: str) -> tuple[dict[str, Any] | None, dict | None, int]:
    init_auth_store()
    ident = str(identifier or "").strip()
    if not ident or not password:
        return None, {"ok": False, "error": "missing_credentials", "detail": "请输入账号和密码"}, 400
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE lower(username)=lower(?) OR lower(email)=lower(?)",
            (ident, ident),
        ).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None, {"ok": False, "error": "invalid_credentials", "detail": "账号或密码错误"}, 401
    return public_user(row), None, 200


def create_session(user_id: str) -> str:
    init_auth_store()
    raw_token = secrets.token_urlsafe(36)
    token_hash = hash_session_token(raw_token)
    now = int(time.time())
    with db() as conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, now, now + SESSION_TTL_SECONDS),
        )
    return raw_token


def delete_session(raw_token: str) -> None:
    if not raw_token:
        return
    init_auth_store()
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (hash_session_token(raw_token),))


def user_from_cookie(cookie_header: str) -> dict[str, Any] | None:
    init_auth_store()
    raw_token = session_token_from_cookie(cookie_header)
    if not raw_token:
        return None
    now = int(time.time())
    with db() as conn:
        row = conn.execute(
            """
            SELECT u.*
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash=? AND s.expires_at > ?
            """,
            (hash_session_token(raw_token), now),
        ).fetchone()
    return public_user(row) if row else None


def increment_run_count(user_id: str) -> None:
    if not user_id:
        return
    init_auth_store()
    with db() as conn:
        conn.execute("UPDATE users SET run_count = run_count + 1 WHERE id=?", (user_id,))


def session_cookie_header(raw_token: str, *, max_age: int = SESSION_TTL_SECONDS) -> str:
    cookie = SimpleCookie()
    cookie[SESSION_COOKIE] = raw_token
    cookie[SESSION_COOKIE]["path"] = SESSION_COOKIE_PATH
    cookie[SESSION_COOKIE]["max-age"] = str(max_age)
    cookie[SESSION_COOKIE]["httponly"] = True
    cookie[SESSION_COOKIE]["samesite"] = "Lax"
    return cookie.output(header="").strip()


def clear_session_cookie_header() -> str:
    cookie = SimpleCookie()
    cookie[SESSION_COOKIE] = ""
    cookie[SESSION_COOKIE]["path"] = SESSION_COOKIE_PATH
    cookie[SESSION_COOKIE]["max-age"] = "0"
    cookie[SESSION_COOKIE]["httponly"] = True
    cookie[SESSION_COOKIE]["samesite"] = "Lax"
    return cookie.output(header="").strip()


def session_token_from_cookie(cookie_header: str) -> str:
    if not cookie_header:
        return ""
    try:
        cookie = SimpleCookie()
        cookie.load(cookie_header)
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel else ""
    except Exception:
        return ""


def normalize_username(value: str) -> str:
    value = re.sub(r"\s+", "", str(value or "").strip())
    if not (2 <= len(value) <= 24):
        return ""
    if not re.fullmatch(r"[\w\-\u4e00-\u9fff]+", value, flags=re.UNICODE):
        return ""
    return value


def normalize_email(value: str) -> str:
    value = str(value or "").strip().lower()
    if len(value) > 160:
        return ""
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        return ""
    return value


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = str(stored or "").split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
