import json
import unittest
from pathlib import Path

from modules.job_runner import _workflow_required_h3_nodes
from modules.multi_reference_workflow import (
    MULTI_REFERENCE_IMAGES_FIELD,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx-h3-te-reverse-te-speed-ref2va-int8.json"
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME


def _workflow() -> dict:
    return json.loads(
        (ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME).read_text(
            encoding="utf-8"
        )
    )


class MiniMaxH3TeReverseWorkflowTests(unittest.TestCase):
    def test_candidate_is_a_valid_api_prompt_with_current_h3_weights(self):
        workflow = _workflow()
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(
            next(field["key"] for field in config["fields"] if field.get("label") == "创作要求"),
            "7::creative_brief",
        )
        self.assertEqual(
            next(field["max"] for field in config["fields"] if field.get("label") == "参考图"),
            2,
        )
        self.assertEqual(
            workflow["1"]["inputs"]["unet_name"],
            "minimax_h3_ref2va_int8_convrot.safetensors",
        )
        self.assertEqual(
            workflow["2"]["inputs"]["clip_name"],
            "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
        )
        self.assertEqual(
            workflow["7"]["class_type"],
            "EZ_H3_MultimodalPromptDirector",
        )
        self.assertEqual(
            workflow["7"]["inputs"]["task_mode"],
            "Ref2VA",
        )
        self.assertEqual(
            workflow["7"]["inputs"]["image_1"],
            ["10", 0],
        )
        self.assertEqual(
            workflow["20"]["inputs"]["prompt"],
            ["7", 0],
        )
        self.assertEqual(workflow["5"]["class_type"], "TESpeedMiniMaxH3")

    def test_required_node_probe_includes_director_and_acceleration_nodes(self):
        required = _workflow_required_h3_nodes(
            str(ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME)
        )

        self.assertIn("EZ_H3_MultimodalPromptDirector", required)
        self.assertIn("EZ_H3_FinalPromptCapture", required)
        self.assertIn("TESpeedMiniMaxH3", required)
        self.assertIn("MiniMaxH3ReferenceToVideo", required)

    def test_single_reference_is_shared_by_reverse_and_ref2va(self):
        workflow = _workflow()
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["portrait.png"]),
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        self.assertEqual(workflow["10"]["inputs"]["image"], "portrait.png")
        self.assertEqual(workflow["7"]["inputs"]["image_1"], ["10", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_user_brief_reaches_director_without_ghost_input(self):
        workflow = _workflow()
        brief = "让主体向镜头挥手，保持参考图中的人物和服装不变。"
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["portrait.png"]),
            # This is the field name sent by the user's already-open page
            # before the config correction. The adapter must still migrate it.
            "7::提示词": brief,
            "__user_prompt": brief,
        }

        # Reproduce JobRunner's ordinary nid::field injection before the
        # workflow-specific reference mutator runs.
        for key, value in fields.items():
            if "::" not in key:
                continue
            node_id, field = key.split("::", 1)
            if field.startswith("__"):
                continue
            workflow[node_id]["inputs"][field] = value

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        self.assertEqual(workflow["7"]["inputs"]["creative_brief"], brief)
        self.assertNotIn("提示词", workflow["7"]["inputs"])
        self.assertEqual(workflow["7"]["inputs"]["image_1"], ["10", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])

    def test_two_references_reach_both_director_and_ref2va(self):
        workflow = _workflow()
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(
                ["character.png", "logo.png"]
            ),
            "7::creative_brief": "让图1中的人物展示图2品牌标识。",
            "20::__duration_seconds": "15",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        self.assertEqual(workflow["10"]["inputs"]["image"], "character.png")
        self.assertEqual(workflow["102"]["inputs"]["image"], "logo.png")
        self.assertEqual(workflow["7"]["inputs"]["image_1"], ["10", 0])
        self.assertEqual(workflow["7"]["inputs"]["image_2"], ["102", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_1"], ["102", 0])
        self.assertEqual(workflow["7"]["inputs"]["creative_brief"], fields["7::creative_brief"])
        self.assertEqual(workflow["7"]["inputs"]["duration"], 15.0)

    def test_missing_reference_fails_closed(self):
        workflow = _workflow()
        fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": "[]"}

        with self.assertRaisesRegex(ValueError, "需要 1~2 张参考图"):
            apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)


if __name__ == "__main__":
    unittest.main()
