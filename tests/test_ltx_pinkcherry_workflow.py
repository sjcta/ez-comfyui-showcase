import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "i2v_ltx23_pinkcherry_v18.json"
WORKFLOW = ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME
CONFIG = ROOT / "data/wf_configs" / WORKFLOW_NAME
BASE_MODEL = "ltx/PinkCherry_FineTune_int8_v1_8_LTX23.safetensors"
DISTILLED_LORA = "ltx/ltx-2.3-22b-distilled-lora-384-1.1.safetensors"


class LtxPinkCherryWorkflowTests(unittest.TestCase):
    def test_workflow_uses_pinkcherry_checkpoint_and_official_lora(self):
        workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))

        self.assertEqual(workflow["320:316"]["class_type"], "CheckpointLoaderSimple")
        self.assertEqual(workflow["320:316"]["inputs"]["ckpt_name"], BASE_MODEL)
        for node_id in ("320:285", "320:325"):
            self.assertEqual(workflow[node_id]["inputs"]["lora_name"], DISTILLED_LORA)
            self.assertEqual(workflow[node_id]["inputs"]["strength_model"], 0.6)
            self.assertEqual(workflow[node_id]["inputs"]["model"], ["320:316", 0])
        self.assertEqual(workflow["320:279"]["inputs"]["vae_name"], "LTX23_audio_vae_bf16.safetensors")
        self.assertEqual(workflow["320:324"]["inputs"]["vae_name"], "LTX23_video_vae_bf16.safetensors")

    def test_config_and_meta_register_private_workflow(self):
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        fields = {item["key"]: item for item in config["fields"]}
        meta = json.loads((ROOT / "data/wf_meta.json").read_text(encoding="utf-8"))

        self.assertEqual(config["workflow"], WORKFLOW_NAME)
        self.assertEqual(fields["320:316::ckpt_name"]["value"], BASE_MODEL)
        self.assertEqual(fields["320:285::lora_name"]["value"], DISTILLED_LORA)
        self.assertEqual(fields["320:325::strength_model"]["value"], 0.6)
        self.assertEqual(fields["320:324::vae_name"]["value"], "LTX23_video_vae_bf16.safetensors")
        self.assertFalse(meta[WORKFLOW_NAME]["shared"])
        self.assertTrue(meta[WORKFLOW_NAME]["is_new"])

    def test_normalization_locks_model_assets(self):
        try:
            import app as app_module
        except ModuleNotFoundError as exc:
            if exc.name == "fastapi":
                self.skipTest("FastAPI dependency is not installed in this Python environment")
            raise

        workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
        normalized = app_module._normalize_workflow_field_values(
            workflow,
            {
                "320:316::ckpt_name": "ltx/other.safetensors",
                "320:285::lora_name": "ltx/old.safetensors",
                "320:285::strength_model": 1.0,
                "320:324::vae_name": "bad.safetensors",
                "320:314::cfg": 3,
            },
            WORKFLOW_NAME,
        )

        self.assertEqual(normalized["320:316::ckpt_name"], BASE_MODEL)
        self.assertEqual(normalized["320:285::lora_name"], DISTILLED_LORA)
        self.assertEqual(normalized["320:285::strength_model"], 0.6)
        self.assertEqual(normalized["320:324::vae_name"], "LTX23_video_vae_bf16.safetensors")
        self.assertEqual(normalized["320:314::cfg"], 1)


if __name__ == "__main__":
    unittest.main()
