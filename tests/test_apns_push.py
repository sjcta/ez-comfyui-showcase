import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.apns_push import (
    APNsResult,
    disable_device,
    dispatch_due_notifications,
    enqueue_broadcast_notification,
    enqueue_user_notification,
    list_user_devices,
    register_device,
)


class APNsPushTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "auth.db")
        self.env = patch.dict(
            os.environ,
            {"EZ_APNS_BUNDLE_ID": "cn.imdjj.ezcomfyui.companion"},
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp_dir.cleanup()

    def register(self, user_id="user-1", installation_id="install_12345678", token=None, **kwargs):
        return register_device(
            self.db_path,
            user_id=user_id,
            installation_id=installation_id,
            device_token=token or ("ab" * 32),
            environment="sandbox",
            **kwargs,
        )

    def test_device_registration_rebinds_token_and_logout_disables_it(self):
        first = self.register()
        second = self.register(user_id="user-2", installation_id="install_87654321")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(list_user_devices(self.db_path, "user-1"), [])
        devices = list_user_devices(self.db_path, "user-2")
        self.assertEqual(len(devices), 1)
        self.assertTrue(devices[0]["active"])
        self.assertTrue(
            disable_device(
                self.db_path,
                user_id="user-2",
                installation_id="install_87654321",
            )
        )
        self.assertFalse(list_user_devices(self.db_path, "user-2")[0]["active"])

    def test_task_outbox_is_idempotent_and_dispatches_once(self):
        self.register()
        values = dict(
            db_path=self.db_path,
            user_id="user-1",
            event_key="job:job_123:done",
            category="task",
            title="EZ ComfyUI 任务完成",
            body="生成结果已准备好，点击查看",
            deep_link="?ez_push=job&job_id=job_123",
            data={"job_id": "job_123", "status": "done"},
        )
        self.assertEqual(enqueue_user_notification(**values), 1)
        self.assertEqual(enqueue_user_notification(**values), 0)
        calls = []

        def sender(device, payload, collapse_id):
            calls.append((device, payload, collapse_id))
            return APNsResult(200)

        result = dispatch_due_notifications(self.db_path, sender=sender)
        self.assertEqual(result["sent"], 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1]["ez"]["job_id"], "job_123")
        self.assertNotIn("prompt", json.dumps(calls[0][1], ensure_ascii=False).lower())
        self.assertEqual(dispatch_due_notifications(self.db_path, sender=sender)["processed"], 0)

    def test_site_broadcast_respects_device_preference(self):
        self.register(user_id="site-on", installation_id="install_site_on")
        self.register(
            user_id="site-off",
            installation_id="install_site_off",
            token="cd" * 32,
            site_enabled=False,
        )
        inserted = enqueue_broadcast_notification(
            self.db_path,
            event_key="site-notification:9",
            title="维护通知",
            body="今晚维护",
            data={"notification_id": 9},
        )
        self.assertEqual(inserted, 1)

    def test_invalid_apns_token_deactivates_device(self):
        self.register()
        enqueue_user_notification(
            self.db_path,
            user_id="user-1",
            event_key="job:bad:error",
            category="task",
            title="任务失败",
            body="点击查看",
        )
        result = dispatch_due_notifications(
            self.db_path,
            sender=lambda *_: APNsResult(410, "Unregistered"),
        )
        self.assertEqual(result["failed"], 1)
        self.assertFalse(list_user_devices(self.db_path, "user-1")[0]["active"])
        conn = sqlite3.connect(self.db_path)
        try:
            status = conn.execute("SELECT status FROM push_outbox").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(status, "failed")

    def test_rejects_an_unexpected_bundle_id(self):
        with self.assertRaisesRegex(ValueError, "Unexpected APNs bundle id"):
            self.register(bundle_id="com.example.other")


if __name__ == "__main__":
    unittest.main()
