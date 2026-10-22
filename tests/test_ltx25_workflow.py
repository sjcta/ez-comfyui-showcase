import json
import copy
import unittest
from pathlib import Path

from modules.instance_picker import strict_preferred_instance_name
from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "t2v_ltx25_distilled_nvfp4.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME


class LTX25WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        cls.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    def test_is_valid_api_prompt(self):
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_uses_blackwell_nvfp4_and_official_int8_encoder(self):
        self.assertEqual(
            self.workflow["405:384"]["inputs"]["unet_name"],
            "ltx-2.5-22b-distilled-transformer-nvfp4-comfy.safetensors",
        )
        self.assertEqual(
            self.workflow["405:387"]["inputs"]["clip_name"],
            "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
        )

    def test_preserves_distilled_schedule_native_audio_and_upscale(self):
        self.assertEqual(
            self.workflow["405:404"]["inputs"]["sigmas"],
            "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0",
        )
        self.assertEqual(self.workflow["405:388"]["inputs"]["video_cfg"], 1)
        self.assertEqual(self.workflow["405:388"]["inputs"]["audio_cfg"], 1)
        self.assertEqual(self.workflow["405:358"]["class_type"], "LTXVAudioVAEDecode")
        self.assertEqual(self.workflow["405:348"]["class_type"], "LTXVLatentUpsampler")

    def test_prompt_enhancer_branch_is_not_required(self):
        classes = {node["class_type"] for node in self.workflow.values()}
        self.assertNotIn("TextGenerateLTX2Prompt", classes)
        clip_loaders = [node for node in self.workflow.values() if node["class_type"] == "CLIPLoader"]
        self.assertEqual(len(clip_loaders), 1)

    def test_config_exposes_simple_user_inputs_and_locks_models(self):
        self.assertEqual(self.config["workflow"], WORKFLOW_NAME)
        fields = {field["key"]: field for field in self.config["fields"]}
        self.assertTrue(fields["405:376::value"]["visible"])
        self.assertTrue(fields["409::aspect_ratio"]["visible"])
        self.assertTrue(fields["405:362::value"]["visible"])
        self.assertFalse(fields["405:384::unet_name"]["visible"])
        self.assertFalse(fields["405:387::clip_name"]["visible"])
        self.assertEqual(fields["405:361::value"]["value"], 24)
        refs = fields["405:376::__multi_reference_images"]
        self.assertEqual((refs["min"], refs["max"]), (0, 5))
        self.assertIn("0 张为文生视频", refs["hint"])

    def test_generic_unified_media_uses_workflow_specific_mode_hint(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text(encoding="utf-8")
        self.assertIn("config.multiField && config.multiField.hint", generate_js)

    def _apply_refs(self, refs, duration=5):
        workflow = copy.deepcopy(self.workflow)
        fields = {
            "405:376::__multi_reference_images": json.dumps(refs, ensure_ascii=False),
            "405:362::value": duration,
            "405:361::value": 24,
        }
        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
        self.assertEqual(validate_api_prompt(workflow), [])
        return workflow, fields

    def test_no_reference_keeps_text_to_video_graph(self):
        workflow, fields = self._apply_refs([])
        self.assertEqual(fields["__ltx25_video_mode"], "t2v")
        self.assertFalse(any(node["class_type"] == "LTXVAddGuide" for node in workflow.values()))
        self.assertEqual(workflow["405:377"]["inputs"]["video_latent"], ["405:356", 0])
        self.assertEqual(workflow["405:340"]["inputs"]["video_latent"], ["405:348", 0])
        self.assertEqual(workflow["405:348"]["inputs"]["samples"], ["405:367", 0])
        self.assertEqual(workflow["405:374"]["inputs"]["samples"], ["405:369", 0])

    def test_one_reference_selects_first_frame_i2v(self):
        workflow, fields = self._apply_refs(["first.png"])
        self.assertEqual(fields["__ltx25_video_mode"], "i2v_first_frame")
        self.assertEqual(workflow["510"]["inputs"]["image"], "first.png")
        self.assertEqual(workflow["520"]["inputs"]["frame_idx"], 0)
        self.assertEqual(workflow["530"]["inputs"]["frame_idx"], 0)
        self.assertEqual(workflow["405:377"]["inputs"]["video_latent"], ["520", 2])
        self.assertEqual(workflow["405:340"]["inputs"]["video_latent"], ["530", 2])
        self.assertEqual(workflow["540"]["class_type"], "LTXVCropGuides")
        self.assertEqual(workflow["541"]["class_type"], "LTXVCropGuides")
        self.assertEqual(workflow["405:348"]["inputs"]["samples"], ["540", 2])
        self.assertEqual(workflow["405:374"]["inputs"]["samples"], ["541", 2])

    def test_two_references_select_first_last_frame_mode(self):
        workflow, fields = self._apply_refs(["first.png", "last.png"])
        self.assertEqual(fields["__ltx25_video_mode"], "flf2v")
        self.assertEqual([workflow[str(520 + i)]["inputs"]["frame_idx"] for i in range(2)], [0, -1])
        self.assertEqual([workflow[str(530 + i)]["inputs"]["frame_idx"] for i in range(2)], [0, -1])
        self.assertEqual(workflow["405:388"]["inputs"]["positive"], ["521", 0])
        self.assertEqual(workflow["405:391"]["inputs"]["positive"], ["531", 0])

    def test_three_to_five_references_are_evenly_distributed(self):
        workflow, fields = self._apply_refs(["a.png", "b.png", "c.png"], duration=5)
        self.assertEqual(fields["__ltx25_video_mode"], "multi_keyframe")
        self.assertEqual([workflow[str(520 + i)]["inputs"]["frame_idx"] for i in range(3)], [0, 60, -1])

        workflow, _ = self._apply_refs([f"{i}.png" for i in range(7)], duration=4)
        self.assertEqual([workflow[str(520 + i)]["inputs"]["frame_idx"] for i in range(5)], [0, 24, 48, 72, -1])
        self.assertNotIn("515", workflow)

    def test_strictly_routes_to_ltx25_lane(self):
        self.assertEqual(strict_preferred_instance_name(WORKFLOW_NAME), "LTX25")

    def test_registered_in_metadata(self):
        meta = json.loads((ROOT / "data" / "wf_meta.json").read_text(encoding="utf-8"))
        self.assertIn(WORKFLOW_NAME, meta)
        self.assertTrue(meta[WORKFLOW_NAME]["shared"])
        self.assertTrue(meta[WORKFLOW_NAME]["is_new"])


if __name__ == "__main__":
    unittest.main()
