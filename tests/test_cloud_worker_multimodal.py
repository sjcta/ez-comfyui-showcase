import base64
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.provider_hub import ensure_provider_tables
from scripts import cloud_worker


class CloudWorkerMultimodalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.auth_db = root / "auth.db"
        self.gen_db = root / "generation.db"
        self.output = root / "outputs"
        self.output.mkdir()
        self.input = root / "input"
        self.input.mkdir()
        self.old = (cloud_worker.AUTH_DB, cloud_worker.GEN_DB, cloud_worker.OUTPUT_ROOT, cloud_worker.INPUT_ROOT)
        cloud_worker.AUTH_DB = str(self.auth_db)
        cloud_worker.GEN_DB = str(self.gen_db)
        cloud_worker.OUTPUT_ROOT = self.output
        cloud_worker.INPUT_ROOT = self.input

    def tearDown(self):
        cloud_worker.AUTH_DB, cloud_worker.GEN_DB, cloud_worker.OUTPUT_ROOT, cloud_worker.INPUT_ROOT = self.old
        self.temp.cleanup()

    def _job(self, capability, media_type, model, prompt="test"):
        conn = sqlite3.connect(self.auth_db)
        ensure_provider_tables(conn)
        request = {
            "capability": capability, "media_type": media_type, "model": model,
            "prompt": prompt, "reference_filename": "",
        }
        conn.execute(
            """INSERT INTO cloud_jobs
               (id,user_id,connection_id,card_id,executor_id,client_request_id,state,request_json,created_at,updated_at)
               VALUES ('job1','user1','conn1','card1','executor1','request1','queued',?,datetime('now'),datetime('now'))""",
            (__import__("json").dumps(request),),
        )
        conn.commit()
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM cloud_jobs WHERE id='job1'").fetchone()
        conn.close()
        return row

    def test_image_response_is_saved_to_unified_history(self):
        observed_states = []
        class Adapter:
            def generate_image(self, **_kwargs):
                conn = sqlite3.connect(cloud_worker.AUTH_DB)
                observed_states.append(conn.execute("SELECT state FROM cloud_jobs WHERE id='job1'").fetchone()[0])
                conn.close()
                return {"id": "image-task", "data": {"image_base64": [base64.b64encode(b"jpeg-data").decode()]}, "metadata": {"success_count": "1"}}
        with patch.object(cloud_worker, "_connection_adapter", return_value=(Adapter(), "account")):
            cloud_worker.process_job(self._job("text_to_image", "image", "image-01"))
        self.assertEqual((self.output / "cloud/minimax_job1.jpg").read_bytes(), b"jpeg-data")
        conn = sqlite3.connect(self.auth_db)
        self.assertEqual(conn.execute("SELECT state FROM cloud_jobs WHERE id='job1'").fetchone()[0], "done")
        conn.close()
        conn = sqlite3.connect(self.gen_db)
        self.assertEqual(conn.execute("SELECT media_type FROM generations WHERE id='job1'").fetchone()[0], "image")
        conn.close()
        self.assertEqual(observed_states, ["generating"])

    def test_speech_response_is_saved_as_mp3(self):
        observed_states = []
        class Adapter:
            def generate_speech(self, **_kwargs):
                conn = sqlite3.connect(cloud_worker.AUTH_DB)
                observed_states.append(conn.execute("SELECT state FROM cloud_jobs WHERE id='job1'").fetchone()[0])
                conn.close()
                return {"trace_id": "speech-task", "data": {"audio": b"mp3-data".hex()}, "extra_info": {"usage_characters": 4}}
        with patch.object(cloud_worker, "_connection_adapter", return_value=(Adapter(), "account")):
            cloud_worker.process_job(self._job("text_to_speech", "audio", "speech-2.8-hd", "你好"))
        self.assertEqual((self.output / "cloud/minimax_job1.mp3").read_bytes(), b"mp3-data")
        conn = sqlite3.connect(self.gen_db)
        self.assertEqual(conn.execute("SELECT media_type FROM generations WHERE id='job1'").fetchone()[0], "audio")
        conn.close()
        self.assertEqual(observed_states, ["generating"])

    def test_music_response_is_saved_as_mp3(self):
        observed_states = []
        observed_models = []
        class Adapter:
            def generate_music(self, **kwargs):
                conn = sqlite3.connect(cloud_worker.AUTH_DB)
                observed_states.append(conn.execute("SELECT state FROM cloud_jobs WHERE id='job1'").fetchone()[0])
                conn.close()
                observed_models.append(kwargs["model"])
                return {"trace_id": "music-task", "data": {"audio": b"music-data".hex()}, "extra_info": {"music_duration": 10}}
        with patch.object(cloud_worker, "_connection_adapter", return_value=(Adapter(), "account")):
            cloud_worker.process_job(self._job("text_to_music", "audio", "music-3.0", "ambient piano"))
        self.assertEqual((self.output / "cloud/minimax_job1.mp3").read_bytes(), b"music-data")
        conn = sqlite3.connect(self.gen_db)
        self.assertEqual(conn.execute("SELECT workflow_name FROM generations WHERE id='job1'").fetchone()[0], "MiniMax Music 3.0 · 音乐生成")
        params = __import__("json").loads(conn.execute("SELECT params FROM generations WHERE id='job1'").fetchone()[0])
        conn.close()
        self.assertEqual(observed_states, ["generating"])
        self.assertEqual(observed_models, ["music-3.0"])
        self.assertEqual(params["model"], "music-3.0")

    def test_music_capability_refusal_is_persisted_on_connection(self):
        conn = sqlite3.connect(self.auth_db)
        ensure_provider_tables(conn)
        conn.execute(
            """INSERT INTO provider_connections
               (id,user_id,provider_type,display_name,secret_ciphertext,secret_nonce,auth_mode,created_at,updated_at)
               VALUES ('conn1','user1','minimax','account',X'01',X'02','token_plan',datetime('now'),datetime('now'))"""
        )
        conn.execute(
            """INSERT INTO generation_cards
               (id,user_id,connection_id,provider_type,model,capability,media_type,display_name,enabled,created_at,updated_at)
               VALUES ('card1','user1','conn1','minimax','music-3.0','text_to_music','audio','Music',1,datetime('now'),datetime('now'))"""
        )
        conn.commit()
        conn.close()

        class Adapter:
            def generate_music(self, **_kwargs):
                raise cloud_worker.ProviderError(
                    "capability_unavailable",
                    "MiniMax 2153: 当前账号未获 Music API 权限",
                    provider_response={"base_resp": {"status_code": 2153}},
                )

        with patch.object(cloud_worker, "_connection_adapter", return_value=(Adapter(), "account")):
            cloud_worker.process_job(self._job("text_to_music", "audio", "music-3.0", "ambient piano"))

        conn = sqlite3.connect(self.auth_db)
        job = conn.execute("SELECT state,error_code FROM cloud_jobs WHERE id='job1'").fetchone()
        config = __import__("json").loads(conn.execute("SELECT config_json FROM provider_connections WHERE id='conn1'").fetchone()[0])
        card_enabled = conn.execute("SELECT enabled FROM generation_cards WHERE id='card1'").fetchone()[0]
        conn.close()
        self.assertEqual(job, ("error", "capability_unavailable"))
        self.assertEqual(card_enabled, 0)
        denial = config["capability_status"]["text_to_music"]
        self.assertFalse(denial["available"])
        self.assertEqual(denial["code"], "capability_unavailable")

    def test_h3_text_video_uses_v2_query_and_saves_result(self):
        class Adapter:
            api_key = "secret"
            def create_h3_task(self, **kwargs):
                self.created = kwargs
                return {"task_id": "h3-task"}
            def query_h3_task(self, task_id):
                return {"task": {"id": task_id, "status": "succeeded", "content": {"url": "https://cdn.hailuoai.com/result.mp4"}, "usage": {"output_seconds": 5}}}
        adapter = Adapter()
        def fake_download(_url, destination, **_kwargs):
            Path(destination).parent.mkdir(parents=True, exist_ok=True)
            Path(destination).write_bytes(b"video-data")
        with patch.object(cloud_worker, "_connection_adapter", return_value=(adapter, "account")), patch.object(cloud_worker, "download_result", side_effect=fake_download):
            cloud_worker.process_job(self._job("multimodal_video", "video", "MiniMax-H3", "ocean"))
        self.assertEqual(adapter.created["content"], [])
        self.assertEqual((self.output / "cloud/minimax_job1.mp4").read_bytes(), b"video-data")
        conn = sqlite3.connect(self.auth_db)
        self.assertEqual(conn.execute("SELECT provider_task_id,state FROM cloud_jobs WHERE id='job1'").fetchone(), ("h3-task", "done"))
        conn.close()


if __name__ == "__main__":
    unittest.main()
