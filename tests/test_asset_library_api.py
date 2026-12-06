import io
import os
import tempfile
import unittest

from fastapi import UploadFile

import app


class AssetLibraryApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_auth_db = app.AUTH_DB
        self.old_input = app.COMFYUI_INPUT
        app.AUTH_DB = os.path.join(self.tmp.name, "auth.db")
        app.COMFYUI_INPUT = os.path.join(self.tmp.name, "input")
        self.user = {"sub": "asset-user", "role": "user"}

    def tearDown(self):
        app.AUTH_DB = self.old_auth_db
        app.COMFYUI_INPUT = self.old_input
        self.tmp.cleanup()

    def _upload_image(self, filename, content):
        return app.asyncio.run(
            app.api_upload_image(UploadFile(io.BytesIO(content), filename=filename), current_user=self.user)
        )

    def test_repeated_upload_reuses_asset_and_runtime_file(self):
        from PIL import Image

        payload = io.BytesIO()
        Image.new("RGB", (12, 8), (10, 20, 30)).save(payload, format="PNG")
        first = self._upload_image("portrait.png", payload.getvalue())
        second = self._upload_image("portrait-copy.png", payload.getvalue())

        self.assertEqual(first["asset_id"], second["asset_id"])
        self.assertEqual(first["filename"], second["filename"])
        self.assertFalse(first["deduplicated"])
        self.assertTrue(second["deduplicated"])
        self.assertTrue(os.path.isfile(first["path"]))

        assets = app.api_assets_list(current_user=self.user)
        self.assertEqual(len(assets["items"]), 1)
        self.assertEqual(assets["items"][0]["name"], "portrait.png")

    def test_same_upload_repairs_a_missing_runtime_replica(self):
        from PIL import Image

        payload = io.BytesIO()
        Image.new("RGB", (9, 7), (40, 50, 60)).save(payload, format="PNG")
        content = payload.getvalue()
        first = self._upload_image("repairable.png", content)
        os.remove(first["path"])

        repaired = self._upload_image("repairable-copy.png", content)

        self.assertEqual(repaired["asset_id"], first["asset_id"])
        self.assertTrue(repaired["deduplicated"])
        self.assertTrue(os.path.isfile(repaired["path"]))

    def test_assets_are_isolated_and_soft_delete_can_restore(self):
        from PIL import Image

        payload = io.BytesIO()
        Image.new("RGB", (6, 6), (80, 90, 100)).save(payload, format="PNG")
        first = self._upload_image("reference.png", payload.getvalue())
        other_user = {"sub": "other-user", "role": "user"}

        self.assertEqual(app.api_assets_list(current_user=other_user)["items"], [])
        app.api_asset_delete(first["asset_id"], current_user=self.user)
        self.assertEqual(app.api_assets_list(current_user=self.user)["items"], [])
        app.api_asset_restore(first["asset_id"], current_user=self.user)
        restored = app.api_assets_list(current_user=self.user)["items"]
        self.assertEqual([item["asset_id"] for item in restored], [first["asset_id"]])
