import json
import pathlib
import unittest

import app


ROOT = pathlib.Path(__file__).resolve().parents[1]
MARKER = "__T2I_PROMPT_WIRING_TEST__"


def _is_prompt_field(field: dict) -> bool:
    """Mirror the frontend's user-input prompt classification contract."""
    class_type = str(field.get("class_type") or "")
    name = str(field.get("field") or "").lower()
    if name in {
        "voice_description",
        "voice_style_custom",
        "reference_text",
        "voice_input_mode",
        "voice_preset",
    }:
        return False
    if field.get("type") == "textarea" or "TextEncode" in class_type:
        return True
    if class_type == "CLIPTextEncode" and name == "text":
        return True
    label = str(field.get("label") or "").lower()
    title = str(field.get("node_title") or "").lower()
    prompt_named = "prompt" in label or "提示词" in label or "prompt" in title or "提示词" in title
    string_like = (
        field.get("type") in {"text", "textarea"}
        or "String" in class_type
        or "Text" in class_type
    )
    return prompt_named and string_like and name in {"text", "prompt", "value", "positive", "negative"}


def _inject_fields(workflow: dict, field_values: dict) -> None:
    for key, value in field_values.items():
        if "::" not in key:
            continue
        node_id, field = key.split("::", 1)
        node = workflow.get(node_id)
        if not isinstance(node, dict) or field.startswith("__"):
            continue
        inputs = node.get("inputs")
        if isinstance(inputs, dict) and field in inputs:
            inputs[field] = value


class T2IPromptWiringTests(unittest.TestCase):
    def test_every_published_t2i_workflow_receives_the_main_prompt(self):
        metadata = json.loads((ROOT / "data/wf_meta.json").read_text())
        checked = 0

        for workflow_name, entry in sorted(metadata.items()):
            if not entry.get("enabled", True) or "文生图" not in (entry.get("tags") or []):
                continue
            with self.subTest(workflow=workflow_name):
                path = app._resolve_workflow(workflow_name, entry)
                self.assertTrue(path and pathlib.Path(path).is_file(), "workflow file is missing")
                workflow = json.loads(pathlib.Path(path).read_text())
                parsed = app.parse_workflow(path, wf_name=workflow_name)

                field_values = {}
                prompt_keys = []
                for field in parsed.get("fields", []):
                    key = f"{field.get('node_id')}::{field.get('field')}"
                    field_values[key] = field.get("value")
                    if field.get("zone") == "user_input" and _is_prompt_field(field):
                        prompt_keys.append(key)

                self.assertEqual(len(prompt_keys), 1, "each t2i workflow must expose exactly one main prompt")
                field_values[prompt_keys[0]] = MARKER
                field_values["__user_prompt"] = MARKER

                normalized = app._normalize_workflow_field_values(
                    workflow,
                    field_values,
                    workflow_name,
                    allow_llm=False,
                )
                _inject_fields(workflow, normalized)

                node_id, field_name = prompt_keys[0].split("::", 1)
                node = workflow[node_id]
                actual = node["inputs"][field_name]
                self.assertIn(MARKER, str(actual), "main prompt was not written into its source node")

                class_type = str(node.get("class_type") or "")
                if class_type == "ZEngineerEnhance":
                    self.assertEqual(workflow["3"]["inputs"]["text"], [node_id, 0])
                elif workflow_name == "t2i_ernie_image_turbo.json":
                    self.assertEqual(workflow["6"]["inputs"]["text"], ["97", 0])
                    self.assertEqual(workflow["97"]["inputs"]["on_true"], ["95", 0])
                    self.assertEqual(workflow["95"]["inputs"]["prompt"], ["102", 0])
                elif class_type == "EZ_CharacterCardPromptBuilder":
                    consumers = [
                        downstream
                        for downstream in workflow.values()
                        if any(
                            value == [node_id, output_index]
                            for output_index in range(8)
                            for value in downstream.get("inputs", {}).values()
                        )
                    ]
                    self.assertTrue(consumers, "character-card prompts must feed downstream encoders")
                else:
                    self.assertTrue(
                        class_type == "CLIPTextEncode" or "TextEncode" in class_type,
                        f"unexpected t2i prompt source node: {class_type}",
                    )
                checked += 1

        expected = sum(
            1
            for entry in metadata.values()
            if entry.get("enabled", True) and "文生图" in (entry.get("tags") or [])
        )
        self.assertEqual(checked, expected)


if __name__ == "__main__":
    unittest.main()
