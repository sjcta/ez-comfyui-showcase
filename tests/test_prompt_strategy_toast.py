from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PromptStrategyToastUiTests(unittest.TestCase):
    def test_minimax_h3_success_toast_is_concise(self):
        source = (ROOT / "static/js/modules/generate.js").read_text()
        start = source.index("if (resolvedId === 'minimax_h3'")
        end = source.index("return {", start)
        h3_block = source[start:end]

        self.assertIn("'视频脚本优化完成'", h3_block)
        self.assertIn("'视频脚本优化完成（本地模板）'", h3_block)
        self.assertNotIn("推荐端点", h3_block)
        self.assertNotIn("已识别", h3_block)
        self.assertNotIn("vLLM", h3_block)

    def test_video_prompt_optimizer_toggles_back_to_original_prompt(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("var _promptOptimizationToggleState = null;", generate_js)
        self.assertIn("function _restorePromptOptimizationIfActive()", generate_js)
        self.assertIn("已返回原提示词", generate_js)
        self.assertIn("if (copy.mode === 'video_script' && _restorePromptOptimizationIfActive()) return;", generate_js)
        self.assertIn("if (copy.mode === 'video_script') _setPromptOptimizationToggle(raw, result.optimized);", generate_js)
        self.assertIn('aria-pressed="false"', generate_js)
        self.assertIn('data-default-title="', generate_js)
        self.assertIn("_handlePromptOptimizationInput", generate_js)
        self.assertIn(".prompt-tool-btn-vibrant.is-optimized", css)
        self.assertIn("0 0 18px rgba(245,158,11,.28)", css)


if __name__ == "__main__":
    unittest.main()
