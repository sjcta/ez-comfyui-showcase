import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "deploy/comfyui/ComfyUI-EZ-H3-PromptDirector"
PACKAGE = "ez_h3_prompt_director_test_package"


def _modules():
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(PLUGIN)]
    sys.modules[PACKAGE] = package
    core = importlib.import_module(f"{PACKAGE}.core")
    nodes = importlib.import_module(f"{PACKAGE}.nodes")
    return core, nodes


CORE, NODES = _modules()


class H3PromptDirectorContractTests(unittest.TestCase):
    def test_duration_contract_is_scoped_to_the_current_sampling_stage(self):
        for duration in (15.0, 5.0):
            with self.subTest(duration=duration):
                result = CORE.normalize_result(
                    {
                        "mode": "T2VA",
                        "prompt_sections": {
                            "integrated_multimodal_description": "[Shot 1] A continuous action.",
                            "overall_soundscape": "Synchronized room tone.",
                            "non_diegetic_music": "N/A",
                        },
                    },
                    prompt="A local stage brief.",
                    mode="T2VA",
                    duration=duration,
                    counts=CORE.MediaCounts(),
                    audio_mode="native",
                )

                final_prompt = result["prompt_h3"]
                self.assertIn(
                    f"The final frame of this H3 sampling stage occurs at {duration:.2f} seconds.",
                    final_prompt,
                )
                self.assertNotIn("The final shot reaches the target video's final frame", final_prompt)

    def test_compact_inline_timeline_preserves_each_dialogue_time_window(self):
        prompt = (
            "全局设定。\n"
            "[0-15s｜S1现场开口对白] S1逐字说出：「前段台词」。\n"
            "[15-20s｜S1现场开口对白] S1逐字说出：「后段台词」。"
        )

        cues = CORE._verbatim_voice_cues(prompt)

        self.assertEqual(
            [(cue["start"], cue["end"], cue["text"]) for cue in cues],
            [(0.0, 15.0, "前段台词"), (15.0, 20.0, "后段台词")],
        )

    def test_plain_inline_timeline_preserves_dialogue_time_window(self):
        prompt = (
            "全局设定。\n"
            "0-8秒: S1现场开口说：「前段台词」。\n"
            "8-12秒，S1现场开口说：「中段台词」。\n"
            "12-20秒: S1继续行动，不新增对白。"
        )

        self.assertEqual(CORE._prompt_shot_starts(prompt, 3), [0.0, 8.0, 12.0])
        cues = CORE._verbatim_voice_cues(prompt)

        self.assertEqual(
            [(cue["start"], cue["end"], cue["text"]) for cue in cues],
            [(0.0, 8.0, "前段台词"), (8.0, 12.0, "中段台词")],
        )

    def test_timecoded_dialogue_is_preserved_once_in_official_ref2va_prompt(self):
        prompt = (
            "全局设定。\n\n"
            "[0–8秒｜S1画外旁白]\nS1逐字说出：「第一句中文！」\n\n"
            "[8–15秒｜S3现场开口对白]\nS3本人逐字说出：「第二句中文！」"
        )
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{
                    "kind": "image",
                    "index": 1,
                    "label": "@图1",
                    "content": "A male student on a school track.",
                }],
                "prompt_sections": {
                    "subject_definitions": "The image defines the protagonist.",
                    "summary": "A continuous school scene.",
                    "retention_analysis": "Keep the identity.",
                    "detailed_description": (
                        "The protagonist walks. 第一句中文！第一句中文！ "
                        "The junior enters."
                    ),
                    "overall_soundscape": "Footsteps.",
                    "non_diegetic_music": "A continuous score.",
                },
            },
            prompt=prompt,
            mode="Ref2VA",
            duration=15,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )

        final_prompt = result["prompt_h3"]
        self.assertIn("verbatim_voice_timing:", final_prompt)
        self.assertIn("S1 voice-over; S1 is the visible speaking subject and says exactly once in a natural Chinese voice: <d>[Chinese]第一句中文！</d>", final_prompt)
        self.assertIn("S3 spoken dialogue; S3 is the visible speaking subject and says exactly once in a natural Chinese voice: <d>[Chinese]第二句中文！</d>", final_prompt)
        self.assertEqual(final_prompt.count("第一句中文！"), 1)
        self.assertEqual(final_prompt.count("第二句中文！"), 1)

    def test_empty_voiceover_placeholders_and_english_paraphrases_are_removed(self):
        prompt = (
            "[0-5秒｜S1画外旁白]\n"
            "S1逐字说出：\"第一句中文！\""
        )
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{"kind": "image", "index": 1, "label": "@图1", "content": "A male student."}],
                "prompt_sections": {
                    "subject_definitions": "The image defines S1.",
                    "summary": "A short scene.",
                    "retention_analysis": "Keep the identity.",
                    "detailed_description": 'Voiceover (S1): "" (At that time I was nineteen.)',
                    "overall_soundscape": "Footsteps.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt=prompt,
            mode="Ref2VA",
            duration=5,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )
        final_prompt = result["prompt_h3"]
        self.assertIn("S1 voice-over; S1 is the visible speaking subject and says exactly once in a natural Chinese voice: <d>[Chinese]第一句中文！</d>", final_prompt)
        self.assertNotIn("At that time I was nineteen", final_prompt)
        self.assertNotIn('Voiceover (S1): ""', final_prompt)

    def test_malformed_audio_voice_placeholders_are_removed_and_none_becomes_na(self):
        prompt = (
            "[0-13秒｜S1现场对白] S1逐字说出：「第一句中文！」\n"
            "[13-20秒｜S1现场对白] S1继续动作，不新增对白。\n"
            "无背景音乐。"
        )
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{"kind": "image", "index": 1, "label": "@图1", "content": "A woman."}],
                "prompt_sections": {
                    "subject_definitions": "The image defines the woman.",
                    "summary": "A short park scene.",
                    "retention_analysis": "Keep the identity.",
                    "detailed_description": (
                        "[Shot 1] The woman acts in a park. Audio: Ambient park sounds. "
                        "Male voice: <d>ZH] </d>. Female voice: <d>ZH] </d>."
                    ),
                    "overall_soundscape": "Park ambience.",
                    "non_diegetic_music": "None.",
                },
            },
            prompt=prompt,
            mode="Ref2VA",
            duration=13,
            counts=CORE.MediaCounts(images=1),
            audio_mode="ambient_only",
        )

        final_prompt = result["prompt_h3"]
        self.assertIn("non_diegetic_music:\nN/A", final_prompt)
        self.assertNotIn("Audio:", final_prompt)
        self.assertNotIn("Male voice:", final_prompt)
        self.assertNotIn("Female voice:", final_prompt)
        self.assertNotIn("<d>ZH]", final_prompt)
        self.assertEqual(final_prompt.count("第一句中文！"), 1)

    def test_untimed_h3_dialogue_tag_is_preserved_verbatim(self):
        prompt = (
            "@图1定义唯一人物。一个连续5秒电影近景，人物回头低声说："
            "<d>[Chinese]他们这是干嘛，急匆匆的？</d> 无背景音乐。"
        )
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{"kind": "image", "index": 1, "label": "@图1", "content": "A woman."}],
                "prompt_sections": {
                    "subject_definitions": "The image defines the woman.",
                    "summary": "A short corridor scene.",
                    "retention_analysis": "Keep the identity.",
                    "detailed_description": "[Shot 1] The woman turns and speaks.",
                    "overall_soundscape": "Quiet room tone.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt=prompt,
            mode="Ref2VA",
            duration=5,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )

        final_prompt = result["prompt_h3"]
        self.assertIn("verbatim_voice_timing:", final_prompt)
        self.assertIn(
            "S1 spoken dialogue; S1 is the visible speaking subject and says exactly once in a natural Chinese voice: "
            "<d>[Chinese]他们这是干嘛，急匆匆的？</d>",
            final_prompt,
        )
        self.assertEqual(final_prompt.count("他们这是干嘛，急匆匆的？"), 1)

    def test_character_identity_contract_separates_classmates_from_picture_one(self):
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{"kind": "image", "index": 1, "label": "@图1", "content": "A male protagonist."}],
                "prompt_sections": {
                    "subject_definitions": "S1 is the protagonist from <Picture 1>.",
                    "summary": "S1 meets S3.",
                    "retention_analysis": "Keep S1.",
                    "detailed_description": "[Shot 1] S1 walks with S3.",
                    "overall_soundscape": "Footsteps.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt="S1 is the protagonist. S3 is a separate classmate. @图1 defines S1.",
            mode="Ref2VA",
            duration=5,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )
        final_prompt = result["prompt_h3"]
        self.assertIn("character_identity_contract:", final_prompt)
        self.assertIn("only character allowed to match <Picture 1>", final_prompt)
        self.assertIn("S3 is a separate 17-19-year-old Chinese mainland high-school male classmate", final_prompt)
        self.assertIn("Background classmates are a same-age Chinese high-school ensemble", final_prompt)

    def test_generic_s1_presenter_does_not_receive_school_story_identity(self):
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{"kind": "image", "index": 1, "label": "@图1", "content": "A woman in a white dress."}],
                "prompt_sections": {
                    "subject_definitions": "S1 is the woman from @图1.",
                    "summary": "S1 records a walking vlog.",
                    "retention_analysis": "Keep S1's appearance.",
                    "detailed_description": "[Shot 1] S1 walks through a city street.",
                    "overall_soundscape": "Traffic and footsteps.",
                    "non_diegetic_music": "Light percussion.",
                },
            },
            prompt="@图1定义唯一出镜人物 S1；她穿白色连衣裙，在城市街头录制自拍视频。",
            mode="Ref2VA",
            duration=4,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )
        final_prompt = result["prompt_h3"]
        self.assertNotIn("character_identity_contract", final_prompt)
        self.assertNotIn("high-school student", final_prompt)
        self.assertNotIn("beige T-shirt", final_prompt)

    def test_ref2va_preserves_exact_camera_profile_in_sampling_prompt(self):
        camera_profile = (
            "#设备A（设备：Super 8 film look, flickering home-movie texture；"
            "镜头：28mm lens, immersive neighborhood view；"
            "光圈：f/1.4, shallow depth of field, soft bokeh background）"
        )
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": [{
                    "kind": "image",
                    "index": 1,
                    "label": "@图1",
                    "content": "A woman in a silver gown.",
                }],
                "prompt_sections": {
                    "subject_definitions": "A woman in a silver gown.",
                    "summary": "She walks out of a palace.",
                    "retention_analysis": "Keep her appearance.",
                    "detailed_description": (
                        "[Shot 1] She walks out of a palace with a vintage film look, "
                        "a 28mm perspective, and soft bokeh."
                    ),
                    "overall_soundscape": "Footsteps.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt=f"@图1 从宫殿漫步走出。{camera_profile}",
            mode="Ref2VA",
            duration=5,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )

        final_prompt = result["prompt_h3"]
        self.assertIn("Camera capture contract #设备A (verbatim, mandatory)", final_prompt)
        self.assertIn("Super 8 film look, flickering home-movie texture", final_prompt)
        self.assertIn("28mm lens, immersive neighborhood view", final_prompt)
        self.assertIn("f/1.4, shallow depth of field, soft bokeh background", final_prompt)
        self.assertLess(final_prompt.index("Camera capture contract"), final_prompt.index("[Shot 1]"))

    def test_base_mode_preserves_multiple_camera_profiles_without_extra_section(self):
        prompt = (
            "A city walk. "
            "#设备A（设备：shot on Sony VENICE, excellent low-light, clean image；"
            "镜头：35mm lens, natural cinematic perspective；"
            "光圈：f/2.8, shallow-mid depth of field） "
            "#设备B（设备：VHS camcorder look, CRT scanlines, tape noise；"
            "镜头：24mm wide-angle lens, environmental framing；"
            "光圈：f/11, deep focus, crisp environmental detail）"
        )
        result = CORE.normalize_result(
            {
                "mode": "T2VA",
                "prompt_sections": {
                    "integrated_multimodal_description": "[Shot 1] A person walks through a city.",
                    "overall_soundscape": "Traffic.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt=prompt,
            mode="T2VA",
            duration=5,
            counts=CORE.MediaCounts(),
            audio_mode="native",
        )

        final_prompt = result["prompt_h3"]
        self.assertIn("#设备A", final_prompt)
        self.assertIn("#设备B", final_prompt)
        self.assertIn("f/2.8, shallow-mid depth of field", final_prompt)
        self.assertIn("f/11, deep focus, crisp environmental detail", final_prompt)
        self.assertNotIn("camera_capture_contract:", final_prompt)

    def test_mode_resolution_is_explicit_and_audio_only_fails_closed(self):
        counts = CORE.MediaCounts(images=2, videos=0, audios=0)
        self.assertEqual(CORE.resolve_mode("Auto", counts), "Ref2VA")
        self.assertEqual(CORE.resolve_mode("FL2VA", CORE.MediaCounts(images=2)), "FL2VA")
        with self.assertRaisesRegex(ValueError, "audio cannot be the only"):
            CORE.resolve_mode("Auto", CORE.MediaCounts(audios=1))

    def test_full_9_3_3_manifest_is_rendered_to_native_h3_labels(self):
        counts = CORE.MediaCounts(images=9, videos=3, audios=3)
        references = [
            {"kind": "image", "index": index, "label": f"@图{index}", "content": f"image {index}"}
            for index in range(1, 10)
        ]
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": references,
                "prompt_sections": {
                    "subject_definitions": "The subjects use @图1 and @图9.",
                    "summary": "[reference generation] A full-reference shot plan.",
                    "retention_analysis": "@图1 fully_preserved.",
                    "detailed_description": "[Shot 1] The scene follows @图1 and @视频1 with @音频1.",
                    "overall_soundscape": "Room tone.",
                    "non_diegetic_music": "N/A",
                },
            },
            prompt="A controlled reference scene.",
            mode="Ref2VA",
            duration=15,
            counts=counts,
            audio_mode="native",
        )
        prompt = result["prompt_h3"]
        self.assertLessEqual(len(prompt), CORE.MAX_PROMPT_CHARS)
        positions = [prompt.index(section) for section in (
            "subject_definitions:",
            "summary:",
            "retention_analysis:",
            "detailed_description:",
            "overall_soundscape:",
            "non_diegetic_music:",
        )]
        self.assertEqual(positions, sorted(positions))
        for label in ("<Picture 1>", "<Picture 9>", "<Video 1>", "<Video 3>", "<Audio 1>", "<Audio 3>"):
            self.assertIn(label, prompt)
        manifest = CORE.build_manifest(counts, video_frame_counts=[12, 8, 4])
        self.assertEqual(manifest["limits"], {"images": 9, "videos": 3, "audios": 3})
        self.assertEqual(manifest["counts"], {"images": 9, "videos": 3, "audios": 3})

    def test_partial_visual_coverage_is_rejected_before_prompt_rendering(self):
        with self.assertRaisesRegex(CORE.H3VisionCoverageError, "expected image indexes 1..2"):
            CORE.normalize_result(
                {
                    "mode": "Ref2VA",
                    "references": [{"kind": "image", "index": 1, "label": "@图1"}],
                    "prompt_sections": {"detailed_description": "[Shot 1] A scene."},
                },
                prompt="Use both images.",
                mode="Ref2VA",
                duration=5,
                counts=CORE.MediaCounts(images=2),
                audio_mode="native",
            )

    def test_reference_normalizer_accepts_qwen_image_aliases_without_relaxing_indexes(self):
        result = CORE.normalize_result(
            {
                "mode": "Ref2VA",
                "references": {
                    "@图片1": {
                        "type": "image",
                        "description": "A woman standing beside a warmly lit doorway.",
                    }
                },
                "prompt_sections": {
                    "detailed_description": "[Shot 1] @图片1 remains the visual identity reference."
                },
            },
            prompt="Use the supplied image.",
            mode="Ref2VA",
            duration=5,
            counts=CORE.MediaCounts(images=1),
            audio_mode="native",
        )
        self.assertIn("<Picture 1>", result["prompt_h3"])
        self.assertEqual(result["references"][0]["content"], "A woman standing beside a warmly lit doorway.")


class H3PromptDirectorNodeTests(unittest.TestCase):
    def test_provider_refusal_is_not_reported_as_malformed_json(self):
        response = {
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": "I can't help create this video because the references contain explicit nudity."},
            }]
        }
        with patch.object(NODES.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode("utf-8")
            with self.assertRaisesRegex(NODES.H3ProviderRefusalError, "classified as explicit nudity"):
                NODES._chat_json([], temperature=0.0, max_tokens=512)

    def test_generic_non_json_response_reports_finish_reason(self):
        response = {
            "choices": [{"finish_reason": "length", "message": {"content": "unfinished plain text"}}]
        }
        with patch.object(NODES.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode("utf-8")
            with self.assertRaisesRegex(NODES.H3ContractError, "non-JSON assistant content.*finish_reason=length"):
                NODES._chat_json([], temperature=0.0, max_tokens=512)

    def test_node_declares_9_3_3_optional_slots(self):
        fields = NODES.EZ_H3_MultimodalPromptDirector.INPUT_TYPES()["optional"]
        self.assertEqual(sum(key.startswith("image_") for key in fields), 9)
        self.assertEqual(sum(key.startswith("video_") for key in fields), 3)
        self.assertEqual(sum(key.startswith("audio_") for key in fields), 3)

    def test_node_sends_real_visual_slots_and_returns_native_prompt(self):
        import numpy as np

        images = {f"image_{index}": np.zeros((1, 4, 4, 3), dtype=np.float32) for index in range(1, 10)}
        videos = {f"video_{index}": np.zeros((6, 4, 4, 3), dtype=np.float32) for index in range(1, 4)}
        audios = {f"audio_{index}": object() for index in range(1, 4)}
        fake_response = {
            "mode": "Ref2VA",
            "references": [
                {"kind": "image", "index": index, "label": f"@图{index}", "content": f"visible image {index}"}
                for index in range(1, 10)
            ],
            "prompt_sections": {
                "subject_definitions": "@图1 and @图9",
                "summary": "[reference generation]",
                "retention_analysis": "@图1 fully_preserved",
                "detailed_description": "[Shot 1] @图1 follows @视频1 with @音频1.",
                "overall_soundscape": "Footsteps.",
                "non_diegetic_music": "N/A",
            },
        }
        node = NODES.EZ_H3_MultimodalPromptDirector()
        with patch.object(NODES, "_chat_json", return_value=fake_response):
            output = node.direct(
                "A reference-led scene.", "Auto", 5.0, "native", 0.2, 1024,
                **images, **videos, **audios,
            )
        self.assertIn("<Picture 1>", output[0])
        self.assertIn("<Video 3>", output[0])
        self.assertIn("<Audio 3>", output[0])
        self.assertEqual(output[4], "Ref2VA")
        manifest = json.loads(output[3])
        self.assertEqual(manifest["counts"], {"images": 9, "videos": 3, "audios": 3})
        context = json.loads(output[2])
        self.assertEqual(context["sampled_video_frames"], [6, 6, 6])

    def test_user_friendly_picture_alias_is_compiled_to_native_label(self):
        import numpy as np

        fake_response = {
            "mode": "I2VA",
            "references": [{"kind": "image", "index": 1, "label": "@图片1", "content": "a safe reference"}],
            "prompt_sections": {
                "alignment_instruction": "@图片1 aligns with the first frame.",
                "integrated_multimodal_description": "[Shot 1] @图片1 moves forward.",
                "overall_soundscape": "Footsteps.",
                "non_diegetic_music": "N/A",
            },
        }
        node = NODES.EZ_H3_MultimodalPromptDirector()
        with patch.object(NODES, "_chat_json", return_value=fake_response):
            output = node.direct(
                "Use @图片1 as the visual reference.", "Auto", 5.0, "native", 0.2, 1024,
                image_1=np.zeros((1, 4, 4, 3), dtype=np.float32),
            )
        self.assertIn("<Picture 1>", output[0])
        self.assertNotIn("@图片1", output[0])

    def test_missing_visual_coverage_gets_one_multimodal_contract_repair(self):
        import numpy as np

        first_response = {
            "mode": "Ref2VA",
            "references": [],
            "prompt_sections": {
                "detailed_description": "[Shot 1] A person walks through the scene."
            },
        }
        repair_response = {
            "references": [{
                "type": "image",
                "label": "@图片1",
                "description": "A person in a dark coat stands beside a doorway.",
            }]
        }
        node = NODES.EZ_H3_MultimodalPromptDirector()
        with patch.object(NODES, "_chat_json", side_effect=[first_response, repair_response]) as chat:
            output = node.direct(
                "Use @图片1 as the visual identity reference.",
                "Ref2VA",
                5.0,
                "native",
                0.0,
                1400,
                image_1=np.zeros((1, 4, 4, 3), dtype=np.float32),
            )
        self.assertEqual(chat.call_count, 2)
        self.assertIn("<Picture 1>", output[0])
        self.assertIn("dark coat", output[0])

    def test_malformed_visual_json_gets_full_contract_repair_with_media(self):
        import numpy as np

        repaired_response = {
            "mode": "Ref2VA",
            "references": [{
                "kind": "image",
                "index": 1,
                "label": "@图1",
                "content": "A fully clothed person stands beside a doorway.",
            }],
            "prompt_sections": {
                "subject_definitions": "@图1 defines the subject.",
                "summary": "[reference generation] A reference-led shot.",
                "retention_analysis": "@图1 fully_preserved.",
                "detailed_description": "[Shot 1] @图1 remains the identity reference.",
                "overall_soundscape": "Footsteps.",
                "non_diegetic_music": "N/A",
            },
        }
        node = NODES.EZ_H3_MultimodalPromptDirector()
        with patch.object(
            NODES,
            "_chat_json",
            side_effect=[NODES.H3ContractError("H3 director returned malformed JSON"), repaired_response],
        ) as chat:
            output = node.direct(
                "Use @图1 as the visual identity reference.",
                "Ref2VA",
                15.0,
                "native",
                0.0,
                1400,
                image_1=np.zeros((1, 4, 4, 3), dtype=np.float32),
            )
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(chat.call_args_list[1].kwargs["max_tokens"], 2400)
        repair_messages = chat.call_args_list[1].args[0]
        self.assertTrue(any(
            isinstance(block, dict) and block.get("type") == "image_url"
            for message in repair_messages
            for block in (message.get("content") if isinstance(message.get("content"), list) else [])
        ))
        self.assertIn("<Picture 1>", output[0])

    def test_visual_coverage_still_fails_closed_after_repair(self):
        import numpy as np

        node = NODES.EZ_H3_MultimodalPromptDirector()
        with patch.object(
            NODES,
            "_chat_json",
            side_effect=[
                {"mode": "Ref2VA", "references": [], "prompt_sections": {}},
                {"references": []},
            ],
        ):
            with self.assertRaisesRegex(CORE.H3VisionCoverageError, "after contract repair"):
                node.direct(
                    "Use @图1.",
                    "Ref2VA",
                    5.0,
                    "native",
                    0.0,
                    1400,
                    image_1=np.zeros((1, 4, 4, 3), dtype=np.float32),
                )


if __name__ == "__main__":
    unittest.main()
