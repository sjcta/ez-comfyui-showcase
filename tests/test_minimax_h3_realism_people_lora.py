import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LORA_NAME = "h3-realism-people-t2v-i2v-r2v.safetensors"
TRIGGER = "r34l1sm"


class MiniMaxH3RealismPeopleLoRARemovalTest(unittest.TestCase):
    def test_no_minimax_h3_workflow_references_people_lora(self):
        workflow_dir = ROOT / "data" / "workflows" / "DGX Spark"
        candidates = [
            path
            for path in workflow_dir.glob("*.json")
            if "minimax_h3" in path.name.lower() or "mmx_h3" in path.name.lower()
        ]
        self.assertTrue(candidates)
        for path in candidates:
            workflow = json.loads(path.read_text(encoding="utf-8"))
            serialized = json.dumps(workflow, ensure_ascii=False).lower()
            self.assertNotIn(LORA_NAME.lower(), serialized, path.name)
            self.assertNotIn(TRIGGER, serialized, path.name)

    def test_no_minimax_h3_config_exposes_people_lora(self):
        config_dir = ROOT / "data" / "wf_configs"
        candidates = [
            path
            for path in config_dir.glob("*.json")
            if "minimax_h3" in path.name.lower() or "mmx_h3" in path.name.lower()
        ]
        self.assertTrue(candidates)
        for path in candidates:
            config = json.loads(path.read_text(encoding="utf-8"))
            serialized = json.dumps(config, ensure_ascii=False).lower()
            self.assertNotIn(LORA_NAME.lower(), serialized, path.name)
            self.assertNotIn("realism people lora", serialized, path.name)

    def test_registered_h3_metadata_no_longer_advertises_people_lora(self):
        meta = json.loads((ROOT / "data" / "wf_meta.json").read_text(encoding="utf-8"))
        for filename, entry in meta.items():
            if "minimax_h3" not in filename.lower() and "mmx_h3" not in filename.lower():
                continue
            serialized = json.dumps(entry, ensure_ascii=False).lower()
            self.assertNotIn("minimax-h3-realism-people-lora", serialized, filename)
            self.assertNotIn("人物写实", serialized, filename)


if __name__ == "__main__":
    unittest.main()
