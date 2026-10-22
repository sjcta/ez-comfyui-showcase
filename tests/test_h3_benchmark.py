import unittest
from dataclasses import replace
from unittest.mock import patch

from modules.h3_benchmark import (
    PROFILE_CATALOG,
    SUITES,
    prepare_comfyui_workflow,
    wait_for_history,
)
from modules.workflow_validation import validate_api_prompt


PROMPT = "A red kite flies above a quiet beach. overall_soundscape: wind and surf."


class H3BenchmarkWorkflowTests(unittest.TestCase):
    def test_matched_suite_materializes_text_only_prompts(self):
        for profile_name in SUITES["matched"]:
            with self.subTest(profile=profile_name):
                profile = PROFILE_CATALOG[profile_name]
                workflow = prepare_comfyui_workflow(
                    profile,
                    prompt=PROMPT,
                    width=832,
                    height=480,
                    frames=124,
                    seed=0,
                    filename_prefix=f"h3_benchmark/{profile.name}",
                )
                h3_nodes = [
                    node
                    for node in workflow.values()
                    if node.get("class_type")
                    in {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}
                ]
                self.assertEqual(len(h3_nodes), 1)
                inputs = h3_nodes[0]["inputs"]
                self.assertEqual(inputs["prompt"], PROMPT)
                self.assertEqual(inputs["width"], 832)
                self.assertEqual(inputs["height"], 480)
                self.assertEqual(inputs["length"], 124)
                self.assertFalse(any(key.startswith("ref_") for key in inputs))
                self.assertEqual(validate_api_prompt(workflow), [])

    def test_profile_seed_and_steps_are_explicit(self):
        profile = PROFILE_CATALOG["fp8_te_speed_20"]
        workflow = prepare_comfyui_workflow(
            profile,
            prompt=PROMPT,
            width=832,
            height=480,
            frames=124,
            seed=123,
            filename_prefix="h3_benchmark/test",
        )
        noise = next(node for node in workflow.values() if node.get("class_type") == "RandomNoise")
        scheduler = next(
            node for node in workflow.values() if node.get("class_type") == "BasicScheduler"
        )
        self.assertEqual(noise["inputs"]["noise_seed"], 123)
        self.assertEqual(scheduler["inputs"]["steps"], 20)

    def test_matched_suite_uses_same_fp8_model_class(self):
        for profile_name in SUITES["matched"]:
            profile = PROFILE_CATALOG[profile_name]
            self.assertEqual(
                profile.unet_name,
                "minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
            )
            self.assertEqual(
                profile.clip_name,
                "qwen3-vl-32b-minimax-h3-fp8-comfyui.safetensors",
            )

    def test_product_suite_keeps_turbo_at_four_steps(self):
        self.assertEqual(PROFILE_CATALOG["turbo_4"].steps, 4)
        self.assertIn("turbo_4", SUITES["product"])

    def test_smoke_step_override_does_not_mutate_catalog(self):
        profile = replace(PROFILE_CATALOG["fp8_native_20"], steps=2)
        self.assertEqual(profile.steps, 2)
        self.assertEqual(PROFILE_CATALOG["fp8_native_20"].steps, 20)

    @patch("modules.h3_benchmark.time.sleep")
    @patch("modules.h3_benchmark.request_json")
    def test_history_poll_recovers_from_transient_reset(self, request_json, _sleep):
        request_json.side_effect = [
            ConnectionResetError("busy decoder"),
            {"prompt-1": {"status": {"completed": True}}},
        ]
        record = wait_for_history("http://example.test", "prompt-1", timeout=10)
        self.assertTrue(record["status"]["completed"])
        self.assertEqual(request_json.call_count, 2)


if __name__ == "__main__":
    unittest.main()
