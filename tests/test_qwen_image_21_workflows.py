import json
import unittest
from pathlib import Path

from modules.config import ModelGroup
from modules.instance_picker import strict_preferred_instance_name
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"


class QwenImage21WorkflowTests(unittest.TestCase):
    def _load(self, name: str) -> dict:
        return json.loads((WORKFLOW_DIR / name).read_text(encoding="utf-8"))

    def test_viggle_siblings_share_weights_and_cache_group(self):
        names = [f"{kind}_qwen_image_21_viggle_turbo{suffix}_bf16.json"
                 for kind in ("t2i", "i2i") for suffix in ("", "_text8")]
        self.assertEqual({ModelGroup.extract_model_group(n) for n in names}, {"qwen-image-21-viggle"})
        for name in names:
            self.assertEqual(strict_preferred_instance_name(name), "Qwen21")
        for name in ("t2i_qwen_image_21_bf16.json", "i2i_qwen_image_21_gguf.json"):
            self.assertNotEqual(ModelGroup.extract_model_group(name), "qwen-image-21-viggle")
        for kind in ("t2i", "i2i"):
            six = self._load(f"{kind}_qwen_image_21_viggle_turbo_bf16.json")
            eight = self._load(f"{kind}_qwen_image_21_viggle_turbo_text8_bf16.json")
            self.assertEqual(validate_api_prompt(eight), [])
            for node in six:
                if node not in {"8", "12"}:
                    self.assertEqual(six[node]["inputs"], eight[node]["inputs"])
            self.assertEqual(eight["8"]["inputs"]["nodes"], "1.0, 0.9375, 0.875, 0.75, 0.625, 0.5, 0.25, 0.125")

    def test_t2i_uses_native_qwen21_encoder_and_is_valid_api_prompt(self):
        workflow = self._load("t2i_qwen_image_21_gguf.json")
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["1"]["class_type"], "UnetLoaderGGUF")
        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "qwen-image-2.1-UC-Q8_0.gguf")
        self.assertEqual(workflow["2"]["inputs"]["clip_name"], "qwen3vl_8b_bf16.safetensors")
        self.assertEqual(workflow["4"]["class_type"], "TextEncodeQwenImage21")
        self.assertEqual(workflow["4"]["inputs"]["clip"], ["2", 0])
        self.assertEqual(workflow["6"]["inputs"]["latent_image"], ["5", 0])

    def test_i2i_uses_uploaded_image_as_qwen21_reference_and_is_valid(self):
        workflow = self._load("i2i_qwen_image_21_gguf.json")
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(
            workflow["5"]["inputs"]["images.image_1"],
            ["1", 0],
        )
        self.assertEqual(workflow["2"]["inputs"]["unet_name"], "qwen-image-2.1-UC-Q8_0.gguf")
        self.assertEqual(workflow["3"]["inputs"]["clip_name"], "qwen3vl_8b_bf16.safetensors")
        self.assertEqual(workflow["7"]["inputs"]["latent_image"], ["5", 2])
        self.assertEqual(workflow["6"]["class_type"], "QwenImage21Cache")

    def test_both_workflows_route_to_dedicated_qwen21_lane(self):
        for name in (
            "t2i_qwen_image_21_gguf.json",
            "i2i_qwen_image_21_gguf.json",
            "t2i_qwen_image_21_bf16.json",
            "i2i_qwen_image_21_bf16.json",
            "t2i_qwen_image_21_viggle_turbo_bf16.json",
            "i2i_qwen_image_21_viggle_turbo_bf16.json",
        ):
            with self.subTest(workflow=name):
                self.assertEqual(strict_preferred_instance_name(name), "Qwen21")

    def test_model_and_workflow_configs_are_registered(self):
        meta = json.loads((ROOT / "data" / "wf_meta.json").read_text(encoding="utf-8"))
        for name in (
            "t2i_qwen_image_21_gguf.json",
            "i2i_qwen_image_21_gguf.json",
            "t2i_qwen_image_21_bf16.json",
            "i2i_qwen_image_21_bf16.json",
            "t2i_qwen_image_21_viggle_turbo_bf16.json",
            "i2i_qwen_image_21_viggle_turbo_bf16.json",
        ):
            config = json.loads((CONFIG_DIR / name).read_text(encoding="utf-8"))
            self.assertEqual(config["workflow"], name)
            self.assertIn(name, meta)
            self.assertTrue(meta[name]["enabled"])

    def test_official_bf16_workflows_use_native_unet_loader(self):
        t2i = self._load("t2i_qwen_image_21_bf16.json")
        i2i = self._load("i2i_qwen_image_21_bf16.json")
        self.assertEqual(validate_api_prompt(t2i), [])
        self.assertEqual(validate_api_prompt(i2i), [])
        self.assertEqual(t2i["1"]["class_type"], "UNETLoader")
        self.assertEqual(t2i["1"]["inputs"]["unet_name"], "qwen_image_2.1_bf16.safetensors")
        self.assertEqual(t2i["2"]["inputs"]["clip_name"], "qwen3vl_8b_bf16.safetensors")
        self.assertEqual(t2i["9"]["class_type"], "QwenImage21Cache")
        self.assertEqual(t2i["9"]["inputs"]["model"], ["1", 0])
        self.assertEqual(t2i["6"]["inputs"]["model"], ["9", 0])
        self.assertEqual(i2i["2"]["class_type"], "UNETLoader")
        self.assertEqual(i2i["2"]["inputs"]["unet_name"], "qwen_image_2.1_bf16.safetensors")
        self.assertEqual(i2i["3"]["inputs"]["clip_name"], "qwen3vl_8b_bf16.safetensors")

    def test_viggle_turbo_uses_exact_six_pass_unmerged_contract(self):
        lora_name = "Qwen-Image-2.1-viggle-turbo-v0.2.1-6step-lora-r256.safetensors"
        for name, latent_ref in (
            ("t2i_qwen_image_21_viggle_turbo_bf16.json", ["5", 0]),
            ("i2i_qwen_image_21_viggle_turbo_bf16.json", ["5", 2]),
        ):
            with self.subTest(workflow=name):
                workflow = self._load(name)
                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(workflow["6"]["class_type"], "ViggleTurboLora")
                self.assertEqual(workflow["6"]["inputs"]["lora_name"], lora_name)
                self.assertEqual(workflow["6"]["inputs"]["strength"], 1.0)
                self.assertEqual(workflow["8"]["class_type"], "ViggleTurboSigmas")
                self.assertEqual(workflow["8"]["inputs"]["latent"], latent_ref)
                self.assertEqual(
                    workflow["8"]["inputs"]["nodes"],
                    "1.0, 0.9375, 0.875, 0.75, 0.5, 0.25",
                )
                self.assertEqual(workflow["9"]["inputs"]["sampler_name"], "euler")
                self.assertEqual(workflow["10"]["class_type"], "SamplerCustomAdvanced")
                self.assertEqual(workflow["10"]["inputs"]["noise"], ["13", 0])
                self.assertEqual(workflow["10"]["inputs"]["guider"], ["14", 0])
                self.assertEqual(workflow["14"]["class_type"], "BasicGuider")
                encoder_id = "4" if name.startswith("t2i_") else "5"
                self.assertEqual(workflow["14"]["inputs"]["conditioning"], [encoder_id, 0])
                self.assertEqual(workflow[encoder_id]["inputs"]["negative_prompt"], "")


if __name__ == "__main__":
    unittest.main()
