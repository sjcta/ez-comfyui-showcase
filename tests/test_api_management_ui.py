from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ApiManagementUiContractTests(unittest.TestCase):
    def test_user_menu_and_management_actions_are_registered(self):
        auth_js = (ROOT / "static/js/modules/auth.js").read_text(encoding="utf-8")
        self.assertIn("CW.auth.showApiManagement()", auth_js)
        self.assertIn('data-api-action="copy-agent-connect"', auth_js)
        self.assertIn('data-api-action="copy-key"', auth_js)
        self.assertIn('data-api-action="revoke"', auth_js)
        self.assertIn("复制 Agent 连接说明", auth_js)
        self.assertIn("请访问以下地址读取 EZ ComfyUI Agent Skill", auth_js)
        self.assertIn("提交生成任务、查询任务状态并获取任务结果", auth_js)
        self.assertIn("一次性授权入口，不是 API key", auth_js)
        self.assertIn("不能直接放进 Authorization: Bearer", auth_js)
        self.assertIn("当前页面可反复复制", auth_js)
        self.assertNotIn("Agent Skill URL", auth_js)
        self.assertNotIn("_apiSkillContent", auth_js)
        self.assertNotIn("skillResult", auth_js)
        self.assertNotIn('data-api-action="download-skill"', auth_js)
        self.assertNotIn('data-api-action="rotate"', auth_js)
        self.assertNotIn("api-management-hero", auth_js)
        self.assertNotIn("api-flow-list", auth_js)

    def test_management_styles_include_mobile_layout(self):
        css = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
        self.assertIn(".api-management-modal", css)
        self.assertIn(".api-management-section", css)
        self.assertIn(".api-create-form", css)
        self.assertIn(".api-key-reveal", css)
        self.assertIn(".api-key-row {", css)
        self.assertIn("@media(max-width:760px)", css)


if __name__ == "__main__":
    unittest.main()
