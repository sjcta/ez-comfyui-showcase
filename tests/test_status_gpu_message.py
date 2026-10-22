import unittest
from unittest import mock

import app


class StatusGpuMessageTests(unittest.TestCase):
    def setUp(self):
        self.resource_telemetry = mock.patch(
            "app._collect_resource_zone_telemetry",
            return_value={
                "llm": {
                    "configured": True,
                    "model_loaded": True,
                    "state_text": "已加载",
                    "profile_name": "测试 LLM",
                    "model": "test-model",
                    "base_url": "http://llm.test",
                },
                "nodes": {},
            },
        )
        self.resource_telemetry.start()

    def tearDown(self):
        self.resource_telemetry.stop()

    def test_empty_gpu_stats_keeps_raw_detail_out_of_message(self):
        stats = app._empty_gpu_stats("VRAM 暂不可用", "Connection closed by 10.10.10.75 port 22")

        self.assertEqual(stats["message"], "VRAM 暂不可用")
        self.assertIn("Connection closed", stats["detail"])
        self.assertNotIn("Connection closed", stats["message"])

    def test_remote_ssh_error_is_not_used_as_status_message(self):
        class Result:
            returncode = 255
            stdout = ""
            stderr = "Connection closed by 10.10.10.75 port 22"

        node = {
            "id": "dgx",
            "host": "10.10.10.75",
            "connection": "remote-ssh",
            "ssh_config": {"user": "root", "port": 22},
        }

        with mock.patch("app.subprocess.run", return_value=Result()):
            stats = app._run_remote_gpu_query(node)

        self.assertEqual(stats["message"], "VRAM 暂不可用")
        self.assertIn("Connection closed", stats["detail"])
        self.assertNotIn("10.10.10.75", stats["message"])

    def test_remote_gpu_uses_recent_good_sample_when_ssh_flakes(self):
        node = {
            "id": "dgx",
            "host": "10.10.10.75",
            "connection": "remote-ssh",
            "ssh_config": {"user": "root", "port": 22},
        }
        app.node_gpu_cache.clear()
        app.node_gpu_cache["dgx"] = {
            "ts": 100.0,
            "data": {
                "vram_used_mb": 52000,
                "vram_total_mb": 122565,
                "vram_pct": 42.4,
                "temp_c": 61,
                "util_pct": 12,
                "memory_source": "nvidia-smi",
                "system_used_mb": 0,
                "system_total_mb": 0,
                "message": "",
                "detail": "",
            },
        }

        class Result:
            returncode = 255
            stdout = ""
            stderr = "Connection closed by 10.10.10.75 port 22"

        try:
            with mock.patch("app.time.time", return_value=112.0), \
                    mock.patch("app.subprocess.run", return_value=Result()):
                stats = app.get_node_gpu_stats(node)
        finally:
            app.node_gpu_cache.clear()

        self.assertEqual(stats["vram_total_mb"], 122565)
        self.assertEqual(stats["vram_used_mb"], 52000)
        self.assertTrue(stats["stale"])
        self.assertEqual(stats["message"], "VRAM 使用缓存值")
        self.assertIn("Connection closed", stats["detail"])

    def test_remote_gpu_uses_process_sum_when_memory_is_na(self):
        node = {
            "id": "dgx",
            "host": "10.10.10.75",
            "connection": "remote-ssh",
            "ssh_config": {"user": "root", "port": 22},
        }
        calls = []

        class Result:
            def __init__(self, returncode=0, stdout="", stderr=""):
                self.returncode = returncode
                self.stdout = stdout
                self.stderr = stderr

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            text = " ".join(cmd)
            if "--query-gpu=memory.used" in text:
                return Result(stdout="[N/A], [N/A], 49, 0\n")
            if "--query-compute-apps" in text:
                return Result(stdout=(
                    "111, 6349, python, python\n"
                    "222, 29097, python, python\n"
                ))
            if "/proc/meminfo" in text:
                return Result(stdout=(
                    "MemTotal:       125506204 kB\n"
                    "MemAvailable:   67385840 kB\n"
                ))
            return Result(returncode=1, stderr="unexpected")

        with mock.patch("app.subprocess.run", side_effect=fake_run):
            stats = app._run_remote_gpu_query(node)

        self.assertEqual(stats["vram_used_mb"], 35446)
        self.assertEqual(stats["vram_total_mb"], 122565)
        self.assertEqual(stats["memory_source"], "process-sum")
        self.assertEqual(stats["system_used_mb"], 56758)
        self.assertEqual(stats["temp_c"], 49)
        self.assertEqual(stats["util_pct"], 0)

    def test_status_gpu_query_targets_one_selected_device(self):
        instances = [
            {"name": "A", "_node_id": "dgx", "url": "http://10.10.10.75:8190"},
            {"name": "B", "_node_id": "dgx", "url": "http://10.10.10.75:8189"},
            {"name": "C", "_node_id": "other", "url": "http://10.10.10.99:8188"},
        ]

        with mock.patch("app._get_node_by_id", side_effect=lambda node_id: {"id": node_id}), \
             mock.patch("app.get_node_gpu_stats", return_value={"vram_total_mb": 1}) as gpu_stats:
            stats_by_node = app._gpu_stats_for_status_node(instances, target_node_id="dgx", target_instance="B")

        self.assertEqual(list(stats_by_node.keys()), ["dgx"])
        gpu_stats.assert_called_once()
        self.assertEqual(gpu_stats.call_args.args[0]["id"], "dgx")

    def test_status_uses_remote_queue_counts_for_generation_instance(self):
        instances = [
            {"name": "A", "url": "http://a", "_node_id": "n1"},
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]

        with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
             mock.patch("app._gpu_stats_for_status_node", return_value={}), \
             mock.patch("app.comfyui_up", return_value=True), \
             mock.patch("app.comfyui_get") as comfyui_get:
            comfyui_get.side_effect = lambda path, base_url=None: (
                {"queue_running": [["1", "prompt-id"]], "queue_pending": []}
                if base_url == "http://b"
                else {"queue_running": [], "queue_pending": []}
            )

            status = app.api_status(current_user={"sub": "admin", "role": "admin"})

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue"], 1)
        self.assertEqual(inst_b["queue_running"], 1)
        self.assertEqual(inst_b["queue_pending"], 0)

    def test_status_includes_active_instance_progress(self):
        instances = [
            {"name": "A", "url": "http://a", "_node_id": "n1"},
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs["job-b"] = {
            "id": "job-b",
            "instance": "B",
            "status": "generating",
            "workflow": "i2i-Qwen-Edit-v2511.json",
            "prompt_preview": "portrait edit prompt",
            "progress": {"pct": 47},
            "last_update": 100.0,
        }

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=True), \
                 mock.patch("app.comfyui_get", return_value={"queue_running": [], "queue_pending": []}):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue_running"], 1)
        self.assertEqual(inst_b["progress"], 47)
        self.assertEqual(inst_b["current_workflow"], "i2i-Qwen-Edit-v2511")
        self.assertEqual(inst_b["current_prompt"], "portrait edit prompt")

    def test_status_instances_are_returned_in_stable_display_order(self):
        instances = [
            {"name": "B", "url": "http://b", "_node_id": "n1"},
            {"name": "A", "url": "http://a", "_node_id": "n1"},
        ]

        with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
             mock.patch("app._gpu_stats_for_status_node", return_value={}), \
             mock.patch("app.comfyui_up", return_value=True), \
             mock.patch("app.comfyui_get", return_value={"queue_running": [], "queue_pending": []}):
            status = app.api_status(current_user={"sub": "admin", "role": "admin"})
            comfy_status = app.api_comfyui_status(current_user={"sub": "admin", "role": "admin"})

        self.assertEqual([item["name"] for item in status["instances"]], ["A", "B"])
        self.assertEqual([item["name"] for item in comfy_status["instances"]], ["A", "B"])

    def test_status_exposes_llm_picture_audio_video_resource_zones(self):
        instances = [
            {"name": "B", "url": "http://b", "_node_id": "n1"},
            {"name": "A", "url": "http://a", "_node_id": "n1"},
            {"name": "H3", "url": "http://h3", "_node_id": "n1"},
            {"name": "LTX25", "url": "http://ltx25", "_node_id": "n1"},
        ]

        with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
             mock.patch("app._gpu_stats_for_status_node", return_value={}), \
             mock.patch("app.comfyui_up", side_effect=lambda base_url=None: base_url != "http://h3"), \
             mock.patch("app.comfyui_get", return_value={"queue_running": [], "queue_pending": []}):
            status = app.api_status(current_user={"sub": "admin", "role": "admin"})

        zones = status["resource_zones"]
        self.assertEqual([item["name"] for item in zones], ["LLM", "P", "A", "V"])
        self.assertEqual([item["label"] for item in zones], ["VLM", "图片", "音频", "视频"])
        self.assertEqual(zones[0]["display_name"], "VLM")
        self.assertTrue(zones[0]["resident"])
        self.assertEqual(zones[0]["state_text"], "已加载")
        self.assertEqual(zones[0]["model"], "test-model")
        self.assertTrue(zones[2]["on_demand"])
        self.assertIn("全部文生视频与图生视频", zones[3]["description"])
        self.assertEqual(zones[1]["resource_members"], ["A", "B"])
        self.assertEqual(zones[3]["resource_members"], ["H3", "LTX25"])

    def test_resource_zone_marks_llm_busy_only_for_inflight_chat_requests(self):
        zones = app._build_resource_zones(
            [],
            telemetry={
                "llm": {
                    "configured": True,
                    "model_loaded": True,
                    "state_text": "已加载",
                    "active_requests": 2,
                },
                "nodes": {},
            },
        )

        llm = next(item for item in zones if item["name"] == "LLM")
        self.assertEqual(llm["queue_running"], 2)
        self.assertEqual(llm["state"], "running")
        self.assertEqual(llm["state_text"], "调用中")

        idle_zones = app._build_resource_zones(
            [],
            telemetry={
                "llm": {
                    "configured": True,
                    "model_loaded": True,
                    "state_text": "已加载",
                    "active_requests": 0,
                },
                "nodes": {},
            },
        )
        idle_llm = next(item for item in idle_zones if item["name"] == "LLM")
        self.assertEqual(idle_llm["state"], "idle")
        self.assertEqual(idle_llm["state_text"], "已加载")

    def test_resource_telemetry_refreshes_llm_activity_outside_probe_cache(self):
        self.resource_telemetry.stop()
        try:
            with mock.patch(
                "app._probe_active_llm_resource",
                return_value={"configured": True, "model_loaded": True},
            ), mock.patch(
                "app.llm_activity_snapshot",
                return_value={"active": True, "active_requests": 1},
            ):
                telemetry = app._collect_resource_zone_telemetry([])
        finally:
            self.resource_telemetry.start()

        self.assertTrue(telemetry["llm"]["active"])
        self.assertEqual(telemetry["llm"]["active_requests"], 1)

    def test_resource_zones_follow_active_workflow_type_for_picture_audio_video(self):
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs.update({
            "image-job": {"status": "generating", "workflow": "t2i_example.json", "workflow_type": "文生图"},
            "audio-job": {"status": "generating", "workflow": "tts_qwen_tts.json", "workflow_type": "音频"},
            "video-job": {"status": "generating", "workflow": "i2v_example.json", "workflow_type": "图生视频"},
        })
        try:
            zones = app._build_resource_zones(
                [
                    {"name": "A", "up": True},
                    {"name": "B", "up": True},
                    {"name": "H3", "up": True},
                ],
                telemetry={"llm": {}, "nodes": {}},
            )
        finally:
            app.jobs.clear()
            app.jobs.update(original_jobs)

        by_name = {zone["name"]: zone for zone in zones}
        self.assertEqual(by_name["P"]["state"], "running")
        self.assertEqual(by_name["A"]["state"], "running")
        self.assertEqual(by_name["V"]["state"], "running")

    def test_resource_zones_use_only_verified_process_memory(self):
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        try:
            zones = app._build_resource_zones(
                [
                    {"name": "A", "up": True, "node_id": "dgx"},
                    {"name": "B", "up": True, "node_id": "dgx"},
                    {"name": "H3", "up": True, "node_id": "dgx"},
                ],
                telemetry={
                    "llm": {
                        "configured": True,
                        "model_loaded": True,
                        "state_text": "已加载",
                        "profile_name": "DGX LLM",
                        "model": "qwen38",
                        "base_url": "https://llm.example",
                    },
                    "nodes": {
                        "dgx": {
                            "instance_vram_mb": {"A": 1973, "B": 1973, "H3": 9101},
                            "audio_services": {"ez-tts-qwen.service": True},
                            "audio_vram_mb": {"ez-tts-qwen.service": 1136},
                            "llm_vram_mb": 25158,
                            "llm_pids": [4890],
                        }
                    },
                },
            )
        finally:
            app.jobs.clear()
            app.jobs.update(original_jobs)

        by_name = {zone["name"]: zone for zone in zones}
        self.assertEqual(by_name["LLM"]["state_text"], "已加载")
        self.assertEqual(by_name["LLM"]["vram_used_mb"], 25158)
        self.assertEqual(by_name["P"]["vram_used_mb"], 3946)
        self.assertEqual(by_name["V"]["vram_used_mb"], 9101)
        self.assertEqual(by_name["A"]["vram_used_mb"], 1136)
        self.assertTrue(by_name["A"]["up"])
        self.assertEqual(by_name["A"]["active_count"], 1)

    def test_llm_probe_verifies_the_configured_model_is_loaded(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"data":[{"id":"qwen38"}]}'

        app.llm_resource_telemetry_cache.update({"ts": 0, "fingerprint": "", "data": None})
        try:
            with mock.patch("app._active_llm_resource_config", return_value={
                "profile_id": "dgx", "profile_name": "DGX LLM", "enabled": True,
                "base_url": "https://llm.example", "model": "qwen38", "api_key": "test-key",
            }), mock.patch("app.urllib.request.urlopen", return_value=Response()):
                result = app._probe_active_llm_resource()
        finally:
            app.llm_resource_telemetry_cache.update({"ts": 0, "fingerprint": "", "data": None})

        self.assertTrue(result["reachable"])
        self.assertTrue(result["model_loaded"])
        self.assertEqual(result["state_text"], "已加载")

    def test_status_does_not_show_local_pending_job_as_down_instance_queue(self):
        instances = [
            {"name": "A", "url": "http://a", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs["job-a"] = {
            "id": "job-a",
            "instance": "A",
            "status": "queued",
            "workflow": "SeedVR2_upscale_4k.json",
            "prompt_preview": "4K 放大",
            "last_update": 100.0,
        }

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=False), \
                 mock.patch("app.comfyui_get", side_effect=RuntimeError("down")):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
                comfy_status = app.api_comfyui_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst_a = next(item for item in status["instances"] if item["name"] == "A")
        self.assertFalse(inst_a["up"])
        self.assertEqual(inst_a["queue_running"], 0)
        self.assertEqual(inst_a["queue_pending"], 0)
        self.assertFalse(inst_a["progress_known"])
        self.assertEqual(inst_a["current_workflow"], "")

        comfy_a = next(item for item in comfy_status["instances"] if item["name"] == "A")
        self.assertFalse(comfy_a["up"])
        self.assertEqual(comfy_a["queue_pending"], 0)
        self.assertEqual(comfy_a["pending_workflows"], [])
        self.assertEqual(comfy_a["current_workflow"], "")

    def test_status_finalizes_running_job_when_instance_is_down(self):
        instances = [
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs["job-b"] = {
            "id": "job-b",
            "instance": "B",
            "status": "generating",
            "workflow": "i2i-Qwen-Edit-v2511.json",
            "progress": {"pct": 9},
            "last_update": 100.0,
        }

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=False), \
                 mock.patch("app.comfyui_get", side_effect=RuntimeError("down")), \
                 mock.patch("app.save_jobs"), \
                 mock.patch("app.add_log"):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            finalized = dict(app.jobs)
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue_running"], 0)
        self.assertFalse(inst_b["progress_known"])
        self.assertEqual(finalized["job-b"]["status"], "error")
        self.assertIn("实例已停止", finalized["job-b"]["message"])

    def test_status_preserves_prompt_job_when_instance_health_is_transiently_down(self):
        instances = [
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs["job-b"] = {
            "id": "job-b",
            "instance": "B",
            "status": "generating",
            "workflow": "i2v_ltx23_sulphur.json",
            "prompt_id": "prompt-still-running",
            "progress": {"pct": 49},
            "last_update": 100.0,
        }

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=False), \
                 mock.patch("app.comfyui_get", side_effect=RuntimeError("down")), \
                 mock.patch("app.save_jobs"), \
                 mock.patch("app.add_log"):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            preserved = dict(app.jobs)
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue_running"], 1)
        self.assertTrue(inst_b["progress_known"])
        self.assertEqual(inst_b["progress"], 49)
        self.assertEqual(preserved["job-b"]["status"], "generating")

    def test_status_finalizes_starting_job_when_instance_stopped_after_grace(self):
        instances = [
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs["job-b"] = {
            "id": "job-b",
            "instance": "B",
            "status": "starting_comfyui",
            "workflow": "i2v_ltx23_10eros.json",
            "progress": {"pct": 0},
            "last_update": 100.0,
        }

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=False), \
                 mock.patch("app.comfyui_get", side_effect=RuntimeError("down")), \
                 mock.patch("app.save_jobs"), \
                 mock.patch("app.add_log"):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            finalized = dict(app.jobs)
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue_running"], 0)
        self.assertEqual(finalized["job-b"]["status"], "error")
        self.assertIn("实例已停止", finalized["job-b"]["message"])

    def test_status_preserves_starting_job_during_instance_start_grace(self):
        instances = [
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        original_grace = dict(app._instance_start_grace)
        app.jobs.clear()
        app._instance_start_grace.clear()
        app._instance_start_grace["B"] = 990.0
        app.jobs["job-b"] = {
            "id": "job-b",
            "instance": "B",
            "status": "starting_comfyui",
            "workflow": "i2i_krea2_ostris_detail_enhancer_test.json",
            "progress": {"pct": 0},
            "last_update": 1000.0,
        }

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=False), \
                 mock.patch("app.comfyui_get", side_effect=RuntimeError("down")), \
                 mock.patch("app.time.time", return_value=1000.0), \
                 mock.patch("app.save_jobs"), \
                 mock.patch("app.add_log"):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            preserved = dict(app.jobs)
            app.jobs.clear()
            app.jobs.update(original_jobs)
            app._instance_start_grace.clear()
            app._instance_start_grace.update(original_grace)

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue_running"], 1)
        self.assertTrue(inst_b["progress_known"])
        self.assertEqual(preserved["job-b"]["status"], "starting_comfyui")

    def test_status_preserves_cold_h3_job_during_service_restart_window(self):
        instances = [
            {"name": "FastH3", "url": "http://fasth3", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app.jobs["job-fasth3"] = {
            "id": "job-fasth3",
            "instance": "FastH3",
            "instance_was_running": False,
            "instance_starting_at": 100.0,
            "status": "starting_comfyui",
            "workflow": "mmx-h3-fasth3-preview-v1.json",
            "progress": {"pct": 0},
            "last_update": 100.0,
        }

        try:
            with (
                mock.patch("app._get_enabled_instances_for_user", return_value=instances),
                mock.patch("app._gpu_stats_for_status_node", return_value={}),
                mock.patch("app.comfyui_up", return_value=False),
                mock.patch("app.comfyui_get", side_effect=RuntimeError("down")),
                mock.patch("app.time.time", return_value=130.0),
                mock.patch("app.save_jobs"),
                mock.patch("app.add_log"),
            ):
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            preserved = dict(app.jobs)
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst = next(item for item in status["instances"] if item["name"] == "FastH3")
        self.assertEqual(inst["queue_running"], 1)
        self.assertEqual(preserved["job-fasth3"]["status"], "starting_comfyui")

    def test_status_marks_remote_running_without_local_job_as_untracked(self):
        instances = [
            {"name": "A", "url": "http://a", "_node_id": "n1"},
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]
        original_jobs = dict(app.jobs)
        app.jobs.clear()
        app._untracked_remote_cleanup_at.clear()

        try:
            with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
                 mock.patch("app._gpu_stats_for_status_node", return_value={}), \
                 mock.patch("app.comfyui_up", return_value=True), \
                 mock.patch("app.comfyui_post", return_value={}) as comfyui_post, \
                 mock.patch("app.comfyui_get") as comfyui_get:
                comfyui_get.side_effect = lambda path, base_url=None: (
                    {"queue_running": [[0, "remote-prompt-id", {}, {}]], "queue_pending": []}
                    if base_url == "http://a"
                    else {"queue_running": [], "queue_pending": []}
                )
                status = app.api_status(current_user={"sub": "admin", "role": "admin"})
        finally:
            app.jobs.clear()
            app.jobs.update(original_jobs)

        inst_a = next(item for item in status["instances"] if item["name"] == "A")
        self.assertEqual(inst_a["queue_running"], 1)
        self.assertEqual(inst_a["progress"], 0)
        self.assertFalse(inst_a["progress_known"])
        self.assertTrue(inst_a["remote_untracked_running"])
        self.assertEqual(inst_a["remote_running_prompt_ids"], ["remote-prompt-id"])
        comfyui_post.assert_not_called()

    def test_comfyui_status_uses_remote_queue_counts_for_generation_instance(self):
        instances = [
            {"name": "A", "url": "http://a", "_node_id": "n1"},
            {"name": "B", "url": "http://b", "_node_id": "n1"},
        ]

        with mock.patch("app._get_enabled_instances_for_user", return_value=instances), \
             mock.patch("app._gpu_stats_for_status_node", return_value={}), \
             mock.patch("app.comfyui_up", return_value=True), \
             mock.patch("app.comfyui_get") as comfyui_get:
            comfyui_get.side_effect = lambda path, base_url=None: (
                {"queue_running": [], "queue_pending": [["2", "prompt-id"]]}
                if base_url == "http://b"
                else {"queue_running": [], "queue_pending": []}
            )

            status = app.api_comfyui_status(current_user={"sub": "admin", "role": "admin"})

        inst_b = next(item for item in status["instances"] if item["name"] == "B")
        self.assertEqual(inst_b["queue"], 1)
        self.assertEqual(inst_b["queue_running"], 0)
        self.assertEqual(inst_b["queue_pending"], 1)


if __name__ == "__main__":
    unittest.main()
