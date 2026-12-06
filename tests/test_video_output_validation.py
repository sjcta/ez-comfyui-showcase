import json
import tempfile
import unittest
from unittest.mock import patch

from modules.video_output_validation import VideoOutputValidationError, validate_video_output


class VideoOutputValidationTests(unittest.TestCase):
    def _run(self, *, yavg, ymax, max_volume="-14.0"):
        def fake_run(command, **_kwargs):
            if command[0].endswith("ffprobe"):
                return type("Result", (), {
                    "returncode": 0,
                    "stdout": json.dumps({
                        "format": {"duration": "5.0"},
                        "streams": [
                            {"codec_type": "video", "width": 640, "height": 1152},
                            {"codec_type": "audio"},
                        ],
                    }),
                    "stderr": "",
                })()
            if "volumedetect" in command:
                return type("Result", (), {
                    "returncode": 0,
                    "stdout": "",
                    "stderr": f"max_volume: {max_volume} dB\n",
                })()
            lines = []
            for low, avg, high in zip(yavg, yavg, ymax):
                lines.extend([
                    f"lavfi.signalstats.YMIN={low}",
                    f"lavfi.signalstats.YAVG={avg}",
                    f"lavfi.signalstats.YMAX={high}",
                ])
            return type("Result", (), {
                "returncode": 0,
                "stdout": "\n".join(lines),
                "stderr": "",
            })()

        with tempfile.NamedTemporaryFile(suffix=".mp4") as handle:
            with patch("modules.video_output_validation._tool", side_effect=lambda name: f"/usr/bin/{name}"), \
                 patch("modules.video_output_validation.subprocess.run", side_effect=fake_run):
                return validate_video_output(handle.name)

    def test_accepts_non_black_video_with_audio(self):
        report = self._run(yavg=[80.0, 120.0], ymax=[180.0, 220.0])
        self.assertEqual(report["audio_max_volume_db"], -14.0)

    def test_rejects_black_video(self):
        with self.assertRaisesRegex(VideoOutputValidationError, "全黑"):
            self._run(yavg=[16.0, 16.0], ymax=[16.0, 16.0])

    def test_rejects_silent_audio(self):
        with self.assertRaisesRegex(VideoOutputValidationError, "全静音"):
            self._run(yavg=[80.0], ymax=[180.0], max_volume="-91.0")


if __name__ == "__main__":
    unittest.main()
