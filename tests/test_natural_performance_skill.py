import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from modules.prompt_optimizer import run_llm_prompt_optimizer


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "deploy/comfyui/ComfyUI-EZ-H3-PromptDirector"
PACKAGE = "ez_natural_performance_tests"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(PLUGIN)]
sys.modules[PACKAGE] = package
CORE = importlib.import_module(f"{PACKAGE}.core")
NODES = importlib.import_module(f"{PACKAGE}.nodes")
PROFILES = importlib.import_module(f"{PACKAGE}.skill_profiles")


class NaturalPerformanceIntegrationTests(unittest.TestCase):
    def test_video_request_receives_shared_skill_but_image_does_not(self):
        captured = []

        def chat(messages, **kwargs):
            captured.append(json.dumps(messages, ensure_ascii=False))
            return "她目光停住，嘴唇微张后合拢。"

        run_llm_prompt_optimizer("她很震惊", prompt_mode="video", chat_fn=chat)
        run_llm_prompt_optimizer("开心的女孩", prompt_mode="image", chat_fn=chat)
        self.assertIn(PROFILES.PERFORMANCE_GUIDANCE, json.loads(captured[0])[-1]["content"])
        self.assertNotIn("NATURAL PERFORMANCE", captured[1])

    def test_all_h3_profiles_compose_performance_without_changing_selection(self):
        for profile in PROFILES.PROFILE_DEFINITIONS:
            with self.subTest(profile=profile):
                contract = PROFILES.profile_contract(profile)
                self.assertEqual(contract["id"], profile)
                self.assertEqual(contract["performance_skill"]["scope"], "llm_rewrite_guidance")
                guidance = CORE.system_prompt(profile)
                self.assertIn(PROFILES.PERFORMANCE_GUIDANCE, guidance)
                self.assertIn(PROFILES.H3_PERFORMANCE_GUIDANCE, guidance)

    def test_real_node_request_and_normalization_keep_concrete_action_and_silent_contract(self):
        action = "[Shot 1] From 0.00 to 5.00 seconds, her gaze pauses, her lips part slightly then settle."
        data = {"mode": "T2VA", "references": [], "prompt_sections": {
            "integrated_multimodal_description": action,
            "overall_soundscape": "N/A", "non_diegetic_music": "N/A",
        }}
        captured = []

        def chat(messages, **kwargs):
            captured.append(messages)
            return data

        with mock.patch.object(NODES, "_chat_json", side_effect=chat), mock.patch.object(NODES, "_cached", return_value=None):
            result = NODES.EZ_H3_MultimodalPromptDirector().direct(
                "她看到来人很震惊。固定镜头，一镜到底。", "T2VA", 5, "silent", 0.15, 1800,
            )
        self.assertIn(PROFILES.PERFORMANCE_GUIDANCE, captured[0][0]["content"])
        self.assertIn("her lips part slightly then settle", result[0])
        self.assertEqual(result[0].count("[Shot 1]"), 1)
        self.assertNotIn("[Shot 2]", result[0])
        self.assertIn("overall_soundscape: N/A", result[0])
        self.assertIn("non_diegetic_music: N/A", result[0])
        self.assertNotIn("NATURAL PERFORMANCE", result[0])
        self.assertNotIn("H3 PERFORMANCE ADAPTER", result[0])

    def test_app_h3_system_uses_same_packaged_skill(self):
        import app
        guidance = app._minimax_h3_official_system_prompt()
        self.assertIn(PROFILES.PERFORMANCE_GUIDANCE, guidance)
        self.assertIn(PROFILES.H3_PERFORMANCE_GUIDANCE, guidance)

    def test_generation_fallback_does_not_leak_instruction_catalog(self):
        result = CORE.deterministic_result("悲伤的雨夜空街，无人", "T2VA", 5, CORE.MediaCounts(), "silent")
        self.assertNotIn("NATURAL PERFORMANCE", result["prompt_h3"])
        self.assertNotIn("lip corners", result["prompt_h3"])


if __name__ == "__main__":
    unittest.main()
