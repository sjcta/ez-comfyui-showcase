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
WORKFLOW_NAME = "i2v_minimax_h3_spectrum_int8_nvfp4.json"


class MiniMaxH3SpectrumWorkflowTests(unittest.TestCase):
    def setUp(self):
        workflow_path = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
        config_path = ROOT / "data" / "wf_configs" / WORKFLOW_NAME
        self.workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
        self.config = json.loads(config_path.read_text(encoding="utf-8"))

    def test_spectrum_node_feeds_scheduler_and_guider(self):
        node = self.workflow["5"]
        self.assertEqual(node["class_type"], "SpectrumApplyMiniMaxH3")
        self.assertEqual(node["inputs"]["model"], ["1", 0])
        self.assertEqual(node["inputs"]["enabled"], True)
        self.assertEqual(node["inputs"]["history_storage"], "system_ram")
        self.assertEqual(self.workflow["31"]["inputs"]["model"], ["5", 0])
        self.assertEqual(self.workflow["33"]["inputs"]["model"], ["5", 0])
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_config_exposes_spectrum_controls(self):
        fields = {item["key"]: item for item in self.config["fields"]}
        for key in (
            "5::enabled",
            "5::blend_weight",
            "5::degree",
            "5::ridge_lambda",
            "5::window_size",
            "5::flex_window",
            "5::warmup_steps",
            "5::tail_actual_steps",
            "5::max_history",
            "5::history_storage",
        ):
            self.assertTrue(fields[key]["visible"], key)

    def test_multi_reference_mutator_supports_five_images(self):
        refs = [f"spectrum-{index}.png" for index in range(1, 6)]
        fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(refs)}

        apply_multi_reference_image_mode_to_workflow(self.workflow, fields, WORKFLOW_NAME)

        h3_inputs = self.workflow["20"]["inputs"]
        self.assertEqual(self.workflow["10"]["inputs"]["image"], refs[0])
        for index in range(5):
            self.assertIn(f"ref_images.ref_image_{index}", h3_inputs)
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_workflow_strict_routes_to_h3_lane(self):
        self.assertEqual(strict_preferred_instance_name(WORKFLOW_NAME), "H3")


if __name__ == "__main__":
    unittest.main()
