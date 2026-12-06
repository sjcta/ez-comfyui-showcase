import json
import os
import sqlite3
import tempfile
import time
import unittest

import app


class JobTimeEstimatesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_gen_db = app.GEN_DB
        self._old_log_file = app._LOG_FILE
        self._old_log_buffer = list(app._log_buffer)
        app.GEN_DB = os.path.join(self._tmp.name, "generation.db")
        app._LOG_FILE = os.path.join(self._tmp.name, "recent.jsonl")
        app._log_buffer[:] = []
        conn = sqlite3.connect(app.GEN_DB)
        conn.execute(
            """CREATE TABLE generations (
                workflow TEXT,
                duration_sec REAL,
                total_duration_sec REAL DEFAULT 0,
                queue_duration_sec REAL DEFAULT 0,
                execution_duration_sec REAL DEFAULT 0,
                cold_start INTEGER DEFAULT -1,
                params TEXT DEFAULT '{}',
                status TEXT DEFAULT 'done'
            )"""
        )
        conn.executemany(
            """INSERT INTO generations
               (workflow, duration_sec, execution_duration_sec, cold_start, status)
               VALUES (?, ?, ?, ?, 'done')""",
            [
                ("t2i-test.json", 60, 60, 1),
                ("t2i-test.json", 90, 90, 1),
                ("t2i-test.json", 210, 210, 0),
                ("other.json", 600, 600, 0),
            ],
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        app.GEN_DB = self._old_gen_db
        app._LOG_FILE = self._old_log_file
        app._log_buffer[:] = self._old_log_buffer
        self._tmp.cleanup()

    def test_job_estimate_uses_cold_start_average(self):
        job = {
            "id": "job-1",
            "workflow": "t2i-test.json",
            "status": "generating",
            "instance_was_running": False,
            "estimated_duration_sec": 999,
            "estimated_duration_label": "预计16.5分钟",
        }

        enriched = app._job_with_time_estimate(job)

        self.assertEqual(enriched["estimated_duration_sec"], 75)
        self.assertEqual(enriched["estimated_duration_label"], "预计1.5分钟")
        self.assertEqual(job["estimated_duration_label"], "预计16.5分钟")

    def test_job_estimate_uses_warm_start_average(self):
        job = {
            "id": "job-1",
            "workflow": "t2i-test.json",
            "status": "generating",
            "instance_was_running": True,
        }

        enriched = app._job_with_time_estimate(job)

        self.assertEqual(enriched["estimated_duration_sec"], 210)
        self.assertEqual(enriched["estimated_duration_label"], "预计3.5分钟")

    def test_same_model_group_averages_active_runtime_without_queue(self):
        conn = sqlite3.connect(app.GEN_DB)
        conn.executemany(
            """INSERT INTO generations
               (workflow, duration_sec, total_duration_sec, queue_duration_sec,
                execution_duration_sec, cold_start, status)
               VALUES (?, ?, ?, ?, ?, ?, 'done')""",
            [
                ("i2i-FireRed-Edit-A.json", 80, 120, 20, 80, 1),
                ("i2i-FireRed-Edit-B.json", 90, 150, 30, 90, 1),
            ],
        )
        conn.commit()
        conn.close()

        enriched = app._job_with_time_estimate({
            "id": "job-1",
            "workflow": "i2i-FireRed-Edit-New.json",
            "status": "starting_comfyui",
        })

        self.assertEqual(enriched["estimated_duration_sec"], 110)
        self.assertEqual(enriched["estimated_duration_label"], "预计2分钟")

    def test_sparse_h3_bucket_scales_from_one_mp_fifteen_seconds(self):
        fields = {
            "20::__h3_resolution_quality": "1MP",
            "20::__duration_seconds": "15",
        }
        conn = sqlite3.connect(app.GEN_DB)
        conn.executemany(
            """INSERT INTO generations
               (workflow, duration_sec, total_duration_sec, queue_duration_sec,
                execution_duration_sec, cold_start, params, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'done')""",
            [
                ("i2v_minimax_h3_test.json", 420, 450, 30, 420, 1, json.dumps(fields)),
                ("i2v_minimax_h3_test.json", 450, 480, 30, 450, 1, json.dumps(fields)),
            ],
        )
        conn.commit()
        conn.close()

        enriched = app._job_with_time_estimate({
            "id": "job-h3-short",
            "workflow": "i2v_minimax_h3_test.json",
            "status": "starting_comfyui",
            "instance_was_running": False,
            "fields": {
                "20::__h3_resolution_quality": "1MP",
                "20::__duration_seconds": "10",
            },
        })

        # Average active runtime is 435s for 15s, so 10s is 290s.
        self.assertEqual(enriched["estimated_duration_sec"], 290)
        self.assertEqual(enriched["estimated_duration_label"], "预计5分钟")

    def test_complete_h3_bucket_uses_same_quality_and_duration_average(self):
        fields = {
            "136::__h3_resolution_quality": "1MP",
            "136::__duration_seconds": "10",
        }
        conn = sqlite3.connect(app.GEN_DB)
        conn.executemany(
            """INSERT INTO generations
               (workflow, duration_sec, execution_duration_sec, cold_start, params, status)
               VALUES (?, ?, ?, ?, ?, 'done')""",
            [
                ("mmx_h3_triple_accel_tir2v.json", 100, 100, 0, json.dumps(fields)),
                ("mmx_h3_triple_accel_tir2v.json", 110, 110, 0, json.dumps(fields)),
                ("mmx_h3_triple_accel_tir2v.json", 120, 120, 0, json.dumps(fields)),
            ],
        )
        conn.commit()
        conn.close()

        enriched = app._job_with_time_estimate({
            "id": "job-h3-exact",
            "workflow": "mmx_h3_triple_accel_tir2v.json",
            "status": "generating",
            "instance_was_running": True,
            "fields": fields,
        })

        self.assertEqual(enriched["estimated_duration_sec"], 110)
        self.assertEqual(enriched["estimated_duration_label"], "预计2分钟")

    def test_missing_history_has_no_estimate(self):
        job = {"id": "job-1", "workflow": "new-workflow.json", "status": "generating"}

        enriched = app._job_with_time_estimate(job)

        self.assertNotIn("estimated_duration_sec", enriched)
        self.assertNotIn("estimated_duration_label", enriched)

    def test_job_update_payload_is_enriched_for_websocket(self):
        payload = {
            "type": "job_update",
            "job": {"id": "job-1", "workflow": "t2i-test.json", "status": "generating"},
        }

        enriched = app._enrich_broadcast_payload(payload)

        self.assertEqual(enriched["job"]["estimated_duration_label"], "预计2分钟")
        self.assertNotIn("estimated_duration_label", payload["job"])

    def test_cold_firered_estimate_uses_conservative_floor(self):
        conn = sqlite3.connect(app.GEN_DB)
        conn.executemany(
            "INSERT INTO generations (workflow, duration_sec, execution_duration_sec, cold_start, status) VALUES (?, ?, ?, ?, 'done')",
            [
                ("i2i-FireRed-Edit-8step.json", 61, 61, 1),
                ("i2i-FireRed-Edit-8step.json", 78, 78, 1),
                ("i2i-FireRed-Edit-8step.json", 225, 225, 1),
            ],
        )
        conn.commit()
        conn.close()

        job = {
            "id": "job-1",
            "workflow": "i2i-FireRed-Edit-8step.json",
            "status": "starting_comfyui",
        }

        enriched = app._job_with_time_estimate(job)

        self.assertEqual(enriched["estimated_duration_sec"], 121)
        self.assertEqual(enriched["estimated_duration_label"], "预计2分钟")

    def test_node_logs_calibrate_estimate_from_current_node(self):
        conn = sqlite3.connect(app.GEN_DB)
        conn.executemany(
            "INSERT INTO generations (workflow, duration_sec, execution_duration_sec, cold_start, status) VALUES (?, ?, ?, ?, 'done')",
            [
                ("node-test.json", 60, 60, -1),
                ("node-test.json", 90, 90, -1),
                ("node-test.json", 120, 120, -1),
            ],
        )
        conn.commit()
        conn.close()
        entries = [
            {"ts": 100, "phase": "开始", "msg": "工作流开始执行", "job_id": "sample-a", "workflow": "node-test.json"},
            {"ts": 120, "phase": "节点", "msg": "[CLIPLoader] 加载CLIP (25%)", "job_id": "sample-a", "workflow": "node-test.json"},
            {"ts": 200, "phase": "完成", "msg": "工作流完成", "job_id": "sample-a", "workflow": "node-test.json"},
            {"ts": 300, "phase": "开始", "msg": "工作流开始执行", "job_id": "sample-b", "workflow": "node-test.json"},
            {"ts": 330, "phase": "节点", "msg": "[CLIPLoader] 加载CLIP (25%)", "job_id": "sample-b", "workflow": "node-test.json"},
            {"ts": 450, "phase": "完成", "msg": "工作流完成", "job_id": "sample-b", "workflow": "node-test.json"},
        ]
        with open(app._LOG_FILE, "w", encoding="utf-8") as f:
            for entry in entries:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        job = {
            "id": "job-current",
            "workflow": "node-test.json",
            "status": "generating",
            "submitted_at": time.time() - 30,
            "progress": {"pct": 25, "current_node": "CLIPLoader"},
        }

        enriched = app._job_with_time_estimate(job)

        self.assertGreaterEqual(enriched["estimated_duration_sec"], 125)
        self.assertEqual(enriched["estimated_duration_label"], "预计2分钟")

    def test_existing_low_estimate_is_recomputed_for_cold_job(self):
        conn = sqlite3.connect(app.GEN_DB)
        conn.executemany(
            "INSERT INTO generations (workflow, duration_sec, execution_duration_sec, cold_start, status) VALUES (?, ?, ?, ?, 'done')",
            [
                ("i2i-FireRed-Edit-8step.json", 61, 61, 1),
                ("i2i-FireRed-Edit-8step.json", 78, 78, 1),
                ("i2i-FireRed-Edit-8step.json", 225, 225, 1),
            ],
        )
        conn.commit()
        conn.close()
        job = {
            "id": "job-1",
            "workflow": "i2i-FireRed-Edit-8step.json",
            "status": "starting_comfyui",
            "estimated_duration_sec": 78,
            "estimated_duration_label": "预计1.5分钟",
        }

        enriched = app._job_with_time_estimate(job)

        self.assertEqual(enriched["estimated_duration_sec"], 121)
        self.assertEqual(enriched["estimated_duration_label"], "预计2分钟")


if __name__ == "__main__":
    unittest.main()
