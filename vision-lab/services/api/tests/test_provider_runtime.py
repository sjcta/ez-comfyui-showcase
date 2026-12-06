import json
import unittest

from vision_lab_api.provider_runtime import primary_result_for_operation


class ReverseImageDisplayPromptTest(unittest.TestCase):
    def test_reverse_image_depths_have_distinct_plain_prompt_outputs(self) -> None:
        structured = {
            "visual_spec": {
                "画面总体概述": (
                    "室内走廊中的情绪化人像，主体靠右，"
                    "冷绿色低饱和胶片调色。"
                ),
                "构图与镜头": (
                    "竖构图中景特写，人物占画面右侧三分之一，"
                    "背景浅景深虚化。"
                ),
                "主体拆解": (
                    "年轻女性侧身倚靠墙壁，闭眼或低眉，"
                    "右手在面部前方夹着香烟。"
                ),
                "空间关系与层次": (
                    "前景为人物上半身，中景是墙面支撑点，"
                    "背景是模糊门框与灯光。"
                ),
                "光线": (
                    "柔和漫射冷光从走廊上方落下，暗部保留青绿色阴影。"
                ),
                "颜色与色调": (
                    "黑色背心和湿发压低亮度，整体低对比冷绿色。"
                ),
                "风格与质感": (
                    "日系胶片摄影、颗粒感、低饱和、忧郁静态氛围。"
                ),
                "关键保留点": (
                    "保持闭眼低眉、手持香烟、烟雾、靠墙姿态和走廊虚化。"
                ),
            },
            "visual_evidence": {
                "primary_subject": "年轻女性",
                "subject_type": "person",
                "visible_body_range": "头部至腰胯区域可见",
                "support_points": "背部和肩部贴近右侧墙壁",
                "hand_endpoints": "右手夹烟位于面部前方",
            },
            "expert_observations": {
                "构图": (
                    "人物位于中右区域，"
                    "墙面与走廊纵深形成向左后方的视觉引导。"
                ),
                "摄影": (
                    "中景特写与浅景深压缩背景，"
                    "使面部、手部和香烟成为视觉重心。"
                ),
                "色彩": "冷绿色覆盖墙面和暗部，黑色服装压低亮度。",
                "肢体": (
                    "头部轻微后仰，肩线贴墙，右肘弯曲带动手腕靠近嘴部。"
                ),
                "表情": (
                    "闭眼或低眉削弱视线交流，形成疲惫、忧郁和沉静的情绪。"
                ),
                "氛围": "烟雾、走廊暗部和胶片颗粒共同形成夜间电影感。",
            },
            "fact_cards": [
                {
                    "dimension": "手部道具",
                    "visible_content": "右手夹着点燃香烟，烟雾在面部前方扩散",
                    "location": "中右上区域",
                    "evidence": "手指和烟体可见",
                    "confidence": "high",
                    "allow_positive": True,
                }
            ],
            "expert_review": {
                "summary": (
                    "主体姿态、烟雾、冷绿色调和浅景深"
                    "是复刻优先级最高的要素。"
                )
            },
            "keyword_prompt": (
                "年轻女性，侧脸，闭眼，黑色湿发，黑色细吊带背心，"
                "手持香烟，烟雾，倚靠走廊墙壁，低饱和冷绿色调，"
                "胶片颗粒感，忧郁氛围"
            ),
        }
        parsed = {
            "json": json.dumps(structured, ensure_ascii=False),
            "prompt_zh": structured["keyword_prompt"],
        }

        standard = primary_result_for_operation(
            "reverse_image",
            {"depth": "standard"},
            parsed,
            "",
            {"output_language": "中文"},
        )
        advanced = primary_result_for_operation(
            "reverse_image",
            {"depth": "advanced"},
            parsed,
            "",
            {"output_language": "中文"},
        )
        expert = primary_result_for_operation(
            "reverse_image",
            {"depth": "expert"},
            parsed,
            "",
            {"output_language": "中文"},
        )

        self.assertEqual(standard, structured["keyword_prompt"])
        self.assertTrue(advanced.startswith(structured["keyword_prompt"]))
        self.assertTrue(expert.startswith(structured["keyword_prompt"]))
        self.assertNotIn("复刻主提示词:", advanced)
        self.assertNotIn("复刻目标:", expert)
        self.assertIn("主体与姿态", advanced)
        self.assertIn("光线与色彩", advanced)
        self.assertIn("主体骨架与动作控制", expert)
        self.assertIn("可见证据锁定", expert)
        self.assertNotEqual(standard, advanced)
        self.assertNotEqual(advanced, expert)


if __name__ == "__main__":
    unittest.main()
