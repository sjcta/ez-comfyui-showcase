import json
import unittest
from pathlib import Path
from unittest import mock

import app
from modules import qwen_image_21_prompt_skill as skill


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"


class QwenImage21PromptSkillTests(unittest.TestCase):
    def setUp(self):
        app._PROMPT_STRATEGY_LLM_CACHE.clear()

    def _workflow(self, name: str) -> dict:
        return json.loads((WORKFLOW_DIR / name).read_text(encoding="utf-8"))

    def test_all_retained_qwen_workflows_use_the_dedicated_strategy(self):
        for name in sorted(skill.QWEN_IMAGE_21_WORKFLOWS):
            with self.subTest(workflow=name):
                self.assertTrue(skill.is_qwen_image_21_workflow(name))
                self.assertEqual(
                    app._resolve_auto_prompt_strategy(name, self._workflow(name), {}),
                    app.PROMPT_STRATEGY_QWEN_IMAGE_21,
                )

    def test_t2i_uses_pinned_skill_contract_and_keeps_ratio_out_of_prompt(self):
        workflow_name = "t2i_qwen_image_21_gguf.json"
        workflow = self._workflow(workflow_name)
        fields = {"4::prompt": "一只猫举着写有新品的牌子", "5::width": 1024, "5::height": 1536}

        def fake_chat(messages, **kwargs):
            self.assertIn("Descriptive prose must be English", messages[0]["content"])
            self.assertIsInstance(messages[1]["content"], str)
            self.assertEqual(kwargs["response_format"], {"type": "json_object"})
            return json.dumps(
                {
                    "rewritten_prompt": 'A curious cat holds a clean sign reading "新品" in a softly lit studio. The balanced vertical composition keeps the cat centered.',
                    "wh_ratio": "2:3",
                    "ratio_follow": None,
                },
                ensure_ascii=False,
            )

        with mock.patch.object(app, "_prompt_strategy_llm_enabled", return_value=True):
            result = app._prompt_strategy_optimize_result(
                fields["4::prompt"],
                "auto",
                workflow_name,
                workflow,
                fields,
                allow_llm=True,
                chat_fn=fake_chat,
            )

        self.assertEqual(result["prompt_strategy"], "qwen_image_21")
        self.assertEqual(result["recommended_ratio"], "2:3")
        self.assertNotIn("2:3", result["optimized_prompt"])
        self.assertIn('"新品"', result["optimized_prompt"])
        self.assertEqual(result["prompt_strategy_qwen_image_21_version"], skill.SKILL_VERSION)

    def test_edit_sends_reference_image_and_preserves_ratio_follow(self):
        workflow_name = "i2i_qwen_image_21_bf16.json"
        workflow = self._workflow(workflow_name)
        fields = {"1::image": "reference.png", "5::prompt": "把外套改成蓝色，其他不变"}

        def fake_chat(messages, **kwargs):
            self.assertIn("only the requested changes", messages[0]["content"])
            content = messages[1]["content"]
            self.assertEqual(content[1]["image_url"]["url"], "data:image/png;base64,TEST")
            return json.dumps(
                {
                    "rewritten_prompt": "将参考图中人物的外套颜色精确改为深蓝色，保持人物身份、五官、姿态、构图、背景、镜头角度和光影等所有未指定内容不变。",
                    "wh_ratio": None,
                    "ratio_follow": "<image1>",
                },
                ensure_ascii=False,
            )

        with mock.patch.object(app, "_prompt_strategy_llm_enabled", return_value=True), mock.patch.object(
            app, "_resolve_input_image_path", return_value="/tmp/reference.png"
        ), mock.patch.object(app, "image_to_data_url", return_value="data:image/png;base64,TEST"):
            result = app._prompt_strategy_optimize_result(
                fields["5::prompt"],
                "qwen_image_21",
                workflow_name,
                workflow,
                fields,
                allow_llm=True,
                chat_fn=fake_chat,
            )

        self.assertEqual(result["ratio_follow"], "<image1>")
        self.assertTrue(result["visual_brief"]["vision_used"])
        self.assertNotIn("<image1>", result["optimized_prompt"])

    def test_edit_without_uploaded_reference_fails_closed(self):
        workflow_name = "i2i_qwen_image_21_gguf.json"
        with mock.patch.object(app, "_prompt_strategy_llm_enabled", return_value=True):
            with self.assertRaisesRegex(app.QwenImage21PromptSkillError, "先上传参考图"):
                app._prompt_strategy_optimize_result(
                    "把衣服改成蓝色",
                    "qwen_image_21",
                    workflow_name,
                    self._workflow(workflow_name),
                    {"5::prompt": "把衣服改成蓝色"},
                    allow_llm=True,
                    chat_fn=lambda *args, **kwargs: self.fail("missing reference must not reach VLM"),
                )

    def test_edit_sends_two_ordered_reference_images(self):
        workflow_name = "i2i_qwen_image_21_viggle_turbo_bf16.json"
        workflow = self._workflow(workflow_name)
        fields = {
            "1::__image_reference_mode": "multi",
            "1::__multi_reference_images": json.dumps(["subject.png", "style.png"]),
            "5::prompt": "保留参考图1的主体，使用参考图2的环境",
        }

        def fake_chat(messages, **kwargs):
            content = messages[1]["content"]
            urls = [item["image_url"]["url"] for item in content if item["type"] == "image_url"]
            self.assertEqual(urls, ["data:image/png;base64,subject", "data:image/png;base64,style"])
            self.assertIn('"reference_image_count":2', content[0]["text"])
            return json.dumps(
                {
                    "rewritten_prompt": "保留参考图1的主体身份与外观，将其自然置于参考图2的环境中，保持其余未指定内容稳定。",
                    "wh_ratio": None,
                    "ratio_follow": "<image1>",
                },
                ensure_ascii=False,
            )

        with mock.patch.object(app, "_prompt_strategy_llm_enabled", return_value=True), mock.patch.object(
            app, "_resolve_input_image_path", side_effect=lambda name: f"/tmp/{name}"
        ), mock.patch.object(
            app, "image_to_data_url", side_effect=["data:image/png;base64,subject", "data:image/png;base64,style"]
        ):
            result = app._prompt_strategy_optimize_result(
                fields["5::prompt"],
                "qwen_image_21",
                workflow_name,
                workflow,
                fields,
                allow_llm=True,
                chat_fn=fake_chat,
            )

        self.assertEqual(result["visual_brief"]["reference_image_count"], 2)
        self.assertEqual(result["visual_brief"]["format"], "2-reference image edit")

    def test_frontend_optimize_button_routes_qwen_directly(self):
        source = (ROOT / "static" / "js" / "modules" / "generate.js").read_text(encoding="utf-8")
        self.assertIn("_isQwenImage21CurrentWorkflow()", source)
        self.assertIn("runPromptOptimizeChoice('strategy', 'qwen_image_21')", source)
        self.assertIn("Qwen-Image 2.1 提示词优化完成", source)


if __name__ == "__main__":
    unittest.main()
