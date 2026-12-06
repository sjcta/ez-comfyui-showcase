import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.stitch_minimax_h3_segments import _duration_and_audio


class StitchMiniMaxH3SegmentsTests(unittest.TestCase):
    def test_video_stream_is_the_master_clock_over_aac_padding(self):
        payload = {
            "format": {"duration": "10.144"},
            "streams": [
                {"codec_type": "video", "duration": "10.125"},
                {"codec_type": "audio", "duration": "10.144"},
            ],
        }
        with patch("scripts.stitch_minimax_h3_segments._probe", return_value=payload):
            self.assertEqual(_duration_and_audio(Path("segment.mp4")), (10.125, True))


if __name__ == "__main__":
    unittest.main()
