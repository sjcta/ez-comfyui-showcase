import json
import unittest
from pathlib import Path

from modules.instance_picker import strict_preferred_instance_name
from modules.multi_reference_workflow import (
    MULTI_REFERENCE_IMAGES_FIELD,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "i2v_minimax_h3_turbo_4step_dual_clock_int8.json"
REF2VA_WORKFLOW_NAME = "i2v_minimax_h3_turbo_4step_ref2va_dual_clock_int8.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class MiniMaxH3TurboWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = _load(ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME)
        self.config = _load(ROOT / "data/wf_configs" / WORKFLOW_NAME)

    def test_dual_clock_lora_graph_is_wired(self):
        self.assertEqual(self.workflow["1"]["inputs"]["unet_name"], "minimax_h3_fl2va_int8_convrot.safetensors")
        self.assertEqual(self.workflow["2"]["inputs"]["clip_name"], "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors")
        self.assertEqual(self.workflow["5"]["class_type"], "LoraLoaderBypassModelOnly")
        self.assertEqual(self.workflow["5"]["inputs"]["strength_model"], 1.0)
        self.assertEqual(self.workflow["32"]["class_type"], "MiniMaxH3DualClockEulerSampler")
        self.assertEqual(self.workflow["31"]["inputs"]["model"], ["5", 0])
        self.assertEqual(self.workflow["33"]["inputs"]["model"], ["5", 0])
        self.assertEqual(self.workflow["34"]["inputs"]["sampler"], ["32", 0])
        self.assertEqual(self.workflow["33"]["inputs"]["steps"], 4)
        self.assertEqual(self.workflow["11"]["class_type"], "ImageScale")
        self.assertEqual(self.workflow["20"]["inputs"]["first_frame"], ["11", 0])
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_optional_single_first_frame_and_text_only(self):
        fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["turbo.png"])}
        apply_multi_reference_image_mode_to_workflow(self.workflow, fields, WORKFLOW_NAME)
        self.assertEqual(self.workflow["20"]["inputs"]["first_frame"], ["11", 0])
        self.assertEqual(self.workflow["10"]["inputs"]["image"], "turbo.png")
        self.assertEqual(self.workflow["11"]["inputs"]["image"], ["10", 0])
        self.assertEqual(self.workflow["11"]["inputs"]["crop"], "center")
        self.assertEqual(
            (self.workflow["11"]["inputs"]["width"], self.workflow["11"]["inputs"]["height"]),
            (self.workflow["20"]["inputs"]["width"], self.workflow["20"]["inputs"]["height"]),
        )
        self.assertEqual(validate_api_prompt(self.workflow), [])

        text_only = _load(ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME)
        apply_multi_reference_image_mode_to_workflow(
            text_only,
            {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": "[]"},
            WORKFLOW_NAME,
        )
        self.assertNotIn("first_frame", text_only["20"]["inputs"])
        self.assertNotIn("10", text_only)
        self.assertNotIn("11", text_only)
        self.assertEqual(validate_api_prompt(text_only), [])

    def test_config_metadata_and_instance_route(self):
        fields = {item["key"]: item for item in self.config["fields"]}
        self.assertEqual(fields["20::__multi_reference_images"]["max"], 1)
        self.assertTrue(fields["33::steps"]["visible"])
        self.assertEqual(fields["33::steps"]["value"], 4)
        self.assertFalse(fields["5::lora_name"]["visible"])
        self.assertEqual(strict_preferred_instance_name(WORKFLOW_NAME), "H3")

        meta = _load(ROOT / "data/wf_meta.json")
        self.assertIn(WORKFLOW_NAME, meta)
        self.assertTrue(meta[WORKFLOW_NAME]["is_new"])
        self.assertIn("Dual-Clock", meta[WORKFLOW_NAME]["tags"])

    def test_ref2va_turbo_graph_is_wired_as_experimental_sibling(self):
        workflow = _load(ROOT / "data/workflows/DGX Spark" / REF2VA_WORKFLOW_NAME)
        config = _load(ROOT / "data/wf_configs" / REF2VA_WORKFLOW_NAME)
        self.assertEqual(
            workflow["1"]["inputs"]["unet_name"],
            "minimax_h3_ref2va_int8_convrot.safetensors",
        )
        self.assertEqual(workflow["5"]["class_type"], "LoraLoaderBypassModelOnly")
        self.assertEqual(workflow["5"]["inputs"]["model"], ["1", 0])
        self.assertEqual(workflow["20"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])
        self.assertEqual(workflow["31"]["inputs"]["model"], ["5", 0])
        self.assertEqual(workflow["32"]["class_type"], "MiniMaxH3DualClockEulerSampler")
        self.assertEqual(workflow["33"]["inputs"]["steps"], 4)
        self.assertEqual(validate_api_prompt(workflow), [])

        fields = {item["key"]: item for item in config["fields"]}
        self.assertEqual(fields["20::__multi_reference_images"]["max"], 5)
        self.assertEqual(fields["20::__reference_video"]["type"], "video")
        self.assertEqual(fields["20::__reference_audio"]["type"], "audio")
        self.assertEqual(fields["20::ref_image_size"]["options"], ["match", "max"])
        self.assertIn("24fps", config["notes"])
        self.assertEqual(strict_preferred_instance_name(REF2VA_WORKFLOW_NAME), "H3")

    def test_ref2va_turbo_wires_images_and_optional_audio(self):
        workflow = _load(ROOT / "data/workflows/DGX Spark" / REF2VA_WORKFLOW_NAME)
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(
                ["subject.png", "wardrobe.png", "prop.png"]
            ),
            "20::__reference_audio": "voice.wav",
        }
        apply_multi_reference_image_mode_to_workflow(workflow, fields, REF2VA_WORKFLOW_NAME)
        h3 = workflow["20"]["inputs"]
        self.assertEqual(h3["ref_images.ref_image_0"], ["10", 0])
        self.assertEqual(h3["ref_images.ref_image_1"], ["102", 0])
        self.assertEqual(h3["ref_images.ref_image_2"], ["103", 0])
        self.assertEqual(h3["ref_audios.ref_audio_0"], ["310", 0])
        self.assertEqual(workflow["10"]["inputs"]["image"], "subject.png")
        self.assertEqual(workflow["102"]["inputs"]["image"], "wardrobe.png")
        self.assertEqual(workflow["103"]["inputs"]["image"], "prop.png")
        self.assertEqual(workflow["310"]["inputs"]["audio"], "voice.wav")
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_ref2va_turbo_wires_reference_video_before_normalization(self):
        workflow = _load(ROOT / "data/workflows/DGX Spark" / REF2VA_WORKFLOW_NAME)
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["subject.png"]),
            "20::__reference_video": "motion.mp4",
        }

        apply_multi_reference_image_mode_to_workflow(
            workflow, fields, REF2VA_WORKFLOW_NAME
        )
        self.assertEqual(workflow["210"]["inputs"]["file"], "motion.mp4")
        self.assertEqual(workflow["20"]["inputs"]["ref_videos.ref_video_0"], ["211", 0])


if __name__ == "__main__":
    unittest.main()
