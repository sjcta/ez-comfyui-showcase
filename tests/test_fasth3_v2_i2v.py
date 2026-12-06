import json
import unittest
from pathlib import Path

import app
from modules.minimax_h3_workflow import apply_h3_duration_to_frames
from modules.multi_reference_workflow import finalize_minimax_h3_ez_director


NAME = "mmx-h3-fasth3-v2-i2v-8step.json"
ROOT = Path(__file__).resolve().parents[1]


class FastH3V2I2VTests(unittest.TestCase):
    def setUp(self):
        self.wf = json.loads((ROOT / "data/workflows/DGX Spark" / NAME).read_text())

    def test_first_frame_survives_preparation_with_shared_director_image(self):
        fields = {"17::image": "uploaded.png", "7::width": 480,
                  "7::height": 864, "7::__duration_seconds": "10"}
        app._sync_minimax_h3_dimensions(NAME, self.wf, fields)
        apply_h3_duration_to_frames(self.wf, fields, NAME)
        finalize_minimax_h3_ez_director(self.wf, fields, NAME)
        h3 = self.wf["7"]["inputs"]
        director = self.wf["600"]["inputs"]
        self.assertEqual(h3["first_frame"], director["image_1"])
        self.assertEqual(h3["prompt"], ["600", 0])
        self.assertEqual(h3["length"], 243)
        self.assertEqual(director["duration"], 10)
        self.assertEqual(director["task_mode"], "I2VA")
        self.assertEqual(self.wf["18"]["inputs"]["width"], h3["width"])
        self.assertEqual(self.wf["18"]["inputs"]["height"], h3["height"])
        hint = app._detect_minimax_h3_endpoint_hint(NAME, self.wf, fields)
        self.assertEqual(hint["mode"], "I2VA")
        self.assertEqual(hint["reference_count"], 1)

        reloaded = json.loads((ROOT / "data/workflows/DGX Spark" / NAME).read_text())
        for key, value in fields.items():
            node_id, field = key.split("::", 1) if "::" in key else ("", "")
            if node_id in reloaded and not field.startswith("__"):
                reloaded[node_id]["inputs"][field] = value
        finalize_minimax_h3_ez_director(reloaded, fields, NAME)
        self.assertEqual(reloaded["18"]["inputs"]["width"], h3["width"])
        self.assertEqual(reloaded["18"]["inputs"]["height"], h3["height"])

    def test_missing_first_frame_runs_as_text_to_video(self):
        fields = {"17::image": "", "7::__h3_mode": "auto", "7::__duration_seconds": "5"}
        finalize_minimax_h3_ez_director(self.wf, fields, NAME)
        self.assertEqual(self.wf["600"]["inputs"]["task_mode"], "T2VA")
        self.assertNotIn("first_frame", self.wf["7"]["inputs"])
        self.assertNotIn("image_1", self.wf["600"]["inputs"])
        self.assertNotIn("17", self.wf)
        self.assertNotIn("18", self.wf)

    def test_disconnected_image_does_not_become_first_frame(self):
        self.wf["18"]["inputs"]["image"] = ["18", 0]
        self.assertFalse(app._h3_loadimage_is_first_frame(self.wf, "17"))

    def test_t2v_old_form_cannot_bypass_director(self):
        name = "mmx-h3-fasth3-v2-8step.json"
        wf = json.loads((ROOT / "data/workflows/DGX Spark" / name).read_text())
        fields = {"7::prompt": "用户旧页面的创作要求", "7::__duration_seconds": "10"}
        wf["7"]["inputs"]["prompt"] = fields["7::prompt"]
        apply_h3_duration_to_frames(wf, fields, name)
        finalize_minimax_h3_ez_director(wf, fields, name)
        self.assertEqual(wf["7"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(wf["600"]["inputs"]["creative_brief"], "用户旧页面的创作要求")
        self.assertEqual(wf["600"]["inputs"]["task_mode"], "T2VA")
        self.assertEqual(wf["600"]["inputs"]["duration"], 10)
        self.assertEqual(wf["7"]["inputs"]["length"], 243)
        self.assertNotIn("7::prompt", fields)
        self.assertNotIn("image_1", wf["600"]["inputs"])

    def test_t2v_new_brief_wins_over_legacy_history_field(self):
        name = "mmx-h3-fasth3-v2-8step.json"
        wf = json.loads((ROOT / "data/workflows/DGX Spark" / name).read_text())
        fields = {"600::creative_brief": "最新要求", "7::prompt": "旧要求"}
        finalize_minimax_h3_ez_director(wf, fields, name)
        self.assertEqual(wf["600"]["inputs"]["creative_brief"], "最新要求")


if __name__ == "__main__":
    unittest.main()
