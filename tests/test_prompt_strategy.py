import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import app


class PromptStrategyTests(unittest.TestCase):
    def test_minimax_h3_three_reference_images_reach_multimodal_payload(self):
        workflow = {"20": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {}}}
        with TemporaryDirectory() as temp_dir:
            paths = []
            for index in range(1, 4):
                path = Path(temp_dir) / f"reference-{index}.png"
                path.write_bytes(b"test image payload")
                paths.append(str(path))
            fields = {
                "20::prompt": "三张参考图中的人物在雨夜相遇",
                "20::__multi_reference_images": json.dumps(paths),
            }

            def fake_chat(messages, **kwargs):
                content = messages[-1]["content"]
                payload = json.loads(content[0]["text"])
                self.assertEqual(payload["reference_image_count"], 3)
                self.assertEqual(
                    len([part for part in content if part.get("type") == "image_url"]),
                    3,
                )
                self.assertEqual(kwargs["timeout"], app.PROMPT_STRATEGY_H3_LLM_TIMEOUT)
                return json.dumps(
                    {
                        "mode": "Ref2VA",
                        "references": [
                            {
                                "index": index,
                                "role": "scene_environment",
                                "retention": "fully_preserved",
                                "content": f"reference {index}",
                            }
                            for index in range(1, 4)
                        ],
                        "prompt_sections": {
                            "subject_definitions": "@图1 @图2 @图3",
                            "summary": "[reference generation] three references",
                            "retention_analysis": "all references preserved",
                            "detailed_description": "[Shot 1] The subjects meet in rain.",
                            "overall_soundscape": "Rain and footsteps.",
                            "non_diegetic_music": "N/A",
                        },
                    },
                    ensure_ascii=False,
                )

            with mock.patch(
                "modules.llm_client.image_to_data_url",
                return_value="data:image/png;base64,TEST",
            ):
                result = app._prompt_strategy_optimize_result(
                    fields["20::prompt"],
                    "minimax_h3",
                    "i2v_minimax_h3_uncen_int8_convrot.json",
                    workflow,
                    fields,
                    allow_llm=True,
                    chat_fn=fake_chat,
                )

        references = result["visual_brief"]["reference_inputs"]
        self.assertEqual(references["reference_image_count"], 3)
        self.assertEqual(references["vllm_referenced_image_count"], 3)
        self.assertFalse(references["references_mismatch"])
        self.assertIn("@图3", result["optimized_prompt"])

    def test_minimax_h3_timeout_reports_request_timeout_without_fake_skeleton(self):
        workflow = {"20": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {}}}
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "reference.png"
            path.write_bytes(b"test image payload")
            fields = {
                "20::prompt": "人物转身",
                "20::__multi_reference_images": json.dumps([str(path)]),
            }

            def timeout_chat(*args, **kwargs):
                self.assertEqual(kwargs["timeout"], app.PROMPT_STRATEGY_H3_LLM_TIMEOUT)
                raise RuntimeError("The read operation timed out")

            with mock.patch(
                "modules.llm_client.image_to_data_url",
                return_value="data:image/png;base64,TEST",
            ), self.assertRaises(app.PromptStrategyVisionRequiredError) as context:
                app._prompt_strategy_optimize_result(
                    fields["20::prompt"],
                    "minimax_h3",
                    "i2v_minimax_h3_uncen_int8_convrot.json",
                    workflow,
                    fields,
                    allow_llm=True,
                    chat_fn=timeout_chat,
                )

        message = str(context.exception)
        self.assertIn("请求超时", message)
        self.assertIn(f"{app.PROMPT_STRATEGY_H3_LLM_TIMEOUT:g}", message)
        self.assertNotIn("通用骨架提示词", message)

    def test_minimax_h3_upload_path_preserves_absolute_paths(self):
        root = Path(__file__).resolve().parents[1]
        absolute = str(root / "data" / "input" / "example.png")

        self.assertEqual(app._resolve_minimax_h3_upload_path(absolute), absolute)
        self.assertEqual(
            app._resolve_minimax_h3_upload_path("example.png"),
            absolute,
        )

    def test_minimax_h3_reference_optimization_fails_closed_without_vision(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        fields = {
            "20::prompt": "@图1",
            "20::__multi_reference_images": json.dumps(["example.png"]),
            "20::__duration_seconds": "10",
            "20::width": 864,
            "20::height": 480,
        }

        def failing_chat(messages, **kwargs):
            raise RuntimeError("vision offline")

        with self.assertRaises(app.PromptStrategyVisionRequiredError):
            app._prompt_strategy_optimize_result(
                "@图1",
                "minimax_h3",
                workflow_name,
                workflow,
                fields,
                allow_llm=True,
                chat_fn=failing_chat,
            )

    def test_minimax_h3_reference_optimization_rejects_unresolved_media(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        fields = {
            "20::prompt": "@图1",
            "20::__multi_reference_images": json.dumps(["missing-reference.png"]),
            "20::__duration_seconds": "10",
        }

        with self.assertRaisesRegex(app.PromptStrategyVisionRequiredError, "没有解析到可读的图片或视频"):
            app._prompt_strategy_optimize_result(
                "@图1",
                "minimax_h3",
                workflow_name,
                workflow,
                fields,
                allow_llm=True,
                chat_fn=lambda *args, **kwargs: self.fail("unresolved media must not reach the LLM"),
            )

    def test_minimax_h3_optimizer_reads_unified_reference_media_and_returns_at_tokens(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        fields = {
            "20::prompt": "让人物缓慢转身看向镜头",
            "20::__multi_reference_images": json.dumps(["example.png"]),
            "20::__reference_video": "sample.mp4",
            "20::__reference_audio": "sample.wav",
            "20::length": 124,
            "20::width": 864,
            "20::height": 480,
        }

        def fake_chat(messages, **kwargs):
            self.assertEqual(kwargs.get("response_format"), {"type": "json_object"})
            user_content = messages[-1]["content"]
            self.assertIsInstance(user_content, list)
            self.assertTrue(any(part.get("type") == "image_url" for part in user_content))
            payload = json.loads(user_content[0]["text"])
            self.assertEqual(payload["reference_image_count"], 1)
            self.assertTrue(payload["reference_video_provided"])
            self.assertTrue(payload["reference_audio_provided"])
            self.assertIn("@图N", messages[0]["content"])
            return json.dumps(
                {
                    "endpoint_recommendation": "reference-to-video",
                    "recommended_ratio": "16:9",
                    "references": [
                        {
                            "index": 1,
                            "role": "identity_appearance",
                            "retention": "fully_preserved",
                            "content": "图中主体穿着红色外套，站在明亮室内",
                        }
                    ],
                    "six_block": {
                        "style_contract": "保持主体服装、身份与室内光线",
                        "timeline": ["[0s-5.2s] 主体缓慢转身并看向镜头"],
                        "camera": "稳定中景跟拍",
                        "audio": "室内环境声",
                        "on_screen_text": [],
                        "negatives": ["不要变形"],
                    },
                    "final_prompt": "【风格契证】保持 <Picture 1> 的红色外套与室内光线。\n"
                    "【时间线】[0s-5.2s] 主体缓慢转身并看向镜头。\n"
                    "【摄像机】稳定中景跟拍。\n【音频】室内环境声。",
                    "negative_prompt": "不要变形",
                },
                ensure_ascii=False,
            )

        result = app._prompt_strategy_optimize_result(
            fields["20::prompt"],
            "minimax_h3",
            workflow_name,
            workflow,
            fields,
            allow_llm=True,
            chat_fn=fake_chat,
        )

        self.assertEqual(result["prompt_strategy_engine"], "llm")
        self.assertEqual(result["endpoint_hint"]["endpoint"], "minimax/h3/reference-to-video")
        self.assertIn("@图1", result["optimized_prompt"])
        self.assertIn("@视频1", result["optimized_prompt"])
        self.assertIn("@音频1", result["optimized_prompt"])
        self.assertNotIn("<Picture 1>", result["optimized_prompt"])
        ref_inputs = result["visual_brief"]["reference_inputs"]
        self.assertEqual(ref_inputs["reference_image_count"], 1)
        self.assertEqual(ref_inputs["vllm_referenced_image_count"], 1)
        self.assertFalse(ref_inputs["references_mismatch"])

    def test_minimax_h3_optimizer_uses_selected_duration_for_timeline(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        fields = {
            "20::prompt": "人物抬手并看向镜头",
            "20::__multi_reference_images": "[]",
            "20::__duration_seconds": "10",
            "20::length": 124,
            "20::width": 864,
            "20::height": 480,
        }

        def fake_chat(messages, **kwargs):
            payload = json.loads(messages[-1]["content"][0]["text"])
            self.assertEqual(payload["video_length_sec_required"], 10.0)
            self.assertEqual(payload["video_length_field"], "20::__duration_seconds")
            return json.dumps(
                {
                    "endpoint_recommendation": "text-to-video",
                    "recommended_ratio": "16:9",
                    "references": [],
                    "six_block": {
                        "style_contract": "电影感写实画面",
                        "timeline": ["[0s-5s] 抬手", "[5s-10s] 看向镜头"],
                        "camera": "稳定中景",
                        "audio": "同步环境声",
                        "on_screen_text": [],
                        "negatives": ["不要变形"],
                    },
                    "final_prompt": "【时间线】[0s-5s] 抬手。[5s-10s] 看向镜头。",
                    "negative_prompt": "不要变形",
                },
                ensure_ascii=False,
            )

        app._PROMPT_STRATEGY_LLM_CACHE.clear()
        result = app._prompt_strategy_optimize_result(
            fields["20::prompt"],
            "minimax_h3",
            workflow_name,
            workflow,
            fields,
            allow_llm=True,
            chat_fn=fake_chat,
        )

        self.assertEqual(result["endpoint_hint"]["video_length_sec"], 10.0)
        self.assertIn("-10s]", result["optimized_prompt"])

    def test_minimax_h3_cache_key_changes_with_selected_duration(self):
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = {"20": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {}}}
        contract_5 = app._prompt_strategy_contract(
            app.PROMPT_STRATEGY_MINIMAX_H3,
            workflow_name,
            workflow,
            {"20::__duration_seconds": "5"},
        )
        contract_10 = app._prompt_strategy_contract(
            app.PROMPT_STRATEGY_MINIMAX_H3,
            workflow_name,
            workflow,
            {"20::__duration_seconds": "10"},
        )

        self.assertEqual(contract_5["video_length_sec"], 5.0)
        self.assertEqual(contract_10["video_length_sec"], 10.0)
        self.assertNotEqual(
            app._prompt_strategy_llm_cache_key("同一个提示词", "minimax_h3", contract_5),
            app._prompt_strategy_llm_cache_key("同一个提示词", "minimax_h3", contract_10),
        )

    def test_minimax_h3_official_t2va_prompt_uses_three_fields_in_order(self):
        workflow_name = "i2v_minimax_h3_turbo_4step_dual_clock_int8.json"
        workflow = {
            "20": {
                "class_type": "MiniMaxH3ImageToVideo",
                "inputs": {},
            }
        }
        fields = {
            "20::prompt": "A woman walks through a rainy station",
            "20::__duration_seconds": "5",
            "20::width": 864,
            "20::height": 480,
        }

        def fake_chat(messages, **kwargs):
            self.assertIn("official MiniMax-H3 h3-prompt-writing skill", messages[0]["content"])
            self.assertIn("For T2VA", messages[0]["content"])
            self.assertNotIn("Draft each of the six blocks", messages[0]["content"])
            payload = json.loads(messages[-1]["content"][0]["text"])
            self.assertEqual(payload["mode_hint"], "T2VA")
            self.assertEqual(payload["official_skill"], "MiniMax-H3/skills/h3-prompt-writing")
            self.assertEqual(payload["official_skill_version"], app.PROMPT_STRATEGY_MINIMAX_H3_VERSION)
            return json.dumps(
                {
                    "mode": "T2VA",
                    "endpoint_recommendation": "text-to-video",
                    "recommended_ratio": "16:9",
                    "references": [],
                    "prompt_sections": {
                        "integrated_multimodal_description": "[Shot 1] At 00:00.000, a woman walks through a rainy station. [Shot 2] At 00:03.000, the camera follows her toward the platform.",
                        "overall_soundscape": "Rain taps on the station roof while footsteps echo across the wet floor.",
                        "non_diegetic_music": "Sparse piano notes at a slow tempo, fading at the final frame.",
                    },
                    "final_prompt": "ignored because sections are authoritative",
                    "negative_prompt": "must not be copied",
                },
                ensure_ascii=False,
            )

        result = app._prompt_strategy_optimize_result(
            fields["20::prompt"],
            "minimax_h3",
            workflow_name,
            workflow,
            fields,
            allow_llm=True,
            chat_fn=fake_chat,
        )
        prompt = result["optimized_prompt"]
        self.assertEqual(result["visual_brief"]["mode"], "T2VA")
        self.assertLess(
            prompt.index("integrated_multimodal_description:"),
            prompt.index("overall_soundscape:"),
        )
        self.assertLess(
            prompt.index("overall_soundscape:"),
            prompt.index("non_diegetic_music:"),
        )
        self.assertNotIn("At 00:00", prompt)
        self.assertNotIn("six_block", prompt)
        self.assertEqual(result["negative_prompt"], "")

    def test_minimax_h3_official_i2va_alignment_uses_user_reference_token(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_turbo_4step_dual_clock_int8.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        fields = {
            "20::prompt": "The character turns toward the camera",
            "20::__multi_reference_images": json.dumps(["example.png"]),
            "20::__duration_seconds": "5",
        }

        def fake_chat(messages, **kwargs):
            payload = json.loads(messages[-1]["content"][0]["text"])
            self.assertEqual(payload["mode_hint"], "I2VA")
            self.assertTrue(payload["first_frame_provided"])
            return json.dumps(
                {
                    "mode": "I2VA",
                    "references": [{
                        "index": 1,
                        "role": "exact_first_frame",
                        "retention": "fully_preserved",
                        "content": "a person standing beside a rain-covered window",
                    }],
                    "prompt_sections": {
                        "alignment_instruction": "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.",
                        "integrated_multimodal_description": "[Shot 1] The person shown in <Picture 1> remains beside the window and turns toward the camera.",
                        "overall_soundscape": "Rain taps against the glass and a low room tone continues.",
                        "non_diegetic_music": "N/A",
                    },
                },
                ensure_ascii=False,
            )

        result = app._prompt_strategy_optimize_result(
            fields["20::prompt"],
            "minimax_h3",
            workflow_name,
            workflow,
            fields,
            allow_llm=True,
            chat_fn=fake_chat,
        )
        prompt = result["optimized_prompt"]
        self.assertEqual(result["visual_brief"]["mode"], "I2VA")
        self.assertIn("For the target video, at 0.00 seconds into the target video, @图1", prompt)
        self.assertNotIn("<Picture 1>", prompt)
        self.assertIn("integrated_multimodal_description:", prompt)

    def test_minimax_h3_official_ref2va_keeps_six_field_order_and_media_tokens(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        fields = {
            "20::prompt": "The subject slowly turns toward the camera",
            "20::__multi_reference_images": json.dumps(["example.png"]),
            "20::__reference_video": "sample.mp4",
            "20::__reference_audio": "sample.wav",
            "20::__duration_seconds": "10",
        }

        def fake_chat(messages, **kwargs):
            payload = json.loads(messages[-1]["content"][0]["text"])
            self.assertEqual(payload["mode_hint"], "Ref2VA")
            self.assertTrue(payload["reference_video_provided"])
            self.assertTrue(payload["reference_audio_provided"])
            return json.dumps(
                {
                    "mode": "Ref2VA",
                    "references": [{
                        "index": 1,
                        "role": "identity_appearance",
                        "retention": "fully_preserved",
                        "content": "a person in a red coat standing in a bright interior",
                    }],
                    "prompt_sections": {
                        "subject_definitions": "<Subject 1> is the person and interior from <Picture 1>. <Video 1> supplies the camera rhythm. <Audio 2> is an independent audio reference.",
                        "summary": "[reference generation + audio reference] The target video uses <Subject 1>, <Video 1>, and <Audio 2> while the subject turns toward the camera.",
                        "retention_analysis": "<Subject 1>: fully_preserved - preserve identity and clothing. <Video 1>: weak_reference - follow camera rhythm. <Audio 2>: reference - follow its timbre.",
                        "detailed_description": "The target video uses a cinematic realistic style. [Shot 1] <Subject 1> stands in the referenced interior as the camera moves slowly toward the face. <Audio 2> guides the synchronized sound while <Video 1> guides the motion rhythm.",
                        "overall_soundscape": "Room tone and soft footsteps continue beneath the referenced audio texture.",
                        "non_diegetic_music": "N/A",
                    },
                },
                ensure_ascii=False,
            )

        result = app._prompt_strategy_optimize_result(
            fields["20::prompt"],
            "minimax_h3",
            workflow_name,
            workflow,
            fields,
            allow_llm=True,
            chat_fn=fake_chat,
        )
        prompt = result["optimized_prompt"]
        keys = [
            "subject_definitions:",
            "summary:",
            "retention_analysis:",
            "detailed_description:",
            "overall_soundscape:",
            "non_diegetic_music:",
        ]
        positions = [prompt.index(key) for key in keys]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(result["visual_brief"]["mode"], "Ref2VA")
        self.assertIn("@图1", prompt)
        self.assertIn("@视频1", prompt)
        self.assertIn("@音频1", prompt)
        self.assertNotIn("<Picture 1>", prompt)
        self.assertNotIn("【参考素材绑定】", prompt)

    def test_minimax_h3_ref2va_fallback_does_not_copy_full_chinese_prompt(self):
        root = Path(__file__).resolve().parents[1]
        workflow_name = "i2v_minimax_h3_uncen_int8_convrot.json"
        workflow = json.loads(
            (root / "data" / "workflows" / "DGX Spark" / workflow_name).read_text()
        )
        raw_prompt = "参考 @图1 制作该图片的动态视频，每个元素都有各自入场的动画。"
        fields = {
            "20::prompt": raw_prompt,
            "20::__multi_reference_images": json.dumps(["example.png"]),
            "20::__duration_seconds": "10",
        }

        def fake_chat(messages, **kwargs):
            return json.dumps(
                {
                    "mode": "Ref2VA",
                    "references": [{
                        "index": 1,
                        "role": "scene_environment",
                        "retention": "fully_preserved",
                        "content": "the supplied poster image",
                    }],
                    "prompt_sections": {
                        "detailed_description": "[Shot 1] The poster elements enter in sequence while the composition remains stable.",
                        "overall_soundscape": "A restrained ambient soundscape continues.",
                        "non_diegetic_music": "N/A",
                    },
                },
                ensure_ascii=False,
            )

        result = app._prompt_strategy_optimize_result(
            raw_prompt,
            "minimax_h3",
            workflow_name,
            workflow,
            fields,
            allow_llm=True,
            chat_fn=fake_chat,
        )
        prompt = result["optimized_prompt"]
        self.assertNotIn(raw_prompt, prompt)
        self.assertIn("summary:\n[reference generation]", prompt)
        self.assertIn("@图1", prompt)
        self.assertIn("fully_preserved", prompt)
        self.assertNotIn("No separately defined reference subject", prompt)

    def test_minimax_h3_official_deterministic_fallback_uses_base_fields(self):
        workflow = {"20": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {}}}
        fields = {"20::prompt": "A train leaves the station", "20::__duration_seconds": "5"}
        result = app._prompt_strategy_optimize_result(
            fields["20::prompt"],
            "minimax_h3",
            "i2v_minimax_h3_turbo_4step_dual_clock_int8.json",
            workflow,
            fields,
            allow_llm=False,
        )
        prompt = result["optimized_prompt"]
        self.assertIn("integrated_multimodal_description:", prompt)
        self.assertIn("overall_soundscape:", prompt)
        self.assertIn("non_diegetic_music:", prompt)
        self.assertIn(
            "final frame of this H3 sampling stage at 5.00 seconds.",
            prompt,
        )
        self.assertNotIn("target video's final frame", prompt)
        self.assertNotIn("【风格契证】", prompt)

    def test_xhs_cover_strategy_enhances_positive_and_negative_prompts(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "一只橘猫"},
                "_meta": {"title": "Positive"},
            },
            "2": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "bad quality"},
                "_meta": {"title": "Negative"},
            },
        }
        fields = {
            "1::text": "一只橘猫",
            "2::text": "bad quality",
            "__user_prompt": "一只橘猫",
        }

        out = app._apply_prompt_strategy_to_fields(workflow, fields, "t2i_flux.json", "xhs_cover")

        self.assertTrue(out["1::text"].startswith("一只橘猫"))
        self.assertIn("小红书封面构图", out["1::text"])
        self.assertNotIn("硬约束", out["1::text"])
        self.assertIn("tiny unreadable text", out["2::text"])
        self.assertEqual(out["__user_prompt_original"], "一只橘猫")
        self.assertIn("手机首屏识别度优先", out["__user_prompt"])
        self.assertEqual(out["__prompt_strategy_id"], "xhs_cover")
        self.assertEqual(out["__prompt_strategy_label"], "小红书封面")
        self.assertEqual(out["__prompt_strategy_engine"], "deterministic")

    def test_auto_strategy_uses_reference_edit_when_reference_image_exists(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "把衣服换成绿色"},
                "_meta": {"title": "Positive"},
            },
            "3": {
                "class_type": "LoadImage",
                "inputs": {"image": ""},
                "_meta": {"title": "Reference Image"},
            },
        }
        fields = {
            "1::text": "把衣服换成绿色",
            "3::image": "input/example.png",
            "__user_prompt": "把衣服换成绿色",
        }

        out = app._apply_prompt_strategy_to_fields(workflow, fields, "i2i_qwen_edit.json", "auto")

        self.assertEqual(out["__prompt_strategy_requested"], "auto")
        self.assertEqual(out["__prompt_strategy_id"], "reference_edit")
        self.assertIn("以参考图为主", out["1::text"])
        self.assertNotIn("硬约束", out["1::text"])
        self.assertIn("只执行用户指定修改：把衣服换成绿色", out["1::text"])

    def test_auto_strategy_leaves_upscale_prompt_unchanged(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "修复细节"},
                "_meta": {"title": "Positive"},
            }
        }
        fields = {"1::text": "修复细节", "__user_prompt": "修复细节"}

        out = app._apply_prompt_strategy_to_fields(workflow, fields, "seedvr_upscale.json", "auto")

        self.assertEqual(out["1::text"], "修复细节")
        self.assertNotIn("__prompt_strategy_id", out)

    def test_strategy_preserves_json_prompt_payloads(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": ""},
                "_meta": {"title": "Positive"},
            }
        }
        prompt = '一只"橘猫"'
        fields = {
            "1::text": json.dumps({"prompt": prompt, "style": {"label": "写实"}}, ensure_ascii=False),
            "__user_prompt": prompt,
        }

        out = app._apply_prompt_strategy_to_fields(workflow, fields, "t2i_flux.json", "realistic_scene")
        parsed = json.loads(out["1::text"])

        self.assertEqual(parsed["style"]["label"], "写实")
        self.assertIn('一只"橘猫"', parsed["prompt"])
        self.assertIn("写实摄影质感", parsed["prompt"])

    def test_strategy_updates_final_workflow_prompt_field(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "一只橘猫"},
                "_meta": {"title": "Positive"},
            }
        }
        fields = {
            "1::text": "一只橘猫",
            "__user_prompt": "一只橘猫",
        }

        strategy_fields = app._apply_prompt_strategy_to_fields(workflow, fields, "t2i_flux.json", "xhs_cover")
        normalized = app._normalize_workflow_field_values(workflow, strategy_fields, "t2i_flux.json", allow_llm=False)
        for key, val in normalized.items():
            if "::" not in key:
                continue
            nid, field = key.split("::", 1)
            if field.startswith("__"):
                continue
            if nid in workflow and "inputs" in workflow[nid]:
                workflow[nid]["inputs"][field] = val

        self.assertTrue(workflow["1"]["inputs"]["text"].startswith("一只橘猫"))
        self.assertNotIn("硬约束", workflow["1"]["inputs"]["text"])
        self.assertIn("手机首屏识别度优先", workflow["1"]["inputs"]["text"])
        self.assertEqual(normalized["__prompt_strategy_enhanced_prompt"], workflow["1"]["inputs"]["text"])

    def test_portrait_strategy_removes_conflicting_comic_terms(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "二次元漫画女孩，日漫风格，大眼睛"},
                "_meta": {"title": "Positive"},
            }
        }
        fields = {
            "1::text": "二次元漫画女孩，日漫风格，大眼睛",
            "__user_prompt": "二次元漫画女孩，日漫风格，大眼睛",
        }

        out = app._apply_prompt_strategy_to_fields(workflow, fields, "t2i_flux.json", "portrait")

        self.assertIn("女孩", out["1::text"])
        self.assertIn("真实人物写真质感", out["1::text"])
        self.assertNotRegex(out["1::text"], r"二次元|漫画|日漫|动漫|卡通|anime|manga|comic|cartoon")
        self.assertNotRegex(out["__prompt_strategy_enhanced_prompt"], r"二次元|漫画|日漫|动漫|卡通")

    def test_strategy_can_use_llm_lingzao_visual_brief(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "一只橘猫"},
                "_meta": {"title": "Positive"},
            },
            "2": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "bad quality"},
                "_meta": {"title": "Negative"},
            },
        }
        fields = {
            "1::text": "一只橘猫",
            "2::text": "bad quality",
            "__user_prompt": "一只橘猫",
        }

        def fake_chat(messages, **kwargs):
            self.assertEqual(kwargs.get("response_format"), {"type": "json_object"})
            self.assertIn("If the user_prompt is Chinese", messages[0]["content"])
            self.assertIn("one-pass hard generation instruction", messages[0]["content"])
            self.assertIn("Do not add titles", messages[0]["content"])
            self.assertIn("resolve style conflicts", messages[0]["content"])
            payload = json.loads(messages[-1]["content"])
            self.assertEqual(payload["selected_strategy"]["id"], "xhs_cover")
            self.assertEqual(payload["lingzao_visual_contract"]["platform"], "小红书")
            return json.dumps(
                {
                    "visual_brief": {
                        "platform": "小红书",
                        "format": "手机竖屏封面",
                        "style_group": "Lingzao XHS cover",
                        "image_purpose": "让橘猫成为首屏点击理由",
                        "audience": "喜欢宠物内容的用户",
                        "main_visual_subject": "一只橘猫",
                        "on_image_text": "",
                        "text_hierarchy": "预留标题安全区，不生成随机字",
                        "layout_structure": "橘猫大主体居中，背景干净",
                        "color_typography": "明亮暖色，清爽对比",
                        "materials_or_reference_role": "无参考图，按文本生成",
                        "negative_constraints": "random text, watermark",
                        "success_criteria": ["一秒看懂橘猫", "背景不乱"],
                    },
                    "final_prompt": "小红书封面成片硬约束：一只橘猫作为大主体居中，明亮干净背景，预留标题安全区但不要生成随机文字。",
                    "negative_prompt": "random text, watermark, deformed animal",
                },
                ensure_ascii=False,
            )

        app._PROMPT_STRATEGY_LLM_CACHE.clear()
        out = app._apply_prompt_strategy_to_fields(
            workflow,
            fields,
            "t2i_flux.json",
            "xhs_cover",
            allow_llm=True,
            chat_fn=fake_chat,
        )

        self.assertTrue(out["1::text"].startswith("一只橘猫作为大主体居中"))
        self.assertNotIn("硬约束", out["1::text"])
        self.assertIn("手机首屏一秒识别主题", out["1::text"])
        self.assertIn("random text", out["2::text"])
        self.assertEqual(out["__prompt_strategy_engine"], "llm")
        self.assertEqual(out["__prompt_strategy_analysis_version"], app.PROMPT_STRATEGY_ANALYSIS_VERSION)
        brief = json.loads(out["__prompt_strategy_brief"])
        self.assertEqual(brief["style_group"], "Lingzao XHS cover")
        self.assertEqual(brief["main_visual_subject"], "一只橘猫")

    def test_strategy_falls_back_when_llm_compile_fails(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "一只橘猫"},
                "_meta": {"title": "Positive"},
            }
        }
        fields = {"1::text": "一只橘猫", "__user_prompt": "一只橘猫"}

        def failing_chat(messages, **kwargs):
            raise RuntimeError("llm offline")

        app._PROMPT_STRATEGY_LLM_CACHE.clear()
        out = app._apply_prompt_strategy_to_fields(
            workflow,
            fields,
            "t2i_flux.json",
            "xhs_cover",
            allow_llm=True,
            chat_fn=failing_chat,
        )

        self.assertEqual(out["__prompt_strategy_engine"], "deterministic")
        self.assertIn("小红书封面构图", out["1::text"])
        self.assertIn("llm offline", out["__prompt_strategy_llm_error"])

    def test_strategy_optimizer_returns_visible_prompt_result(self):
        workflow = {
            "1": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": "一只橘猫"},
                "_meta": {"title": "Positive"},
            }
        }
        fields = {"1::text": "一只橘猫"}

        result = app._prompt_strategy_optimize_result(
            "一只橘猫",
            "xhs_cover",
            "t2i_flux.json",
            workflow,
            fields,
            allow_llm=False,
        )

        self.assertTrue(result["changed"])
        self.assertEqual(result["prompt_strategy"], "xhs_cover")
        self.assertEqual(result["prompt_strategy_label"], "小红书封面")
        self.assertEqual(result["prompt_strategy_engine"], "deterministic")
        self.assertTrue(result["optimized_prompt"].startswith("一只橘猫"))
        self.assertIn("小红书封面构图", result["optimized_prompt"])
        self.assertNotIn("硬约束", result["optimized_prompt"])
        self.assertIn("手机首屏识别度优先", result["prompt"])
        self.assertIn("tiny unreadable text", result["negative_prompt"])


if __name__ == "__main__":
    unittest.main()
