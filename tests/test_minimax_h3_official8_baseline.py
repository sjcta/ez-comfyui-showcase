import json
import unittest
from pathlib import Path

from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = (
    ROOT
    / "data/workflows/DGX Spark/mmx_h3_fl2va_lightx2v_8step_official_baseline.json"
)
ADDGUIDE_WORKFLOW_PATH = (
    ROOT
    / "data/workflows/DGX Spark/mmx_h3_fl2va_lightx2v_8step_official_addguide_test.json"
)


class MiniMaxH3Official8BaselineTests(unittest.TestCase):
    def test_graph_matches_lightx2v_official_eight_step_contract(self):
        workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(
            workflow["1"]["inputs"]["unet_name"],
            "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        )
        self.assertEqual(workflow["2"]["class_type"], "LoraLoaderModelOnly")
        self.assertEqual(
            workflow["2"]["inputs"]["lora_name"],
            "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        )
        self.assertEqual(workflow["2"]["inputs"]["strength_model"], 1.0)
        self.assertEqual(workflow["3"]["class_type"], "MiniMaxH3SigmaShift")
        self.assertEqual(workflow["3"]["inputs"]["shift_video"], 12.0)
        self.assertEqual(workflow["3"]["inputs"]["shift_audio"], 3.0)
        self.assertEqual(workflow["11"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(workflow["12"]["inputs"]["scheduler"], "simple")
        self.assertEqual(workflow["12"]["inputs"]["steps"], 8)
        self.assertEqual(workflow["10"]["inputs"]["model"], ["3", 0])
        self.assertEqual(workflow["12"]["inputs"]["model"], ["3", 0])

    def test_addguide_graph_uses_official_conditioning_and_eight_step_contract(self):
        workflow = json.loads(ADDGUIDE_WORKFLOW_PATH.read_text(encoding="utf-8"))

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["18"]["class_type"], "MiniMaxH3AddGuide")
        self.assertEqual(workflow["18"]["inputs"]["positive"], ["8", 0])
        self.assertEqual(workflow["18"]["inputs"]["latent"], ["8", 1])
        self.assertEqual(workflow["18"]["inputs"]["frame_idx"], 0)
        self.assertNotIn("first_frame", workflow["8"]["inputs"])
        self.assertEqual(workflow["10"]["inputs"]["conditioning"], ["18", 0])
        self.assertEqual(workflow["13"]["inputs"]["latent_image"], ["8", 1])
        self.assertEqual(workflow["2"]["class_type"], "LoraLoaderModelOnly")
        self.assertEqual(workflow["12"]["inputs"]["steps"], 8)


if __name__ == "__main__":
    unittest.main()
