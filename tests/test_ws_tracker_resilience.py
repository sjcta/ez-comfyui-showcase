"""WS 追踪韧性测试：ping 保活、断连重连续传、H3 启动超时。

覆盖本次对 ws_tracker.py / job_runner.py 的改进，避免任务掉进 HTTP 轮询
或因子任务启动慢被误判卡住而重提。
"""

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from modules.ws_tracker import WSTracker, WSDisconnected

ROOT = Path(__file__).resolve().parents[1]
WF_DIR = ROOT / "data" / "workflows" / "DGX Spark"

H3_WF = "i2v_minimax_h3_uncen_int8_convrot.json"


def _load_wf(name: str) -> dict:
    return json.loads((WF_DIR / name).read_text(encoding="utf-8"))


def _make_tracker(workflow: dict, prompt_id: str = "test-pid") -> WSTracker:
    """构造一个最小可用的 WSTracker（不需要真实的 step_info）。"""
    # step_info 只需要 total_units / node_weights；用 MagicMock 兜底。
    step_info = MagicMock()
    step_info.total_units = 10.0
    step_info.node_weights = {}
    step_info.node_repeats = {}
    step_info.time_estimates = {}
    node_types = {
        str(nid): v.get("class_type", "")
        for nid, v in workflow.items()
        if isinstance(v, dict)
    }
    tracker = WSTracker(
        job_id="job-test",
        workflow=workflow,
        step_info=step_info,
        instance_url="http://127.0.0.1:8190",
        node_types=node_types,
    )
    tracker._prompt_id = prompt_id
    tracker._prompt_started = True
    return tracker


class WSDisconnectedTests(unittest.TestCase):
    """WS 通道真实断开时应抛 WSDisconnected，交由上层重连续传。"""

    def test_connection_closed_raises_wsdisconnected(self):
        wf = _load_wf(H3_WF)
        tracker = _make_tracker(wf)

        # 造一个 recv 直接抛 ConnectionClosed 的假 ws
        fake_ws = AsyncMock()
        fake_ws.recv.side_effect = __import__(
            "websockets.exceptions", fromlist=["ConnectionClosed"]
        ).ConnectionClosed(None, "closed")

        with self.assertRaises(WSDisconnected):
            asyncio.run(
                tracker._ws_track_loop(fake_ws, timeout=30, enforce_prompt_start_timeout=False)
            )


class H3StartTimeoutTests(unittest.TestCase):
    """H3 应拿到宽松启动窗口，避免被误判卡住而重提。"""

    def test_h3_gets_generous_start_timeout(self):
        # 直接复用 job_runner 的判定函数
        from modules.job_runner import _workflow_prompt_start_timeout

        wf = _load_wf(H3_WF)
        self.assertEqual(_workflow_prompt_start_timeout(wf), 600.0)

    def test_non_h3_keeps_default(self):
        from modules.job_runner import _workflow_prompt_start_timeout

        # 用一个不含 H3/ZEngineer 节点的小 workflow 验证默认值
        plain = {"1": {"class_type": "KSampler"}, "2": {"class_type": "VAEDecode"}}
        self.assertEqual(_workflow_prompt_start_timeout(plain), WSTracker.PROMPT_START_TIMEOUT)


class PingKeepaliveConfigTests(unittest.TestCase):
    """连接参数应包含 ping 保活，避免远程实例被静默掐断。"""

    def test_ping_params_defined(self):
        self.assertEqual(WSTracker.WS_PING_INTERVAL, 20.0)
        self.assertEqual(WSTracker.WS_PING_TIMEOUT, 20.0)
        self.assertEqual(WSTracker.WS_RECONNECT_RETRIES, 3)
        self.assertEqual(WSTracker.WS_SILENT_TIMEOUT, 600.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
