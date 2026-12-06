import json
from unittest import mock
import app
import unittest
from pathlib import Path

from modules.instance_picker import strict_preferred_instance_name
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx_h3_ltx25_upscale.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME


class MmxH3Ltx25UpscaleWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        cls.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    def test_is_valid_api_prompt(self):
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_matches_reference_api_topology_without_example_compare_branch(self):
        classes = {node["class_type"] for node in self.workflow.values()}
        for class_type in (
            "LoadVideo",
            "GetVideoComponents",
            "LTXVLatentUpsampler",
            "LTXAddVideoICLoRAGuide",
            "LTXVCropGuides",
            "SamplerCustomAdvanced",
            "CreateVideo",
            "SaveVideo",
        ):
            self.assertIn(class_type, classes)
        self.assertNotIn("VHS_LoadVideo", classes)
        self.assertNotIn("ImageConcatMulti", classes)
        self.assertNotIn("VHS_VideoCombine", classes)
        self.assertEqual(self.workflow["6"]["inputs"]["pixels"], ["8", 0])
        self.assertEqual(self.workflow["36"]["inputs"]["samples"], ["6", 0])
        self.assertEqual(self.workflow["53"]["inputs"]["latent"], ["36", 0])
        self.assertEqual(self.workflow["53"]["inputs"]["image"], ["8", 0])
        self.assertEqual(self.workflow["40"]["inputs"]["video_latent"], ["53", 2])
        self.assertEqual(self.workflow["69"]["inputs"]["latent"], ["37", 0])

    def test_preserves_source_audio_and_frame_rate(self):
        self.assertEqual(self.workflow["44"]["inputs"]["audio"], ["8", 1])
        self.assertEqual(self.workflow["44"]["inputs"]["fps"], ["8", 2])
        self.assertEqual(self.workflow["45"]["inputs"]["video"], ["44", 0])

    def test_uses_deployed_ltx25_model_contract(self):
        self.assertEqual(
            self.workflow["1"]["inputs"]["unet_name"],
            "ltx-2.5-22b-distilled-transformer-nvfp4-comfy.safetensors",
        )
        self.assertEqual(
            self.workflow["4"]["inputs"]["clip_name"],
            "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
        )
        self.assertEqual(
            self.workflow["57"]["inputs"]["lora_name"],
            "ltx-2.3-22b-ic-lora-ingredients-0.9.safetensors",
        )
        self.assertEqual(self.workflow["52"]["inputs"]["steps"], 3)
        self.assertEqual(self.workflow["52"]["inputs"]["denoise"], 0.25)
        self.assertEqual(self.workflow["59"]["inputs"]["cfg"], 1)

    def test_config_exposes_video_and_locks_runtime_models(self):
        self.assertEqual(self.config["workflow"], WORKFLOW_NAME)
        fields = {field["key"]: field for field in self.config["fields"]}
        self.assertEqual(fields["7::file"]["type"], "video")
        self.assertTrue(fields["7::file"]["visible"])
        self.assertTrue(fields["46::text"]["visible"])
        self.assertFalse(fields["1::unet_name"]["visible"])
        self.assertFalse(fields["4::clip_name"]["visible"])
        self.assertFalse(fields["57::lora_name"]["visible"])

    def test_strictly_routes_to_ltx25_lane(self):
        self.assertEqual(strict_preferred_instance_name(WORKFLOW_NAME), "LTX25")

    def test_registered_in_metadata(self):
        meta = json.loads((ROOT / "data" / "wf_meta.json").read_text(encoding="utf-8"))
        self.assertIn(WORKFLOW_NAME, meta)
        self.assertTrue(meta[WORKFLOW_NAME]["shared"])
        # NEW is a time-limited badge, not a permanent registration flag.
        entry = dict(meta[WORKFLOW_NAME])
        self.assertTrue(entry["new_since"])
        with mock.patch.object(app, "_workflow_update_mtime", return_value=0):
            registered = app._workflow_timestamp(entry["new_since"])
            with mock.patch.object(app.time, "time", return_value=registered + 1):
                self.assertTrue(app._workflow_is_new(WORKFLOW_NAME, entry))
            with mock.patch.object(app.time, "time", return_value=registered + app.WORKFLOW_NEW_WINDOW_SECONDS + 1):
                self.assertFalse(app._workflow_is_new(WORKFLOW_NAME, entry))


if __name__ == "__main__":
    unittest.main()
