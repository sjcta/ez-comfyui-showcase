import base64
import io
import json
import tempfile
import unittest
import urllib.error

from PIL import Image

from modules import llm_client


class LlmClientTests(unittest.TestCase):
    def test_image_to_data_url_normalizes_webp_for_vision_llm(self):
        with tempfile.NamedTemporaryFile(suffix=".webp") as source:
            Image.new("RGB", (8, 6), (240, 80, 40)).save(source.name, format="WEBP")

            data_url = llm_client.image_to_data_url(source.name)

        self.assertTrue(data_url.startswith("data:image/png;base64,"))
        image_bytes = base64.b64decode(data_url.split(",", 1)[1])
        with Image.open(io.BytesIO(image_bytes)) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (8, 6))

    def test_image_to_data_url_downsizes_large_images_for_vision_llm(self):
        with tempfile.NamedTemporaryFile(suffix=".png") as source:
            Image.new("RGB", (4500, 6000), (40, 80, 120)).save(source.name, format="PNG")

            data_url = llm_client.image_to_data_url(source.name)

        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))
        image_bytes = base64.b64decode(data_url.split(",", 1)[1])
        with Image.open(io.BytesIO(image_bytes)) as image:
            self.assertLessEqual(max(image.size), llm_client.VISION_IMAGE_MAX_SIDE)
        self.assertLessEqual(len(image_bytes), llm_client.VISION_IMAGE_MAX_BYTES)

    def test_chat_completion_retries_when_json_object_response_format_is_rejected(self):
        calls = []
        old_urlopen = llm_client.urllib.request.urlopen
        try:
            def fake_urlopen(req, timeout=0):
                payload = json.loads(req.data.decode("utf-8"))
                calls.append(payload)
                if len(calls) == 1:
                    body = json.dumps(
                        {"error": "'response_format.type' must be 'json_schema' or 'text'"},
                        ensure_ascii=False,
                    ).encode("utf-8")
                    raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))
                return io.BytesIO(
                    json.dumps({"choices": [{"message": {"content": "{\"ok\": true}"}}]}).encode("utf-8")
                )

            llm_client.urllib.request.urlopen = fake_urlopen
            result = llm_client.chat_completion(
                [{"role": "user", "content": "Return JSON"}],
                base_url="http://llm",
                model="test-model",
                response_format={"type": "json_object"},
            )
        finally:
            llm_client.urllib.request.urlopen = old_urlopen

        self.assertEqual(result["choices"][0]["message"]["content"], "{\"ok\": true}")
        self.assertEqual(calls[0]["response_format"], {"type": "json_object"})
        self.assertNotIn("response_format", calls[1])

    def test_chat_completion_reports_in_flight_request(self):
        old_urlopen = llm_client.urllib.request.urlopen
        observed = []
        try:
            def fake_urlopen(req, timeout=0):
                observed.append(llm_client.llm_activity_snapshot())
                return io.BytesIO(
                    json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
                )

            llm_client.urllib.request.urlopen = fake_urlopen
            result = llm_client.chat_completion(
                [{"role": "user", "content": "Reply with ok"}],
                base_url="http://llm",
                model="test-model",
            )
        finally:
            llm_client.urllib.request.urlopen = old_urlopen

        self.assertEqual(result["choices"][0]["message"]["content"], "ok")
        self.assertEqual(observed, [{"active": True, "active_requests": 1}])
        self.assertEqual(llm_client.llm_activity_snapshot(), {"active": False, "active_requests": 0})

    def test_chat_completion_explains_context_limit_errors(self):
        old_urlopen = llm_client.urllib.request.urlopen
        try:
            def fake_urlopen(req, timeout=0):
                body = json.dumps({
                    "error": "request (65827 tokens) exceeds the available context size (65536 tokens)"
                }).encode("utf-8")
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))

            llm_client.urllib.request.urlopen = fake_urlopen
            with self.assertRaisesRegex(llm_client.LLMClientError, "context limit exceeded"):
                llm_client.chat_completion(
                    [{"role": "user", "content": "too long"}],
                    base_url="http://llm",
                    model="test-model",
                )
        finally:
            llm_client.urllib.request.urlopen = old_urlopen


if __name__ == "__main__":
    unittest.main()
