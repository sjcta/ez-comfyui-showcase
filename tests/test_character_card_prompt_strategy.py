import json
import unittest

import app


class CharacterCardPromptStrategyTests(unittest.TestCase):
    def setUp(self):
        self.workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "成年亚洲女性，28岁"},
                "_meta": {"title": "角色设定图纯提示词"},
            },
            "2": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "low quality"},
                "_meta": {"title": "角色设定图反向提示词"},
            },
        }

    def test_normal_submit_defaults_to_character_card_strategy(self):
        fields = {
            "1::text": "成年亚洲女性，28岁",
            "2::text": "low quality",
            "__user_prompt": "成年亚洲女性，28岁",
        }

        out = app._apply_prompt_strategy_to_fields(
            self.workflow,
            fields,
            "character_card_prompt_sheet_qwen.json",
            "none",
            allow_llm=False,
        )

        self.assertEqual(out["__prompt_strategy_requested"], "none")
        self.assertEqual(out["__prompt_strategy_id"], app.PROMPT_STRATEGY_CHARACTER_CARD)
        self.assertEqual(out["__prompt_strategy_engine"], "deterministic")
        self.assertIn("严格分成三条横向区域", out["1::text"])
        self.assertIn("皮肤微纹理", out["1::text"])
        self.assertIn("材质按物理规律表现", out["1::text"])
        self.assertIn("plastic skin", out["2::text"])
        self.assertIn("cropped head", out["2::text"])

    def test_style_preset_is_applied_without_leaking_json_to_qwen(self):
        fields = {
            "1::text": json.dumps(
                {
                    "prompt": "an adult Asian woman, 28 years old",
                    "style": {"label": "3D", "preset_id": "premium_3d"},
                },
                ensure_ascii=False,
            ),
            "2::text": "low quality",
            "__user_prompt": "an adult Asian woman, 28 years old",
            "__style_preset_id": "premium_3d",
            "__style_prompt_text": json.dumps(
                {
                    "label": "3D",
                    "general_style": "High-end 3D render aesthetic with PBR materials",
                },
                ensure_ascii=False,
            ),
        }

        strategy_fields = app._apply_prompt_strategy_to_fields(
            self.workflow,
            fields,
            "character_card_prompt_sheet_qwen.json",
            "none",
            allow_llm=False,
        )
        normalized = app._normalize_workflow_field_values(
            self.workflow,
            strategy_fields,
            "character_card_prompt_sheet_qwen.json",
            allow_llm=False,
        )

        self.assertNotIsInstance(normalized["1::text"], dict)
        self.assertNotIn('"style"', normalized["1::text"])
        self.assertIn("high-end CG/3D production render", normalized["1::text"])
        self.assertIn("exactly three horizontal bands", normalized["1::text"])
        self.assertIn("PBR materials", normalized["1::text"])

    def test_auto_contract_exposes_layout_quality_and_selected_style(self):
        fields = {
            "__user_prompt": "adult Asian woman character",
            "__style_preset_id": "hyperrealistic",
        }
        contract = app._prompt_strategy_contract(
            app.PROMPT_STRATEGY_CHARACTER_CARD,
            "character_card_prompt_sheet_qwen.json",
            self.workflow,
            fields,
        )

        self.assertEqual(contract["aspect_ratio"], "fixed portrait 3:4, 1536x2048")
        self.assertIn("exactly three horizontal bands", contract["layout_lock"])
        self.assertIn("natural skin microtexture", contract["rendering_quality_lock"])
        self.assertEqual(contract["style_preset"]["id"], "hyperrealistic")

    def test_llm_result_is_hardened_when_it_omits_sheet_gates(self):
        fields = {
            "1::text": "adult Asian woman character",
            "2::text": "low quality",
            "__user_prompt": "adult Asian woman character",
        }

        def fake_chat(messages, **kwargs):
            payload = json.loads(messages[-1]["content"])
            self.assertEqual(payload["selected_strategy"]["id"], app.PROMPT_STRATEGY_CHARACTER_CARD)
            self.assertEqual(payload["style_preset"]["id"], "default_realistic")
            return json.dumps(
                {
                    "visual_brief": {"main_visual_subject": "adult Asian woman character"},
                    "final_prompt": "A beautiful adult Asian woman character in a clean studio setting.",
                    "negative_prompt": "low quality",
                },
                ensure_ascii=False,
            )

        app._PROMPT_STRATEGY_LLM_CACHE.clear()
        out = app._apply_prompt_strategy_to_fields(
            self.workflow,
            fields,
            "character_card_prompt_sheet_qwen.json",
            "none",
            allow_llm=True,
            chat_fn=fake_chat,
        )

        self.assertEqual(out["__prompt_strategy_engine"], "llm")
        self.assertIn("exactly three horizontal bands", out["1::text"])
        self.assertIn("natural skin microtexture", out["1::text"])


if __name__ == "__main__":
    unittest.main()
