import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from fastapi import HTTPException

import app
from modules.provider_hub import ensure_provider_tables


class CloudJobControlTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "auth.db")
        self.old_auth_db = app.AUTH_DB
        app.AUTH_DB = self.db_path
        conn = sqlite3.connect(self.db_path)
        ensure_provider_tables(conn)
        conn.execute(
            """INSERT INTO cloud_jobs
               (id,user_id,connection_id,card_id,executor_id,client_request_id,state,request_json,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            ("cloud-queued", "u1", "conn-1", "card-1", "api:conn-1:MiniMax-H3", "req-1", "queued", '{"prompt":"hello","capability":"multimodal_video","media_type":"video"}', "2026-08-12 10:00:00", "2026-08-12 10:00:00"),
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        app.AUTH_DB = self.old_auth_db
        self.temp_dir.cleanup()

    @staticmethod
    def user():
        return {"sub": "u1", "role": "user"}

    def test_pause_and_resume_only_change_local_queue_state(self):
        paused = app.api_cloud_job_pause("cloud-queued", current_user=self.user())
        self.assertTrue(paused["ok"])
        self.assertEqual(paused["job"]["state"], "paused")
        self.assertIn("尚未提交", paused["job"]["message"])

        resumed = app.api_cloud_job_resume("cloud-queued", current_user=self.user())
        self.assertTrue(resumed["ok"])
        self.assertEqual(resumed["job"]["state"], "queued")

    def test_delete_queued_job_removes_only_local_record(self):
        result = app.api_cloud_job_delete("cloud-queued", current_user=self.user())
        self.assertEqual(result, {"ok": True, "deleted": True, "job_id": "cloud-queued"})
        conn = sqlite3.connect(self.db_path)
        self.assertIsNone(conn.execute("SELECT id FROM cloud_jobs WHERE id='cloud-queued'").fetchone())
        conn.close()

    def test_active_h3_remote_job_is_cancelled_before_local_delete(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "UPDATE cloud_jobs SET state='generating', provider_task_id='remote-1', provider_status='running' WHERE id='cloud-queued'"
        )
        conn.commit()
        conn.close()

        adapter = Mock()
        adapter.delete_h3_task.return_value = {"task_id": "remote-1", "action": "cancelled", "status": "cancelled"}
        with patch.object(app, "_provider_conn_row", return_value={"id": "conn-1"}), \
                patch.object(app, "_provider_adapter_for_row", return_value=adapter):
            result = app.api_cloud_job_delete("cloud-queued", current_user=self.user())
        self.assertTrue(result["cancelled_remote"])
        adapter.delete_h3_task.assert_called_once_with("remote-1")

    def test_active_non_h3_remote_job_cannot_be_deleted(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "UPDATE cloud_jobs SET state='generating', provider_task_id='remote-1', provider_status='running', request_json=? WHERE id='cloud-queued'",
            ('{"prompt":"hello","capability":"image_to_video","media_type":"video"}',),
        )
        conn.commit()
        conn.close()

        with self.assertRaises(HTTPException) as ctx:
            app.api_cloud_job_delete("cloud-queued", current_user=self.user())
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("已提交到 MiniMax", str(ctx.exception.detail))

    def test_done_cloud_job_exposes_gallery_result_aliases(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute(
            "UPDATE cloud_jobs SET state='done', result_path='cloud/minimax_cloud-queued.mp4', request_json=? WHERE id='cloud-queued'",
            ('{"prompt":"hello","capability":"multimodal_video","media_type":"video"}',),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM cloud_jobs WHERE id='cloud-queued'").fetchone()
        conn.close()

        public = app._cloud_job_public(row)
        self.assertEqual(public["image"], "cloud/minimax_cloud-queued.mp4")
        self.assertEqual(public["filename"], public["image"])
        self.assertEqual(public["workflow_name"], "MiniMax H3 · 多模态视频")

    def test_retry_reuses_known_remote_task_without_resubmitting(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            """UPDATE cloud_jobs
               SET state='error', provider_task_id='remote-1', provider_status='Fail',
                   error_code='result_download_failed', error_message='blocked host'
               WHERE id='cloud-queued'"""
        )
        conn.commit()
        conn.close()

        result = app.api_cloud_job_retry("cloud-queued", current_user=self.user())
        self.assertTrue(result["remote_task_reused"])
        self.assertEqual(result["job"]["state"], "generating")
        self.assertEqual(result["job"]["provider_task_id"], "remote-1")
        self.assertEqual(result["job"]["error_code"], "")

        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM cloud_jobs").fetchone()[0], 1)
        self.assertEqual(
            conn.execute("SELECT event_type FROM provider_audit_events ORDER BY rowid DESC LIMIT 1").fetchone()[0],
            "cloud_job.retried",
        )
        conn.close()


if __name__ == "__main__":
    unittest.main()
