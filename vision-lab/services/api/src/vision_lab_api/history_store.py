from __future__ import annotations

import json
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[4]
LOCAL_DIR = ROOT / ".local"
DB_PATH = LOCAL_DIR / "vision_lab.sqlite3"


def _connect() -> sqlite3.Connection:
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_history_store() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history_items (
                id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                mode TEXT NOT NULL,
                pipeline TEXT NOT NULL,
                time_label TEXT NOT NULL,
                image TEXT NOT NULL,
                prompt TEXT NOT NULL,
                content TEXT NOT NULL,
                english TEXT NOT NULL,
                quality_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                favorite INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (id, user_id)
            )
            """
        )


def list_history_items(user_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM history_items
            WHERE user_id = ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (user_id, int(limit)),
        ).fetchall()
    return [_public_item(row) for row in rows]


def save_history_item(user_id: str, item: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    item_id = str(item.get("id") or f"hist_{int(now * 1000)}_{secrets.token_hex(3)}")
    existing_created_at = _existing_created_at(user_id, item_id)
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    quality = item.get("quality") if isinstance(item.get("quality"), dict) else {}
    payload = {
        "id": item_id,
        "user_id": user_id,
        "title": str(item.get("title") or "Vision Lab 结果").strip()[:120],
        "mode": _safe_mode(str(item.get("mode") or "reverse")),
        "pipeline": str(item.get("pipeline") or item.get("mode") or "reverse").strip()[:80],
        "time_label": str(item.get("time") or item.get("time_label") or "").strip()[:40],
        "image": str(item.get("image") or "").strip()[:500],
        "prompt": str(item.get("prompt") or "").strip()[:4000],
        "content": str(item.get("content") or "").strip()[:12000],
        "english": str(item.get("english") or "").strip()[:8000],
        "quality_json": json.dumps(quality, ensure_ascii=False),
        "metadata_json": json.dumps(metadata, ensure_ascii=False),
        "favorite": 1 if item.get("favorite") else 0,
        "created_at": existing_created_at or float(item.get("created_at") or now),
        "updated_at": now,
    }
    if not payload["time_label"]:
        payload["time_label"] = time.strftime("%m/%d %H:%M", time.localtime(now))
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO history_items (
                id, user_id, title, mode, pipeline, time_label, image, prompt, content,
                english, quality_json, metadata_json, favorite, created_at, updated_at
            )
            VALUES (
                :id, :user_id, :title, :mode, :pipeline, :time_label, :image, :prompt,
                :content, :english, :quality_json, :metadata_json, :favorite,
                :created_at, :updated_at
            )
            ON CONFLICT(id, user_id) DO UPDATE SET
                title = excluded.title,
                mode = excluded.mode,
                pipeline = excluded.pipeline,
                time_label = excluded.time_label,
                image = excluded.image,
                prompt = excluded.prompt,
                content = excluded.content,
                english = excluded.english,
                quality_json = excluded.quality_json,
                metadata_json = excluded.metadata_json,
                favorite = excluded.favorite,
                updated_at = excluded.updated_at
            """,
            payload,
        )
        row = conn.execute(
            "SELECT * FROM history_items WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()
    return _public_item(row)


def patch_history_item(user_id: str, item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    allowed: dict[str, Any] = {}
    if "favorite" in patch:
        allowed["favorite"] = 1 if patch.get("favorite") else 0
    if "title" in patch:
        allowed["title"] = str(patch.get("title") or "").strip()[:120]
    if not allowed:
        return get_history_item(user_id, item_id)
    allowed["updated_at"] = time.time()
    assignments = ", ".join(f"{key} = :{key}" for key in allowed)
    allowed["id"] = item_id
    allowed["user_id"] = user_id
    with _connect() as conn:
        conn.execute(
            f"UPDATE history_items SET {assignments} WHERE id = :id AND user_id = :user_id",
            allowed,
        )
    return get_history_item(user_id, item_id)


def delete_history_item(user_id: str, item_id: str) -> bool:
    with _connect() as conn:
        cursor = conn.execute("DELETE FROM history_items WHERE id = ? AND user_id = ?", (item_id, user_id))
    return cursor.rowcount > 0


def get_history_item(user_id: str, item_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM history_items WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()
    return _public_item(row) if row else None


def _existing_created_at(user_id: str, item_id: str) -> float | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT created_at FROM history_items WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()
    return float(row["created_at"]) if row else None


def _safe_mode(mode: str) -> str:
    return mode if mode in {"reverse", "optimize", "video"} else "reverse"


def _load_json(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except Exception:
        return fallback


def _public_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "mode": row["mode"],
        "pipeline": row["pipeline"],
        "time": row["time_label"],
        "image": row["image"],
        "prompt": row["prompt"],
        "content": row["content"],
        "english": row["english"],
        "quality": _load_json(row["quality_json"], {}),
        "metadata": _load_json(row["metadata_json"], {}),
        "favorite": bool(row["favorite"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
