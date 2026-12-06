import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from modules import provider_hub


class ProviderHubUnitTests(unittest.TestCase):
    def setUp(self):
        self.old_key = os.environ.get(provider_hub.PROVIDER_SECRET_ENV)
        self.old_file = os.environ.get(provider_hub.PROVIDER_SECRET_FILE_ENV)
        os.environ[provider_hub.PROVIDER_SECRET_ENV] = "phase1-test-master-key"

    def tearDown(self):
        if self.old_key is None:
            os.environ.pop(provider_hub.PROVIDER_SECRET_ENV, None)
        else:
            os.environ[provider_hub.PROVIDER_SECRET_ENV] = self.old_key
        if self.old_file is None:
            os.environ.pop(provider_hub.PROVIDER_SECRET_FILE_ENV, None)
        else:
            os.environ[provider_hub.PROVIDER_SECRET_FILE_ENV] = self.old_file

    def test_secret_file_is_used_when_environment_key_is_missing(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as fh:
            fh.write("file-backed-master-key")
            fh.flush()
            os.environ.pop(provider_hub.PROVIDER_SECRET_ENV, None)
            os.environ[provider_hub.PROVIDER_SECRET_FILE_ENV] = fh.name
            ciphertext, nonce, version, _hint = provider_hub.encrypt_secret("file-secret")
            self.assertEqual(provider_hub.decrypt_secret(ciphertext, nonce, version), "file-secret")

    def test_encrypt_secret_round_trip_and_tables(self):
        ciphertext, nonce, version, hint = provider_hub.encrypt_secret("mmx-secret-1234")
        self.assertNotEqual(ciphertext, b"mmx-secret-1234")
        self.assertEqual(provider_hub.decrypt_secret(ciphertext, nonce, version), "mmx-secret-1234")
        self.assertEqual(hint, "mmx****1234")
        conn = sqlite3.connect(":memory:")
        provider_hub.ensure_provider_tables(conn)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"provider_connections", "generation_cards", "cloud_jobs", "provider_audit_events"} <= tables)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(provider_connections)")}
        self.assertIn("auth_mode", columns)
        conn.close()

    def test_manifest_exposes_h3_video_image_speech_and_music_cards(self):
        manifest = provider_hub.minimax_manifest()
        self.assertEqual(manifest["provider"], "minimax")
        self.assertEqual(manifest["models"], ["MiniMax-H3", "MiniMax-Hailuo-2.3", "image-01", "speech-2.8-hd", "music-3.0"])
        self.assertEqual([card["capability"] for card in manifest["cards"]], ["multimodal_video", "image_to_video", "text_to_image", "text_to_speech", "text_to_music"])
        self.assertEqual(manifest["fields"]["reference_assets"]["max"], 3)
        self.assertEqual(manifest["endpoint_strategy"], "auto_detect_v1_models")
        cards = {card["model"]: card for card in manifest["cards"]}
        self.assertEqual(cards["MiniMax-H3"]["auth_modes"], ["payg"])
        self.assertEqual(cards["MiniMax-Hailuo-2.3"]["auth_modes"], ["token_plan", "payg"])
        self.assertEqual(cards["MiniMax-Hailuo-2.3"]["token_plan_quota_model"], "video")
        self.assertEqual(cards["image-01"]["auth_modes"], ["token_plan", "payg"])
        self.assertEqual(cards["speech-2.8-hd"]["auth_modes"], ["token_plan", "payg"])
        self.assertEqual(cards["music-3.0"]["conditional_entitlement"], "historical_paid_music_api")

    def test_table_sync_disables_denied_cards_and_token_plan_h3(self):
        conn = sqlite3.connect(":memory:")
        provider_hub.ensure_provider_tables(conn)
        conn.execute(
            """INSERT INTO provider_connections
               (id,user_id,provider_type,display_name,auth_mode,secret_ciphertext,secret_nonce,config_json,created_at,updated_at)
               VALUES ('token','u1','minimax','Token Plan','token_plan',X'01',X'02',?, 'now','now')""",
            ('{"capability_status":{"text_to_music":{"available":false}}}',),
        )
        for card_id, model, capability in (
            ("h3", "MiniMax-H3", "multimodal_video"),
            ("music", "music-3.0", "text_to_music"),
            ("image", "image-01", "text_to_image"),
        ):
            conn.execute(
                """INSERT INTO generation_cards
                   (id,user_id,connection_id,provider_type,model,capability,media_type,display_name,enabled,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,1,'now','now')""",
                (card_id, "u1", "token", "minimax", model, capability, "audio" if capability == "text_to_music" else "video", model),
            )
        conn.commit()
        provider_hub.ensure_provider_tables(conn)
        states = dict(conn.execute("SELECT id,enabled FROM generation_cards").fetchall())
        conn.close()
        self.assertEqual(states, {"h3": 0, "music": 0, "image": 1})

    def test_key_kind_uses_documented_prefixes_only_for_billing_family(self):
        self.assertEqual(provider_hub.minimax_key_kind("sk-cp-example"), "token_plan")
        self.assertEqual(provider_hub.minimax_key_kind("sk-api-example"), "payg")
        self.assertEqual(provider_hub.minimax_key_kind("sk-legacy-example"), "unknown")

    def test_dual_credentials_select_payg_for_h3_and_token_plan_for_other_cards(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        provider_hub.ensure_provider_tables(conn)
        payg = provider_hub.encrypt_secret("sk-api-payg-test")
        token = provider_hub.encrypt_secret("sk-cp-token-test")
        conn.execute(
            """INSERT INTO provider_connections
               (id,user_id,provider_type,display_name,base_url,region,auth_mode,secret_ciphertext,secret_nonce,secret_version,secret_hint,status,created_at,updated_at,
                payg_secret_ciphertext,payg_secret_nonce,payg_secret_version,payg_secret_hint,
                token_plan_secret_ciphertext,token_plan_secret_nonce,token_plan_secret_version,token_plan_secret_hint)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("conn-dual", "u1", "minimax", "dual", "https://api.minimaxi.com", "cn", "dual", payg[0], payg[1], payg[2], payg[3], "available", "now", "now", *payg, *token),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM provider_connections WHERE id='conn-dual'").fetchone()
        self.assertEqual(provider_hub.configured_provider_key_modes(row), ["payg", "token_plan"])
        self.assertEqual(provider_hub.select_minimax_auth_mode("multimodal_video", row), "payg")
        self.assertEqual(provider_hub.select_minimax_auth_mode("text_to_speech", row), "token_plan")
        self.assertEqual(provider_hub.decrypt_provider_key(row, "payg")[0], "sk-api-payg-test")
        self.assertEqual(provider_hub.decrypt_provider_key(row, "token_plan")[0], "sk-cp-token-test")
        conn.close()

    def test_legacy_single_credential_stays_in_its_original_slot(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        provider_hub.ensure_provider_tables(conn)
        encrypted = provider_hub.encrypt_secret("sk-cp-legacy-test")
        conn.execute(
            """INSERT INTO provider_connections
               (id,user_id,provider_type,display_name,base_url,region,auth_mode,secret_ciphertext,secret_nonce,secret_version,secret_hint,status,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("conn-legacy", "u1", "minimax", "legacy", "https://api.minimaxi.com", "cn", "token_plan", *encrypted, "available", "now", "now"),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM provider_connections WHERE id='conn-legacy'").fetchone()
        self.assertEqual(provider_hub.configured_provider_key_modes(row), ["token_plan"])
        self.assertIsNone(provider_hub.select_minimax_auth_mode("multimodal_video", row))
        self.assertEqual(provider_hub.decrypt_provider_key(row, "token_plan")[0], "sk-cp-legacy-test")
        conn.close()

    def test_endpoint_detection_falls_back_from_cn_to_global_without_generation(self):
        calls = []

        def fake_request(url, **kwargs):
            calls.append(url)
            if "api.minimaxi.com" in url:
                raise provider_hub.ProviderError("connection_invalid", "wrong region")
            return {"object": "list", "data": [{"id": "MiniMax-Hailuo-2.3"}]}

        with patch.object(provider_hub, "_request_json", side_effect=fake_request):
            result = provider_hub.detect_minimax_endpoint("sk-api-example")
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["region"], "global")
        self.assertEqual(result["base_url"], provider_hub.MINIMAX_GLOBAL_API_BASE)
        self.assertEqual(calls, [
            "https://api.minimaxi.com/v1/models",
            "https://api.minimax.io/v1/models",
        ])

    def test_adapter_uses_selected_region_for_token_plan_quota_probe(self):
        calls = []

        def fake_request(url, **kwargs):
            calls.append(url)
            if url.endswith("/v1/models"):
                return {"object": "list", "data": []}
            return {"status": "ok", "remaining": 0}

        with patch.object(provider_hub, "_request_json", side_effect=fake_request):
            result = provider_hub.MiniMaxAdapter("sk-cp-example").validate_connection()
        self.assertEqual(result["region"], "cn")
        self.assertEqual(result["key_kind"], "token_plan")
        self.assertIn("https://www.minimaxi.com/v1/token_plan/remains", calls)

    def test_quota_probe_normalizes_official_model_usage(self):
        payload = {"model_remains": [{
            "model_name": "video", "current_interval_total_count": 3,
            "current_interval_usage_count": 1, "current_interval_remaining_percent": 66,
            "end_time": 1234, "current_weekly_total_count": 21, "current_weekly_usage_count": 4,
        }]}
        with patch.object(provider_hub, "_request_json", return_value=payload):
            result = provider_hub.MiniMaxAdapter("sk-cp-example").quota_probe()
        self.assertEqual(result["items"][0]["remaining"], 2)
        self.assertEqual(result["items"][0]["weekly_used"], 4)

    def test_image_and_speech_generation_use_official_endpoints(self):
        calls = []
        def fake_request(url, **kwargs):
            calls.append((url, kwargs))
            return {"base_resp": {"status_code": 0}}
        adapter = provider_hub.MiniMaxAdapter("sk-api-example")
        with patch.object(provider_hub, "_request_json", side_effect=fake_request):
            adapter.generate_image(prompt="a lake", aspect_ratio="16:9")
            adapter.generate_speech(text="你好", emotion="happy", speed=1.2)
        self.assertTrue(calls[0][0].endswith("/v1/image_generation"))
        self.assertEqual(calls[0][1]["payload"]["response_format"], "base64")
        self.assertTrue(calls[1][0].endswith("/v1/t2a_v2"))
        self.assertEqual(calls[1][1]["payload"]["voice_setting"]["emotion"], "happy")

    def test_h3_uses_v2_multimodal_contract_and_path_query(self):
        calls = []
        def fake_request(url, **kwargs):
            calls.append((url, kwargs))
            return {"task_id": "h3-task"}
        adapter = provider_hub.MiniMaxAdapter("sk-api-example")
        reference = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}, "role": "first_frame"}
        with patch.object(provider_hub, "_request_json", side_effect=fake_request):
            adapter.create_h3_task(prompt="a lake", content=[reference], duration=5, resolution="2K", ratio="adaptive")
            adapter.query_h3_task("task / 1")
        self.assertTrue(calls[0][0].endswith("/v2/video_generation"))
        self.assertEqual(calls[0][1]["payload"]["content"], [{"type": "text", "text": "a lake"}, reference])
        self.assertTrue(calls[1][0].endswith("/v2/query/video_generation/task%20%2F%201"))

    def test_music_uses_documented_model_and_hex_output(self):
        calls = []
        with patch.object(provider_hub, "_request_json", side_effect=lambda url, **kwargs: calls.append((url, kwargs)) or {"data": {"audio": "00"}}):
            provider_hub.MiniMaxAdapter("sk-api-example").generate_music(prompt="ambient piano", lyrics_optimizer=True)
        self.assertTrue(calls[0][0].endswith("/v1/music_generation"))
        self.assertEqual(calls[0][1]["payload"]["model"], "music-3.0")
        self.assertEqual(calls[0][1]["payload"]["output_format"], "hex")

    def test_provisional_music_2_6_model_is_normalized_without_changing_endpoint(self):
        calls = []
        with patch.object(provider_hub, "_request_json", side_effect=lambda url, **kwargs: calls.append((url, kwargs)) or {"data": {"audio": "00"}}):
            provider_hub.MiniMaxAdapter("sk-cp-example").generate_music(prompt="ambient piano", model="music-2.6", is_instrumental=True)
        self.assertTrue(calls[0][0].endswith("/v1/music_generation"))
        self.assertEqual(calls[0][1]["payload"]["model"], "music-3.0")

    def test_music_2153_maps_to_account_capability_refusal(self):
        error = provider_hub._provider_error({"base_resp": {"status_code": 2153, "status_msg": "closed"}}, 200)
        self.assertEqual(error.code, "capability_unavailable")
        self.assertIn("2026-08-20", error.message)

    def test_h3_delete_uses_v2_task_endpoint(self):
        calls = []
        with patch.object(provider_hub, "_request_json", side_effect=lambda url, **kwargs: calls.append((url, kwargs)) or {"task_id": "h3-task", "action": "cancelled", "status": "cancelled"}):
            result = provider_hub.MiniMaxAdapter("sk-api-example").delete_h3_task("h3-task")
        self.assertEqual(result["action"], "cancelled")
        self.assertEqual(calls[0][0], "https://api.minimaxi.com/v2/video_generation/h3-task")
        self.assertEqual(calls[0][1]["method"], "DELETE")

    def test_h3_openai_style_402_error_maps_to_balance(self):
        error = provider_hub._provider_error({"error": {"message": "insufficient balance"}}, 402)
        self.assertEqual(error.code, "insufficient_balance")
        self.assertIn("insufficient balance", error.message)

    def test_quota_probe_unknown_never_blocks_payg_connection(self):
        adapter = provider_hub.MiniMaxAdapter("test-key")
        error = provider_hub.ProviderError("connection_invalid", "token-plan endpoint rejected payg key")
        with patch.object(provider_hub, "_request_json", side_effect=error):
            result = adapter.quota_probe()
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["provider_error"], "connection_invalid")

    def test_result_download_url_is_strictly_allowlisted(self):
        self.assertEqual(provider_hub._safe_result_url("https://filecdn.minimax.chat/result.mp4"), "https://filecdn.minimax.chat/result.mp4")
        self.assertEqual(
            provider_hub._safe_result_url(
                "https://public-cdn-video-data-algeng.oss-cn-wulanchabu.aliyuncs.com/output.mp4?signature=test"
            ),
            "https://public-cdn-video-data-algeng.oss-cn-wulanchabu.aliyuncs.com/output.mp4?signature=test",
        )
        self.assertEqual(
            provider_hub._safe_result_url(
                "https://algeng-video-infer.oss-cn-shanghai.aliyuncs.com/output.mp4?signature=test"
            ),
            "https://algeng-video-infer.oss-cn-shanghai.aliyuncs.com/output.mp4?signature=test",
        )
        for url in ("http://filecdn.minimax.chat/result.mp4", "https://127.0.0.1/result.mp4", "https://evil.example/result.mp4"):
            with self.assertRaises(provider_hub.ProviderError):
                provider_hub._safe_result_url(url)


if __name__ == "__main__":
    unittest.main()
