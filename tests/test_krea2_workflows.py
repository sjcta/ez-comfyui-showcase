import json
import pathlib
import unittest

from modules.workflow_validation import validate_api_prompt


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data/workflows/DGX Spark"
CONFIG_DIR = ROOT / "data/wf_configs"
META = ROOT / "data/wf_meta.json"


class Krea2WorkflowsTest(unittest.TestCase):
    def test_turbo_mxfp8_uses_native_krea2_contract(self):
        workflow = json.loads((WORKFLOW_DIR / "t2i_krea2_turbo_mxfp8.json").read_text())
        config = json.loads((CONFIG_DIR / "t2i_krea2_turbo_mxfp8.json").read_text())
        fields = {item["key"]: item for item in config["fields"]}

        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "krea2_turbo_mxfp8.safetensors")
        self.assertEqual(workflow["13"]["inputs"]["clip_name"], "qwen3vl_4b_fp8_scaled.safetensors")
        self.assertEqual(workflow["13"]["inputs"]["type"], "krea2")
        self.assertEqual(workflow["4"]["inputs"]["vae_name"], "qwen_image_vae.safetensors")
        self.assertEqual(workflow["8"]["class_type"], "CLIPTextEncode")
        self.assertEqual(workflow["8"]["inputs"]["text"], "")
        self.assertEqual(workflow["2"]["inputs"]["steps"], 8)
        self.assertEqual(workflow["2"]["inputs"]["cfg"], 1)
        self.assertEqual(workflow["2"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(workflow["2"]["inputs"]["scheduler"], "simple")
        self.assertFalse(fields["2::cfg"]["visible"])
        self.assertFalse(fields["8::text"]["visible"])
        self.assertIn("cfg=1, not cfg=0", config["notes"])
        self.assertEqual(fields["10::width"]["role"], "width")
        self.assertEqual(fields["10::height"]["role"], "height")
        self.assertEqual(fields["10::width"]["max"], 2048)
        self.assertEqual(config["required_models"], [
            "diffusion_models/krea2_turbo_mxfp8.safetensors",
            "text_encoders/qwen3vl_4b_fp8_scaled.safetensors",
            "vae/qwen_image_vae.safetensors",
        ])

    def test_base_fallback_is_scaled_fp8_when_mxfp8_is_absent(self):
        workflow = json.loads((WORKFLOW_DIR / "t2i_krea2_base_fp8_scaled.json").read_text())
        config = json.loads((CONFIG_DIR / "t2i_krea2_base_fp8_scaled.json").read_text())
        fields = {item["key"]: item for item in config["fields"]}

        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "krea2_raw_fp8_scaled.safetensors")
        self.assertEqual(workflow["13"]["inputs"]["clip_name"], "qwen3vl_4b_fp8_scaled.safetensors")
        self.assertEqual(workflow["13"]["inputs"]["type"], "krea2")
        self.assertEqual(workflow["4"]["inputs"]["vae_name"], "qwen_image_vae.safetensors")
        self.assertEqual(workflow["8"]["class_type"], "CLIPTextEncode")
        self.assertEqual(workflow["8"]["inputs"]["text"], "")
        self.assertEqual(workflow["2"]["inputs"]["steps"], 52)
        self.assertEqual(workflow["2"]["inputs"]["cfg"], 3.5)
        self.assertEqual(workflow["2"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(fields["10::width"]["max"], 1024)
        self.assertIn("no krea2_raw_mxfp8.safetensors", config["notes"])
        self.assertEqual(config["required_models"], [
            "diffusion_models/krea2_raw_fp8_scaled.safetensors",
            "text_encoders/qwen3vl_4b_fp8_scaled.safetensors",
            "vae/qwen_image_vae.safetensors",
        ])

    def test_detail_enhancer_lora_t2i_is_separate_test_workflow(self):
        original = json.loads((WORKFLOW_DIR / "t2i_krea2_turbo_mxfp8.json").read_text())
        workflow = json.loads((WORKFLOW_DIR / "t2i_krea2_turbo_detail_enhancer_lora_test.json").read_text())
        config = json.loads((CONFIG_DIR / "t2i_krea2_turbo_detail_enhancer_lora_test.json").read_text())
        fields = {item["key"]: item for item in config["fields"]}

        self.assertEqual(original["2"]["inputs"]["model"], ["1", 0])
        self.assertEqual(workflow["14"]["class_type"], "LoraLoaderModelOnly")
        self.assertEqual(workflow["14"]["inputs"]["model"], ["1", 0])
        self.assertEqual(workflow["14"]["inputs"]["lora_name"], "krea-detail-enhancer-exp.safetensors")
        self.assertEqual(workflow["2"]["inputs"]["model"], ["14", 0])
        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "krea2_turbo_mxfp8.safetensors")
        self.assertEqual(workflow["2"]["inputs"]["cfg"], 1)
        self.assertEqual(fields["14::strength_model"]["label"], "LoRA 强度")
        self.assertIn("loras/krea-detail-enhancer-exp.safetensors", config["required_models"])
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_ostris_detail_enhancer_i2i_uses_edit_patch_and_prompt_encoder(self):
        workflow = json.loads((WORKFLOW_DIR / "i2i_krea2_ostris_detail_enhancer_test.json").read_text())
        config = json.loads((CONFIG_DIR / "i2i_krea2_ostris_detail_enhancer_test.json").read_text())
        fields = {item["key"]: item for item in config["fields"]}

        self.assertEqual(workflow["55"]["inputs"]["unet_name"], "krea2_turbo_mxfp8.safetensors")
        self.assertEqual(workflow["56"]["inputs"]["clip_name"], "qwen3vl_4b_fp8_scaled.safetensors")
        self.assertEqual(workflow["57"]["inputs"]["vae_name"], "wan_2.1_vae.safetensors")
        self.assertEqual(workflow["110"]["class_type"], "Krea2OstrisEditModelPatch")
        self.assertEqual(workflow["110"]["inputs"]["model"], ["55", 0])
        self.assertEqual(workflow["105"]["class_type"], "LoraLoaderModelOnly")
        self.assertEqual(workflow["105"]["inputs"]["model"], ["110", 0])
        self.assertEqual(workflow["105"]["inputs"]["lora_name"], "krea-detail-enhancer-exp.safetensors")
        self.assertEqual(workflow["109"]["class_type"], "TextEncodeKrea2OstrisEdit")
        self.assertEqual(workflow["109"]["inputs"]["image1"], ["106", 0])
        self.assertEqual(workflow["109"]["inputs"]["vae"], ["57", 0])
        self.assertEqual(workflow["111"]["inputs"]["reference_latents_method"], "index_timestep_zero")
        self.assertEqual(workflow["81"]["inputs"]["positive"], ["111", 0])
        self.assertEqual(workflow["52"]["inputs"]["width"], ["122", 0])
        self.assertEqual(workflow["52"]["inputs"]["height"], ["122", 1])
        self.assertEqual(fields["106::image"]["type"], "image")
        self.assertEqual(fields["106::__multi_reference_images"]["max"], 3)
        self.assertIn("ostris/ComfyUI-Krea2-Ostris-Edit", config["notes"])
        self.assertIn("vae/wan_2.1_vae.safetensors", config["required_models"])
        self.assertNotIn("vae/qwen_image_vae.safetensors", config["required_models"])
        self.assertIn("loras/krea-detail-enhancer-exp.safetensors", config["required_models"])
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_meta_entries_are_registered_as_test_workflows(self):
        meta = json.loads(META.read_text())
        base = meta["t2i_krea2_base_fp8_scaled.json"]
        turbo = meta["t2i_krea2_turbo_mxfp8.json"]
        lora = meta["t2i_krea2_turbo_detail_enhancer_lora_test.json"]
        i2i = meta["i2i_krea2_ostris_detail_enhancer_test.json"]

        self.assertFalse(base["shared"])
        self.assertFalse(turbo["shared"])
        self.assertFalse(lora["shared"])
        self.assertFalse(i2i["shared"])
        self.assertIn("Krea2", base["tags"])
        self.assertIn("MXFP8", turbo["tags"])
        self.assertIn("FP8 Scaled", base["tags"])
        self.assertIn("LoRA", lora["tags"])
        self.assertIn("图生图", i2i["tags"])
        self.assertEqual(base["sort_order"], 54)
        self.assertEqual(turbo["sort_order"], 55)
        self.assertEqual(lora["sort_order"], 56)
        self.assertEqual(i2i["sort_order"], 57)


if __name__ == "__main__":
    unittest.main()
