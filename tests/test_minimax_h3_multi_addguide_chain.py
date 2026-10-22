import unittest

from modules.workflow_validation import validate_api_prompt
from scripts.run_minimax_h3_multi_addguide_chain import CHAIN_PROMPTS, prepare_stage


class MiniMaxH3MultiAddGuideChainTests(unittest.TestCase):
    def test_nine_prompts_keep_one_shot_and_three_h3_fields(self):
        self.assertEqual(len(CHAIN_PROMPTS), 9)
        for prompt in CHAIN_PROMPTS:
            self.assertIn("integrated_multimodal_description:", prompt)
            self.assertIn("overall_soundscape:", prompt)
            self.assertIn("non_diegetic_music:", prompt)
            self.assertIn("[Shot 1]", prompt)
            self.assertNotIn("[Shot 2]", prompt)

    def test_stage_one_uses_native_first_frame_without_addguide(self):
        workflow, _ = prepare_stage(
            1,
            width=320,
            height=576,
            frames=124,
            seed=1,
            initial_image="opening.png",
        )
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["7"]["inputs"]["image"], "opening.png")
        self.assertEqual(workflow["8"]["inputs"]["first_frame"], ["7", 0])
        self.assertNotIn("18", workflow)

    def test_later_stage_routes_image_and_audio_through_one_addguide(self):
        workflow, _ = prepare_stage(
            9,
            width=320,
            height=576,
            frames=124,
            seed=9,
            initial_image="opening.png",
            guide_image="stage8.png",
            guide_audio="stage8.wav",
        )
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["7"]["inputs"]["image"], "stage8.png")
        self.assertEqual(workflow["19"]["inputs"]["audio"], "stage8.wav")
        self.assertEqual(workflow["18"]["inputs"]["audio"], ["19", 0])
        self.assertEqual(workflow["18"]["inputs"]["audio_vae"], ["6", 0])
        self.assertEqual(workflow["10"]["inputs"]["conditioning"], ["18", 0])
        self.assertEqual(workflow["8"]["inputs"]["length"], 124)
        self.assertEqual(workflow["12"]["inputs"]["steps"], 8)

    def test_acceleration_diagnostic_profiles_rewire_to_the_actual_last_patch(self):
        common = dict(
            stage_index=1,
            width=320,
            height=576,
            frames=124,
            seed=11,
            initial_image="opening.png",
            triple_accel=True,
        )
        sage_sol, sage_sol_name = prepare_stage(
            **common,
            enable_easy_cache=False,
        )
        self.assertTrue(sage_sol_name.endswith("#sage_sol"))
        self.assertNotIn("22", sage_sol)
        self.assertEqual(sage_sol["10"]["inputs"]["model"], ["21", 0])
        self.assertEqual(sage_sol["12"]["inputs"]["model"], ["21", 0])

        sage, sage_name = prepare_stage(
            **common,
            enable_sol_attn=False,
            enable_easy_cache=False,
        )
        self.assertTrue(sage_name.endswith("#sage"))
        self.assertNotIn("21", sage)
        self.assertNotIn("22", sage)
        self.assertEqual(sage["10"]["inputs"]["model"], ["20", 0])
        self.assertEqual(sage["12"]["inputs"]["model"], ["20", 0])

    def test_triple_accel_is_after_lora_and_sigma_shift_on_both_model_consumers(self):
        workflow, name = prepare_stage(
            2,
            width=320,
            height=576,
            frames=124,
            seed=10,
            initial_image="opening.png",
            guide_image="stage1.png",
            guide_audio="stage1.wav",
            triple_accel=True,
            accelerator_verbose=True,
        )
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertTrue(name.endswith("#triple"))
        self.assertEqual(workflow["3"]["inputs"]["model"], ["2", 0])
        self.assertEqual(workflow["20"]["class_type"], "PathchSageAttentionKJ")
        self.assertEqual(workflow["20"]["inputs"]["model"], ["3", 0])
        self.assertEqual(workflow["20"]["inputs"]["sage_attention"], "sageattn3")
        self.assertEqual(workflow["21"]["class_type"], "SolAttnPatch")
        self.assertEqual(workflow["21"]["inputs"]["model"], ["20", 0])
        self.assertEqual(workflow["21"]["inputs"]["min_tokens"], 4096)
        self.assertEqual(
            workflow["21"]["inputs"]["sink_conditioning"], "exact_kv_and_rows"
        )
        self.assertEqual(workflow["21"]["inputs"]["morton_curve"], "2d_frame")
        self.assertTrue(workflow["21"]["inputs"]["verbose"])
        self.assertEqual(workflow["22"]["class_type"], "EasyCache")
        self.assertEqual(workflow["22"]["inputs"]["model"], ["21", 0])
        self.assertEqual(workflow["10"]["inputs"]["model"], ["22", 0])
        self.assertEqual(workflow["12"]["inputs"]["model"], ["22", 0])
        self.assertEqual(workflow["18"]["inputs"]["positive"], ["8", 0])
        self.assertEqual(workflow["18"]["inputs"]["audio_vae"], ["6", 0])

    def test_native20_addguide_uses_full_model_without_lora_and_triple_after_sigma_shift(self):
        workflow, name = prepare_stage(
            2,
            width=320,
            height=576,
            frames=124,
            seed=20,
            initial_image="opening.png",
            guide_image="stage1.png",
            guide_audio="stage1.wav",
            triple_accel=True,
            inference_profile="native20",
        )

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertTrue(name.endswith("#triple"))
        self.assertEqual(
            workflow["1"]["inputs"]["unet_name"],
            "minimax_h3_fl2va_int8_convrot.safetensors",
        )
        self.assertFalse(
            any(node["class_type"].startswith("LoraLoader") for node in workflow.values())
        )
        self.assertEqual(workflow["2"]["class_type"], "MiniMaxH3SigmaShift")
        self.assertEqual(workflow["20"]["inputs"]["model"], ["2", 0])
        self.assertEqual(workflow["21"]["inputs"]["sink_conditioning"], "exact_kv_and_rows")
        self.assertEqual(workflow["22"]["class_type"], "EasyCache")
        self.assertEqual(workflow["10"]["inputs"]["model"], ["22", 0])
        self.assertEqual(workflow["12"]["inputs"]["model"], ["22", 0])
        self.assertEqual(workflow["12"]["inputs"]["steps"], 20)
        self.assertEqual(workflow["11"]["inputs"]["sampler_name"], "res_multistep")
        self.assertEqual(workflow["10"]["inputs"]["conditioning"], ["18", 0])
        self.assertEqual(workflow["13"]["inputs"]["latent_image"], ["8", 1])


if __name__ == "__main__":
    unittest.main()
