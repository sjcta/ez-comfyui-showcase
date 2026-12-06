import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from modules.job_runner import (
    H3_TRACK_TIMEOUT_MAX,
    H3_TRACK_TIMEOUT_MIN,
    JobRunner,
    TrackResult,
    PromptStartTimeout,
    _build_generation_performance,
    _is_transient_comfyui_error,
    _workflow_required_h3_nodes,
    _workflow_track_timeout,
)
from modules.config import ModelGroup


class _FakeInstanceManager:
    def __init__(self):
        self.ensure_started = asyncio.Event()
        self.ensure_calls = 0

    async def ensure_running(self, _instance, timeout=300):
        self.ensure_calls += 1
        self.ensure_started.set()
        return True


class _FakeTracker:
    PROMPT_START_TIMEOUT = 45.0

    def __init__(self, *args, **kwargs):
        self.prompt_id = "prompt-next"

    async def track(self, timeout=900):
        return TrackResult(ok=True, prompt_id=self.prompt_id, elapsed=1.0)


class JobRunnerQueueTest(unittest.TestCase):
    def test_h3_ready_probe_uses_custom_nodes_from_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflow_path = Path(tmp) / "mmx_h3.json"
            workflow_path.write_text(
                json.dumps({
                    "1": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {}},
                    "2": {"class_type": "SaveVideo", "inputs": {}},
                }),
                encoding="utf-8",
            )
            self.assertEqual(
                _workflow_required_h3_nodes(str(workflow_path)),
                ("MiniMaxH3ReferenceToVideo",),
            )

    def test_h3_ready_probe_rejects_missing_custom_node(self):
        runner = object.__new__(JobRunner)
        runner._comfyui_get = lambda _path, _url: {}
        self.assertFalse(
            runner._instance_has_required_nodes(
                {"url": "http://h3"},
                ("MiniMaxH3ReferenceToVideo",),
            )
        )

    def test_h3_tracking_timeout_scales_with_output_frames(self):
        timeout = _workflow_track_timeout(
            {
                "workflow_type": "图生视频",
                "width": 768,
                "height": 1376,
                "fields": {
                    "20::__h3_resolution_quality": "1MP",
                    "20::__duration_seconds": "15",
                    # A stale hidden length must not shorten the 15s timeout.
                    "20::length": 124,
                },
            },
            "i2v_minimax_h3_uncen_te_speed_int8_convrot.json",
        )
        self.assertGreater(timeout, 3600)
        self.assertGreaterEqual(timeout, H3_TRACK_TIMEOUT_MIN)
        self.assertLessEqual(timeout, H3_TRACK_TIMEOUT_MAX)

    def test_generation_performance_covers_click_to_saved_output(self):
        performance = _build_generation_performance(
            {
                "created_at_ts": 100,
                "dispatching_at": 101,
                "semaphore_acquired_at": 105,
                "instance_probe_started_at": 105,
                "instance_starting_at": 108,
                "instance_ready_at": 138,
                "submitted_at": 140,
                "generating_at": 141,
                "remote_done_at": 151,
                "download_started_at": 151,
                "instance_was_running": False,
            },
            completed_at=154,
            execution_elapsed=11,
        )

        self.assertTrue(performance["cold_start"])
        self.assertEqual(performance["durations"]["total_sec"], 54)
        self.assertEqual(performance["durations"]["queue_sec"], 5)
        self.assertEqual(performance["durations"]["resource_prepare_sec"], 3)
        self.assertEqual(performance["durations"]["startup_sec"], 30)
        self.assertEqual(performance["durations"]["cold_start_sec"], 30)
        self.assertEqual(performance["durations"]["prepare_sec"], 2)
        self.assertEqual(performance["durations"]["execution_sec"], 11)
        self.assertEqual(performance["durations"]["download_sec"], 3)
        self.assertEqual(performance["durations"]["unaccounted_sec"], 0)

    def test_gateway_errors_are_transient_comfyui_errors(self):
        self.assertTrue(_is_transient_comfyui_error(RuntimeError("HTTP Error 502: Bad Gateway")))
        self.assertTrue(_is_transient_comfyui_error(RuntimeError("HTTP Error 503: Service Unavailable")))
        self.assertTrue(_is_transient_comfyui_error(RuntimeError("HTTP Error 504: Gateway Timeout")))

    def test_model_group_switch_releases_remote_comfyui_cache(self):
        async def run_case():
            posted = []
            jobs = {"job-switch": {"status": "queued", "progress": {"pct": 0}}}
            runner = object.__new__(JobRunner)
            runner._jobs = jobs
            runner._instance_group = {"A": "i2i-qwen"}
            runner._comfyui_post = lambda path, payload, url: posted.append((path, payload, url)) or {}
            runner._save_jobs = lambda: None
            runner._broadcast = lambda _payload: asyncio.sleep(0)
            runner._add_log = lambda *_args, **_kwargs: None

            await runner._release_model_cache_before_switch(
                "job-switch",
                {"name": "A", "url": "http://a"},
                "i2i-FireRed-Edit-8step.json",
            )

            self.assertEqual(
                posted,
                [("/free", {"unload_models": True, "free_memory": True}, "http://a")],
            )
            self.assertEqual(runner._instance_group["A"], "")

        asyncio.run(run_case())

    def test_minimax_h3_workflow_variants_share_one_model_group(self):
        self.assertEqual(
            ModelGroup.extract_model_group("i2v_minimax_h3_uncen_int8_convrot.json"),
            "minimax-h3",
        )
        self.assertEqual(
            ModelGroup.extract_model_group("mmx_h3_triple_accel_tir2v.json"),
            "minimax-h3",
        )

    def test_switch_between_minimax_h3_variants_keeps_remote_cache(self):
        async def run_case():
            posted = []
            runner = object.__new__(JobRunner)
            runner._jobs = {"job-h3": {"status": "queued", "progress": {"pct": 0}}}
            runner._instance_group = {"H3": "minimax-h3"}
            runner._comfyui_post = lambda path, payload, url: posted.append((path, payload, url)) or {}
            runner._save_jobs = lambda: None
            runner._broadcast = lambda _payload: asyncio.sleep(0)
            runner._add_log = lambda *_args, **_kwargs: None

            await runner._release_model_cache_before_switch(
                "job-h3",
                {"name": "H3", "url": "http://h3"},
                "mmx_h3_triple_accel_tir2v.json",
            )

            self.assertEqual(posted, [])
            self.assertEqual(runner._instance_group["H3"], "minimax-h3")

        asyncio.run(run_case())

    def test_submit_stall_retry_does_not_recursively_restart_vllm(self):
        async def run_case():
            jobs = {
                "job-retry": {
                    "id": "job-retry",
                    "status": "queued",
                    "workflow": "retry.json",
                    "fields": {},
                    "seed": "1",
                },
            }
            fake_mgr = _FakeInstanceManager()
            semas = {"A": asyncio.Semaphore(1)}
            calls = {"track": 0, "stop_vllm": 0, "start_vllm": 0, "recover": 0}

            class RetryTracker:
                PROMPT_START_TIMEOUT = 45.0

                def __init__(self, *args, **kwargs):
                    pass

                async def track(self, timeout=900):
                    calls["track"] += 1
                    if calls["track"] == 1:
                        raise PromptStartTimeout("prompt-stalled", 45)
                    return TrackResult(ok=True, prompt_id="prompt-ok", elapsed=1.0)

            async def fake_recover(*_args):
                calls["recover"] += 1

            with tempfile.TemporaryDirectory() as tmp:
                workflow_path = Path(tmp) / "retry.json"
                workflow_path.write_text(
                    json.dumps({"1": {"class_type": "SaveImage", "inputs": {}}}),
                    encoding="utf-8",
                )

                runner = JobRunner(
                    inst_mgr=fake_mgr,
                    jobs=jobs,
                    history=[],
                    broadcast_fn=lambda _payload: asyncio.sleep(0),
                    add_log_fn=lambda *_args, **_kwargs: None,
                    save_jobs_fn=lambda: None,
                    save_history_fn=lambda: None,
                    make_thumbnail_fn=lambda _path: "",
                    get_image_size_fn=lambda _path: (0, 0),
                    comfyui_up_fn=lambda _url: True,
                    comfyui_get_fn=lambda _path, _url: {"queue_running": [], "queue_pending": []},
                    download_images_fn=lambda *_args: [],
                    vllm_running_fn=lambda: True,
                    stop_vllm_fn=lambda: calls.__setitem__("stop_vllm", calls["stop_vllm"] + 1),
                    start_vllm_fn=lambda: calls.__setitem__("start_vllm", calls["start_vllm"] + 1),
                    get_node_by_id_fn=lambda _node_id: None,
                    run_instance_action_fn=lambda *_args: True,
                    instance_semas=semas,
                    instance_group={},
                    instance_last_active={},
                    output_dir=tmp,
                    history_dir=tmp,
                    input_dir=tmp,
                    get_enabled_instances_fn=lambda: [{"name": "A", "id": "i-a", "url": "http://a"}],
                )
                runner._recover_submit_stall = fake_recover

                async def fake_save_output(**_kwargs):
                    jobs["job-retry"]["status"] = "done"

                runner._save_output = fake_save_output

                with mock.patch("modules.job_runner.validate_api_prompt", return_value=[]), \
                        mock.patch("modules.job_runner.ensure_workflow_images_available"), \
                        mock.patch("modules.job_runner.WSTracker", RetryTracker):
                    await runner.run("job-retry", str(workflow_path), {}, 1, True)

            self.assertEqual(calls["track"], 2)
            self.assertEqual(calls["recover"], 1)
            self.assertEqual(calls["stop_vllm"], 2)
            self.assertEqual(calls["start_vllm"], 1)
            self.assertFalse(semas["A"].locked())
            self.assertEqual(jobs["job-retry"]["status"], "done")
            self.assertEqual(jobs["job-retry"].get("failed_instances"), ["A"])

        asyncio.run(run_case())

    def test_prompt_id_fallback_recovers_completed_result_after_tracker_drop(self):
        async def run_case():
            jobs = {
                "job-fallback": {
                    "id": "job-fallback",
                    "status": "queued",
                    "workflow": "i2v_resume.json",
                    "workflow_type": "图生视频",
                    "fields": {},
                    "seed": "1",
                },
            }

            class DropAfterSubmitTracker:
                PROMPT_START_TIMEOUT = 45.0

                def __init__(self, *args, **kwargs):
                    self._progress_callback = kwargs["progress_callback"]

                async def track(self, timeout=900):
                    await self._progress_callback({
                        "pct": 0,
                        "message": "等待实例开始执行...",
                        "prompt_id": "prompt-known",
                    })
                    raise TimeoutError("WebSocket dropped")

            with tempfile.TemporaryDirectory() as tmp:
                workflow_path = Path(tmp) / "i2v_resume.json"
                workflow_path.write_text(
                    json.dumps({"1": {"class_type": "SaveImage", "inputs": {}}}),
                    encoding="utf-8",
                )
                runner = JobRunner(
                    inst_mgr=_FakeInstanceManager(),
                    jobs=jobs,
                    history=[],
                    broadcast_fn=lambda _payload: asyncio.sleep(0),
                    add_log_fn=lambda *_args, **_kwargs: None,
                    save_jobs_fn=lambda: None,
                    save_history_fn=lambda: None,
                    make_thumbnail_fn=lambda _path: "",
                    get_image_size_fn=lambda _path: (0, 0),
                    comfyui_up_fn=lambda _url: True,
                    comfyui_get_fn=lambda path, _url: (
                        {"prompt-known": {"status": {"completed": True}}}
                        if path == "/history/prompt-known"
                        else {"queue_running": [], "queue_pending": []}
                    ),
                    download_images_fn=lambda *_args: [],
                    vllm_running_fn=lambda: False,
                    stop_vllm_fn=lambda: None,
                    start_vllm_fn=lambda: None,
                    get_node_by_id_fn=lambda _node_id: None,
                    run_instance_action_fn=lambda *_args: True,
                    instance_semas={"B": asyncio.Semaphore(1)},
                    instance_group={},
                    instance_last_active={},
                    output_dir=tmp,
                    history_dir=tmp,
                    input_dir=tmp,
                    get_enabled_instances_fn=lambda: [{"name": "B", "id": "i-b", "url": "http://b"}],
                )

                async def fake_save_output(**_kwargs):
                    jobs["job-fallback"]["status"] = "done"

                runner._save_output = fake_save_output
                with mock.patch("modules.job_runner.validate_api_prompt", return_value=[]), \
                        mock.patch("modules.job_runner.ensure_workflow_images_available"), \
                        mock.patch("modules.job_runner.WSTracker", DropAfterSubmitTracker):
                    await runner.run("job-fallback", str(workflow_path), {}, 1, False)

            self.assertEqual(jobs["job-fallback"]["status"], "done")
            self.assertEqual(jobs["job-fallback"]["prompt_id"], "prompt-known")
            self.assertEqual(jobs["job-fallback"]["remote_tracking"]["state"], "completed")

        asyncio.run(run_case())

    def test_running_job_blocks_next_job_before_cold_start(self):
        async def run_case():
            jobs = {
                "job-running": {
                    "id": "job-running",
                    "status": "generating",
                    "instance": "B",
                    "prompt_id": "prompt-running",
                    "last_update": 100.0,
                },
                "job-next": {
                    "id": "job-next",
                    "status": "queued",
                    "workflow": "resume.json",
                    "fields": {},
                    "seed": "1",
                },
            }
            broadcasts = []
            fake_mgr = _FakeInstanceManager()
            semas = {"B": asyncio.Semaphore(1)}

            async def fake_broadcast(payload):
                broadcasts.append(payload)

            with tempfile.TemporaryDirectory() as tmp:
                workflow_path = Path(tmp) / "resume.json"
                workflow_path.write_text(
                    json.dumps({"1": {"class_type": "SaveImage", "inputs": {}}}),
                    encoding="utf-8",
                )

                runner = JobRunner(
                    inst_mgr=fake_mgr,
                    jobs=jobs,
                    history=[],
                    broadcast_fn=fake_broadcast,
                    add_log_fn=lambda *_args, **_kwargs: None,
                    save_jobs_fn=lambda: None,
                    save_history_fn=lambda: None,
                    make_thumbnail_fn=lambda _path: "",
                    get_image_size_fn=lambda _path: (0, 0),
                    comfyui_up_fn=lambda _url: True,
                    comfyui_get_fn=lambda _path, _url: {"queue_running": [], "queue_pending": []},
                    download_images_fn=lambda *_args: [],
                    vllm_running_fn=lambda: False,
                    stop_vllm_fn=lambda: None,
                    start_vllm_fn=lambda: None,
                    get_node_by_id_fn=lambda _node_id: None,
                    run_instance_action_fn=lambda *_args: True,
                    instance_semas=semas,
                    instance_group={},
                    instance_last_active={},
                    output_dir=tmp,
                    history_dir=tmp,
                    input_dir=tmp,
                    get_enabled_instances_fn=lambda: [{"name": "B", "id": "i-b", "url": "http://b"}],
                )

                async def fake_save_output(**_kwargs):
                    jobs["job-next"]["status"] = "done"

                runner._save_output = fake_save_output

                with mock.patch("modules.job_runner.validate_api_prompt", return_value=[]), \
                        mock.patch("modules.job_runner.ensure_workflow_images_available"), \
                        mock.patch("modules.job_runner.WSTracker", _FakeTracker):
                    task = asyncio.create_task(
                        runner.run(
                            "job-next",
                            str(workflow_path),
                            {},
                            1,
                            False,
                            preferred_instance="B",
                        )
                    )
                    await asyncio.sleep(0.05)
                    self.assertEqual(fake_mgr.ensure_calls, 0)
                    self.assertEqual(jobs["job-next"]["status"], "queued")
                    self.assertIn("排队等待 B 当前任务完成", jobs["job-next"]["message"])

                    jobs["job-running"]["status"] = "done"
                    await asyncio.wait_for(fake_mgr.ensure_started.wait(), timeout=3)
                    await asyncio.wait_for(task, timeout=3)

            self.assertEqual(fake_mgr.ensure_calls, 1)
            self.assertEqual(jobs["job-next"]["status"], "done")

        asyncio.run(run_case())


if __name__ == "__main__":
    unittest.main()
