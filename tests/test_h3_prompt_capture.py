import json
import unittest
from pathlib import Path

from modules.h3_prompt_capture import (
    H3_FINAL_PROMPT_CAPTURE_NODE,
    H3_FINAL_PROMPT_FIELD,
    attach_h3_prompt_capture,
    extract_h3_final_prompt,
    extract_h3_final_prompt_stages,
    h3_prompt_captures_complete,
    prompt_capture_ids,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]


class H3PromptCaptureTests(unittest.TestCase):
    def test_capture_observes_the_same_prompt_link_without_changing_sampler(self):
        workflow = {
            "20": {
                "class_type": "MiniMaxH3ReferenceToVideo",
                "inputs": {"prompt": ["601", 0], "ref_images": "1"},
            },
            "601": {"class_type": "H3_Promptor", "inputs": {"prompt": "raw"}},
        }
        fields = {}

        ids = attach_h3_prompt_capture(workflow, fields)

        self.assertEqual(len(ids), 1)
        capture = workflow[ids[0]]
        self.assertEqual(capture["class_type"], H3_FINAL_PROMPT_CAPTURE_NODE)
        self.assertEqual(capture["inputs"]["prompt"], ["601", 0])
        self.assertEqual(prompt_capture_ids(fields), ids)
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_capture_handles_direct_prompt_and_is_idempotent(self):
        workflow = {
            "20": {
                "class_type": "MiniMaxH3ImageToVideo",
                "inputs": {"prompt": "subject_definitions: a dancer"},
            }
        }
        fields = {}

        first = attach_h3_prompt_capture(workflow, fields)
        second = attach_h3_prompt_capture(workflow, fields)

        self.assertEqual(first, second)
        self.assertEqual(len(workflow), 2)
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_history_and_ws_output_variants_return_the_exact_text(self):
        expected = "subject_definitions: <Picture 1>\nsummary: the subject turns"
        history = {
            "prompt-id": {
                "outputs": {"99": {"text": [expected]}}
            }
        }
        ws_output = {"99": {"ui": {"text": [expected]}}}

        self.assertEqual(extract_h3_final_prompt(history, ["99"]), expected)
        self.assertEqual(extract_h3_final_prompt(ws_output, ["99"]), expected)

    def test_long_video_capture_returns_all_stages_in_submit_order(self):
        history = {
            "prompt-id": {
                # History output order is not the contract; capture_ids is.
                "outputs": {
                    "3005": {"ui": {"text": ["stage 2 prompt"]}},
                    "3004": {"ui": {"text": ["stage 1 prompt"]}},
                }
            }
        }

        self.assertEqual(
            extract_h3_final_prompt(history, ["3004", "3005"]),
            "stage 1 prompt\n\nstage 2 prompt",
        )
        self.assertEqual(
            extract_h3_final_prompt_stages(history, ["3004", "3005"]),
            ["stage 1 prompt", "stage 2 prompt"],
        )

    def test_partial_ws_capture_is_not_treated_as_the_final_prompt(self):
        partial_ws = {"3004": {"ui": {"text": ["stage 1 prompt"]}}}
        complete_history = {
            "prompt-id": {
                "outputs": {
                    "3004": {"ui": {"text": ["stage 1 prompt"]}},
                    "3005": {"ui": {"text": ["stage 2 prompt"]}},
                }
            }
        }

        self.assertFalse(
            h3_prompt_captures_complete(partial_ws, ["3004", "3005"])
        )
        self.assertTrue(
            h3_prompt_captures_complete(complete_history, ["3004", "3005"])
        )
        self.assertEqual(
            extract_h3_final_prompt(complete_history, ["3004", "3005"]),
            "stage 1 prompt\n\nstage 2 prompt",
        )

    def test_all_registered_h3_workflows_get_a_capture_node(self):
        workflow_dir = ROOT / "data" / "workflows"
        count = 0
        for path in workflow_dir.rglob("*.json"):
            workflow = json.loads(path.read_text())
            if not any(
                isinstance(node, dict)
                and str(node.get("class_type", "")) in {
                    "MiniMaxH3ReferenceToVideo",
                    "MiniMaxH3ImageToVideo",
                    "MiniMaxH3AudioConditioningT8",
                }
                for node in workflow.values()
            ):
                continue
            fields = {}
            ids = attach_h3_prompt_capture(workflow, fields)
            self.assertTrue(ids, path.name)
            self.assertTrue(all(workflow[node_id]["class_type"] == H3_FINAL_PROMPT_CAPTURE_NODE for node_id in ids))
            count += 1
        self.assertGreaterEqual(count, 10)


if __name__ == "__main__":
    unittest.main()
