import importlib
import json
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "deploy/comfyui/ComfyUI-EZ-H3-PromptDirector"
PACKAGE = "ez_h3_skill_profiles_test_package"


def _modules():
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(PLUGIN)]
    sys.modules[PACKAGE] = package
    core = importlib.import_module(f"{PACKAGE}.core")
    nodes = importlib.import_module(f"{PACKAGE}.nodes")
    multishot = importlib.import_module(f"{PACKAGE}.multishot")
    return core, nodes, multishot


CORE, NODES, MULTISHOT = _modules()


class H3SkillProfileTests(unittest.TestCase):
    def test_auto_detection_covers_upstream_workflow_profiles(self):
        self.assertEqual(
            CORE.resolve_skill_profile("auto", "做一个 10 秒极简产品广告"),
            "minimalist_product_ad_generator",
        )
        self.assertEqual(
            CORE.resolve_skill_profile("auto", "一支有歌词的 music video MV"),
            "music_video_subtitle_generator",
        )
        self.assertEqual(
            CORE.resolve_skill_profile("auto", "纸雕立体书的 stop motion 解说"),
            "papercraft_stop_motion_explainer",
        )
        self.assertEqual(
            CORE.resolve_skill_profile("brand_promo", "anything"),
            "brand_promo_video_generator",
        )

    def test_profile_is_applied_to_deterministic_h3_contract_and_audit_metadata(self):
        result = CORE.deterministic_result(
            "产品广告：展示瓶身材质和开盖动作",
            "T2VA",
            5,
            CORE.MediaCounts(),
            "native",
            "minimalist_product_ad_generator",
        )
        self.assertEqual(result["creative_skill_profile"], "minimalist_product_ad_generator")
        self.assertIn("clean full-frame product film", result["prompt_h3"])
        self.assertEqual(
            result["vision_context"]["creative_skill_contract"]["source"],
            "MiniMax-H3/skills/minimalist-product-ad-generator",
        )

    def test_profile_is_optional_on_existing_nodes_and_multishot(self):
        self.assertIn("creative_profile", NODES.EZ_H3_MultimodalPromptDirector.INPUT_TYPES()["optional"])
        self.assertIn("creative_profile", MULTISHOT.EZ_H3_MultishotPromptDirector.INPUT_TYPES()["optional"])
        self.assertEqual(
            NODES.EZ_H3_MultimodalPromptDirector.INPUT_TYPES()["optional"]["creative_profile"][1]["default"],
            "auto",
        )

    def test_profile_guidance_keeps_collage_audio_opt_in(self):
        guidance = CORE.system_prompt("paper_collage_explainer_generator")
        self.assertIn("Default to tactile collage SFX only", guidance)
        self.assertIn("Review gates:", guidance)
        self.assertIn("CREATIVE SKILL PROFILE", guidance)
        self.assertIn("second-based storyboard", guidance)
        self.assertIn("meaningful action beats", guidance)
        self.assertIn("single continuous shot is valid in any mode", guidance)

    def test_deterministic_profile_fallback_allows_one_take_at_any_duration(self):
        result = CORE.deterministic_result(
            "做一个10秒极简产品广告，展示瓶身材质、开盖动作和最终定格",
            "T2VA",
            10,
            CORE.MediaCounts(),
            "native",
            "auto",
        )
        prompt = result["prompt_h3"]
        self.assertIn("[Shot 1] From 0.00 to 10.00 seconds", prompt)
        self.assertNotIn("[Shot 2]", prompt)
        self.assertIn("single take", prompt)

    def test_deterministic_profile_fallback_splits_when_user_requests_multishot(self):
        result = CORE.deterministic_result(
            "做一个10秒极简产品广告，多镜头快切展示瓶身、开盖和最终定格",
            "T2VA",
            10,
            CORE.MediaCounts(),
            "native",
            "auto",
        )
        prompt = result["prompt_h3"]
        self.assertIn("[Shot 1] From 0.00 to 3.33 seconds", prompt)
        self.assertIn("[Shot 2] At 00:03.333, from 3.33 to 6.67 seconds", prompt)
        self.assertIn("[Shot 3] At 00:06.667, from 6.67 to 10.00 seconds", prompt)

    def test_normalizer_preserves_provider_single_take_for_long_t2va(self):
        result = CORE.normalize_result(
            {
                "mode": "T2VA",
                "prompt_sections": {
                    "integrated_multimodal_description": (
                        "[Shot 1] A dancer crosses the room in one uninterrupted tracking shot."
                    ),
                    "overall_soundscape": "Footsteps and room ambience.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt="15秒一镜到底，摄影机持续跟随舞者",
            mode="T2VA",
            duration=15,
            counts=CORE.MediaCounts(),
            audio_mode="native",
            creative_profile="auto",
        )
        prompt = result["prompt_h3"]
        self.assertIn("[Shot 1] From 0.00 to 15.00 seconds", prompt)
        self.assertNotIn("[Shot 2]", prompt)

    def test_normalizer_repairs_missing_cut_times_into_second_storyboard(self):
        result = CORE.normalize_result(
            {
                "mode": "T2VA",
                "prompt_sections": {
                    "integrated_multimodal_description": (
                        "[Shot 1] A bottle rotates into view. "
                        "[Shot 2] The cap opens. "
                        "[Shot 3] The bottle settles into the final composition."
                    ),
                    "overall_soundscape": "Soft bottle and cap sounds.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt="10秒产品广告",
            mode="T2VA",
            duration=10,
            counts=CORE.MediaCounts(),
            audio_mode="native",
            creative_profile="minimalist_product_ad_generator",
        )
        prompt = result["prompt_h3"]
        self.assertIn("[Shot 1] From 0.00 to 3.33 seconds", prompt)
        self.assertIn("[Shot 2] At 00:03.333, from 3.33 to 6.67 seconds", prompt)
        self.assertIn("[Shot 3] At 00:06.667, from 6.67 to 10.00 seconds", prompt)

    def test_normalizer_preserves_provider_cut_times_and_adds_interval_ends(self):
        result = CORE.normalize_result(
            {
                "mode": "T2VA",
                "prompt_sections": {
                    "integrated_multimodal_description": (
                        "[Shot 1] 0.00-to-2.50s: A singer waits backstage. "
                        "[Shot 2] At 00:02.500, 2.50-to-7.25s: the singer walks onto the stage. "
                        "[Shot 3] At 00:07.250, 7.25-to-10.00s: the singer reaches the microphone."
                    ),
                    "overall_soundscape": "Footsteps and stage ambience.",
                    "non_diegetic_music": "A steady drum pattern.",
                },
            },
            prompt="10秒音乐MV",
            mode="T2VA",
            duration=10,
            counts=CORE.MediaCounts(),
            audio_mode="native",
            creative_profile="music_video_subtitle_generator",
        )
        prompt = result["prompt_h3"]
        self.assertIn("[Shot 1] From 0.00 to 2.50 seconds", prompt)
        self.assertIn("[Shot 2] At 00:02.500, from 2.50 to 7.25 seconds", prompt)
        self.assertIn("[Shot 3] At 00:07.250, from 7.25 to 10.00 seconds", prompt)
        self.assertNotIn("2.50-to-7.25s", prompt)

    def test_normalizer_promotes_nested_inline_ranges_to_official_shots(self):
        result = CORE.normalize_result(
            {
                "mode": "T2VA",
                "prompt_sections": {
                    "integrated_multimodal_description": (
                        "[Shot 1] A 10-second product film. "
                        "Shot 1 (0.00-3.50): The bottle enters the light. "
                        "Shot 2 (3.50-7.00): A hand opens the cap. "
                        "Shot 3 (7.00-10.00): Fine mist settles around the bottle."
                    ),
                    "overall_soundscape": "Cap click and soft spray.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt="10秒产品广告",
            mode="T2VA",
            duration=10,
            counts=CORE.MediaCounts(),
            audio_mode="native",
            creative_profile="minimalist_product_ad_generator",
        )
        prompt = result["prompt_h3"]
        self.assertIn("[Shot 1] From 0.00 to 3.50 seconds", prompt)
        self.assertIn("[Shot 2] At 00:03.500, from 3.50 to 7.00 seconds", prompt)
        self.assertIn("[Shot 3] At 00:07.000, from 7.00 to 10.00 seconds", prompt)
        self.assertNotIn("Shot 2 (3.50-7.00)", prompt)

    def test_multishot_fallback_receives_profile_rules_for_each_window(self):
        prompts = MULTISHOT._compile_prompts(
            [],
            brief="Explain the idea with paper fragments",
            count=2,
            audio_mode="native",
            creative_profile="paper_collage",
        )
        self.assertEqual(len(prompts), 2)
        self.assertTrue(all("intentional tactile paper collage" in prompt for prompt in prompts))


class MainAppH3SkillProfileTests(unittest.TestCase):
    def test_main_optimizer_auto_detects_profile_and_returns_it(self):
        import app

        workflow = {"20": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {}}}
        result = app._prompt_strategy_optimize_result(
            "做一个极简产品广告视频，展示瓶身材质和开盖动作",
            "minimax_h3",
            "i2v_minimax_h3_uncen_int8_convrot.json",
            workflow,
            {"20::__duration_seconds": "5"},
            allow_llm=False,
        )
        self.assertEqual(result["creative_skill_profile"], "minimalist_product_ad_generator")
        self.assertIn("clean full-frame product film", result["optimized_prompt"])
        self.assertEqual(result["visual_brief"]["creative_skill_profile"], "minimalist_product_ad_generator")

    def test_main_h3_llm_payload_contains_profile_contract(self):
        import app

        workflow = {"20": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {}}}
        fields = {"__user_prompt": "做一个有歌词的音乐 MV", "__duration_seconds": "10"}
        contract = app._prompt_strategy_contract(
            "minimax_h3",
            "music_video.json",
            workflow,
            fields,
        )
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["system"] = messages[0]["content"]
            content = messages[-1]["content"]
            captured["payload"] = json.loads(content[0]["text"])
            return json.dumps({
                "mode": "T2VA",
                "prompt_sections": {
                    "integrated_multimodal_description": "[Shot 1] A singer performs in a studio.",
                    "overall_soundscape": "The supplied music drives the performance.",
                    "non_diegetic_music": "N/A",
                },
                "final_prompt": "[Shot 1] A singer performs in a studio.",
            })

        app._llm_compile_minimax_h3_prompt(
            fields["__user_prompt"],
            app.PROMPT_STRATEGIES["minimax_h3"],
            contract,
            {"mode": "T2VA", "endpoint": "minimax/h3/text-to-video", "video_length_sec": 10},
            {"video_length_sec": 10, "audio_mode": "native"},
            chat_fn=fake_chat,
        )
        self.assertEqual(captured["payload"]["creative_skill_profile"], "music_video_subtitle_generator")
        self.assertEqual(
            captured["payload"]["creative_skill_contract"]["source"],
            "MiniMax-H3/skills/music-video-subtitle-generator",
        )
        self.assertIn("music window as the timing spine", captured["system"])


if __name__ == "__main__":
    unittest.main()
