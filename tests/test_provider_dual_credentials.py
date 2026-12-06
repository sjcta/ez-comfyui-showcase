import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class ProviderDualCredentialApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_auth_db = app.AUTH_DB
        app.AUTH_DB = str(Path(self.tmp.name) / "auth.db")
        self.old_secret = os.environ.get("EZ_PROVIDER_SECRET_KEY")
        os.environ["EZ_PROVIDER_SECRET_KEY"] = "dual-credential-test-master-key"
        app._init_auth_db()

    def tearDown(self):
        app.AUTH_DB = self.old_auth_db
        if self.old_secret is None:
            os.environ.pop("EZ_PROVIDER_SECRET_KEY", None)
        else:
            os.environ["EZ_PROVIDER_SECRET_KEY"] = self.old_secret
        self.tmp.cleanup()

    @staticmethod
    def user():
        return {"sub": "u-dual", "role": "user", "auth_type": "session"}

    def test_create_keeps_both_keys_separate_and_returns_only_metadata(self):
        request = app.ProviderConnectionCreateRequest(
            display_name="双 Key 连接",
            payg_api_key="sk-api-payg-test",
            token_plan_api_key="sk-cp-token-test",
            asset_consent=True,
        )
        fake_test = {
            "status": "available",
            "auth_mode": "dual",
            "keys": {
                "payg": {"status": "available", "error_code": "", "error_message": ""},
                "token_plan": {"status": "available", "error_code": "", "error_message": ""},
            },
        }
        with patch.object(app, "_provider_test_connection", return_value=fake_test):
            result = app.api_provider_connection_create(request, self.user())

        connection = result["connection"]
        self.assertEqual(connection["auth_modes"], ["payg", "token_plan"])
        self.assertTrue(connection["credentials"]["payg"]["configured"])
        self.assertTrue(connection["credentials"]["token_plan"]["configured"])
        self.assertNotIn("sk-api-payg-test", repr(result))
        self.assertNotIn("sk-cp-token-test", repr(result))

        conn = sqlite3.connect(app.AUTH_DB)
        row = conn.execute(
            "SELECT secret_ciphertext, payg_secret_ciphertext, token_plan_secret_ciphertext FROM provider_connections"
        ).fetchone()
        conn.close()
        self.assertTrue(row[0])
        self.assertTrue(row[1])
        self.assertTrue(row[2])

        stored = app._provider_conn_row(connection["id"], self.user())
        self.assertEqual(app.select_minimax_auth_mode("multimodal_video", stored), "payg")
        self.assertEqual(app.select_minimax_auth_mode("text_to_music", stored), "token_plan")

    def test_update_one_slot_does_not_replace_the_other(self):
        create = app.ProviderConnectionCreateRequest(
            display_name="保留另一组",
            payg_api_key="sk-api-before",
            token_plan_api_key="sk-cp-before",
            asset_consent=True,
        )
        fake_test = {"status": "available", "auth_mode": "dual", "keys": {}}
        with patch.object(app, "_provider_test_connection", return_value=fake_test):
            created = app.api_provider_connection_create(create, self.user())
            updated = app.api_provider_connection_update(
                created["connection"]["id"],
                app.ProviderConnectionPatchRequest(
                    display_name="已更新普通 Key",
                    payg_api_key="sk-api-after",
                ),
                self.user(),
            )
        row = app._provider_conn_row(created["connection"]["id"], self.user())
        self.assertEqual(app.decrypt_provider_key(row, "payg")[0], "sk-api-after")
        self.assertEqual(app.decrypt_provider_key(row, "token_plan")[0], "sk-cp-before")
        self.assertEqual(updated["connection"]["auth_modes"], ["payg", "token_plan"])

    def test_new_single_key_connection_is_classified_and_exposes_only_its_family(self):
        request = app.ProviderConnectionCreateRequest(
            display_name="普通 API 卡片",
            api_key="sk-api-single-test",
            asset_consent=True,
        )
        fake_test = {
            "status": "available",
            "auth_mode": "payg",
            "keys": {"payg": {"status": "available", "error_code": "", "error_message": ""}},
        }
        with patch.object(app, "_provider_test_connection", return_value=fake_test):
            result = app.api_provider_connection_create(request, self.user())
        connection = result["connection"]
        self.assertEqual(connection["auth_modes"], ["payg"])
        self.assertTrue(connection["credentials"]["payg"]["configured"])
        self.assertFalse(connection["credentials"]["token_plan"]["configured"])
        row = app._provider_conn_row(connection["id"], self.user())
        self.assertEqual(app.select_minimax_auth_mode("multimodal_video", row), "payg")
        self.assertEqual(app.select_minimax_auth_mode("text_to_music", row), "payg")
        self.assertNotIn("sk-api-single-test", repr(result))

    def test_token_plan_connection_cannot_enable_h3_and_duplicate_card_is_idempotent(self):
        request = app.ProviderConnectionCreateRequest(
            display_name="Token Plan 卡片",
            api_key="sk-cp-single-test",
            asset_consent=True,
        )
        fake_test = {
            "status": "available",
            "auth_mode": "token_plan",
            "keys": {"token_plan": {"status": "available", "error_code": "", "error_message": ""}},
        }
        with patch.object(app, "_provider_test_connection", return_value=fake_test):
            created = app.api_provider_connection_create(request, self.user())
        connection_id = created["connection"]["id"]
        with self.assertRaises(app.HTTPException) as error:
            app.api_provider_card_create(
                app.GenerationCardCreateRequest(connection_id=connection_id, model="MiniMax-H3"),
                self.user(),
            )
        self.assertEqual(error.exception.status_code, 409)
        music = app.api_provider_card_create(
            app.GenerationCardCreateRequest(connection_id=connection_id, model="music-3.0"),
            self.user(),
        )
        duplicate = app.api_provider_card_create(
            app.GenerationCardCreateRequest(connection_id=connection_id, model="music-3.0"),
            self.user(),
        )
        self.assertEqual(duplicate["card_id"], music["card_id"])
        self.assertTrue(duplicate["existing"])

    def test_generation_card_list_marks_legacy_card_unavailable_after_key_family_change(self):
        request = app.ProviderConnectionCreateRequest(
            display_name="仅 Token Plan",
            api_key="sk-cp-list-test",
            asset_consent=True,
        )
        with patch.object(app, "_provider_test_connection", return_value={"status": "available", "auth_mode": "token_plan", "keys": {}}):
            created = app.api_provider_connection_create(request, self.user())
        connection_id = created["connection"]["id"]
        spec = app.minimax_card_spec("MiniMax-H3")
        now = "2026-08-12 00:00:00"
        conn = sqlite3.connect(app.AUTH_DB)
        try:
            conn.execute(
                """INSERT INTO generation_cards
                   (id,user_id,access_point_id,connection_id,provider_type,model,capability,media_type,display_name,manifest_version,schema_json,executor_json,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "card-legacy-h3",
                    self.user()["sub"],
                    f"api:{connection_id}",
                    connection_id,
                    "minimax",
                    "MiniMax-H3",
                    spec["capability"],
                    spec["media_type"],
                    "旧版 H3 卡片",
                    app.minimax_manifest()["manifest_version"],
                    app._json_dumps_compact(spec["fields"]),
                    app._json_dumps_compact({"type": "cloud_api", "model": "MiniMax-H3"}),
                    now,
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        items = app.api_provider_cards(self.user())["items"]
        h3 = next(item for item in items if item["model"] == "MiniMax-H3")
        self.assertFalse(h3["available"])
        self.assertEqual(h3["availability_reason"], "需要普通 API Key")
        public_items = app.api_generation_cards(self.user())["items"]
        self.assertNotIn("MiniMax-H3", [item["model"] for item in public_items])

    def test_single_key_editor_can_replace_legacy_dual_connection(self):
        create = app.ProviderConnectionCreateRequest(
            display_name="迁移旧连接",
            payg_api_key="sk-api-old",
            token_plan_api_key="sk-cp-old",
            asset_consent=True,
        )
        with patch.object(app, "_provider_test_connection", return_value={"status": "available", "auth_mode": "dual", "keys": {}}):
            created = app.api_provider_connection_create(create, self.user())
        replacement = app.ProviderConnectionPatchRequest(
            api_key="sk-cp-replacement",
            replace_credentials=True,
        )
        with patch.object(app, "_provider_test_connection", return_value={"status": "available", "auth_mode": "token_plan", "keys": {}}):
            updated = app.api_provider_connection_update(created["connection"]["id"], replacement, self.user())
        self.assertEqual(updated["connection"]["auth_modes"], ["token_plan"])
        row = app._provider_conn_row(created["connection"]["id"], self.user())
        self.assertEqual(app.decrypt_provider_key(row, "token_plan")[0], "sk-cp-replacement")
        with self.assertRaises(Exception):
            app.decrypt_provider_key(row, "payg")


if __name__ == "__main__":
    unittest.main()
