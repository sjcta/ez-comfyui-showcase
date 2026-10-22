import os
import json
import sqlite3
import tempfile
import unittest

import app
from modules.provider_hub import ensure_provider_tables


class ProviderCardToggleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_auth_db = app.AUTH_DB
        app.AUTH_DB = os.path.join(self.tmp.name, "auth.db")
        conn = sqlite3.connect(app.AUTH_DB)
        ensure_provider_tables(conn)
        conn.execute(
            """INSERT INTO provider_connections
               (id,user_id,provider_type,display_name,secret_ciphertext,secret_nonce,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            ("conn-1", "user-1", "minimax", "MiniMax", b"cipher", b"nonce", "2026-08-13 00:00:00", "2026-08-13 00:00:00"),
        )
        for card_id, model, enabled in (("card-on", "MiniMax-H3", 1), ("card-off", "music-3.0", 0)):
            conn.execute(
                """INSERT INTO generation_cards
                   (id,user_id,connection_id,provider_type,model,capability,media_type,display_name,enabled,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (card_id, "user-1", "conn-1", "minimax", model, "test", "video", model, enabled, "2026-08-13 00:00:00", "2026-08-13 00:00:00"),
            )
        conn.commit()
        conn.close()
        self.user = {"sub": "user-1", "role": "user"}

    def tearDown(self):
        app.AUTH_DB = self.old_auth_db
        self.tmp.cleanup()

    def test_management_keeps_disabled_cards_but_generation_list_hides_them(self):
        management = app.api_provider_cards(self.user)
        generation = app.api_generation_cards(self.user)
        self.assertEqual({item["id"] for item in management["items"]}, {"card-on", "card-off"})
        self.assertEqual([item["id"] for item in generation["items"]], ["card-on"])

    def test_toggle_reuses_card_and_records_audit_without_deleting_history(self):
        app.api_provider_card_update("card-on", app.GenerationCardPatchRequest(enabled=False), self.user)
        conn = sqlite3.connect(app.AUTH_DB)
        self.assertEqual(conn.execute("SELECT enabled FROM generation_cards WHERE id='card-on'").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM generation_cards").fetchone()[0], 2)
        self.assertEqual(
            conn.execute("SELECT event_type FROM provider_audit_events ORDER BY rowid DESC LIMIT 1").fetchone()[0],
            "generation_card.disabled",
        )
        conn.close()
        self.assertEqual(app.api_generation_cards(self.user)["items"], [])
        app.api_provider_card_update("card-on", app.GenerationCardPatchRequest(enabled=True), self.user)
        self.assertEqual([item["id"] for item in app.api_generation_cards(self.user)["items"]], ["card-on"])

    def test_account_capability_refusal_hides_music_from_generation_picker(self):
        refusal = {
            "capability_status": {
                "text_to_music": {
                    "available": False,
                    "code": "capability_unavailable",
                    "message": "MiniMax 2153: 当前账号未获 Music API 权限",
                }
            }
        }
        conn = sqlite3.connect(app.AUTH_DB)
        conn.execute("UPDATE provider_connections SET config_json=?,auth_mode='payg' WHERE id='conn-1'", (json.dumps(refusal),))
        conn.execute("UPDATE generation_cards SET model='music-3.0',capability='text_to_music',media_type='audio',enabled=1 WHERE id='card-off'")
        conn.commit()
        conn.close()

        items = {item["id"]: item for item in app.api_provider_cards(self.user)["items"]}
        self.assertFalse(items["card-off"]["available"])
        self.assertIn("2153", items["card-off"]["availability_reason"])
        self.assertNotIn("card-off", {item["id"] for item in app.api_generation_cards(self.user)["items"]})
        with self.assertRaises(app.HTTPException) as error:
            app.api_provider_card_update("card-off", app.GenerationCardPatchRequest(enabled=True), self.user)
        self.assertEqual(error.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
