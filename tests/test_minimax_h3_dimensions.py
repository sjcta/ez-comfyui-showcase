from pathlib import Path
import json
import unittest

import app


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    "i2v_minimax_h3_spectrum_int8_nvfp4.json",
    "i2v_minimax_h3_turbo_4step_dual_clock_int8.json",
)
ALL_H3_CONFIGS = (
    "i2v_minimax_h3_spectrum_int8_nvfp4.json",
    "i2v_minimax_h3_turbo_4step_dual_clock_int8.json",
    "i2v_minimax_h3_turbo_4step_ref2va_dual_clock_int8.json",
    "i2v_minimax_h3_uncen_int8_convrot.json",
    "i2v_minimax_h3_uncen_te_speed_int8_convrot.json",
    "mmx_h3_triple_accel_tir2v.json",
)


class MiniMaxH3DimensionTests(unittest.TestCase):
    def _workflow(self, filename: str) -> dict:
        path = ROOT / "data/workflows/DGX Spark" / filename
        return json.loads(path.read_text())

    def _config(self, filename: str) -> dict:
        path = ROOT / "data/wf_configs" / filename
        return json.loads(path.read_text())

    def test_all_h3_cards_expose_four_quality_tiers(self):
        for filename in ALL_H3_CONFIGS:
            quality_fields = [
                item for item in self._config(filename)["fields"]
                if item.get("type") == "h3_resolution_quality"
            ]
            self.assertEqual(len(quality_fields), 1, filename)
            self.assertEqual(
                quality_fields[0]["options"],
                ["0.4MP", "0.7MP", "1MP", "2MP"],
                filename,
            )

    def test_cards_expose_optional_image_video_audio_and_four_quality_tiers(self):
        for filename in WORKFLOWS:
            fields = {item["key"]: item for item in self._config(filename)["fields"]}
            self.assertEqual(fields["20::__multi_reference_images"]["min"], 0)
            if "turbo_4step" in filename:
                self.assertEqual(fields["20::__multi_reference_images"]["max"], 1)
                self.assertNotIn("20::__reference_video", fields)
                self.assertNotIn("20::__reference_audio", fields)
            else:
                self.assertEqual(fields["20::__multi_reference_images"]["max"], 5)
                self.assertEqual(fields["20::__reference_video"]["type"], "video")
                self.assertFalse(fields["20::__reference_video"]["required"])
                self.assertEqual(fields["20::__reference_audio"]["type"], "audio")
                self.assertFalse(fields["20::__reference_audio"]["required"])
            quality = fields["20::__h3_resolution_quality"]
            self.assertEqual(quality["type"], "h3_resolution_quality")
            self.assertEqual(quality["value"], "0.4MP")
            self.assertEqual(quality["options"], ["0.4MP", "0.7MP", "1MP", "2MP"])

    def test_standard_and_te_speed_default_to_official_04mp_buckets(self):
        cases = (
            ((432, 768), (480, 864)),
            ((528, 704), (576, 736)),
            ((640, 640), (640, 640)),
            ((704, 528), (736, 576)),
            ((864, 480), (864, 480)),
        )
        for filename in WORKFLOWS:
            for submitted, expected in cases:
                with self.subTest(workflow=filename, submitted=submitted):
                    workflow = self._workflow(filename)
                    fields = {
                        "20::width": submitted[0],
                        "20::height": submitted[1],
                    }
                    size = app._sync_minimax_h3_dimensions(filename, workflow, fields)
                    self.assertEqual(size, expected)
                    self.assertEqual(fields["20::width"], expected[0])
                    self.assertEqual(fields["20::height"], expected[1])
                    self.assertEqual(fields["__h3_resolution_quality"], "0.4MP")
                    self.assertEqual(workflow["20"]["inputs"]["width"], expected[0])
                    self.assertEqual(workflow["20"]["inputs"]["height"], expected[1])
                    if "turbo_4step" in filename:
                        self.assertEqual(workflow["11"]["inputs"]["width"], expected[0])
                        self.assertEqual(workflow["11"]["inputs"]["height"], expected[1])

    def test_selected_quality_uses_matching_official_bucket(self):
        quality_cases = {
            "0.7MP": (
                ((480, 864), (640, 1120)),
                ((576, 736), (736, 960)),
                ((640, 640), (832, 832)),
                ((736, 576), (960, 736)),
                ((864, 480), (1120, 640)),
            ),
            "1MP": (
                ((480, 864), (768, 1376)),
                ((576, 736), (896, 1184)),
                ((640, 640), (1024, 1024)),
                ((736, 576), (1184, 896)),
                ((864, 480), (1376, 768)),
            ),
            "2MP": (
                ((480, 864), (1088, 1920)),
                ((576, 736), (1248, 1664)),
                ((640, 640), (1440, 1440)),
                ((736, 576), (1664, 1248)),
                ((864, 480), (1920, 1088)),
            ),
        }
        for filename in WORKFLOWS:
            for quality, cases in quality_cases.items():
                for submitted, expected in cases:
                    with self.subTest(workflow=filename, quality=quality, submitted=submitted):
                        workflow = self._workflow(filename)
                        fields = {
                            "20::width": submitted[0],
                            "20::height": submitted[1],
                            "20::__h3_resolution_quality": quality,
                        }
                        size = app._sync_minimax_h3_dimensions(filename, workflow, fields)
                        self.assertEqual(size, expected)
                        self.assertEqual(fields["20::width"], expected[0])
                        self.assertEqual(fields["20::height"], expected[1])
                        self.assertEqual(fields["__h3_resolution_quality"], quality)

    def test_quality_alias_is_normalized(self):
        workflow = self._workflow(WORKFLOWS[0])
        fields = {
            "20::width": 864,
            "20::height": 480,
            "20::__h3_resolution_quality": "2m",
        }

        self.assertEqual(
            app._sync_minimax_h3_dimensions(WORKFLOWS[0], workflow, fields),
            (1920, 1088),
        )
        self.assertEqual(fields["__h3_resolution_quality"], "2MP")

    def test_07mp_quality_alias_is_normalized(self):
        workflow = self._workflow(WORKFLOWS[0])
        fields = {
            "20::width": 864,
            "20::height": 480,
            "20::__h3_resolution_quality": "0.7m",
        }

        self.assertEqual(
            app._sync_minimax_h3_dimensions(WORKFLOWS[0], workflow, fields),
            (1120, 640),
        )
        self.assertEqual(fields["__h3_resolution_quality"], "0.7MP")

    def test_non_h3_workflow_is_untouched(self):
        workflow = {"1": {"class_type": "EmptyLatentImage", "inputs": {"width": 432, "height": 768}}}
        fields = {"1::width": 432, "1::height": 768}

        self.assertEqual(app._sync_minimax_h3_dimensions("other.json", workflow, fields), (0, 0))
        self.assertEqual(fields, {"1::width": 432, "1::height": 768})


if __name__ == "__main__":
    unittest.main()
