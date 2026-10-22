import json
import unittest
from pathlib import Path

from modules.instance_picker import strict_preferred_instance_name
from modules.multi_reference_workflow import (
    MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS,
    MULTI_REFERENCE_IMAGES_FIELD,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
BASELINE_NAME = "i2v_minimax_h3_uncen_int8_convrot.json"
TE_SPEED_NAME = "i2v_minimax_h3_uncen_te_speed_int8_convrot.json"
UNCEN_CLIP = "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors"


def _workflow(name: str) -> dict:
    return json.loads((ROOT / "data" / "workflows" / "DGX Spark" / name).read_text(encoding="utf-8"))


def _config(name: str) -> dict:
    return json.loads((ROOT / "data" / "wf_configs" / name).read_text(encoding="utf-8"))


class MiniMaxH3UncenWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.baseline = _workflow(BASELINE_NAME)
        self.te_speed = _workflow(TE_SPEED_NAME)

    def test_both_workflows_are_valid_api_prompts(self):
        self.assertEqual(validate_api_prompt(self.baseline), [])
        self.assertEqual(validate_api_prompt(self.te_speed), [])

    def test_uncen_text_encoder_is_wired_into_h3_node(self):
        for workflow in (self.baseline, self.te_speed):
            clip_loader = workflow["2"]
            self.assertEqual(clip_loader["class_type"], "CLIPLoader")
            self.assertEqual(clip_loader["inputs"]["clip_name"], UNCEN_CLIP)
            self.assertEqual(clip_loader["inputs"]["type"], "minimax")
            self.assertEqual(workflow["20"]["inputs"]["clip"], ["2", 0])

    def test_official_diffusion_and_vae_contract_is_unchanged(self):
        for workflow in (self.baseline, self.te_speed):
            self.assertEqual(
                workflow["1"]["inputs"],
                {
                    "unet_name": "minimax_h3_ref2va_int8_convrot.safetensors",
                    "weight_dtype": "default",
                },
            )
            self.assertEqual(
                workflow["3"]["inputs"],
                {"vae_name": "minimax_h3_video_vae_fp16.safetensors"},
            )
            self.assertEqual(
                workflow["4"]["inputs"],
                {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"},
            )
            self.assertEqual(workflow["20"]["class_type"], "MiniMaxH3ReferenceToVideo")
            self.assertEqual(workflow["41"]["class_type"], "VAEDecodeAudio")
            self.assertEqual(workflow["43"]["class_type"], "SaveVideo")

    def test_te_speed_patch_feeds_guider_and_scheduler(self):
        node = self.te_speed["5"]
        self.assertEqual(node["class_type"], "TESpeedMiniMaxH3")
        self.assertIn("SageAttention", node["_meta"]["title"])
        self.assertEqual(node["inputs"]["model"], ["1", 0])
        self.assertEqual(node["inputs"]["processing_control_value"], 0.12)
        self.assertEqual(node["inputs"]["cache_depth"], 0.75)
        self.assertEqual(self.te_speed["31"]["inputs"]["model"], ["5", 0])
        self.assertEqual(self.te_speed["33"]["inputs"]["model"], ["5", 0])

    def test_baseline_has_no_te_speed_node(self):
        classes = {node.get("class_type") for node in self.baseline.values()}
        self.assertNotIn("TESpeedMiniMaxH3", classes)
        self.assertEqual(self.baseline["31"]["inputs"]["model"], ["1", 0])
        self.assertEqual(self.baseline["33"]["inputs"]["model"], ["1", 0])

    def test_output_prefixes_are_distinct_from_official_variants(self):
        self.assertEqual(
            self.baseline["43"]["inputs"]["filename_prefix"],
            "video/MiniMax_H3_Uncen_INT8_ConvRot",
        )
        self.assertEqual(
            self.te_speed["43"]["inputs"]["filename_prefix"],
            "video/MiniMax_H3_Uncen_TE_Speed_INT8_ConvRot",
        )

    def test_configs_match_their_workflow_and_hide_the_encoder_field(self):
        for name in (BASELINE_NAME, TE_SPEED_NAME):
            config = _config(name)
            self.assertEqual(config["workflow"], name)
            fields = {item["key"]: item for item in config["fields"]}
            self.assertFalse(fields["2::clip_name"]["visible"])
            self.assertTrue(fields["20::prompt"]["visible"])
            self.assertTrue(fields["20::__multi_reference_images"]["visible"])
            self.assertEqual(fields["20::__h3_resolution_quality"]["value"], "0.4MP")

    def test_te_speed_config_exposes_cache_controls(self):
        fields = {item["key"]: item for item in _config(TE_SPEED_NAME)["fields"]}
        self.assertTrue(fields["5::cache_depth"]["visible"])
        self.assertTrue(fields["5::processing_control_value"]["visible"])
        self.assertTrue(fields["5::mcs"]["visible"])
        self.assertFalse(fields["5::processing_percent_1"]["visible"])
        self.assertFalse(fields["5::processing_percent_2"]["visible"])

    def test_registered_for_multi_reference_mutation(self):
        self.assertIn(BASELINE_NAME, MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS)
        self.assertIn(TE_SPEED_NAME, MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS)

    def test_multi_reference_mutator_supports_five_images(self):
        for name, workflow in ((BASELINE_NAME, self.baseline), (TE_SPEED_NAME, self.te_speed)):
            refs = [f"uncen-{index}.png" for index in range(1, 6)]
            fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(refs)}

            apply_multi_reference_image_mode_to_workflow(workflow, fields, name)

            self.assertEqual(workflow["10"]["inputs"]["image"], refs[0])
            for index in range(5):
                self.assertIn(f"ref_images.ref_image_{index}", workflow["20"]["inputs"])
            self.assertEqual(validate_api_prompt(workflow), [])

    def test_workflows_strict_route_to_h3_lane(self):
        self.assertEqual(strict_preferred_instance_name(BASELINE_NAME), "H3")
        self.assertEqual(strict_preferred_instance_name(TE_SPEED_NAME), "H3")

    def test_registered_in_workflow_metadata(self):
        meta = json.loads((ROOT / "data" / "wf_meta.json").read_text(encoding="utf-8"))
        for name in (BASELINE_NAME, TE_SPEED_NAME):
            self.assertIn(name, meta)
            entry = meta[name]
            self.assertIn("Uncen", entry["tags"])
            self.assertIn("MiniMax H3", entry["tags"])
            self.assertTrue(entry["source_path"].endswith(name))
        self.assertIn("SageAttention", meta[TE_SPEED_NAME]["tags"])


if __name__ == "__main__":
    unittest.main()
