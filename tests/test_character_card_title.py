import unittest

from modules.character_card_title import (
    DEFAULT_CHARACTER_CARD_TITLE,
    build_character_card_title_messages,
    generate_character_card_title,
    is_auto_character_card_title,
    normalize_character_card_title,
)


class CharacterCardTitleTests(unittest.TestCase):
    def test_default_and_legacy_titles_request_auto_generation(self):
        for value in ("", "auto", "自动生成", "CHARACTER DESIGN SHEET", "角色设定卡"):
            self.assertTrue(is_auto_character_card_title(value))
        self.assertFalse(is_auto_character_card_title("赤焰锦衣卫"))

    def test_title_response_is_normalized_to_one_short_line(self):
        self.assertEqual(normalize_character_card_title('```text\n标题：赤焰锦衣卫\n```'), "赤焰锦衣卫")
        self.assertEqual(normalize_character_card_title('{"title":"月下青衫剑客"}'), "月下青衫剑客")
        self.assertEqual(normalize_character_card_title(""), DEFAULT_CHARACTER_CARD_TITLE)

    def test_llm_title_uses_prompt_but_does_not_modify_it(self):
        calls = []

        def fake_chat(messages, **kwargs):
            calls.append((messages, kwargs))
            return "标题：赤焰锦衣卫"

        prompt = "成年男性，深红色飞鱼服，古代锦衣卫，长刀，冷峻气质"
        title = generate_character_card_title(prompt, style="realistic", chat_fn=fake_chat)
        self.assertEqual(title, "赤焰锦衣卫")
        self.assertEqual(len(calls), 1)
        self.assertIn(prompt, calls[0][0][1]["content"])
        self.assertEqual(calls[0][1]["max_tokens"], 48)

    def test_prompt_messages_request_title_only(self):
        messages = build_character_card_title_messages("武侠男主角", "anime")
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("Return only one title", messages[0]["content"])
        self.assertIn("武侠男主角", messages[1]["content"])


if __name__ == "__main__":
    unittest.main()
