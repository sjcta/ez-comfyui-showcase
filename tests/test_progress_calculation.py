import asyncio
import json
from pathlib import Path
import unittest
from unittest import mock

from modules.step_calculator import StepCalculator, StepInfo
from modules.time_estimator import TimeEstimator
from modules.ws_tracker import WSTracker, TrackResult, PromptStartTimeout, PromptSubmitError


class ProgressCalculationTests(unittest.TestCase):
    def setUp(self):
        TimeEstimator._history.clear()

    def test_tracker_uses_persisted_client_id_for_ws_and_prompt_submit(self):
        workflow = {
            "1": {
                "class_type": "SaveImage",
                "inputs": {},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        captured = {}
        tracker = WSTracker(
            job_id="job-client-id-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
            client_id="client-persisted",
        )

        class CompleteWS:
            async def recv(self):
                return json.dumps({
                    "type": "executing",
                    "data": {"node": None, "prompt_id": "prompt-client"},
                })

            async def close(self):
                pass

        async def fake_connect(url, **_kwargs):
            captured["ws_url"] = url
            return CompleteWS()

        def fake_post(_url, payload):
            captured["payload"] = payload
            return {"prompt_id": "prompt-client"}

        async def run_track():
            with mock.patch("modules.ws_tracker.websockets.client.connect", side_effect=fake_connect):
                with mock.patch("modules.ws_tracker._http_post", side_effect=fake_post):
                    return await tracker.track(timeout=5)

        result = asyncio.run(run_track())

        self.assertTrue(result.ok)
        self.assertIn("clientId=client-persisted", captured["ws_url"])
        self.assertEqual(captured["payload"]["client_id"], "client-persisted")

    def test_waiting_for_execution_reports_zero_progress_until_nodes_start(self):
        workflow = {
            "1": {
                "class_type": "KSampler",
                "inputs": {"steps": 4},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        progress_events = []
        tracker = WSTracker(
            job_id="job-waiting-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
            progress_callback=lambda progress: progress_events.append(progress),
        )
        tracker._prompt_start_timeout = 0.01
        tracker.WS_SILENT_TIMEOUT = 10

        class QuietWS:
            async def recv(self):
                await asyncio.sleep(1)

            async def close(self):
                pass

        async def fake_connect(*_args, **_kwargs):
            return QuietWS()

        async def run_timeout():
            with mock.patch("modules.ws_tracker.websockets.client.connect", side_effect=fake_connect):
                with mock.patch("modules.ws_tracker._http_post", return_value={"prompt_id": "prompt-waiting"}):
                    with self.assertRaises(PromptStartTimeout):
                        await tracker.track(timeout=5)

        asyncio.run(run_timeout())

        waiting = [event for event in progress_events if event.get("message") == "等待实例开始执行..."]
        self.assertTrue(waiting)
        self.assertEqual(waiting[-1]["pct"], 0)
        submitting = [event for event in progress_events if event.get("message") == "提交工作流..."]
        self.assertTrue(submitting)
        self.assertEqual(submitting[-1]["pct"], 0)

    def test_unfinished_progress_never_displays_as_100_percent(self):
        tracker = WSTracker(
            job_id="job-display-pct-test",
            workflow={"1": {"class_type": "SaveImage", "inputs": {}}},
            step_info=StepInfo(total_units=100.0, node_weights={"1": 100.0}),
            instance_url="http://127.0.0.1:8190",
            node_types={"1": "SaveImage"},
        )
        tracker._completed_units = 100.0

        self.assertEqual(tracker._calc_pct(), 99.0)
        self.assertEqual(tracker._build_status_message(99.8), "99%...")

        tracker._workflow_done = True
        self.assertEqual(tracker._calc_pct(), 100.0)
        self.assertEqual(tracker._build_status_message(100.0), "100%...")

    def test_resume_tracker_can_seed_existing_progress(self):
        tracker = WSTracker(
            job_id="job-resume-seed-test",
            workflow={"1": {"class_type": "SaveImage", "inputs": {}}},
            step_info=StepInfo(total_units=100.0, node_weights={"1": 100.0}),
            instance_url="http://127.0.0.1:8190",
            node_types={"1": "SaveImage"},
        )

        tracker.seed_progress_pct(62)

        self.assertEqual(tracker._calc_pct(), 62.0)
        self.assertEqual(tracker._build_status_message(62), "62%...")

    def test_expanded_loop_node_ids_log_readable_titles(self):
        workflow = {
            "31": {
                "class_type": "WanSCAILToVideo",
                "_meta": {"title": "SCAIL-2 Loop Chunk"},
                "inputs": {},
            },
            "32": {
                "class_type": "SamplerCustom",
                "_meta": {"title": "Sample Loop Chunk"},
                "inputs": {},
            },
            "38": {
                "class_type": "easy forLoopEnd",
                "_meta": {"title": "SCAIL Segment Loop End"},
                "inputs": {},
            },
        }
        logs = []
        progress_events = []
        tracker = WSTracker(
            job_id="job-loop-log-test",
            workflow=workflow,
            step_info=StepInfo(total_units=10.0, node_weights={"32": 6.0, "38": 0.0}),
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
            progress_callback=lambda progress: progress_events.append(progress),
            log_callback=lambda level, phase, msg, job_id: logs.append((phase, msg)),
        )

        asyncio.run(tracker._handle_executing(
            {"node": "38.0.0.3.0.0.32"},
            total_units=10,
            node_weights={"32": 6.0, "38": 0.0},
        ))

        self.assertTrue(logs)
        self.assertEqual(logs[-1][0], "node")
        self.assertIn("SCAIL Segment Loop End / Sample Loop Chunk", logs[-1][1])
        self.assertNotIn("[]", logs[-1][1])
        self.assertNotIn("38.0.0.3.0.0.32", logs[-1][1])
        self.assertEqual(progress_events[-1]["current_node"], "SamplerCustom")

    def test_flux2_loader_and_sampler_use_time_weighted_budget(self):
        workflow_path = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "workflows"
            / "DGX Spark"
            / "t2i_flux2_dev_turbo_q4km.json"
        )
        workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
        step_info = StepCalculator().calculate(workflow)

        self.assertIn("13", step_info.sampler_steps)
        self.assertEqual(step_info.sampler_steps["13"], 8)
        self.assertIn("38", step_info.time_estimates)
        self.assertGreater(step_info.node_weights["38"], step_info.node_weights["13"])
        self.assertLess(step_info.node_weights["13"], 90)

        tracker = WSTracker(
            job_id="job-flux2-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )
        tracker._last_pct = 0

        async def run_sequence():
            pct_by_node = {}
            for nid in ("10", "47", "48", "16", "38", "13"):
                await tracker._handle_executing(
                    {"node": nid},
                    step_info.total_units,
                    step_info.node_weights,
                )
                pct_by_node[nid] = tracker._calc_pct()
            return pct_by_node

        pct_by_node = asyncio.run(run_sequence())

        self.assertEqual(pct_by_node["10"], 0)
        self.assertGreater(pct_by_node["38"], 8)
        self.assertLess(pct_by_node["38"], 15)
        self.assertGreater(pct_by_node["13"], 50)
        self.assertLess(pct_by_node["13"], 65)

    def test_scail2_loop_sampler_progress_is_divided_by_loop_count(self):
        workflow_path = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "workflows"
            / "DGX Spark"
            / "i2v_scail2_vantage_gguf_q4_quality_test.json"
        )
        workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
        workflow["1"]["inputs"]["frame_load_cap"] = 501
        workflow["10"]["inputs"]["steps"] = 6
        step_info = StepCalculator().calculate(workflow)

        self.assertEqual(step_info.node_repeats["32"], 6)

        tracker = WSTracker(
            job_id="job-scail-loop-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_two_loop_sampler_passes():
            sampler_node = "38.0.0.3.0.0.32"
            for _ in range(2):
                await tracker._handle_executing(
                    {"node": sampler_node},
                    step_info.total_units,
                    step_info.node_weights,
                )
                await tracker._handle_progress(
                    {"node": sampler_node, "value": 6, "max": 6},
                    step_info.total_units,
                    step_info.node_weights,
                )
            return tracker._completed_units

        completed = asyncio.run(run_two_loop_sampler_passes())
        expected = step_info.node_weights["32"] / 6 * 2
        self.assertAlmostEqual(completed, expected, places=4)
        self.assertLess(tracker._calc_pct(), step_info.node_weights["32"])

    def test_sampler_and_upscale_split_long_budget_by_expected_runtime(self):
        workflow = {
            "1": {"class_type": "LoadImage", "inputs": {"image": "input.png"}},
            "2": {"class_type": "KSampler", "inputs": {"steps": 8, "denoise": 1.0}},
            "3": {"class_type": "SeedVR2VideoUpscaler", "inputs": {"image": ["1", 0], "resolution": 2048}},
            "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}},
        }
        step_info = StepCalculator().calculate(workflow)
        sampler_expected = 8 * StepCalculator.SAMPLER_SECONDS_PER_STEP
        upscale_expected = TimeEstimator.estimate("SeedVR2VideoUpscaler", 2048)
        total_expected = sampler_expected + upscale_expected
        sampler_weight = StepCalculator.LONG_RUNNING_BUDGET * sampler_expected / total_expected
        upscale_weight = StepCalculator.LONG_RUNNING_BUDGET * upscale_expected / total_expected

        self.assertAlmostEqual(step_info.total_units, 100.0)
        self.assertAlmostEqual(step_info.node_weights["2"], sampler_weight)
        self.assertAlmostEqual(step_info.node_weights["3"], upscale_weight)
        self.assertAlmostEqual(step_info.node_weights["1"], 5.0)
        self.assertAlmostEqual(step_info.node_weights["4"], 5.0)

        tracker = WSTracker(
            job_id="job-budget-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            await tracker._handle_executing({"node": "1"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_executed({"node": "1"})
            after_load = tracker._calc_pct()

            await tracker._handle_executing({"node": "2"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_progress({"node": "2", "value": 1, "max": 8}, step_info.total_units, step_info.node_weights)
            after_one_sampler_step = tracker._calc_pct()
            await tracker._handle_progress({"node": "2", "value": 8, "max": 8}, step_info.total_units, step_info.node_weights)
            after_sampler = tracker._calc_pct()

            await tracker._handle_executing({"node": "3"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_progress({"node": "3", "value": 5, "max": 100}, step_info.total_units, step_info.node_weights)
            after_upscale_five = tracker._calc_pct()
            return after_load, after_one_sampler_step, after_sampler, after_upscale_five

        after_load, after_one_sampler_step, after_sampler, after_upscale_five = asyncio.run(run_sequence())

        self.assertAlmostEqual(after_load, 5.0)
        self.assertAlmostEqual(after_one_sampler_step, 5.0 + sampler_weight / 8)
        self.assertAlmostEqual(after_sampler, 5.0 + sampler_weight)
        self.assertAlmostEqual(after_upscale_five, 5.0 + sampler_weight + upscale_weight * 0.05)

    def test_sampler_and_two_upscales_split_long_budget_by_expected_runtime(self):
        workflow = {
            "1": {"class_type": "LoadImage", "inputs": {"image": "input.png"}},
            "2": {"class_type": "KSampler", "inputs": {"steps": 8, "denoise": 1.0}},
            "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"image": ["1", 0]}},
            "4": {"class_type": "SeedVR2VideoUpscaler", "inputs": {"image": ["3", 0], "resolution": 4096}},
            "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0]}},
        }
        step_info = StepCalculator().calculate(workflow)
        sampler_expected = 8 * StepCalculator.SAMPLER_SECONDS_PER_STEP
        image_upscale_expected = TimeEstimator.estimate("ImageUpscaleWithModel", 4096)
        seedvr_expected = TimeEstimator.estimate("SeedVR2VideoUpscaler", 4096)
        total_expected = sampler_expected + image_upscale_expected + seedvr_expected

        self.assertAlmostEqual(step_info.total_units, 100.0)
        self.assertAlmostEqual(
            step_info.node_weights["2"],
            StepCalculator.LONG_RUNNING_BUDGET * sampler_expected / total_expected,
        )
        self.assertAlmostEqual(
            step_info.node_weights["3"],
            StepCalculator.LONG_RUNNING_BUDGET * image_upscale_expected / total_expected,
        )
        self.assertAlmostEqual(
            step_info.node_weights["4"],
            StepCalculator.LONG_RUNNING_BUDGET * seedvr_expected / total_expected,
        )
        self.assertAlmostEqual(step_info.node_weights["1"], 5.0)
        self.assertAlmostEqual(step_info.node_weights["5"], 5.0)

    def test_prompt_submit_error_is_raised_with_details(self):
        workflow = {
            "1": {
                "class_type": "SaveImage",
                "inputs": {},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-submit-error-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        class FakeWS:
            async def close(self):
                pass

        async def fake_connect(*_args, **_kwargs):
            return FakeWS()

        async def run_submit_error():
            with mock.patch("modules.ws_tracker.websockets.client.connect", side_effect=fake_connect):
                with mock.patch(
                    "modules.ws_tracker._http_post",
                    side_effect=RuntimeError("HTTP Error 400: validation failed"),
                ):
                    with self.assertRaises(PromptSubmitError) as ctx:
                        await tracker.track(timeout=1)
            self.assertIn("validation failed", str(ctx.exception))

        asyncio.run(run_submit_error())

    def test_prompt_start_timeout_raises_before_long_ws_timeout(self):
        workflow = {
            "1": {
                "class_type": "KSampler",
                "inputs": {"steps": 4},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-submit-stall-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )
        tracker._prompt_start_timeout = 0.01
        tracker.WS_SILENT_TIMEOUT = 10
        tracker._start_time = 0
        tracker._prompt_id = "prompt-stalled"
        tracker._prompt_started = False

        class QuietWS:
            async def recv(self):
                await asyncio.sleep(1)

        async def run_timeout():
            with self.assertRaises(PromptStartTimeout):
                await tracker._ws_track_loop(QuietWS(), timeout=5)

        asyncio.run(run_timeout())

    def test_ws_exception_http_fallback_uses_remaining_total_timeout(self):
        workflow = {
            "1": {
                "class_type": "SaveImage",
                "inputs": {},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-ws-fallback-remaining-timeout-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )
        captured = {}
        clock = {"now": 100.0}

        class FailingWS:
            async def close(self):
                pass

        async def fake_connect(*_args, **_kwargs):
            return FailingWS()

        async def fake_loop(_ws, _timeout):
            clock["now"] += 275.0
            raise RuntimeError("ws dropped")

        async def fake_fallback(timeout):
            captured["timeout"] = timeout
            return TrackResult(ok=False, prompt_id="prompt-fallback", elapsed=clock["now"] - 100.0)

        async def run_track():
            with mock.patch("modules.ws_tracker.time.time", side_effect=lambda: clock["now"]):
                with mock.patch("modules.ws_tracker.websockets.client.connect", side_effect=fake_connect):
                    with mock.patch("modules.ws_tracker._http_post", return_value={"prompt_id": "prompt-fallback"}):
                        with mock.patch.object(tracker, "_ws_track_loop", side_effect=fake_loop):
                            with mock.patch.object(tracker, "_http_fallback_track", side_effect=fake_fallback):
                                return await tracker.track(timeout=900)

        result = asyncio.run(run_track())

        self.assertFalse(result.ok)
        self.assertAlmostEqual(captured["timeout"], 625.0)

    def test_http_polling_keeps_waiting_after_transient_connection_refused(self):
        workflow = {
            "1": {
                "class_type": "SaveVideo",
                "inputs": {},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-http-transient-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )
        tracker.HTTP_POLL_INTERVAL = 0
        tracker._start_time = 0
        tracker._prompt_id = "prompt-video"
        calls = []

        def fake_get(_url):
            calls.append(_url)
            if len(calls) == 1:
                raise RuntimeError(
                    "HTTP GET http://127.0.0.1:8190/history/prompt-video 失败: "
                    "<urlopen error [Errno 61] Connection refused>"
                )
            return {"prompt-video": {"status": {"completed": True}}}

        async def run_poll():
            with mock.patch("modules.ws_tracker._http_get", side_effect=fake_get):
                return await tracker._http_poll_track(timeout=1)

        result = asyncio.run(run_poll())

        self.assertTrue(result.ok)
        self.assertEqual(result.prompt_id, "prompt-video")
        self.assertGreaterEqual(len(calls), 2)

    def test_http_polling_keeps_waiting_after_gateway_502(self):
        workflow = {
            "1": {
                "class_type": "SaveVideo",
                "inputs": {},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-http-502-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )
        tracker.HTTP_POLL_INTERVAL = 0
        tracker._start_time = 0
        tracker._prompt_id = "prompt-video"
        calls = []

        def fake_get(_url):
            calls.append(_url)
            if len(calls) == 1:
                raise RuntimeError(
                    "HTTP GET http://127.0.0.1:8190/history/prompt-video 失败: "
                    "HTTP Error 502: Bad Gateway"
                )
            return {"prompt-video": {"status": {"completed": True}}}

        async def run_poll():
            with mock.patch("modules.ws_tracker._http_get", side_effect=fake_get):
                return await tracker._http_poll_track(timeout=1)

        result = asyncio.run(run_poll())

        self.assertTrue(result.ok)
        self.assertEqual(result.prompt_id, "prompt-video")
        self.assertGreaterEqual(len(calls), 2)

    def test_http_polling_surfaces_comfyui_execution_error_message(self):
        workflow = {
            "1": {
                "class_type": "SaveVideo",
                "inputs": {},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-http-error-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )
        tracker.HTTP_POLL_INTERVAL = 0
        tracker._start_time = 0
        tracker._prompt_id = "prompt-error"

        def fake_get(_url):
            return {
                "prompt-error": {
                    "status": {
                        "status_str": "error",
                        "messages": [
                            ["execution_start", {"prompt_id": "prompt-error"}],
                            [
                                "execution_error",
                                {
                                    "exception_message": "list index out of range",
                                    "exception_type": "IndexError",
                                },
                            ],
                        ],
                    }
                }
            }

        async def run_poll():
            with mock.patch("modules.ws_tracker._http_get", side_effect=fake_get):
                return await tracker._http_poll_track(timeout=1)

        with self.assertRaisesRegex(RuntimeError, "ComfyUI: list index out of range"):
            asyncio.run(run_poll())

    def test_normal_nodes_complete_on_executed_not_executing(self):
        workflow = {
            "1": {
                "class_type": "KSampler",
                "inputs": {"steps": 4, "denoise": 1.0},
                "_meta": {"title": "K采样器"},
            },
            "2": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["1", 0]},
                "_meta": {"title": "VAE解码"},
            },
            "3": {
                "class_type": "SaveImage",
                "inputs": {"images": ["2", 0]},
                "_meta": {"title": "保存图像"},
            },
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            await tracker._handle_executing({"node": "1"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_progress({"node": "1", "value": 4, "max": 4}, step_info.total_units, step_info.node_weights)
            after_sampler = tracker._calc_pct()

            await tracker._handle_executing({"node": "2"}, step_info.total_units, step_info.node_weights)
            vae_started = tracker._calc_pct()
            await tracker._handle_executed({"node": "2"})
            vae_done = tracker._calc_pct()

            await tracker._handle_executing({"node": "3"}, step_info.total_units, step_info.node_weights)
            save_started = tracker._calc_pct()
            await tracker._handle_executed({"node": "3"})
            save_done = tracker._calc_pct()

            await tracker._handle_executing({"node": None}, step_info.total_units, step_info.node_weights)
            workflow_done = tracker._calc_pct()
            return after_sampler, vae_started, vae_done, save_started, save_done, workflow_done

        after_sampler, vae_started, vae_done, save_started, save_done, workflow_done = asyncio.run(run_sequence())

        self.assertLess(after_sampler, 96)
        self.assertEqual(vae_started, after_sampler)
        self.assertGreater(vae_done, vae_started)
        self.assertEqual(save_started, vae_done)
        self.assertLess(save_started, 100)
        self.assertGreater(save_done, save_started)
        self.assertEqual(workflow_done, 100)

    def test_normal_nodes_are_counted_when_execution_advances_without_executed_event(self):
        workflow = {
            "60": {"class_type": "PrimitiveInt", "inputs": {"value": 2}},
            "30": {"class_type": "EmptyLatentImage", "inputs": {}},
            "64": {"class_type": "VAELoader", "inputs": {}},
            "65": {"class_type": "CLIPLoader", "inputs": {}},
            "67": {"class_type": "UNETLoader", "inputs": {}},
            "68": {"class_type": "CLIPTextEncode", "inputs": {}},
            "29": {"class_type": "ConditioningZeroOut", "inputs": {}},
            "27": {"class_type": "KSampler", "inputs": {"steps": 8, "denoise": 1.0}},
            "31": {"class_type": "VAEDecode", "inputs": {"samples": ["27", 0]}},
            "71": {"class_type": "ImageScaleBy", "inputs": {"image": ["31", 0]}},
            "72": {"class_type": "VAEEncode", "inputs": {"pixels": ["71", 0]}},
            "35": {"class_type": "KSampler", "inputs": {"steps": 2, "denoise": 0.25}},
            "37": {"class_type": "VAEDecode", "inputs": {"samples": ["35", 0]}},
            "40": {"class_type": "ImageScaleBy", "inputs": {"image": ["37", 0]}},
            "61": {"class_type": "SaveImage", "inputs": {"images": ["40", 0]}},
        }
        step_info = StepCalculator().calculate(workflow)
        self.assertEqual(step_info.node_weights["60"], 0.0)
        tracker = WSTracker(
            job_id="job-executing-transition-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            for nid in ("64", "30", "65", "68", "29", "67", "27"):
                await tracker._handle_executing({"node": nid}, step_info.total_units, step_info.node_weights)
            first_sampler_started = tracker._calc_pct()
            await tracker._handle_progress({"node": "27", "value": 8, "max": 8}, step_info.total_units, step_info.node_weights)
            first_sampler_done = tracker._calc_pct()

            for nid in ("31", "71", "72", "35"):
                await tracker._handle_executing({"node": nid}, step_info.total_units, step_info.node_weights)
            second_sampler_started = tracker._calc_pct()
            await tracker._handle_progress({"node": "35", "value": 2, "max": 2}, step_info.total_units, step_info.node_weights)
            second_sampler_done = tracker._calc_pct()

            for nid in ("37", "40", "61"):
                await tracker._handle_executing({"node": nid}, step_info.total_units, step_info.node_weights)
            save_started = tracker._calc_pct()
            await tracker._handle_executing({"node": None}, step_info.total_units, step_info.node_weights)
            workflow_done = tracker._calc_pct()
            return first_sampler_started, first_sampler_done, second_sampler_started, second_sampler_done, save_started, workflow_done

        (
            first_sampler_started,
            first_sampler_done,
            second_sampler_started,
            second_sampler_done,
            save_started,
            workflow_done,
        ) = asyncio.run(run_sequence())

        self.assertGreater(first_sampler_started, 0)
        self.assertGreater(first_sampler_started, 65)
        self.assertLess(first_sampler_started, 75)
        self.assertGreater(first_sampler_done, first_sampler_started)
        self.assertLess(first_sampler_done, 95)
        self.assertGreater(second_sampler_started, first_sampler_done)
        self.assertGreater(second_sampler_done, second_sampler_started)
        self.assertLess(second_sampler_done, 99)
        self.assertGreater(save_started, second_sampler_done)
        self.assertLess(save_started, 100)
        self.assertEqual(workflow_done, 100)

    def test_z_image_cold_start_loaders_are_weighted_before_sampler(self):
        workflow_path = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "workflows"
            / "ez-comfy"
            / "t2i_z_image_AIO_8step.json"
        )
        workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
        step_info = StepCalculator().calculate(workflow)

        node_types = {str(nid): node["class_type"] for nid, node in workflow.items() if isinstance(node, dict)}
        loader_nodes = {cls: nid for nid, cls in node_types.items() if cls in {"CLIPLoader", "VAELoader", "UNETLoader"}}
        sampler_node = next(nid for nid, cls in node_types.items() if cls == "KSampler")

        self.assertIn(loader_nodes["CLIPLoader"], step_info.time_estimates)
        self.assertIn(loader_nodes["VAELoader"], step_info.time_estimates)
        self.assertIn(loader_nodes["UNETLoader"], step_info.time_estimates)

        pre_sampler_weight = 0.0
        for nid in step_info.node_order:
            if nid == sampler_node:
                break
            pre_sampler_weight += step_info.node_weights.get(nid, 0.0)

        self.assertGreater(pre_sampler_weight, 70)
        self.assertLess(pre_sampler_weight, 85)
        self.assertGreater(step_info.node_weights[sampler_node], 15)
        self.assertLess(step_info.node_weights[sampler_node], 30)

    def test_z_image_hot_start_cached_nodes_are_removed_from_runtime_total(self):
        workflow_path = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "workflows"
            / "ez-comfy"
            / "t2i_z_image_AIO_8step.json"
        )
        workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
        step_info = StepCalculator().calculate(workflow)
        node_types = {str(nid): node["class_type"] for nid, node in workflow.items() if isinstance(node, dict)}
        node_titles = {
            str(nid): str(node.get("_meta", {}).get("title") or "")
            for nid, node in workflow.items()
            if isinstance(node, dict)
        }
        sampler_node = next(nid for nid, cls in node_types.items() if cls == "KSampler")
        positive_node = next(
            nid
            for nid, title in node_titles.items()
            if "Positive Prompt" in title
        )
        cached_nodes = [
            nid
            for nid in step_info.node_order
            if nid not in {positive_node, sampler_node}
            and step_info.node_order.index(nid) < step_info.node_order.index(sampler_node)
        ]
        tracker = WSTracker(
            job_id="job-z-image-hot-cache-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types=node_types,
        )

        async def run_sequence():
            await tracker._handle_execution_cached({"nodes": cached_nodes})
            await tracker._handle_executing({"node": positive_node}, step_info.total_units, step_info.node_weights)
            positive_started = tracker._calc_pct()
            await tracker._handle_executing({"node": sampler_node}, step_info.total_units, step_info.node_weights)
            sampler_started = tracker._calc_pct()
            await tracker._handle_progress(
                {"node": sampler_node, "value": 8, "max": 8},
                step_info.total_units,
                step_info.node_weights,
            )
            sampler_done = tracker._calc_pct()
            return positive_started, sampler_started, sampler_done, tracker._effective_total_units()

        positive_started, sampler_started, sampler_done, effective_total = asyncio.run(run_sequence())

        self.assertLess(effective_total, step_info.total_units / 3)
        self.assertEqual(positive_started, 0)
        self.assertGreater(sampler_started, 5)
        self.assertLess(sampler_started, 15)
        self.assertGreater(sampler_done, 80)
        self.assertLess(sampler_done, 95)

    def test_time_estimated_loader_progress_advances_while_running(self):
        workflow = {
            "1": {"class_type": "CLIPLoader", "inputs": {}},
            "2": {"class_type": "KSampler", "inputs": {"steps": 8, "denoise": 1.0}},
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-loader-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            await tracker._handle_executing({"node": "1"}, step_info.total_units, step_info.node_weights)
            loader_started = tracker._calc_pct()
            entered = tracker._node_entered_at["1"]
            tracker._node_entered_at["1"] = entered - (step_info.time_estimates["1"] / 2)
            await tracker._refresh_delayed_node_loop_once_for_test()
            loader_halfway = tracker._calc_pct()
            await tracker._handle_executing({"node": "2"}, step_info.total_units, step_info.node_weights)
            sampler_started = tracker._calc_pct()
            return loader_started, loader_halfway, sampler_started

        loader_started, loader_halfway, sampler_started = asyncio.run(run_sequence())

        self.assertEqual(loader_started, 0)
        self.assertGreater(loader_halfway, 20)
        self.assertLess(loader_halfway, 40)
        self.assertGreater(sampler_started, loader_halfway)

    def test_seedvr_upscale_uses_time_estimated_progress(self):
        workflow = {
            "1": {
                "class_type": "LoadImage",
                "inputs": {"image": "input.png"},
            },
            "2": {
                "class_type": "SeedVR2VideoUpscaler",
                "inputs": {"image": ["1", 0], "resolution": 2048, "seed": 42},
            },
            "3": {
                "class_type": "SaveImage",
                "inputs": {"images": ["2", 0]},
            },
        }
        step_info = StepCalculator().calculate(workflow)

        self.assertIn("2", step_info.time_estimates)
        self.assertEqual(step_info.time_estimates["2"], TimeEstimator.estimate("SeedVR2VideoUpscaler", 2048))
        self.assertGreater(step_info.node_weights["2"], step_info.node_weights["1"])

        tracker = WSTracker(
            job_id="job-upscale-progress-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            await tracker._handle_executing({"node": "1"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_executed({"node": "1"})
            before_upscale = tracker._calc_pct()

            await tracker._handle_executing({"node": "2"}, step_info.total_units, step_info.node_weights)
            upscale_started = tracker._calc_pct()
            entered = tracker._node_entered_at["2"]
            tracker._node_entered_at["2"] = entered - (step_info.time_estimates["2"] / 2)
            await tracker._refresh_delayed_node_loop_once_for_test()
            halfway = tracker._calc_pct()
            await tracker._handle_executed({"node": "2"})
            upscale_done = tracker._calc_pct()

            await tracker._handle_executing({"node": "3"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_executed({"node": "3"})
            save_done = tracker._calc_pct()
            return before_upscale, upscale_started, halfway, upscale_done, save_done

        before_upscale, upscale_started, halfway, upscale_done, save_done = asyncio.run(run_sequence())

        self.assertEqual(upscale_started, before_upscale)
        self.assertGreater(halfway, upscale_started)
        self.assertLess(halfway, 96)
        self.assertGreater(upscale_done, halfway)
        self.assertGreater(save_done, upscale_done)

    def test_progress_state_does_not_double_count_legacy_progress_event(self):
        workflow = {
            "1": {"class_type": "KSampler", "inputs": {"steps": 8, "denoise": 1.0}},
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-progress-state-dedupe-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            await tracker._handle_executing({"node": "1"}, step_info.total_units, step_info.node_weights)
            await tracker._handle_progress_state({
                "prompt_id": "prompt-progress-state",
                "nodes": {
                    "1": {
                        "value": 4,
                        "max": 8,
                        "state": "running",
                        "node_id": "1",
                        "prompt_id": "prompt-progress-state",
                        "display_node_id": "1",
                    }
                },
            })
            after_state = tracker._calc_pct()
            await tracker._handle_progress({"node": "1", "value": 4, "max": 8}, step_info.total_units, step_info.node_weights)
            after_duplicate_legacy = tracker._calc_pct()
            await tracker._handle_progress({"node": "1", "value": 8, "max": 8}, step_info.total_units, step_info.node_weights)
            after_sampler = tracker._calc_pct()
            return after_state, after_duplicate_legacy, after_sampler

        after_state, after_duplicate_legacy, after_sampler = asyncio.run(run_sequence())

        self.assertAlmostEqual(after_state, 45.0)
        self.assertAlmostEqual(after_duplicate_legacy, after_state)
        self.assertAlmostEqual(after_sampler, 90.0)

    def test_progress_state_starts_time_estimated_loader_without_executing_event(self):
        workflow = {
            "1": {"class_type": "CLIPLoader", "inputs": {}},
            "2": {"class_type": "KSampler", "inputs": {"steps": 8, "denoise": 1.0}},
        }
        step_info = StepCalculator().calculate(workflow)
        tracker = WSTracker(
            job_id="job-progress-state-loader-test",
            workflow=workflow,
            step_info=step_info,
            instance_url="http://127.0.0.1:8190",
            node_types={nid: node["class_type"] for nid, node in workflow.items()},
        )

        async def run_sequence():
            await tracker._handle_progress_state({
                "prompt_id": "prompt-loader-state",
                "nodes": {
                    "1": {
                        "value": 0,
                        "max": 1,
                        "state": "running",
                        "node_id": "1",
                        "prompt_id": "prompt-loader-state",
                        "display_node_id": "1",
                    }
                },
            })
            loader_started = tracker._calc_pct()
            entered = tracker._node_entered_at["1"]
            tracker._node_entered_at["1"] = entered - (step_info.time_estimates["1"] / 2)
            await tracker._refresh_delayed_node_loop_once_for_test()
            loader_halfway = tracker._calc_pct()
            return loader_started, loader_halfway

        loader_started, loader_halfway = asyncio.run(run_sequence())

        self.assertEqual(loader_started, 0)
        self.assertGreater(loader_halfway, 20)
        self.assertLess(loader_halfway, 40)

    def test_seedvr_upscale_resolves_linked_flux_latent_dimensions(self):
        workflow = {
            "8": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["70", 0], "vae": ["63", 0]},
            },
            "63": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": "flux2-vae.safetensors"},
            },
            "70": {
                "class_type": "KSampler",
                "inputs": {"steps": 8, "denoise": 1.0, "latent_image": ["71", 0]},
            },
            "71": {
                "class_type": "EmptyFlux2LatentImage",
                "inputs": {"width": ["80", 0], "height": ["81", 0]},
            },
            "80": {
                "class_type": "PrimitiveInt",
                "_meta": {"title": "Width"},
                "inputs": {"value": 848},
            },
            "81": {
                "class_type": "PrimitiveInt",
                "_meta": {"title": "Height"},
                "inputs": {"value": 1264},
            },
            "110": {
                "class_type": "SeedVR2VideoUpscaler",
                "inputs": {"image": ["8", 0], "resolution": 2048, "seed": 42},
            },
        }

        step_info = StepCalculator().calculate(workflow)

        self.assertEqual(step_info.sampler_steps["110"], 0)
        self.assertIn("110", step_info.time_estimates)
        self.assertEqual(
            step_info.time_estimates["110"],
            TimeEstimator.estimate("SeedVR2VideoUpscaler", 2048),
        )


if __name__ == "__main__":
    unittest.main()
