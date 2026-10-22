import json
import inspect
import os
import tempfile
import time
import unittest

from fastapi import HTTPException

import app


class WorkflowMetaApiTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_gen_db = app.GEN_DB
        self._old_auth_db = app.AUTH_DB
        self._old_wf_dir = app.WORKFLOW_DIR
        self._old_wf_meta = app.WF_META_FILE
        self._old_wf_dirs = app.WF_DIRS_FILE
        self._old_wf_config_dir = app.WF_CONFIG_DIR
        app.GEN_DB = os.path.join(self._tmp.name, "generation.db")
        app.AUTH_DB = os.path.join(self._tmp.name, "auth.db")
        app.WORKFLOW_DIR = os.path.join(self._tmp.name, "workflows")
        app.WF_META_FILE = os.path.join(self._tmp.name, "wf_meta.json")
        app.WF_DIRS_FILE = os.path.join(self._tmp.name, "wf_dirs.json")
        app.WF_CONFIG_DIR = os.path.join(self._tmp.name, "wf_configs")
        os.makedirs(app.WORKFLOW_DIR, exist_ok=True)
        os.makedirs(app.WF_CONFIG_DIR, exist_ok=True)
        with open(app.WF_DIRS_FILE, "w") as f:
            json.dump([app.WORKFLOW_DIR], f)
        app._init_gen_db()
        app._init_auth_db()
        for filename in ("a.json", "b.json", "c.json"):
            with open(os.path.join(app.WORKFLOW_DIR, filename), "w") as f:
                json.dump({}, f)
        app._save_wf_meta(
            {
                "a.json": {"owner_id": "admin", "sort_order": 0},
                "b.json": {"owner_id": "admin", "sort_order": 1},
                "c.json": {"owner_id": "u1", "sort_order": 2},
            }
        )

    def tearDown(self):
        app.GEN_DB = self._old_gen_db
        app.AUTH_DB = self._old_auth_db
        app.WORKFLOW_DIR = self._old_wf_dir
        app.WF_META_FILE = self._old_wf_meta
        app.WF_DIRS_FILE = self._old_wf_dirs
        app.WF_CONFIG_DIR = self._old_wf_config_dir
        self._tmp.cleanup()

    def test_sort_workflows_persists_order(self):
        result = app.api_sort_wf_meta(
            {"b.json": 0, "a.json": 1, "c.json": 2},
            current_user={"sub": "admin", "role": "admin"},
        )

        self.assertTrue(result["ok"])
        meta = app._load_wf_meta()
        self.assertEqual(meta["b.json"]["sort_order"], 0)
        self.assertEqual(meta["a.json"]["sort_order"], 1)
        self.assertEqual(meta["c.json"]["sort_order"], 2)

    def test_sort_workflows_rejects_unmanaged_workflow(self):
        with self.assertRaises(HTTPException) as ctx:
            app.api_sort_wf_meta(
                {"c.json": 0},
                current_user={"sub": "u2", "role": "user"},
            )

        self.assertEqual(ctx.exception.status_code, 403)

    def test_db_connect_uses_current_gen_db(self):
        conn = app._db_connect()
        db_path = conn.execute("PRAGMA database_list").fetchone()["file"]
        conn.close()

        self.assertEqual(os.path.realpath(db_path), os.path.realpath(app.GEN_DB))

    def test_new_workflow_defaults_to_front_and_uses_explicit_new_state(self):
        with open(os.path.join(app.WORKFLOW_DIR, "d.json"), "w") as f:
            json.dump({}, f)

        meta = app.api_workflows_meta(current_user={"sub": "admin", "role": "admin"})

        self.assertEqual(meta["d.json"]["sort_order"], -1)
        self.assertTrue(meta["d.json"]["is_new"])
        self.assertNotIn("NEW", meta["d.json"]["tags"])
        conn = app._db_connect()
        row = conn.execute(
            "SELECT sort_order, is_new FROM workflow_meta WHERE filename=?",
            ("d.json",),
        ).fetchone()
        conn.close()
        self.assertEqual(row["sort_order"], -1)
        self.assertEqual(row["is_new"], 1)

    def test_disabled_workflow_is_hidden_from_catalog_metadata(self):
        meta = app._load_wf_meta()
        meta["b.json"]["enabled"] = False
        app._save_wf_meta(meta)

        visible = app.api_workflows_meta(current_user={"sub": "admin", "role": "admin"})

        self.assertIn("a.json", visible)
        self.assertNotIn("b.json", visible)
        self.assertFalse(app._load_wf_meta()["b.json"]["enabled"])

    def test_guest_can_browse_only_shared_workflows_and_fields(self):
        meta = app._load_wf_meta()
        meta["a.json"]["shared"] = True
        meta["b.json"]["shared"] = False
        meta["c.json"]["shared"] = False
        app._save_wf_meta(meta)

        catalog = app.api_workflows(current_user=None)
        self.assertEqual([item["name"] for item in catalog], ["a.json"])
        self.assertEqual(app.api_workflow_fields("a.json", current_user=None)["fields"], [])
        with self.assertRaises(HTTPException) as ctx:
            app.api_workflow_fields("b.json", current_user=None)
        self.assertEqual(ctx.exception.status_code, 403)

        list_dependency = inspect.signature(app.api_workflows).parameters["current_user"].default
        fields_dependency = inspect.signature(app.api_workflow_fields).parameters["current_user"].default
        self.assertIs(list_dependency.dependency, app.get_current_user_optional)
        self.assertIs(fields_dependency.dependency, app.get_current_user_optional)

    def test_h3_catalog_has_five_curated_entries_and_preserves_private_access(self):
        manifest_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "wf_meta.json")
        with open(manifest_path, encoding="utf-8") as handle:
            manifest = json.load(handle)
        expected = {
            "mmx-h3-fasth3-v2-8step.json": False,
            "mmx-h3-fasth3-v2-i2v-8step.json": False,
            "mmx-h3-add-ez-hybrid-lora-4step.json": True,
            "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json": True,
            "mmx-h3-fasth3-vsa-ez-learned-twopass-ref2va-test.json": False,
        }
        active = {name for name, entry in manifest.items()
                  if "h3" in name.lower() and name != "mmx_h3_ltx25_upscale.json"
                  and entry.get("enabled", True)}
        self.assertEqual(active, set(expected))
        for name, shared in expected.items():
            with self.subTest(workflow=name):
                self.assertEqual(manifest[name]["shared"], shared)
                self.assertTrue(manifest[name]["owner_id"])
                self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(manifest_path), "wf_configs", name)))
                self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(manifest_path), "workflows", "DGX Spark", name)))
        self.assertTrue(manifest["mmx_h3_ltx25_upscale.json"]["enabled"])

    def test_workflow_thumbnail_response_disables_cache(self):
        thumb_path = os.path.join(app.WORKFLOW_DIR, "a.png")
        with open(thumb_path, "wb") as f:
            f.write(b"png")

        response = app.api_get_wf_thumbnail("a.png")

        self.assertEqual(response.headers.get("cache-control"), "no-store, max-age=0")

    def test_new_workflow_marker_expires_after_one_week(self):
        workflow_path = os.path.join(app.WORKFLOW_DIR, "a.json")
        old_time = time.time() - app.WORKFLOW_NEW_WINDOW_SECONDS - 60
        os.utime(workflow_path, (old_time, old_time))

        meta = app.api_workflows_meta(current_user={"sub": "admin", "role": "admin"})

        self.assertNotIn("is_new", meta["a.json"])

    def test_recent_editor_config_marks_workflow_new(self):
        workflow_path = os.path.join(app.WORKFLOW_DIR, "a.json")
        old_time = time.time() - app.WORKFLOW_NEW_WINDOW_SECONDS - 60
        os.utime(workflow_path, (old_time, old_time))
        with open(os.path.join(app.WF_CONFIG_DIR, "a.json"), "w") as f:
            json.dump({"workflow": "a.json", "fields": []}, f)

        meta = app.api_workflows_meta(current_user={"sub": "admin", "role": "admin"})

        self.assertTrue(meta["a.json"]["is_new"])


if __name__ == "__main__":
    unittest.main()
