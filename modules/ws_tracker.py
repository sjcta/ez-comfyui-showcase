"""
modules/ws_tracker.py — WebSocket 通信 + 实时进度追踪 + HTTP fallback + 断线重连。

Ez ComfyUI v4.0 重构。
从 app.py 的 comfyui_ws_track() 提取并重构。

依赖: step_calculator.py (StepInfo), time_estimator.py (TimeEstimator)
"""

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import websockets.client

from modules.config import NODE_STATUS_MAP
from modules.step_calculator import StepInfo
from modules.time_estimator import TimeEstimator


# ── 返回类型 ────────────────────────────────────────────────────────────

@dataclass
class TrackResult:
    """WebSocket 追踪的最终结果。

    Attributes:
        ok: 出图是否成功。
        prompt_id: ComfyUI 返回的 prompt_id。
        elapsed: 总耗时（秒）。
    """
    ok: bool
    prompt_id: str
    elapsed: float


class PromptStartTimeout(TimeoutError):
    """Raised when ComfyUI accepts a prompt but does not begin executing it soon."""

    def __init__(self, prompt_id: str, timeout: float) -> None:
        super().__init__(f"Prompt {prompt_id[-12:]} 启动超时 ({timeout:.0f}s)")
        self.prompt_id = prompt_id
        self.timeout = timeout


class PromptSubmitError(RuntimeError):
    """Raised when ComfyUI rejects the prompt before it enters the queue."""


class WSDisconnected(Exception):
    """Raised when the WS progress channel drops mid-track.

    调用方据此用同一 client_id 重连续传，而不是立即退化 HTTP 轮询。
    """


def _is_transient_http_error(err: Exception) -> bool:
    """Return True for transport errors that should not stop polling."""
    text = str(err)
    transient_markers = (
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
    return any(marker in text for marker in transient_markers)


def _history_status_error_message(status: dict) -> str:
    """Extract the useful ComfyUI error from a /history status payload."""
    for msg in status.get("messages", []) or []:
        if not isinstance(msg, (list, tuple)) or len(msg) < 2:
            continue
        msg_type, data = msg[0], msg[1]
        if msg_type != "execution_error" or not isinstance(data, dict):
            continue
        err = str(data.get("exception_message") or data.get("exception_type") or "").strip()
        if err:
            return f"ComfyUI: {err}"
    return "ComfyUI 执行出错"


# ── HTTP 辅助函数（纯同步，通过 asyncio.to_thread 调用） ────────────────

import urllib.request
import urllib.error


def _http_post(url: str, data: dict) -> dict:
    """同步 HTTP POST 请求。

    Args:
        url: 完整 URL。
        data: JSON 可序列化的请求体。

    Returns:
        响应 JSON dict。

    Raises:
        RuntimeError: 请求失败或非 200 响应。
    """
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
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
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        raise RuntimeError(f"HTTP POST {url} 失败: {e}") from e


def _http_get(url: str, timeout: int = 15) -> dict | list:
    """同步 HTTP GET 请求。

    Args:
        url: 完整 URL。
        timeout: 超时秒数。

    Returns:
        响应 JSON。

    Raises:
        RuntimeError: 请求失败。
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        raise RuntimeError(f"HTTP GET {url} 失败: {e}") from e


def _build_ws_url(instance_url: str, client_id: str) -> str:
    """将 HTTP URL 转换为 WebSocket URL。

    Args:
        instance_url: ComfyUI 实例的 HTTP URL（如 http://127.0.0.1:8190）。
        client_id: 客户端 ID。

    Returns:
        WebSocket URL（如 ws://127.0.0.1:8190/ws?clientId=xxx）。
    """
    ws_base = instance_url.replace("http://", "ws://").replace("https://", "wss://")
    return f"{ws_base}/ws?clientId={client_id}"


# ── WSTracker ───────────────────────────────────────────────────────────

class WSTracker:
    """WebSocket 通信追踪器。

    负责：
    - WebSocket 连接（3 次重试）
    - 提交 workflow 到 ComfyUI
    - 实时进度追踪（通过 StepInfo 驱动）
    - 断线退化 HTTP polling
    - 超时检测

    用法:
        tracker = WSTracker(job_id, workflow, step_info, instance_url, node_types)
        tracker.set_progress_callback(my_async_callback)
        result = await tracker.track(timeout=900)
    """

    # ── 常量 ────────────────────────────────────────────────────────────
    WS_RETRY_COUNT: int = 3
    """WebSocket 初始连接重试次数"""
    WS_RETRY_DELAY: float = 2.0
    """重试间隔（秒）"""
    WS_SILENT_TIMEOUT: float = 600.0
    """WS 无消息超时（秒），退化 HTTP。已带 ping 保活，这里只兜底超长单节点。"""
    WS_RECONNECT_RETRIES: int = 3
    """追踪中 WS 断开后的自动重连次数（同一 client_id 续传）"""
    WS_RECONNECT_DELAY: float = 2.0
    """重连间隔（秒）"""
    WS_PING_INTERVAL: float = 20.0
    """WS ping 保活间隔（秒），防止远程实例被 NAT/防火墙静默掐断"""
    WS_PING_TIMEOUT: float = 20.0
    """WS ping 无应答超时（秒），到点即判定连接已死并重连"""
    PROMPT_START_TIMEOUT: float = 45.0
    """POST /prompt 后等待 ComfyUI 开始执行的最长时间（秒）"""
    HTTP_POLL_INTERVAL: float = 3.0
    """HTTP polling 间隔（秒）"""
    PROGRESS_REFRESH_INTERVAL: float = 5.0
    """时长推算节点刷新间隔（秒）"""

    def __init__(
        self,
        job_id: str,
        workflow: dict,
        step_info: StepInfo,
        instance_url: str,
        node_types: dict[str, str],
        progress_callback: Callable[[dict], Awaitable[None]] | None = None,
        log_callback: Callable[[str, str, str, str], None] | None = None,
        client_id: str | None = None,
        prompt_start_timeout: float | None = None,
    ) -> None:
        """初始化 WSTracker。

        Args:
            job_id: 任务 ID。
            workflow: ComfyUI prompt 格式的工作流。
            step_info: StepCalculator 计算出的进度信息。
            instance_url: ComfyUI 实例 URL。
            node_types: {node_id: class_type} 映射。
            progress_callback: 进度更新的异步回调，参数为进度 dict。
            log_callback: 日志回调，参数为 (level, phase, msg, job_id)。
            client_id: 可复用的 ComfyUI client_id，用于服务重启后重连同一 WS 客户端。
            prompt_start_timeout: 针对慢加载工作流覆盖 ComfyUI 开始执行等待时间。
        """
        self._job_id: str = job_id
        self._workflow: dict = workflow
        self._step_info: StepInfo = step_info
        self._instance_url: str = instance_url
        self._node_types: dict[str, str] = node_types
        self._node_titles: dict[str, str] = {}

        # 从 workflow 提取节点标题
        for nid, v in workflow.items():
            if isinstance(v, dict):
                title = v.get("_meta", {}).get("title", "")
                if title:
                    self._node_titles[str(nid)] = title

        self._progress_callback: Callable[[dict], Awaitable[None]] | None = progress_callback
        self._log_callback: Callable[[str, str, str, str], None] | None = log_callback
        self._prompt_start_timeout = float(prompt_start_timeout or self.PROMPT_START_TIMEOUT)

        # 运行时状态
        self._client_id: str = str(client_id or uuid.uuid4().hex[:12])
        self._prompt_id: str = ""
        self._reset_runtime_state(clear_prompt_id=False)

    def _reset_runtime_state(self, clear_prompt_id: bool) -> None:
        if clear_prompt_id:
            self._prompt_id = ""
        self._completed_units: float = 0.0
        self._last_prog: int = 0
        self._current_node_id: str = ""
        self._current_node_cls: str = ""
        self._sampler_cur: int = 0
        self._sampler_total: int = 0
        self._completed_node_ids: set[str] = set()
        self._node_entered_at: dict[str, float] = {}  # time-estimated node → entry time
        self._time_node_units: dict[str, float] = {}  # time-estimated node → contributed units
        self._progress_state_units: dict[str, float] = {}  # progress_state node → contributed units
        self._active_node_base_units: dict[str, float] = {}  # node → units completed before current pass
        self._cached_node_ids: set[str] = set()
        self._cached_units: float = 0.0
        self._start_time: float = 0.0
        self._cancelled: bool = False
        self._workflow_done: bool = False
        self._last_pct: float = 0.0
        self._prompt_started: bool = False
        self._executed_outputs: dict[str, dict] = {}

    @property
    def client_id(self) -> str:
        return self._client_id

    @property
    def executed_outputs(self) -> dict[str, dict]:
        """Outputs received from ComfyUI ``executed`` events."""
        return dict(self._executed_outputs)

    def _resolve_node(self, node_id: str) -> tuple[str, str, str]:
        """Return canonical id, class and readable title for expanded subgraph ids."""
        nid = str(node_id or "")
        cls = self._node_types.get(nid, "")
        title = self._node_titles.get(nid, cls or nid)
        if cls or title != nid:
            return nid, cls, title

        parts = [part for part in nid.split(".") if part]
        parent_id = parts[0] if parts else ""
        parent_cls = self._node_types.get(parent_id, "")
        parent_title = self._node_titles.get(parent_id, parent_cls or parent_id)
        if parent_cls or parent_title != parent_id:
            for part in reversed(parts[1:]):
                child_cls = self._node_types.get(part, "")
                child_title = self._node_titles.get(part, "")
                if (
                    child_cls in {"WanSCAILToVideo", "SamplerCustom", "VAEDecode"}
                    or any(token in child_title for token in ("Loop", "SCAIL", "Sample", "Decode"))
                ):
                    return part, child_cls, f"{parent_title} / {child_title or child_cls}"
            if "Recurse" in parts:
                return parent_id, parent_cls or "Subgraph", f"{parent_title} / Recurse"
            return parent_id, parent_cls or "Subgraph", f"{parent_title} / internal subgraph"

        if "Recurse" in parts:
            return nid, "Subgraph", "Loop subgraph / Recurse"
        return nid, "", nid

    def _remaining_timeout(self, timeout: float) -> float:
        if not self._start_time:
            return float(timeout)
        return max(0.1, float(timeout) - (time.time() - self._start_time))

    def seed_progress_pct(self, pct: float) -> None:
        """Seed progress when resuming an already-running prompt."""
        try:
            pct_value = float(pct)
        except (TypeError, ValueError):
            return
        pct_value = max(0.0, min(99.0, pct_value))
        total = float(getattr(self._step_info, "total_units", 0.0) or 0.0)
        if total <= 0:
            return
        self._completed_units = max(self._completed_units, total * (pct_value / 100.0))
        self._last_pct = max(self._last_pct, pct_value)

    # ── 注入 ────────────────────────────────────────────────────────────

    def set_progress_callback(self, callback: Callable[[dict], Awaitable[None]]) -> None:
        """设置进度更新回调。

        Args:
            callback: 异步回调，参数为 {pct, message, current_node} 等。
        """
        self._progress_callback = callback

    def set_log_callback(self, callback: Callable[[str, str, str, str], None]) -> None:
        """设置日志回调。

        Args:
            callback: 日志回调，参数为 (level, phase, msg, job_id)。
        """
        self._log_callback = callback

    # ── 主入口 ──────────────────────────────────────────────────────────

    async def _connect_ws(self, retries: int | None = None) -> Any | None:
        """建立 ComfyUI WebSocket 连接（带 ping 保活），失败返回 None。

        Args:
            retries: 重试次数；默认用 WS_RETRY_COUNT。

        Returns:
            已连接的 ws 对象，或 None（全部重试失败）。
        """
        retries = self.WS_RETRY_COUNT if retries is None else int(retries)
        ws_url = _build_ws_url(self._instance_url, self._client_id)
        for attempt in range(retries):
            if self._cancelled:
                return None
            try:
                return await websockets.client.connect(
                    ws_url,
                    open_timeout=10,
                    ping_interval=self.WS_PING_INTERVAL,
                    ping_timeout=self.WS_PING_TIMEOUT,
                )
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError,
                    websockets.exceptions.WebSocketException) as e:
                self._log("warn", "ws", f"WS 连接尝试 {attempt + 1}/{retries} 失败: {e}",
                          self._job_id)
                if attempt < retries - 1:
                    await asyncio.sleep(self.WS_RETRY_DELAY)
        return None

    async def _safe_close(self, ws: Any) -> None:
        """安全关闭 WS，忽略异常。"""
        if ws is None:
            return
        try:
            await ws.close()
        except Exception:
            pass

    async def track(self, timeout: int = 900) -> TrackResult:
        """执行 WebSocket 追踪主流程。

        步骤:
        1. WS 连接（最多 3 次重试）
        2. POST /prompt 提交 workflow
        3. WS 收消息直到完成或超时
        4. WS 断连 → 退化 HTTP polling
        5. 返回 TrackResult

        Args:
            timeout: 总超时秒数。

        Returns:
            TrackResult 包含是否成功、prompt_id、耗时。
        """
        self._reset_runtime_state(clear_prompt_id=True)
        self._start_time = time.time()

        ws = None

        # ── Phase 1: WS 连接（3 次重试，带 ping 保活） ───────────────
        ws = await self._connect_ws()
        if ws is None:
            self._log("warn", "ws", "WS 连接全部失败，退化 HTTP", self._job_id)
            return await self._http_fallback_track(self._remaining_timeout(timeout))

        # ── Phase 2: 提交 prompt ──────────────────────────────────────
        await self._report_progress({
            "pct": 0, "message": "提交工作流...", "current_node": ""
        })
        try:
            resp = await asyncio.to_thread(
                _http_post,
                f"{self._instance_url.rstrip('/')}/prompt",
                {"prompt": self._workflow, "client_id": self._client_id},
            )
            self._prompt_id = resp.get("prompt_id", "")
            if not self._prompt_id:
                raise RuntimeError(
                    f"ComfyUI 返回无 prompt_id: {json.dumps(resp)[:200]}"
                )
            await self._report_progress({
                # Persist the remote identity before the first execution event.
                # If WS drops here, the caller can still recover via queue/history.
                "pct": 0,
                "message": "等待实例开始执行...",
                "current_node": "",
                "prompt_id": self._prompt_id,
            })
        except Exception as e:
            await self._safe_close(ws)
            self._log("error", "ws", f"提交 prompt 失败: {e}", self._job_id)
            raise PromptSubmitError(str(e)) from e

        self._log("info", "ws", f"Prompt 已提交: {self._prompt_id[-12:]}", self._job_id)

        # ── Phase 3: WS 追踪循环（断连自动重连续传，最后才降级 HTTP） ─
        max_reconnect = self.WS_RECONNECT_RETRIES
        attempt = 0
        while True:
            try:
                result = await self._ws_track_loop(ws, timeout)
                await self._safe_close(ws)
                return result
            except WSDisconnected:
                await self._safe_close(ws)
                if attempt >= max_reconnect:
                    self._log("warn", "ws", f"WS 重连 {max_reconnect} 次仍失败，退化 HTTP",
                              self._job_id)
                    break
                attempt += 1
                self._log("warn", "ws",
                          f"WS 通道断开，重连 {attempt}/{max_reconnect}（续传同一 prompt_id）",
                          self._job_id)
                try:
                    ws = await self._connect_ws(retries=1)
                except Exception as e:
                    self._log("warn", "ws", f"WS 重连异常: {e}", self._job_id)
                    ws = None
                if ws is None:
                    continue
            except PromptStartTimeout:
                await self._safe_close(ws)
                raise
            except Exception as e:
                await self._safe_close(ws)
                self._log("warn", "ws", f"WS 异常: {e}，退化 HTTP", self._job_id)
                break
        return await self._http_fallback_track(self._remaining_timeout(timeout))

    async def resume(self, prompt_id: str, timeout: int = 900) -> TrackResult:
        """重连已有 ComfyUI prompt 的 WebSocket，仅恢复实时事件，不重新提交。

        Args:
            prompt_id: 已提交到 ComfyUI 的 prompt_id。
            timeout: WS 重连追踪最长等待秒数。

        Returns:
            TrackResult。未收到完成事件时返回 ok=False，让上层继续 queue/history 兜底。
        """
        self._reset_runtime_state(clear_prompt_id=True)
        self._start_time = time.time()
        self._prompt_id = str(prompt_id or "")
        if not self._prompt_id:
            return TrackResult(ok=False, prompt_id="", elapsed=0.0)
        self._prompt_started = True
        ws_url = _build_ws_url(self._instance_url, self._client_id)
        try:
            ws = await websockets.client.connect(
                ws_url,
                open_timeout=10,
                ping_interval=self.WS_PING_INTERVAL,
                ping_timeout=self.WS_PING_TIMEOUT,
            )
        except (ConnectionRefusedError, OSError, asyncio.TimeoutError,
                websockets.exceptions.WebSocketException) as e:
            self._log("warn", "ws", f"恢复 WS 连接失败: {e}", self._job_id)
            return TrackResult(ok=False, prompt_id=self._prompt_id, elapsed=time.time() - self._start_time)
        try:
            return await self._ws_track_loop(
                ws,
                timeout,
                allow_http_fallback=False,
                enforce_prompt_start_timeout=False,
            )
        finally:
            try:
                await ws.close()
            except Exception:
                pass

    def cancel(self) -> None:
        """取消追踪。设置取消标志，下次迭代将停止。"""
        self._cancelled = True

    def get_current_progress(self) -> dict:
        """获取当前进度快照。

        Returns:
            {pct: float, message: str, current_node: str, prompt_id: str}
        """
        pct = self._calc_pct()
        msg = self._build_status_message(pct)
        return {
            "pct": pct,
            "message": msg,
            "current_node": self._current_node_cls,
            "prompt_id": self._prompt_id,
        }

    # ── WS 追踪循环 ─────────────────────────────────────────────────────

    async def _ws_track_loop(
        self,
        ws: Any,
        timeout: int,
        allow_http_fallback: bool = True,
        enforce_prompt_start_timeout: bool = True,
    ) -> TrackResult:
        """WS 消息接收循环。

        处理 executing/progress/executed/execution_error/execution_start 消息。
        超时 300s 无消息时退化 HTTP polling。

        Args:
            ws: WebSocket 连接对象。
            timeout: 总超时秒数。

        Returns:
            TrackResult。

        Raises:
            RuntimeError: execution_error 时抛出。
        """
        start = time.time()
        total_units = self._step_info.total_units
        node_weights = self._step_info.node_weights
        last_ws_msg = time.time()
        prompt_wait_started = time.time()

        # 启动定时进度刷新（处理 weight=0 的时长推算节点）
        refresh_task = asyncio.create_task(self._refresh_delayed_node_loop())

        try:
            while time.time() - start < timeout and not self._workflow_done:
                if self._cancelled:
                    return TrackResult(
                        ok=False, prompt_id=self._prompt_id,
                        elapsed=time.time() - self._start_time,
                    )

                # 检查 WS 静默超时
                if time.time() - last_ws_msg > self.WS_SILENT_TIMEOUT:
                    self._log("warn", "ws", f"WS 无消息 {self.WS_SILENT_TIMEOUT:.0f}s，退化 HTTP",
                              self._job_id)
                    break

                now = time.time()
                if (
                    enforce_prompt_start_timeout
                    and
                    self._prompt_id
                    and not self._prompt_started
                    and now - prompt_wait_started > self._prompt_start_timeout
                ):
                    self._log(
                        "warn", "ws",
                        f"Prompt {self._prompt_id[-12:]} {self._prompt_start_timeout:.0f}s 未开始执行",
                        self._job_id,
                    )
                    raise PromptStartTimeout(self._prompt_id, self._prompt_start_timeout)

                recv_timeout = min(300.0, max(0.1, self.WS_SILENT_TIMEOUT - (now - last_ws_msg)))
                if enforce_prompt_start_timeout and self._prompt_id and not self._prompt_started:
                    recv_timeout = min(
                        recv_timeout,
                        max(0.1, self._prompt_start_timeout - (now - prompt_wait_started)),
                    )

                try:
                    async with asyncio.timeout(recv_timeout):
                        raw = await ws.recv()
                    last_ws_msg = time.time()
                except asyncio.TimeoutError:
                    if enforce_prompt_start_timeout and self._prompt_id and not self._prompt_started:
                        self._log(
                            "warn", "ws",
                            f"Prompt {self._prompt_id[-12:]} {self._prompt_start_timeout:.0f}s 未开始执行",
                            self._job_id,
                        )
                        raise PromptStartTimeout(self._prompt_id, self._prompt_start_timeout)
                    # 连接层面已无数据：交给上层用同一 client_id 重连续传
                    raise WSDisconnected("WS recv 超时")
                except websockets.exceptions.ConnectionClosed:
                    raise WSDisconnected("WS 连接断开")

                if isinstance(raw, (bytes, bytearray, memoryview)):
                    try:
                        raw = bytes(raw).decode("utf-8")
                    except UnicodeDecodeError:
                        # ComfyUI may send binary preview frames on the WS.
                        continue
                elif not isinstance(raw, str):
                    continue

                try:
                    msg = json.loads(raw)
                except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
                    continue

                msg_type = msg.get("type", "")
                data = msg.get("data", {})

                # 过滤其他 prompt_id 的消息（多 job 共存的 ComfyUI 实例）
                msg_pid = data.get("prompt_id", "")
                if msg_pid and self._prompt_id and msg_pid != self._prompt_id:
                    continue

                if msg_type == "executing":
                    self._prompt_started = True
                    await self._handle_executing(data, total_units, node_weights)

                elif msg_type == "progress":
                    self._prompt_started = True
                    await self._handle_progress(data, total_units, node_weights)

                elif msg_type == "progress_state":
                    self._prompt_started = True
                    await self._handle_progress_state(data)

                elif msg_type == "execution_cached":
                    self._prompt_started = True
                    await self._handle_execution_cached(data)

                elif msg_type == "executed":
                    self._prompt_started = True
                    await self._handle_executed(data)

                elif msg_type == "execution_error":
                    self._handle_error(data)
                    break

                elif msg_type == "execution_start":
                    self._prompt_started = True
                    self._log("info", "start", "Workflow execution started", self._job_id)

            # ── WS 循环结束 → 检查是否已完成 ──────────────────────────
            effective_total = self._effective_total_units()
            if self._workflow_done and self._completed_units >= effective_total and effective_total > 0:
                elapsed = time.time() - self._start_time
                return TrackResult(ok=True, prompt_id=self._prompt_id, elapsed=elapsed)

        except RuntimeError:
            raise
        finally:
            refresh_task.cancel()
            try:
                await refresh_task
            except asyncio.CancelledError:
                pass

        # ── 退化 HTTP polling ─────────────────────────────────────────
        if not allow_http_fallback:
            return TrackResult(
                ok=False,
                prompt_id=self._prompt_id,
                elapsed=time.time() - self._start_time,
            )
        return await self._http_poll_track(self._remaining_timeout(timeout))

    async def _http_fallback_track(self, timeout: int) -> TrackResult:
        """纯 HTTP fallback：通过 POST /prompt 提交后 polling /history。

        Args:
            timeout: 剩余超时秒数。

        Returns:
            TrackResult。
        """
        if not self._prompt_id:
            try:
                resp = await asyncio.to_thread(
                    _http_post,
                    f"{self._instance_url.rstrip('/')}/prompt",
                    {"prompt": self._workflow, "client_id": self._client_id},
                )
                self._prompt_id = resp.get("prompt_id", "")
            except Exception as e:
                self._log("error", "http", f"HTTP fallback prompt 提交失败: {e}", self._job_id)
                raise PromptSubmitError(str(e)) from e

        return await self._http_poll_track(timeout)

    async def _http_poll_track(self, timeout: int) -> TrackResult:
        """HTTP polling 追踪：轮询 /history/{prompt_id}。

        Args:
            timeout: 剩余超时秒数。

        Returns:
            TrackResult。
        """
        start_remaining = time.time()
        last_status_report = 0.0
        while time.time() - start_remaining < timeout:
            if self._cancelled:
                return TrackResult(
                    ok=False, prompt_id=self._prompt_id,
                    elapsed=time.time() - self._start_time,
                )
            await asyncio.sleep(self.HTTP_POLL_INTERVAL)
            now = time.time()
            if now - last_status_report >= 10:
                last_status_report = now
                await self._report_progress({
                    "pct": min(self._calc_pct(), 99),
                    # /history can confirm that a task is alive, but it does
                    # not expose sampler progress.  Never present this cached
                    # estimate as a live percentage to the caller.
                    "message": "任务执行中",
                    "current_node": "",
                    "progress_source": "remote_status",
                })
            try:
                hist = await asyncio.to_thread(
                    _http_get,
                    f"{self._instance_url.rstrip('/')}/history/{self._prompt_id}",
                )
                if isinstance(hist, dict) and self._prompt_id in hist:
                    entry = hist[self._prompt_id]
                    status = entry.get("status", {})
                    if status.get("completed", False):
                        elapsed = time.time() - self._start_time
                        self._completed_units = self._step_info.total_units
                        await self._report_progress({
                            "pct": 100, "message": "完成",
                            "current_node": "",
                        })
                        return TrackResult(ok=True, prompt_id=self._prompt_id, elapsed=elapsed)
                    if status.get("status_str") == "error":
                        raise RuntimeError(_history_status_error_message(status))
            except RuntimeError as e:
                if _is_transient_http_error(e):
                    continue
                raise
            except Exception:
                pass

        raise TimeoutError(f"出图超时 ({timeout}s)")

    # ── 消息处理 ─────────────────────────────────────────────────────────

    async def _handle_executing(
        self, data: dict, total_units: int, node_weights: dict[str, float]
    ) -> None:
        """处理 executing 消息。

        Args:
            data: 消息 data 字段。
            total_units: 总进度单元数。
            node_weights: 节点权重映射。
        """
        node_id = data.get("node")
        if node_id is None:
            # executing:null → 完成
            self._completed_units = self._effective_total_units()
            pct = self._calc_pct()
            await self._report_progress({
                "pct": pct, "message": "完成", "current_node": "",
            })
            self._log("info", "complete", "Workflow finished", self._job_id)
            self._workflow_done = True  # 标记完成，让主循环退出
            return

        nid = str(node_id)
        node_key, display_cls, title = self._resolve_node(nid)
        if self._current_node_id and self._current_node_id != node_key:
            self._mark_node_completed(self._current_node_id)
        cls = self._node_types.get(node_key, display_cls)
        self._current_node_id = node_key
        self._current_node_cls = cls
        weight = node_weights.get(node_key, 1.0)
        cum_pct = self._calc_pct()
        log_cls = cls or "Subgraph"
        self._log("info", "node", f"[{log_cls}] {title} ({cum_pct:.0f}%)", self._job_id)

        # 采样器/超分器：不在此加 weight（由 progress 事件逐 step 累加）。
        # 普通节点也必须等 executed 事件才计入完成；否则 VAEDecode/SaveImage
        # 一开始执行就会把整体进度推到 100%。
        if node_key in self._step_info.time_estimates:
            self._node_entered_at[node_key] = time.time()
            self._time_node_units.setdefault(node_key, 0.0)
        if cls in NodeCategoryDict.SAMPLER or cls in NodeCategoryDict.UPSCALE:
            self._last_prog = 0
            self._sampler_cur = 0
            self._sampler_total = 0
            self._active_node_base_units[node_key] = max(
                self._progress_state_units.get(node_key, 0.0),
                self._time_node_units.get(node_key, 0.0),
            )
        elif weight <= 0:
            # weight=0 节点 → 记录进入时间，供时长推算
            self._node_entered_at[node_key] = time.time()

        pct = self._calc_pct()
        await self._report_progress({
            "pct": pct,
            "message": self._build_status_message(pct),
            "current_node": self._current_node_cls,
        })

    async def _handle_progress(
        self, data: dict, total_units: int, node_weights: dict[str, float]
    ) -> None:
        """处理 progress 消息。

        Args:
            data: 消息 data 字段。
            total_units: 总进度单元数。
            node_weights: 节点权重映射。
        """
        cur = data.get("value", 0)
        total = data.get("max", 1)
        self._sampler_cur = cur
        self._sampler_total = total

        raw_node_id = str(data.get("node", "")) if data.get("node") is not None else self._current_node_id
        node_id, _display_cls, _title = self._resolve_node(raw_node_id)
        if node_id in self._cached_node_ids:
            return
        if cur > self._last_prog:
            weight = node_weights.get(node_id, 1.0)
            repeat_count = max(1, int(self._step_info.node_repeats.get(node_id, 1)))
            per_execution_weight = weight / repeat_count
            if weight > 0:
                ratio = min(max(cur / max(total, 1), 0.0), 1.0)
                base_units = self._active_node_base_units.get(
                    node_id,
                    max(
                        self._progress_state_units.get(node_id, 0.0),
                        self._time_node_units.get(node_id, 0.0),
                    ),
                )
                contribution = min(weight, base_units + ratio * per_execution_weight)
                self._apply_progress_state_contribution(node_id, contribution)
            else:
                delta = (cur - self._last_prog) / total * 1.0
                self._completed_units += delta
            self._last_prog = cur

        # 更新 current_node_cls
        prog_node = data.get("node")
        if prog_node is not None:
            node_key, display_cls, _title = self._resolve_node(str(prog_node))
            self._current_node_id = node_key
            cls = self._node_types.get(node_key, display_cls)
            if cls:
                self._current_node_cls = cls

        pct = self._calc_pct()
        await self._report_progress({
            "pct": pct,
            "message": self._build_status_message(pct),
            "current_node": self._current_node_cls,
            "sampler_cur": self._sampler_cur,
            "sampler_total": self._sampler_total,
        })

    async def _handle_progress_state(self, data: dict) -> None:
        """处理 ComfyUI 新版 progress_state 消息。

        progress_state 是官方前端当前使用的节点状态事件：它会带上所有
        非 pending 节点的 value/max/state。这里把每个节点的状态转换为
        StepCalculator 的加权 units，和旧 progress/executed 事件共用同一套 pct。
        """
        nodes = data.get("nodes", {})
        if not isinstance(nodes, dict) or not nodes:
            return

        running_node_id = ""
        running_cls = ""
        running_value = 0
        running_max = 0

        for raw_node_id, raw_state in nodes.items():
            if not isinstance(raw_state, dict):
                continue
            state = str(raw_state.get("state") or "").lower()
            display_id = raw_state.get("display_node_id") or raw_state.get("node_id") or raw_node_id
            node_id, display_cls, _title = self._resolve_node(str(display_id))
            cls = self._node_types.get(node_id, display_cls)
            if not node_id or not cls:
                continue
            if node_id in self._cached_node_ids:
                continue

            weight = self._step_info.node_weights.get(node_id, 0.0)
            if state == "running":
                running_node_id = node_id
                running_cls = cls
                if node_id in self._step_info.time_estimates:
                    self._node_entered_at.setdefault(node_id, time.time())
                    self._time_node_units.setdefault(node_id, 0.0)
                contribution = self._progress_state_contribution(node_id, raw_state, weight)
                if contribution > 0:
                    self._apply_progress_state_contribution(node_id, contribution)
                    try:
                        running_value = int(float(raw_state.get("value") or 0))
                        running_max = int(float(raw_state.get("max") or 0))
                    except (TypeError, ValueError):
                        running_value = 0
                        running_max = 0
            elif state == "finished":
                if weight > 0:
                    repeat_count = max(1, int(self._step_info.node_repeats.get(node_id, 1)))
                    if repeat_count > 1:
                        base_units = self._active_node_base_units.get(
                            node_id,
                            max(
                                self._progress_state_units.get(node_id, 0.0),
                                self._time_node_units.get(node_id, 0.0),
                            ),
                        )
                        contribution = min(weight, base_units + weight / repeat_count)
                    else:
                        contribution = weight
                    self._apply_progress_state_contribution(node_id, contribution)
                    self._time_node_units[node_id] = max(
                        self._time_node_units.get(node_id, 0.0),
                        contribution,
                    )
                self._completed_node_ids.add(node_id)
                entered = self._node_entered_at.pop(node_id, None)
                if entered and node_id in self._step_info.time_estimates:
                    TimeEstimator.record(cls, max(0.0, time.time() - entered))

        if running_node_id:
            self._current_node_id = running_node_id
            self._current_node_cls = running_cls
            if running_max > 0:
                self._sampler_cur = running_value
                self._sampler_total = running_max

        pct = self._calc_pct()
        await self._report_progress({
            "pct": pct,
            "message": self._build_status_message(pct),
            "current_node": self._current_node_cls,
            "sampler_cur": self._sampler_cur,
            "sampler_total": self._sampler_total,
        })

    async def _handle_execution_cached(self, data: dict) -> None:
        """处理 ComfyUI execution_cached 消息。

        缓存命中的节点没有本次真实耗时；把它们从本次有效总量中移除，
        而不是立即加到 completed_units，避免热启动一开始就虚高。
        """
        raw_nodes = data.get("nodes", [])
        if not isinstance(raw_nodes, list):
            return

        changed = False
        for raw_node_id in raw_nodes:
            node_id, _display_cls, _title = self._resolve_node(str(raw_node_id))
            if not node_id or node_id in self._cached_node_ids:
                continue
            weight = max(0.0, float(self._step_info.node_weights.get(node_id, 0.0) or 0.0))
            already_contributed = max(
                self._progress_state_units.get(node_id, 0.0),
                self._time_node_units.get(node_id, 0.0),
            )
            cached_units = max(0.0, weight - already_contributed)
            self._cached_units += cached_units
            self._cached_node_ids.add(node_id)
            self._completed_node_ids.add(node_id)
            self._node_entered_at.pop(node_id, None)
            changed = changed or cached_units > 0

        if changed:
            pct = self._calc_pct()
            await self._report_progress({
                "pct": pct,
                "message": self._build_status_message(pct),
                "current_node": self._current_node_cls,
            })

    def _progress_state_contribution(self, node_id: str, state: dict, weight: float) -> float:
        """Convert a progress_state node entry into weighted completed units."""
        if weight <= 0:
            return 0.0
        try:
            value = float(state.get("value") or 0.0)
            max_value = float(state.get("max") or 0.0)
        except (TypeError, ValueError):
            return 0.0
        if max_value <= 0:
            return 0.0
        ratio = min(max(value / max_value, 0.0), 0.98)
        if ratio <= 0:
            return 0.0
        repeat_count = max(1, int(self._step_info.node_repeats.get(node_id, 1)))
        per_execution_weight = weight / repeat_count
        base_units = self._active_node_base_units.get(
            node_id,
            max(
                self._progress_state_units.get(node_id, 0.0),
                self._time_node_units.get(node_id, 0.0),
            ),
        )
        return min(weight, base_units + ratio * per_execution_weight)

    def _apply_progress_state_contribution(self, node_id: str, contribution: float) -> None:
        """Apply monotonic progress_state contribution for one node."""
        previous = max(
            self._progress_state_units.get(node_id, 0.0),
            self._time_node_units.get(node_id, 0.0),
        )
        if contribution > previous:
            self._completed_units += contribution - previous
            self._progress_state_units[node_id] = contribution
            if node_id in self._step_info.time_estimates:
                self._time_node_units[node_id] = contribution

    async def _handle_executed(self, data: dict) -> None:
        """处理 executed 消息。

        Args:
            data: 消息 data 字段。
        """
        enode = data.get("node")
        output = data.get("output")
        if enode is not None and isinstance(output, dict):
            self._executed_outputs[str(enode)] = output
        if enode is not None:
            raw_node_id = str(enode)
            node_id, display_cls, title = self._resolve_node(raw_node_id)
            cls = self._node_types.get(node_id, display_cls)
            if cls:
                self._current_node_id = node_id
                self._current_node_cls = cls
                self._mark_node_completed(node_id)
                log_cls = cls or "Subgraph"
                self._log("info", "done", f"[{log_cls}] {title} completed ({self._calc_pct():.0f}%)", self._job_id)

        pct = self._calc_pct()
        await self._report_progress({
            "pct": pct,
            "message": self._build_status_message(pct),
            "current_node": self._current_node_cls,
        })

    def _mark_node_completed(self, node_id: str) -> None:
        """Mark a non-progress-reporting node done once ComfyUI moves past it."""
        node_id = str(node_id or "")
        if not node_id or node_id in self._completed_node_ids:
            return
        if node_id in self._cached_node_ids:
            return
        cls = self._node_types.get(node_id, "")
        if (
            not cls
            or cls in NodeCategoryDict.SAMPLER
            or (cls in NodeCategoryDict.UPSCALE and node_id not in self._step_info.time_estimates)
        ):
            return
        weight = self._step_info.node_weights.get(node_id, 1.0)
        if weight > 0:
            previous = self._time_node_units.get(node_id, 0.0)
            self._completed_units += max(0.0, weight - previous)
            self._time_node_units[node_id] = weight
        self._completed_node_ids.add(node_id)
        entered = self._node_entered_at.pop(node_id, None)
        if entered and node_id in self._step_info.time_estimates:
            TimeEstimator.record(cls, max(0.0, time.time() - entered))

    def _handle_error(self, data: dict) -> None:
        """处理 execution_error 消息。

        Args:
            data: 消息 data 字段。

        Raises:
            RuntimeError: 始终抛出，包含错误信息。
        """
        err = data.get("exception_message", str(data)[:300])
        self._log("error", "error", f"ComfyUI execution error: {err[:100]}", self._job_id)
        raise RuntimeError(f"ComfyUI: {err}")

    # ── 时长推算节点刷新循环 ─────────────────────────────────────────────

    async def _refresh_delayed_node_loop(self) -> None:
        """定时刷新时长推算节点的进度。

        每 PROGRESS_REFRESH_INTERVAL 秒检查一次，
        通过 TimeEstimator.progress() 计算已进入节点的时间占比，
        并更新 completed_units。
        """
        while True:
            await asyncio.sleep(self.PROGRESS_REFRESH_INTERVAL)
            await self._refresh_delayed_node_loop_once_for_test()

    async def _refresh_delayed_node_loop_once_for_test(self) -> None:
        """Refresh time-estimated nodes once. Used by the loop and unit tests."""
        if not self._node_entered_at:
            return

        now = time.time()
        for node_id, entered in list(self._node_entered_at.items()):
            if node_id in self._cached_node_ids:
                continue
            cls = self._node_types.get(node_id, "")
            if not cls:
                continue
            elapsed = now - entered
            weight = self._step_info.node_weights.get(node_id, 0.0)
            expected = self._step_info.time_estimates.get(node_id, 0.0)
            if weight > 0.0 and expected > 0:
                contribution = min(elapsed / expected, 0.95) * weight
                previous = self._time_node_units.get(node_id, 0.0)
                if contribution > previous:
                    self._completed_units += contribution - previous
                    self._time_node_units[node_id] = contribution
                    pct = self._calc_pct()
                    await self._report_progress({
                        "pct": pct,
                        "message": self._build_status_message(pct),
                        "current_node": cls,
                    })

    # ── 工具方法 ────────────────────────────────────────────────────────

    def _calc_pct(self) -> float:
        """计算当前进度百分比。

        Returns:
            0~100 的浮点数。
        """
        total = self._effective_total_units()
        if total <= 0:
            raw = 0.0
        else:
            raw = min(1.0, max(0.0, self._completed_units / total))
        if self._workflow_done:
            pct = 100.0
        else:
            pct = min(raw * 100.0, 99.0)
        self._last_pct = max(self._last_pct, pct)
        return self._last_pct

    def _effective_total_units(self) -> float:
        """Return runtime total units after removing cached nodes."""
        total = float(getattr(self._step_info, "total_units", 0.0) or 0.0)
        return max(0.0, total - self._cached_units)

    def _build_status_message(self, pct: float) -> str:
        """构造可读的状态消息。

        Args:
            pct: 当前进度百分比。

        Returns:
            状态字符串。
        """
        cls = self._current_node_cls
        label = NODE_STATUS_MAP.get(cls, cls) if cls else ""

        if not label and self._completed_units == 0:
            return "准备中..."

        if label and self._sampler_total > 0:
            if "采样" in label and "准备" not in label:
                return f"{label} {self._sampler_cur}/{self._sampler_total}"
            if "超分" in label and "准备" not in label:
                return f"{label} {self._sampler_cur}/{self._sampler_total}"

        if label and "采样" in label:
            return "采样准备中"
        if label and "超分" in label:
            return "超分准备中"

        if label:
            return label

        if self._workflow_done or pct >= 100:
            display_pct = 100
        else:
            display_pct = max(0, min(99, int(pct)))
        return f"{display_pct}%..."

    async def _report_progress(self, progress: dict) -> None:
        """报告进度更新，自动注入 prompt_id。

        Args:
            progress: 进度 dict，含 pct/message/current_node 等。
        """
        if self._progress_callback:
            try:
                full = dict(progress)
                if self._prompt_id:
                    full["prompt_id"] = self._prompt_id
                await self._progress_callback(full)
            except Exception:
                pass

    def _log(self, level: str, phase: str, msg: str, job_id: str = "") -> None:
        """记录日志。

        Args:
            level: 日志级别（info/warn/error）。
            phase: 阶段名（ws/http/node）。
            msg: 日志消息。
            job_id: 关联的 job ID。
        """
        if self._log_callback:
            try:
                self._log_callback(level, phase, msg, job_id)
            except Exception:
                pass


# ── 轻量节点分类字典（避免直接引用 NodeCategory 类型注释） ──────────────

class NodeCategoryDict:
    """运行时节点分类快速查找（避免循环依赖）。"""
    SAMPLER = {
        "KSampler",
        "KSamplerAdvanced",
        "SamplerCustom",
        "SamplerCustomAdvanced",
        "FluxSampler",
    }
    UPSCALE = {"ImageUpscaleWithModel", "SeedVR2VideoUpscaler"}
