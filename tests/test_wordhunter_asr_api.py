import io
import json
import unittest
import wave
from unittest import mock

from fastapi import UploadFile

import app


class _Client:
    host = "203.0.113.10"


class _Request:
    client = _Client()

    def __init__(self, origin: str = "https://imdjj.cn:1313", forwarded_for: str = ""):
        self.headers = {"origin": origin}
        if forwarded_for:
            self.headers["x-forwarded-for"] = forwarded_for


class WordHunterAsrApiTests(unittest.TestCase):
    def setUp(self):
        app._wordhunter_asr_attempts.clear()

    def _upload(self, content: bytes = b"audio"):
        return UploadFile(io.BytesIO(content), filename="pronunciation.webm")

    def _wav_bytes(self, seconds: float, sample_rate: int = 16000):
        frames = int(seconds * sample_rate)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(b"\0\0" * frames)
        return buf.getvalue()

    def test_public_wordhunter_asr_returns_transcript_with_cors(self):
        request = _Request()
        with mock.patch.object(app, "_normalize_uploaded_audio_content", return_value=self._wav_bytes(1.2)), \
             mock.patch.object(
                 app,
                 "_transcribe_audio_bytes",
                 return_value={
                     "ok": True,
                     "text": "apple",
                     "language": "en",
                     "duration": 134217.7279,
                     "elapsed": 0.08,
                     "provider": "funasr",
                     "model": "sensevoice",
                 },
             ):
            response = app.asyncio.run(
                app.api_wordhunter_speech_transcribe(request, self._upload(), target="apple")
            )

        payload = json.loads(response.body.decode("utf-8"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["transcript"], "apple")
        self.assertEqual(payload["target"], "apple")
        self.assertAlmostEqual(payload["duration"], 1.2)
        self.assertEqual(response.headers["access-control-allow-origin"], "https://imdjj.cn:1313")

    def test_wordhunter_asr_rejects_audio_by_local_pcm_duration(self):
        request = _Request()
        with mock.patch.object(app, "_normalize_uploaded_audio_content", return_value=self._wav_bytes(9.0)), \
             mock.patch.object(app, "_transcribe_audio_bytes") as transcribe:
            response = app.asyncio.run(
                app.api_wordhunter_speech_transcribe(request, self._upload(), target="apple")
            )

        payload = json.loads(response.body.decode("utf-8"))
        self.assertEqual(response.status_code, 413)
        self.assertFalse(payload["ok"])
        transcribe.assert_not_called()

    def test_wordhunter_asr_rejects_over_limit_rate(self):
        old_limit = app.WORDHUNTER_ASR_RATE_LIMIT_MAX
        try:
            app.WORDHUNTER_ASR_RATE_LIMIT_MAX = 1
            request = _Request(forwarded_for="198.51.100.20")
            app._check_wordhunter_asr_rate_limit(request)
            with self.assertRaises(app.HTTPException) as ctx:
                app._check_wordhunter_asr_rate_limit(request)
        finally:
            app.WORDHUNTER_ASR_RATE_LIMIT_MAX = old_limit

        self.assertEqual(ctx.exception.status_code, 429)

    def test_wordhunter_asr_options_allows_configured_origin(self):
        response = app.asyncio.run(app.api_wordhunter_speech_transcribe_options(_Request()))

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["access-control-allow-origin"], "https://imdjj.cn:1313")
        self.assertIn("POST", response.headers["access-control-allow-methods"])


if __name__ == "__main__":
    unittest.main()
