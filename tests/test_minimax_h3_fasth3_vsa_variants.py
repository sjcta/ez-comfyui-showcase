import json
import unittest
from pathlib import Path

from modules.job_runner import _workflow_required_h3_nodes
from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class FastH3VsaVariantTests(unittest.TestCase):
    def test_ez_soloff_variant_changes_only_attention_path(self):
        sol_name = "mmx-h3-fasth3-vsa-sol-ez-4step.json"
        dense_name = "mmx-h3-fasth3-vsa-soloff-ez-4step-test.json"
        sol = _load(WORKFLOW_DIR / sol_name)
        dense = _load(WORKFLOW_DIR / dense_name)
        config = _load(CONFIG_DIR / dense_name)

        self.assertEqual(validate_api_prompt(dense), [])
        self.assertNotIn("2", dense)
        self.assertEqual(dense["3"]["inputs"]["model"], ["1", 0])
        self.assertFalse(any(node["class_type"] == "MiniMaxH3ScheduledSolAttentionPatch" for node in dense.values()))
        for node_id in ("1", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "600"):
            expected = json.loads(json.dumps(sol[node_id]))
            actual = json.loads(json.dumps(dense[node_id]))
            if node_id == "9":
                expected["inputs"]["model"] = ["3", 0]
            self.assertEqual(actual, expected)
        self.assertEqual(config["workflow"], dense_name)
        self.assertNotIn("MiniMaxH3ScheduledSolAttentionPatch", _workflow_required_h3_nodes(str(WORKFLOW_DIR / dense_name)))

    def test_ez_variant_preserves_official_fast_schedule(self):
        name = "mmx-h3-fasth3-vsa-sol-ez-4step.json"
        workflow = _load(WORKFLOW_DIR / name)
        config = _load(CONFIG_DIR / name)

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["7"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["600"]["class_type"], "EZ_H3_MultimodalPromptDirector")
        self.assertEqual(workflow["10"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(workflow["11"]["inputs"]["scheduler"], "simple")
        self.assertEqual(workflow["11"]["inputs"]["steps"], 5)
        self.assertEqual(config["workflow"], name)
        self.assertIn("MiniMaxH3ScheduledSolAttentionPatch", _workflow_required_h3_nodes(str(WORKFLOW_DIR / name)))

    def test_t8_variant_replaces_only_conditioning_sampler_and_decode(self):
        name = "mmx-h3-fasth3-vsa-sol-t8-4step-exp.json"
        workflow = _load(WORKFLOW_DIR / name)
        config = _load(CONFIG_DIR / name)

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors")
        self.assertEqual(workflow["2"]["class_type"], "MiniMaxH3ScheduledSolAttentionPatch")
        self.assertEqual(workflow["6"]["class_type"], "MiniMaxH3AudioConditioningT8")
        self.assertEqual(workflow["6"]["inputs"]["task_type"], "T2VA")
        self.assertEqual(workflow["7"]["inputs"]["steps"], 4)
        self.assertEqual(workflow["7"]["inputs"]["sampler_name"], "dual_clock_euler")
        self.assertEqual(workflow["7"]["inputs"]["scheduler"], "native_flow")
        self.assertEqual(workflow["11"]["class_type"], "MiniMaxH3AVDecodeT8")
        self.assertFalse(any(node["class_type"] in {"LoraLoader", "LoraLoaderModelOnly", "PathchSageAttentionKJ", "EasyCache"} for node in workflow.values()))
        self.assertEqual(config["workflow"], name)

        required = set(_workflow_required_h3_nodes(str(WORKFLOW_DIR / name)))
        self.assertTrue({
            "MiniMaxH3ScheduledSolAttentionPatch",
            "MiniMaxH3AudioConditioningT8",
            "MiniMaxH3DualClockSamplerT8",
            "MiniMaxH3AVDecodeT8",
        }.issubset(required))

    def test_kijai_examples_preserve_the_three_core_model_combinations(self):
        ex1 = _load(WORKFLOW_DIR / "mmx-h3-fasth3-vsa-kijai-ex1-turbo-realism-8step-test.json")
        ex2 = _load(WORKFLOW_DIR / "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-8step-test.json")
        ex3 = _load(WORKFLOW_DIR / "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-8step-test.json")

        self.assertIn("fastvideo_vsa", ex1["1"]["inputs"]["unet_name"])
        self.assertEqual(ex2["1"]["inputs"]["unet_name"], "minimax_h3_ref2va_pruned_fp8_scaled.safetensors")
        self.assertIn("fastvideo_vsa", ex3["1"]["inputs"]["unet_name"])
        self.assertEqual(ex1["2"]["inputs"]["lora_name"], "minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors")
        self.assertEqual(ex2["2"]["inputs"]["lora_name"], "minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors")
        self.assertEqual(ex3["2"]["inputs"]["lora_name"], "h3-realism-people-t2v-i2v-r2v.safetensors")
        for name, workflow in (("ex1", ex1), ("ex2", ex2), ("ex3", ex3)):
            with self.subTest(name=name):
                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertFalse(any(node["class_type"] == "MiniMaxH3ScheduledSolAttentionPatch" for node in workflow.values()))
                self.assertTrue(any(node["class_type"] == "MiniMaxH3ReferenceToVideo" for node in workflow.values()))
                scheduler = next(node for node in workflow.values() if node["class_type"] == "BasicScheduler")
                sampler = next(node for node in workflow.values() if node["class_type"] == "KSamplerSelect")
                self.assertEqual(scheduler["inputs"]["steps"], 8)
                self.assertEqual(scheduler["inputs"]["scheduler"], "simple")
                self.assertEqual(sampler["inputs"]["sampler_name"], "res_multistep")

    def test_kijai_example_accepts_standard_ez_image_and_audio_references(self):
        name = "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-8step-test.json"
        workflow = _load(WORKFLOW_DIR / name)
        config = _load(CONFIG_DIR / name)
        fields = {
            "9::__multi_reference_images": '["benchmark/identity.png"]',
            "9::__reference_audio": "benchmark/voice.wav",
            "9::__multi_reference_videos": "[]",
            "9::__h3_mode": "reference",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, name)

        self.assertEqual(workflow["7"]["inputs"]["image"], "benchmark/identity.png")
        self.assertEqual(workflow["9"]["inputs"]["ref_images.ref_image_0"], ["7", 0])
        self.assertEqual(workflow["310"]["inputs"]["audio"], "benchmark/voice.wav")
        self.assertEqual(workflow["9"]["inputs"]["ref_audios.ref_audio_0"], ["310", 0])
        self.assertEqual(validate_api_prompt(workflow), [])
        mode = next(field for field in config["fields"] if field["key"].endswith("::__h3_mode"))
        self.assertEqual(mode["value"], "reference")

    def test_kijai_ex3_ez_director_optimizes_before_sampling_without_trigger_word(self):
        name = "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-8step-test.json"
        workflow = _load(WORKFLOW_DIR / name)
        config = _load(CONFIG_DIR / name)

        self.assertEqual(validate_api_prompt(workflow), [])

        self.assertEqual(workflow["8"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["600"]["class_type"], "EZ_H3_MultimodalPromptDirector")
        self.assertEqual(workflow["600"]["inputs"]["task_mode"], "Ref2VA")
        self.assertEqual(workflow["600"]["inputs"]["image_1"], ["6", 0])
        self.assertEqual(workflow["600"]["inputs"]["audio_1"], ["310", 0])
        self.assertNotIn("r34l1sm", json.dumps(workflow, ensure_ascii=False).lower())
        self.assertEqual(config["workflow"], name)
        brief_field = next(field for field in config["fields"] if field["key"] == "600::creative_brief")
        self.assertFalse(brief_field["prefill"])
        self.assertIn("快速看懂优势", brief_field["value"])
        self.assertNotIn("r34l1sm", brief_field["value"].lower())
        self.assertFalse(any(field["key"] == "8::prompt" for field in config["fields"]))

        fields = {
            "8::__multi_reference_images": '["benchmark/live_identity.png"]',
            "8::__reference_audio": "benchmark/live_voice.wav",
            "8::__multi_reference_videos": "[]",
            "8::__h3_mode": "reference",
        }
        apply_multi_reference_image_mode_to_workflow(workflow, fields, name)
        self.assertEqual(workflow["600"]["inputs"]["image_1"], ["6", 0])
        self.assertEqual(workflow["600"]["inputs"]["audio_1"], ["310", 0])
        self.assertEqual(workflow["310"]["inputs"]["audio"], "benchmark/live_voice.wav")
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_ez_uncen_predecessors_are_replaced_by_addguide_variants(self):
        replacements = {
            "mmx-h3-fasth3-vsa-kijai-ex1-turbo-realism-ez-uncen-8step-test.json":
                "mmx-h3-add-ez-uncen-kijai-ex1-vsa-turbo-realism-8step.json",
            "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-ez-uncen-8step-test.json":
                "mmx-h3-add-ez-uncen-kijai-ex2-ref2va-fp8-turbo-realism-8step.json",
            "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-uncen-8step-test.json":
                "mmx-h3-add-ez-uncen-kijai-ex3-vsa-realism-8step.json",
        }
        for predecessor, replacement in replacements.items():
            with self.subTest(predecessor=predecessor):
                self.assertFalse((WORKFLOW_DIR / predecessor).exists())
                self.assertFalse((CONFIG_DIR / predecessor).exists())
                workflow = _load(WORKFLOW_DIR / replacement)
                self.assertTrue(any(
                    node["class_type"] == "MiniMaxH3AddGuide"
                    for node in workflow.values()
                ))
                self.assertEqual(validate_api_prompt(workflow), [])

    def test_kijai_ex2_ez_official_encoder_is_the_enabled_quality_candidate(self):
        name = "mmx-h3-fasth3-vsa-kijai-ex2-fp8-turbo-realism-ez-8step-test.json"
        workflow = _load(WORKFLOW_DIR / name)
        config = _load(CONFIG_DIR / name)

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["1"]["inputs"]["unet_name"], "minimax_h3_ref2va_pruned_fp8_scaled.safetensors")
        self.assertEqual(workflow["4"]["inputs"]["clip_name"], "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors")
        self.assertEqual(workflow["9"]["inputs"]["prompt"], ["600", 0])
        self.assertEqual(workflow["13"]["inputs"]["steps"], 8)
        self.assertNotIn("r34l1sm", json.dumps(workflow, ensure_ascii=False).lower())
        self.assertEqual(config["workflow"], name)
        self.assertEqual(workflow["12"]["inputs"]["sampler_name"], "res_multistep")
        self.assertEqual(workflow["13"]["inputs"]["steps"], 8)
        self.assertFalse(any(node["class_type"] == "MiniMaxH3ScheduledSolAttentionPatch" for node in workflow.values()))
        self.assertNotIn("r34l1sm", json.dumps(workflow, ensure_ascii=False).lower())
        self.assertEqual(config["workflow"], name)

        fields = {
            "9::__multi_reference_images": '["benchmark/live_identity.png"]',
            "9::__reference_audio": "benchmark/live_voice.wav",
            "9::__multi_reference_videos": "[]",
            "9::__h3_mode": "reference",
        }
        apply_multi_reference_image_mode_to_workflow(workflow, fields, name)
        self.assertEqual(workflow["7"]["inputs"]["image"], "benchmark/live_identity.png")
        self.assertEqual(workflow["310"]["inputs"]["audio"], "benchmark/live_voice.wav")
        self.assertEqual(workflow["600"]["inputs"]["image_1"], ["7", 0])
        self.assertEqual(workflow["600"]["inputs"]["audio_1"], ["310", 0])


if __name__ == "__main__":
    unittest.main()
