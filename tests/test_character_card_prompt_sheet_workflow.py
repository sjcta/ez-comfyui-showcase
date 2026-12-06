import json
import unittest
from pathlib import Path

from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "character_card_prompt_sheet_qwen.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME


class CharacterCardPromptSheetWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        cls.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    def test_is_registered_and_api_valid(self):
        metadata = json.loads((ROOT / "data/wf_meta.json").read_text(encoding="utf-8"))
        self.assertIn(WORKFLOW_NAME, metadata)
        self.assertTrue(metadata[WORKFLOW_NAME]["enabled"])
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_is_single_pass_without_crop_or_composition_nodes(self):
        classes = [node["class_type"] for node in self.workflow.values()]
        self.assertEqual(classes.count("KSampler"), 1)
        self.assertEqual(classes.count("VAEDecode"), 1)
        self.assertEqual(classes.count("SaveImage"), 1)
        self.assertNotIn("EZ_CharacterCardComposer", classes)
        self.assertNotIn("EZ_CharacterStripSplitter", classes)
        self.assertNotIn("ImageCrop", classes)
        self.assertNotIn("SeedVR2VideoUpscaler", classes)

    def test_prompt_explicitly_describes_three_bands_and_identity_lock(self):
        prompt = self.workflow["76:6"]["inputs"]["text"]
        for phrase in (
            "exactly three horizontal bands",
            "front facial close-up",
            "45-degree three-quarter facial close-up",
            "strict 90-degree right-facing profile",
            "three equal full-body panels",
            "five small isolated detail panels",
            "same person in every view",
            "dominant color swatches with material samples",
        ):
            self.assertIn(phrase, prompt)

    def test_dimensions_are_fixed_for_repeatable_layout(self):
        latent = self.workflow["76:58"]["inputs"]
        self.assertEqual((latent["width"], latent["height"]), (1536, 2048))
        self.assertFalse(self.workflow["76:86"]["inputs"]["value"])
        fields = {field["key"]: field for field in self.config["fields"]}
        self.assertTrue(fields["76:6::text"]["visible"])
        self.assertFalse(fields["76:58::width"]["visible"])
        self.assertFalse(fields["76:58::height"]["visible"])


if __name__ == "__main__":
    unittest.main()
