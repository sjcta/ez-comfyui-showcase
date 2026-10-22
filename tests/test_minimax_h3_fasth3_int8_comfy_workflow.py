import json
import unittest
from pathlib import Path

from modules.job_runner import _workflow_required_h3_nodes
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx-h3-fasth3-vsa-sol-ez-4step.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class FastH3Int8ComfyWorkflowTests(unittest.TestCase):
    def test_workflow_is_a_valid_api_prompt(self):
        workflow = _load_json(WORKFLOW_PATH)
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors")
        self.assertEqual(workflow["4"]["inputs"]["clip_name"], "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors")
        self.assertEqual(workflow["7"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["7"]["inputs"]["length"], 124)
        self.assertEqual(workflow["11"]["inputs"]["steps"], 5)
        self.assertEqual(workflow["16"]["inputs"]["codec"], "h264")

    def test_workflow_contains_the_runtime_nodes_used_by_the_test(self):
        workflow = _load_json(WORKFLOW_PATH)
        self.assertEqual(
            set(_workflow_required_h3_nodes(str(WORKFLOW_PATH))),
            {
                "MiniMaxH3ScheduledSolAttentionPatch",
                "MiniMaxH3SigmaShift",
                "MiniMaxH3ImageToVideo",
                "EZ_H3_MultimodalPromptDirector",
            },
        )
        self.assertEqual(workflow["2"]["inputs"]["sink_conditioning"], "exact_kv")
        self.assertEqual(workflow["3"]["inputs"]["shift_audio"], 3.0)
        self.assertEqual(workflow["600"]["class_type"], "EZ_H3_MultimodalPromptDirector")

    def test_editor_config_matches_workflow_inputs(self):
        config = _load_json(CONFIG_PATH)
        fields = {field["key"]: field for field in config["fields"]}
        self.assertEqual(fields["600::creative_brief"]["type"], "textarea")
        self.assertEqual(fields["7::__duration_seconds"]["value"], "5")
        self.assertEqual(fields["7::width"]["value"], 864)
        self.assertEqual(fields["7::height"]["value"], 480)
        self.assertEqual(fields["7::__duration_seconds"]["presets"], [5, 10, 15])
        self.assertEqual(fields["11::steps"]["value"], 5)
        self.assertFalse(fields["1::unet_name"]["visible"])


if __name__ == "__main__":
    unittest.main()
