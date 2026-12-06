import json
import unittest
from unittest import mock

import app


class _FakeResponse:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self._body


class ComfyUIHttpTest(unittest.TestCase):
    def test_post_accepts_empty_success_response(self):
        with mock.patch.object(app.urllib.request, "urlopen", return_value=_FakeResponse(b"")):
            self.assertEqual(
                app.comfyui_post(
                    "/free",
                    {"unload_models": True, "free_memory": True},
                    base_url="http://comfy",
                ),
                {},
            )

    def test_post_still_rejects_non_json_success_response(self):
        with mock.patch.object(app.urllib.request, "urlopen", return_value=_FakeResponse(b"not-json")):
            with self.assertRaises(json.JSONDecodeError):
                app.comfyui_post("/free", {}, base_url="http://comfy")


if __name__ == "__main__":
    unittest.main()
