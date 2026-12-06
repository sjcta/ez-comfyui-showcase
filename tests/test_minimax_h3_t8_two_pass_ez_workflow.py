import copy
import json
import unittest
from pathlib import Path

from modules.h3_prompt_capture import attach_h3_prompt_capture
from modules.instance_picker import strict_preferred_instance_name
from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx-h3-fasth3-vsa-ez-learned-twopass-ref2va-test.json"


def _load(relative_path: str) -> dict:
    return json.loads((ROOT / relative_path).read_text(encoding="utf-8"))


class MiniMaxH3T8TwoPassEZWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = _load(f"data/workflows/DGX Spark/{WORKFLOW_NAME}")
        self.config = _load(f"data/wf_configs/{WORKFLOW_NAME}")

    def test_static_graph_preserves_the_learned_two_pass_contract(self):
        workflow = self.workflow
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["600"]["class_type"], "EZ_H3_MultimodalPromptDirector")
        self.assertEqual(workflow["600"]["inputs"]["creative_profile"], "h3_prompt_writing")
        self.assertEqual(workflow["7"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["14"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["9"]["inputs"]["base_steps"], 8)
        self.assertEqual(workflow["9"]["inputs"]["coarse_steps"], 4)
        self.assertEqual(workflow["9"]["inputs"]["refine_steps"], 4)
        self.assertEqual(workflow["13"]["inputs"]["scale_by"], 1.5)
        self.assertEqual(workflow["13"]["inputs"]["av_latent"], ["12", 1])
        self.assertEqual(workflow["15"]["inputs"]["audio_policy"], "auto")
        self.assertEqual(workflow["15"]["inputs"]["second_pass_audio_source"], "legacy_policy")
        self.assertEqual(workflow["15"]["inputs"]["second_pass_audio_strength"], 0.0)
        self.assertFalse(workflow["34"]["inputs"]["enabled"])

    def test_config_and_metadata_publish_the_verified_card_admin_only(self):
        field_map = {field["key"]: field for field in self.config["fields"]}
        metadata = _load("data/wf_meta.json")[WORKFLOW_NAME]
        self.assertEqual(self.config["workflow"], WORKFLOW_NAME)
        self.assertEqual(field_map["7::__multi_reference_images"]["max"], 9)
        self.assertEqual(field_map["7::__multi_reference_videos"]["max"], 3)
        self.assertEqual(field_map["7::__multi_reference_audios"]["max"], 3)
        self.assertEqual(field_map["7::__h3_mode"]["value"], "reference")
        self.assertEqual(field_map["600::creative_profile"]["value"], "h3_prompt_writing")
        self.assertEqual(field_map["163::__duration_seconds"]["presets"], [5, 10, 15])
        self.assertFalse(field_map["34::enabled"]["value"])
        self.assertTrue(metadata["enabled"])
        self.assertFalse(metadata["shared"])
        self.assertEqual(strict_preferred_instance_name(WORKFLOW_NAME), "FastH3VSA")

    def test_submit_fans_out_the_same_references_and_final_prompt(self):
        workflow = copy.deepcopy(self.workflow)
        fields = {
            "7::__h3_mode": "reference",
            "7::__multi_reference_images": json.dumps(["actor-a.png", "actor-b.png"]),
            "7::__multi_reference_videos": json.dumps(["blocking.mp4"]),
            "7::__multi_reference_audios": json.dumps(["voice-a.wav", "voice-b.wav"]),
            "600::creative_brief": "两个人在电影院走廊低声交谈，保留中文对白。",
            "163::__duration_seconds": "10",
            "7::__audio_mode": "ambient_only",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        low = workflow["7"]["inputs"]
        high = workflow["14"]["inputs"]
        director = workflow["600"]["inputs"]
        for key in (
            "ref_images.ref_image_0",
            "ref_images.ref_image_1",
            "ref_videos.ref_video_0",
            "ref_video_audios.ref_video_audio_0",
            "ref_audios.ref_audio_0",
            "ref_audios.ref_audio_1",
        ):
            self.assertEqual(high[key], low[key])
        self.assertEqual(low["prompt"], ["600", 0])
        self.assertEqual(high["prompt"], ["600", 0])
        self.assertEqual(director["image_1"], low["ref_images.ref_image_0"])
        self.assertEqual(director["image_2"], low["ref_images.ref_image_1"])
        self.assertEqual(director["video_1"], low["ref_videos.ref_video_0"])
        self.assertEqual(director["audio_1"], low["ref_audios.ref_audio_0"])
        self.assertEqual(director["audio_2"], low["ref_audios.ref_audio_1"])
        self.assertEqual(director["task_mode"], "Ref2VA")
        self.assertEqual(director["duration"], 10.0)
        self.assertEqual(director["audio_mode"], "ambient_only")
        self.assertEqual(director["max_tokens"], 4096)
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_prompt_capture_is_idempotent_for_both_sampling_prompts(self):
        workflow = copy.deepcopy(self.workflow)
        fields = {}
        self.assertEqual(attach_h3_prompt_capture(workflow, fields), ["601", "602"])
        self.assertEqual(attach_h3_prompt_capture(workflow, fields), ["601", "602"])
        self.assertEqual(workflow["601"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["602"]["inputs"]["prompt"], ["600", 0])

    def test_non_ref2va_mode_fails_closed(self):
        workflow = copy.deepcopy(self.workflow)
        fields = {
            "7::__h3_mode": "i2v",
            "7::__multi_reference_images": json.dumps(["opening.png"]),
        }
        with self.assertRaisesRegex(ValueError, "仅支持 Ref2VA"):
            apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)


if __name__ == "__main__":
    unittest.main()
