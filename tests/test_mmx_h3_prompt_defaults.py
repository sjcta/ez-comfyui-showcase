import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "data" / "wf_configs"


class MiniMaxH3PromptDefaultTests(unittest.TestCase):
    def test_all_mmx_h3_prompt_fields_open_empty(self):
        config_paths = sorted(CONFIG_DIR.glob("mmx-h3*.json"))
        config_paths.extend(sorted(CONFIG_DIR.glob("mmx_h3*.json")))
        self.assertTrue(config_paths)

        for path in config_paths:
            config = json.loads(path.read_text(encoding="utf-8"))
            for field in config.get("fields", []):
                key = str(field.get("key") or "").lower()
                prompt_like = (
                    field.get("type") == "textarea"
                    or "prompt" in key
                    or "brief" in key
                )
                if prompt_like:
                    with self.subTest(workflow=path.name, key=field.get("key")):
                        self.assertIsNot(field.get("prefill"), True)


if __name__ == "__main__":
    unittest.main()
