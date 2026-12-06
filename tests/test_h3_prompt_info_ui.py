import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class H3PromptInfoUiContractTests(unittest.TestCase):
    def test_lightbox_contains_h3_info_button_and_modal(self):
        html = (ROOT / "static/index.html").read_text()
        self.assertIn('id="lbH3PromptInfoBtn"', html)
        self.assertIn('id="h3PromptInfoModal"', html)
        self.assertIn('id="h3PromptInfoStages"', html)
        self.assertIn('id="h3PromptInfoText"', html)

    def test_history_module_hydrates_and_copies_final_prompt(self):
        js = (ROOT / "static/js/modules/history.js").read_text()
        for token in (
            "openLBH3PromptInfo",
            "getHistoryDetail(item)",
            "final_prompt",
            "var finalPrompt = String(",
            "var text = _h3FinalPromptText(detail) || initialText",
            "function _h3FinalPromptStages(item, text)",
            "class=\"h3-prompt-info-stage\"",
            "_isMinimaxH3HistoryItem(item) && !!_h3FinalPromptText(item)",
            "copyLBH3Prompt",
        ):
            self.assertIn(token, js)

    def test_static_cache_versions_are_synchronized(self):
        html = (ROOT / "static/index.html").read_text()
        loader = (ROOT / "static/js/module_loader.js").read_text()
        self.assertIn("1787076200", html)
        self.assertIn("1787076200", loader)

    def test_h3_prompt_info_modal_stays_above_video_lightbox(self):
        css = (ROOT / "static/css/style.css").read_text()
        self.assertIn(".h3-prompt-info-modal {\n  z-index: 10070 !important;", css)


if __name__ == "__main__":
    unittest.main()
