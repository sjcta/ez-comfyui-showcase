import json
import pathlib
import unittest

import app


ROOT = pathlib.Path(__file__).resolve().parents[1]
MARKER = "__ALL_WORKFLOW_PROMPT_WIRING_TEST__"
PURE_MEDIA_WORKFLOWS = {
    "FlashVSR_SeedVR2_8K.json",
    "SeedVR2_upscale_2k.json",
    "SeedVR2_upscale_4k.json",
    "SeedVR2_video_upscale_2k.json",
    "SeedVR2_video_upscale_4k.json",
}


def _is_prompt_field(field: dict) -> bool:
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


def _contains_marker(workflow: dict, value, seen=None) -> bool:
    if isinstance(value, str):
        return MARKER in value
    if not isinstance(value, list) or len(value) < 2:
        return False
    seen = seen or set()
    node_id = str(value[0])
    if node_id in seen:
        return False
    seen.add(node_id)
    node = workflow.get(node_id)
    if not isinstance(node, dict):
        return False
    return any(_contains_marker(workflow, item, seen) for item in (node.get("inputs") or {}).values())


class AllWorkflowPromptWiringTests(unittest.TestCase):
    def test_all_prompt_bearing_workflows_receive_the_main_prompt(self):
        metadata = json.loads((ROOT / "data/wf_meta.json").read_text())
        checked = 0

        for workflow_name, entry in sorted(metadata.items()):
            path = app._resolve_workflow(workflow_name, entry)
            if not path or not pathlib.Path(path).is_file():
                continue
            with self.subTest(workflow=workflow_name):
                workflow = json.loads(pathlib.Path(path).read_text())
                parsed = app.parse_workflow(path, wf_name=workflow_name)
                fields = parsed.get("fields", [])
                prompt_fields = [
                    field for field in fields
                    if field.get("zone") == "user_input" and _is_prompt_field(field)
                ]
                if not prompt_fields:
                    continue

                self.assertEqual(len(prompt_fields), 1)
                prompt_key = f"{prompt_fields[0].get('node_id')}::{prompt_fields[0].get('field')}"
                field_values = {
                    f"{field.get('node_id')}::{field.get('field')}": field.get("value")
                    for field in fields
                }
                field_values[prompt_key] = MARKER
                field_values["__user_prompt"] = MARKER
                normalized = app._normalize_workflow_field_values(
                    workflow,
                    field_values,
                    workflow_name,
                    allow_llm=False,
                )
                _inject_fields(workflow, normalized)

                node_id, field_name = prompt_key.split("::", 1)
                source = workflow[node_id]
                self.assertIn(MARKER, str(source["inputs"][field_name]))

                has_downstream_marker = False
                for node in workflow.values():
                    if not isinstance(node, dict):
                        continue
                    for value in (node.get("inputs") or {}).values():
                        if isinstance(value, list) and _contains_marker(workflow, value):
                            has_downstream_marker = True
                            break
                    if has_downstream_marker:
                        break
                self.assertTrue(has_downstream_marker, "prompt source is not connected to a downstream node")
                checked += 1

        self.assertEqual(checked, 67)

    def test_only_pure_media_upscale_workflows_lack_prompt_inputs(self):
        metadata = json.loads((ROOT / "data/wf_meta.json").read_text())
        no_prompt = set()
        for workflow_name, entry in sorted(metadata.items()):
            path = app._resolve_workflow(workflow_name, entry)
            if not path or not pathlib.Path(path).is_file():
                continue
            fields = app.parse_workflow(path, wf_name=workflow_name).get("fields", [])
            if not any(field.get("zone") == "user_input" and _is_prompt_field(field) for field in fields):
                no_prompt.add(workflow_name)
        self.assertEqual(no_prompt, PURE_MEDIA_WORKFLOWS)


if __name__ == "__main__":
    unittest.main()
