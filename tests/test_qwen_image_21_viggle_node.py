import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODE_FILE = (
    ROOT
    / "deploy"
    / "dgx-qwen-image-21"
    / "custom_nodes"
    / "ComfyUI-Qwen21-Viggle"
    / "__init__.py"
)


class QwenImage21ViggleNodeTests(unittest.TestCase):
    def test_upstream_unmerged_node_contract_is_present(self):
        source = NODE_FILE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        classes = {
            node.name for node in tree.body if isinstance(node, ast.ClassDef)
        }
        self.assertIn("ViggleTurboSigmas", classes)
        self.assertIn("ViggleTurboLora", classes)
        self.assertIn("add_wrapper_with_key", source)
        self.assertIn('"viggle_turbo_lora"', source)
        self.assertNotIn("QwenImage21ViggleSigmas", source)

    def test_v021_six_step_schedule_is_default(self):
        source = NODE_FILE.read_text(encoding="utf-8")
        self.assertIn("1.0, 0.9375, 0.875, 0.75, 0.5, 0.25", source)


if __name__ == "__main__":
    unittest.main()
