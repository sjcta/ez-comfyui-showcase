from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PromptClearUiTests(unittest.TestCase):
    def test_clear_prompt_clears_visible_editor_and_hidden_value(self):
        ui_js = (ROOT / "static/js/modules/ui.js").read_text()

        self.assertIn("var editor = $('#promptInputEditor');", ui_js)
        self.assertIn("if (editor) editor.innerHTML = '';", ui_js)
        self.assertIn("inp.value = '';", ui_js)
        self.assertIn("(editor || inp).focus();", ui_js)
        self.assertIn("CW.syncClearPromptButton();", ui_js)


if __name__ == "__main__":
    unittest.main()
