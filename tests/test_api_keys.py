import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from urllib.parse import urlsplit
from unittest import mock

from fastapi import HTTPException

import app


class ApiKeyTests(unittest.TestCase):
    def setUp(self):
        self._old_auth_db = app.AUTH_DB
        self._tmp = tempfile.TemporaryDirectory()
        app.AUTH_DB = os.path.join(self._tmp.name, "auth.db")
        app._api_key_last_used.clear()
        app._api_key_rate_attempts.clear()
        app._init_auth_db()
        conn = sqlite3.connect(app.AUTH_DB)
        conn.execute(
            "INSERT INTO users (id, username, password_hash, role) VALUES (?, ?, ?, ?)",
            ("u1", "alice", "not-used", "user"),
        )
        conn.commit()
        conn.close()
        self.session_user = {"sub": "u1", "role": "user", "auth_type": "session"}

    def tearDown(self):
        app._api_key_last_used.clear()
        app._api_key_rate_attempts.clear()
        app.AUTH_DB = self._old_auth_db
        self._tmp.cleanup()

    def _request(self, raw_key, path="/api/jobs", method="GET"):
        return SimpleNamespace(
            headers={"Authorization": f"Bearer {raw_key}"},
            url=SimpleNamespace(path=path),
            method=method,
        )

    def test_create_stores_only_hash_and_authenticates_principal(self):
        result = app.api_key_create(app.APIKeyCreateRequest(name="agent"), self.session_user)
        raw_key = result["key"]

        self.assertTrue(raw_key.startswith(app.API_KEY_PREFIX))
        self.assertNotIn(raw_key, result["data"].values())
        conn = sqlite3.connect(app.AUTH_DB)
        stored = conn.execute("SELECT key_hash, scopes_json FROM api_keys").fetchone()
        conn.close()
        self.assertNotEqual(stored[0], raw_key)
        self.assertNotIn(raw_key, stored[1])

        principal = app.get_current_user(self._request(raw_key))
        self.assertEqual(principal["sub"], "u1")
        self.assertEqual(principal["auth_type"], "api_key")
        self.assertIn("workflow:run", principal["scopes"])

    def test_route_scope_guard_blocks_unscoped_status(self):
        result = app.api_key_create(
            app.APIKeyCreateRequest(name="monitor", scopes=["job:read"]),
            self.session_user,
        )
        with self.assertRaises(HTTPException) as ctx:
            app.get_current_user(self._request(result["key"], "/api/status"))
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail["code"], "insufficient_scope")

    def test_rotate_deletes_old_secret_and_delete_removes_metadata(self):
        result = app.api_key_create(app.APIKeyCreateRequest(name="agent"), self.session_user)
        old_key = result["key"]
        old_key_id = result["data"]["id"]
        rotated = app.api_key_rotate(
            old_key_id,
            app.APIKeyRotateRequest(name="agent-rotated"),
            self.session_user,
        )

        with self.assertRaises(HTTPException) as ctx:
            app.get_current_user(self._request(old_key))
        self.assertEqual(ctx.exception.status_code, 401)
        conn = sqlite3.connect(app.AUTH_DB)
        self.assertIsNone(conn.execute("SELECT 1 FROM api_keys WHERE id=?", (old_key_id,)).fetchone())
        conn.close()
        self.assertEqual(app.get_current_user(self._request(rotated["key"]))["sub"], "u1")

        deleted_id = rotated["data"]["id"]
        deleted = app.api_key_revoke(deleted_id, self.session_user)
        self.assertTrue(deleted["deleted"])
        with self.assertRaises(HTTPException) as ctx:
            app.get_current_user(self._request(rotated["key"]))
        self.assertEqual(ctx.exception.status_code, 401)
        conn = sqlite3.connect(app.AUTH_DB)
        self.assertIsNone(conn.execute("SELECT 1 FROM api_keys WHERE id=?", (deleted_id,)).fetchone())
        conn.close()
        with self.assertRaises(HTTPException) as ctx:
            app.api_key_revoke(deleted_id, self.session_user)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_init_auth_db_purges_legacy_revoked_key_rows(self):
        result = app.api_key_create(app.APIKeyCreateRequest(name="legacy"), self.session_user)
        conn = sqlite3.connect(app.AUTH_DB)
        conn.execute("UPDATE api_keys SET revoked_at='2026-08-07 00:00:00' WHERE id=?", (result["data"]["id"],))
        conn.commit()
        conn.close()

        app._init_auth_db()

        conn = sqlite3.connect(app.AUTH_DB)
        self.assertIsNone(conn.execute("SELECT 1 FROM api_keys WHERE id=?", (result["data"]["id"],)).fetchone())
        conn.close()

    def test_idempotency_replays_same_response_and_rejects_body_mismatch(self):
        response = {"job_id": "job-1", "seed": 42}
        self.assertIsNone(
            app._claim_idempotency_response("u1", "request-1", "hash-a", "job-1", response)
        )
        self.assertEqual(app._load_idempotency_response("u1", "request-1", "hash-a"), response)
        with self.assertRaises(HTTPException) as ctx:
            app._load_idempotency_response("u1", "request-1", "hash-b")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_generate_replays_idempotent_job_without_enqueueing_twice(self):
        result = app.api_key_create(app.APIKeyCreateRequest(name="agent"), self.session_user)
        principal = app.get_current_user(
            SimpleNamespace(
                headers={
                    "Authorization": f"Bearer {result['key']}",
                    "Idempotency-Key": "",
                },
                url=SimpleNamespace(path="/api/generate"),
                method="POST",
            )
        )
        with tempfile.TemporaryDirectory() as td:
            workflow_path = os.path.join(td, "wf.json")
            with open(workflow_path, "w", encoding="utf-8") as handle:
                handle.write('{"1": {"class_type": "SaveImage", "inputs": {}}}')

            old_jobs = app.jobs
            old_queue = app._job_queue
            queued = []

            class FakeQueue:
                def put_nowait(self, item):
                    queued.append(item)

            app.jobs = {}
            app._job_queue = FakeQueue()
            request = SimpleNamespace(
                headers={
                    "Authorization": f"Bearer {result['key']}",
                    "Idempotency-Key": "business-request-1",
                },
                url=SimpleNamespace(path="/api/generate"),
                method="POST",
            )
            try:
                with mock.patch.object(app, "_load_wf_meta", return_value={"wf.json": {}}), \
                        mock.patch.object(app, "_resolve_workflow", return_value=workflow_path), \
                        mock.patch.object(app, "_can_view_workflow", return_value=True), \
                        mock.patch.object(app, "validate_api_prompt", return_value=[]), \
                        mock.patch.object(app, "save_jobs"), \
                        mock.patch.object(app, "add_log"):
                    first = app.api_generate(
                        app.GenerateRequest(workflow="wf.json", fields={}, seed=123),
                        bg=SimpleNamespace(),
                        request=request,
                        current_user=principal,
                    )
                    second = app.api_generate(
                        app.GenerateRequest(workflow="wf.json", fields={}, seed=123),
                        bg=SimpleNamespace(),
                        request=request,
                        current_user=principal,
                    )
            finally:
                app.jobs = old_jobs
                app._job_queue = old_queue

        self.assertEqual(first["job_id"], second["job_id"])
        self.assertEqual(len(queued), 1)

    def test_api_key_rate_limit_returns_retry_after(self):
        result = app.api_key_create(app.APIKeyCreateRequest(name="agent"), self.session_user)
        principal = app.get_current_user(self._request(result["key"]))
        old_limit = app._API_KEY_GENERATE_RATE_LIMIT
        try:
            app._API_KEY_GENERATE_RATE_LIMIT = 1
            app._check_api_key_rate_limit(principal, "generate")
            with self.assertRaises(HTTPException) as ctx:
                app._check_api_key_rate_limit(principal, "generate")
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertIn("Retry-After", ctx.exception.headers)
        finally:
            app._API_KEY_GENERATE_RATE_LIMIT = old_limit

    def test_agent_bootstrap_exchanges_once_and_preserves_user_binding(self):
        parent = app.api_key_create(app.APIKeyCreateRequest(name="parent"), self.session_user)
        request = SimpleNamespace(
            base_url="https://imdjj.cn/",
            headers={
                "origin": "https://imdjj.cn:1313",
                "referer": "https://imdjj.cn:1313/comfy/",
            },
        )
        connection = app.agent_connection_create(
            app.AgentConnectionCreateRequest(api_key_id=parent["data"]["id"], name="openclaw"),
            request,
            self.session_user,
        )
        parsed_url = urlsplit(connection["connect_url"])
        self.assertEqual(parsed_url.scheme, "https")
        self.assertEqual(parsed_url.netloc, "imdjj.cn:1313")
        self.assertEqual(parsed_url.path, "/comfy/agent")
        self.assertTrue(parsed_url.fragment.startswith("ezb_"))
        self.assertNotIn("ezk_live_", connection["connect_url"])
        bootstrap = parsed_url.fragment

        exchanged = app.agent_exchange(
            app.AgentExchangeRequest(bootstrap_token=bootstrap, agent_name="openclaw-prod")
        )
        agent_key = exchanged["agent_key"]
        self.assertTrue(agent_key.startswith(app.AGENT_KEY_PREFIX))
        self.assertEqual(exchanged["data"]["name"], "openclaw-prod")

        principal = app.get_current_user(self._request(agent_key, "/api/jobs"))
        self.assertEqual(principal["sub"], "u1")
        self.assertEqual(principal["auth_type"], "agent_key")
        self.assertEqual(principal["agent_connection_id"], connection["data"]["id"])
        self.assertIn("workflow:run", principal["scopes"])

        with self.assertRaises(HTTPException) as ctx:
            app.agent_exchange(app.AgentExchangeRequest(bootstrap_token=bootstrap))
        self.assertEqual(ctx.exception.status_code, 401)

        conn = sqlite3.connect(app.AUTH_DB)
        stored = conn.execute(
            "SELECT agent_key_hash, bootstrap_hash, user_id FROM agent_connections WHERE id=?",
            (connection["data"]["id"],),
        ).fetchone()
        conn.close()
        self.assertNotEqual(stored[0], agent_key)
        self.assertIsNone(stored[1])
        self.assertEqual(stored[2], "u1")

    def test_public_base_url_preserves_proxy_port_and_prefix(self):
        request = SimpleNamespace(
            base_url="https://imdjj.cn/comfy/",
            headers={"origin": "https://imdjj.cn:1313"},
        )
        self.assertEqual(
            app._public_base_url(request),
            "https://imdjj.cn:1313/comfy",
        )
        forwarded_request = SimpleNamespace(
            base_url="http://127.0.0.1:18000/",
            headers={
                "origin": "https://imdjj.cn:1313",
                "referer": "https://imdjj.cn:1313/comfy/",
                "x-forwarded-prefix": "/comfy",
            },
        )
        self.assertEqual(
            app._public_base_url(forwarded_request),
            "https://imdjj.cn:1313/comfy",
        )

    def test_agent_key_requires_scope_and_parent_deletion_invalidates_it(self):
        parent = app.api_key_create(app.APIKeyCreateRequest(name="parent"), self.session_user)
        connection = app.agent_connection_create(
            app.AgentConnectionCreateRequest(api_key_id=parent["data"]["id"]),
            SimpleNamespace(base_url="https://example.test/"),
            self.session_user,
        )
        bootstrap = connection["connect_url"].split("#", 1)[1]
        agent_key = app.agent_exchange(app.AgentExchangeRequest(bootstrap_token=bootstrap))["agent_key"]

        with self.assertRaises(HTTPException) as ctx:
            app.get_current_user(self._request(agent_key, "/api/status"))
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail["code"], "insufficient_scope")

        app.api_key_revoke(parent["data"]["id"], self.session_user)
        with self.assertRaises(HTTPException) as ctx:
            app.get_current_user(self._request(agent_key, "/api/jobs"))
        self.assertEqual(ctx.exception.status_code, 401)

        conn = sqlite3.connect(app.AUTH_DB)
        self.assertIsNone(
            conn.execute(
                "SELECT 1 FROM agent_connections WHERE id=?",
                (connection["data"]["id"],),
            ).fetchone()
        )
        conn.close()

    def test_agent_connection_delete_invalidates_agent_key(self):
        parent = app.api_key_create(app.APIKeyCreateRequest(name="parent"), self.session_user)
        connection = app.agent_connection_create(
            app.AgentConnectionCreateRequest(api_key_id=parent["data"]["id"]),
            SimpleNamespace(base_url="https://example.test/"),
            self.session_user,
        )
        bootstrap = connection["connect_url"].split("#", 1)[1]
        agent_key = app.agent_exchange(app.AgentExchangeRequest(bootstrap_token=bootstrap))["agent_key"]

        deleted = app.agent_connection_delete(connection["data"]["id"], self.session_user)
        self.assertTrue(deleted["deleted"])
        with self.assertRaises(HTTPException) as ctx:
            app.get_current_user(self._request(agent_key, "/api/jobs"))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_agent_skill_endpoint_returns_current_skill_without_secret(self):
        result = app.api_key_agent_skill(self.session_user)
        self.assertTrue(result["ok"])
        self.assertEqual(result["skill_name"], "ez-comfyui-agent-api")
        self.assertEqual(result["filename"], "SKILL.md")
        self.assertEqual(result["url"], "/agent")
        self.assertIn("GET /api/workflows", result["content"])
        self.assertNotIn("alice", result["content"])

    def test_agent_skill_markdown_url_is_readable_without_account_content_wrapper(self):
        response = app.api_key_agent_skill_raw()
        self.assertEqual(response.media_type, "text/markdown")
        self.assertIn("EZ ComfyUI Agent API", response.body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
