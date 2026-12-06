from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[4]
API_SRC = ROOT / "services" / "api" / "src"
CORE_SRC = ROOT / "packages" / "vision-core" / "src"
if str(API_SRC) not in sys.path:
    sys.path.insert(0, str(API_SRC))
if str(CORE_SRC) not in sys.path:
    sys.path.insert(0, str(CORE_SRC))

from vision_core import OperationRequest  # noqa: E402
from vision_lab_api.asset_store import load_image_asset, load_image_data_url, save_image_payload  # noqa: E402
from vision_lab_api.auth_store import (  # noqa: E402
    clear_session_cookie_header,
    create_session,
    delete_session,
    increment_run_count,
    init_auth_store,
    register_user,
    session_cookie_header,
    session_token_from_cookie,
    user_from_cookie,
    authenticate_user,
)
from vision_lab_api.history_store import (  # noqa: E402
    delete_history_item,
    init_history_store,
    list_history_items,
    patch_history_item,
    save_history_item,
)
from vision_lab_api.provider_runtime import run_provider_operation, test_provider  # noqa: E402


HOST = "127.0.0.1"
PORT = 19100

PROVIDERS = [
    {
        "id": "visionlab-vlm",
        "label": "系统内置",
        "status": "ready",
        "type": "openai-compatible",
        "base_url": "https://imdjj.cn:8000/v1",
        "models": ["qwen38"],
        "note": "Vision Lab 内置模型入口；复用已验证的模型入口与提示词策略，不依赖 ez-comfyui API、数据库或登录态。",
    },
    {
        "id": "custom",
        "label": "自定义 OpenAI-compatible",
        "status": "manual",
        "type": "openai-compatible",
        "base_url": "",
        "models": [],
        "note": "前端设置页填写；Base URL/Model 保存在浏览器，API Key 只保存在本次会话。",
    },
]

WORKFLOWS = [
    {
        "id": "reverse_image",
        "label": "反推提示词",
        "status": "ready",
        "provider": "visionlab-vlm",
        "output": "自然语言 / 高级 JSON / 专家 JSON",
    },
    {
        "id": "optimize_prompt",
        "label": "提示词优化",
        "status": "ready",
        "provider": "visionlab-vlm",
        "output": "自然语言 / 高级 JSON / 专家 JSON",
    },
    {
        "id": "write_video_script",
        "label": "反推故事脚本",
        "status": "ready",
        "provider": "visionlab-vlm",
        "output": "分镜脚本 / 高级 JSON / 专家 JSON",
    },
]


def mode_for_operation(operation: str, options: dict | None = None) -> str:
    pipeline = str((options or {}).get("pipeline") or "").strip()
    if pipeline == "optimize_video":
        return "video"
    if operation == "write_video_script":
        return "video"
    if operation == "optimize_prompt":
        return "optimize"
    return "reverse"


def normalized_run_options(data: dict) -> dict:
    options = data.get("options") if isinstance(data.get("options"), dict) else {}
    options = dict(options)
    if data.get("pipeline"):
        options["pipeline"] = data.get("pipeline")
    if data.get("output_language"):
        options["output_language"] = data.get("output_language")
    depth = data.get("depth")
    if depth:
        advanced = options.get("advanced") if isinstance(options.get("advanced"), dict) else {}
        options["advanced"] = {
            **advanced,
            "depth": depth,
            "depth_label": {"standard": "标准", "advanced": "高级", "expert": "专家"}.get(str(depth), str(depth)),
        }
    if "show_json" in data:
        advanced = options.get("advanced") if isinstance(options.get("advanced"), dict) else {}
        outputs = advanced.get("outputs") if isinstance(advanced.get("outputs"), dict) else {}
        options["advanced"] = {**advanced, "outputs": {**outputs, "json": bool(data.get("show_json"))}}
    if data.get("source_run_id"):
        options["source_run_id"] = data.get("source_run_id")
    return options


def history_item_from_run(user_id: str, request: OperationRequest, payload: dict) -> dict:
    card = (payload.get("cards") or [{}])[0]
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    quality = payload.get("quality") if isinstance(payload.get("quality"), dict) else {}
    image_id = metadata.get("source_image_id") or request.image_id or ""
    image = f"/api/v1/assets/images/{image_id}" if image_id else ""
    title = str(card.get("title") or "Vision Lab 结果")
    return {
        "id": payload.get("run_id"),
        "title": title,
        "mode": mode_for_operation(request.operation, request.options),
        "pipeline": request.options.get("pipeline") or mode_for_operation(request.operation, request.options),
        "image": image,
        "prompt": request.text,
        "content": str(card.get("content") or ""),
        "english": str(metadata.get("english") or ""),
        "quality": quality,
        "metadata": {**metadata, "user_id": user_id},
        "favorite": False,
    }


class VisionLabHandler(BaseHTTPRequestHandler):
    server_version = "VisionLabAPI/0.1"

    def _send_json(self, payload: dict, status: int = 200, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        origin = self.headers.get("Origin", "")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", origin or "*")
        if origin:
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-CSRF-Token")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_binary(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _current_user(self) -> dict | None:
        return user_from_cookie(self.headers.get("Cookie", ""))

    def _require_user(self) -> dict | None:
        user = self._current_user()
        if not user:
            self._send_json({"ok": False, "error": "not_authenticated", "detail": "请先注册或登录 Vision Lab"}, 401)
            return None
        return user

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_json({"ok": True})

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/v1/health":
            self._send_json({"ok": True, "service": "vision-lab-api", "provider": "visionlab-vlm", "version": "0.2"})
            return
        if path == "/api/v1/auth/me":
            user = self._current_user()
            self._send_json({"ok": True, "authenticated": bool(user), "user": user})
            return
        if path == "/api/v1/providers":
            self._send_json({"ok": True, "providers": PROVIDERS})
            return
        if path == "/api/v1/workflows":
            self._send_json({"ok": True, "workflows": WORKFLOWS})
            return
        if path == "/api/v1/history":
            user = self._require_user()
            if not user:
                return
            init_history_store()
            self._send_json({"ok": True, "history": list_history_items(user["id"])})
            return
        if path.startswith("/api/v1/assets/images/"):
            image_id = path.rsplit("/", 1)[-1]
            asset = load_image_asset(image_id)
            if not asset:
                self._send_json({"ok": False, "error": "image_not_found"}, 404)
                return
            self._send_binary(asset["data"], asset["mime"])
            return
        self._send_json({"ok": False, "error": "not_found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "invalid_json"}, 400)
            return

        if path == "/api/v1/auth/register":
            user, error, status = register_user(
                str(data.get("username") or ""),
                str(data.get("email") or ""),
                str(data.get("password") or ""),
            )
            if error:
                self._send_json(error, status)
                return
            token = create_session(user["id"])
            self._send_json({"ok": True, "user": user}, headers={"Set-Cookie": session_cookie_header(token)})
            return

        if path == "/api/v1/auth/login":
            user, error, status = authenticate_user(
                str(data.get("identifier") or data.get("email") or data.get("username") or ""),
                str(data.get("password") or ""),
            )
            if error:
                self._send_json(error, status)
                return
            token = create_session(user["id"])
            self._send_json({"ok": True, "user": user}, headers={"Set-Cookie": session_cookie_header(token)})
            return

        if path == "/api/v1/auth/logout":
            delete_session(session_token_from_cookie(self.headers.get("Cookie", "")))
            self._send_json({"ok": True}, headers={"Set-Cookie": clear_session_cookie_header()})
            return

        if path == "/api/v1/runs":
            user = self._current_user()
            options = normalized_run_options(data)
            request = OperationRequest(
                operation=str(data.get("operation") or "reverse_image"),
                text=str(data.get("text") or ""),
                image_id=data.get("image_id"),
                options=options,
            )
            result, error, status = run_provider_operation(
                request,
                image_data_url=load_image_data_url(request.image_id),
                image_asset=load_image_asset(request.image_id),
            )
            if error:
                self._send_json(error, status)
                return
            if user:
                increment_run_count(user["id"])
            payload = result.to_dict()
            payload["metadata"] = {
                **payload.get("metadata", {}),
                "source_image_id": request.image_id or payload.get("metadata", {}).get("source_image_id", ""),
                "depth": options.get("advanced", {}).get("depth", "standard") if isinstance(options.get("advanced"), dict) else "standard",
                "output_language": options.get("output_language", "中文"),
                "pipeline": options.get("pipeline") or mode_for_operation(request.operation, options),
                "source_run_id": options.get("source_run_id", ""),
            }
            if user and options.get("autosave", True) is not False:
                init_history_store()
                history_item = save_history_item(user["id"], history_item_from_run(user["id"], request, payload))
                payload["history_item"] = history_item
                payload["metadata"] = {**payload.get("metadata", {}), "history_id": history_item["id"], "user_id": user["id"]}
            self._send_json(payload)
            return

        if path == "/api/v1/assets/images":
            try:
                self._send_json(save_image_payload(data))
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            return

        if path == "/api/v1/history":
            user = self._require_user()
            if not user:
                return
            init_history_store()
            items = data.get("items") if isinstance(data.get("items"), list) else None
            if items is not None:
                saved = [save_history_item(user["id"], item if isinstance(item, dict) else {}) for item in items]
                self._send_json({"ok": True, "history": saved})
                return
            self._send_json({"ok": True, "item": save_history_item(user["id"], data)})
            return

        if path == "/api/v1/provider-test":
            if not self._require_user():
                return
            result, status = test_provider(data.get("provider") if isinstance(data.get("provider"), dict) else data)
            self._send_json(result, status)
            return

        self._send_json({"ok": False, "error": "not_found"}, 404)

    def do_PATCH(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "invalid_json"}, 400)
            return
        if path.startswith("/api/v1/history/"):
            user = self._require_user()
            if not user:
                return
            init_history_store()
            item_id = path.rsplit("/", 1)[-1]
            item = patch_history_item(user["id"], item_id, data)
            if not item:
                self._send_json({"ok": False, "error": "history_not_found"}, 404)
                return
            self._send_json({"ok": True, "item": item})
            return
        self._send_json({"ok": False, "error": "not_found"}, 404)

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path.startswith("/api/v1/history/"):
            user = self._require_user()
            if not user:
                return
            init_history_store()
            item_id = path.rsplit("/", 1)[-1]
            deleted = delete_history_item(user["id"], item_id)
            self._send_json({"ok": True, "deleted": deleted})
            return
        self._send_json({"ok": False, "error": "not_found"}, 404)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    init_auth_store()
    init_history_store()
    server = ThreadingHTTPServer((HOST, PORT), VisionLabHandler)
    print(f"Vision Lab API running at http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
