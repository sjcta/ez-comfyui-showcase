import json
import unittest
from pathlib import Path

from app import parse_workflow
from modules.instance_picker import strict_preferred_instance_name
from modules.job_runner import _h3_frame_count, _workflow_required_h3_nodes
from modules.minimax_h3_workflow import (
    H3_ADD_GUIDE_DURATION_PRESETS,
    H3_ADD_GUIDE_GUIDE_FRAMES,
    _h3_seconds_to_frames,
    apply_h3_duration_to_frames,
    h3_addguide_segment_frame_plan,
    h3_addguide_segment_plan,
)
from modules.multi_reference_workflow import (
    MINIMAX_H3_ADD_GUIDE_WORKFLOWS,
    _h3_addguide_prompt_frame_plan,
    _h3_addguide_stage_brief,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx-h3-add-ez-fl2va-ref2va-lora-4step.json"
WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data/wf_configs" / WORKFLOW_NAME
TRIPLE_WORKFLOW_NAME = "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json"
TRIPLE_WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / TRIPLE_WORKFLOW_NAME
HYBRID_WORKFLOW_NAME = "mmx-h3-add-ez-hybrid-ess-20step.json"
HYBRID_WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / HYBRID_WORKFLOW_NAME
EIGHT_WORKFLOW_NAME = "mmx-h3-add-ez-fl2va-ref2va-lora-8step.json"
EIGHT_WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / EIGHT_WORKFLOW_NAME
HYBRID_EIGHT_WORKFLOW_NAME = "mmx-h3-add-ez-hybrid-lora-8step.json"
HYBRID_EIGHT_WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / HYBRID_EIGHT_WORKFLOW_NAME
HYBRID_FOUR_WORKFLOW_NAME = "mmx-h3-add-ez-hybrid-lora-4step.json"
HYBRID_FOUR_WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / HYBRID_FOUR_WORKFLOW_NAME
UNCEN_ADDGUIDE_WORKFLOW_NAMES = (
    "mmx-h3-add-ez-uncen-kijai-ex1-vsa-turbo-realism-8step.json",
    "mmx-h3-add-ez-uncen-kijai-ex2-ref2va-fp8-turbo-realism-8step.json",
    "mmx-h3-add-ez-uncen-kijai-ex3-vsa-realism-8step.json",
)
def _load_workflow() -> dict:
    return json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class MiniMaxH3AddGuideWorkflowTests(unittest.TestCase):
    def test_plain_inline_timeline_uses_natural_boundary_before_fifteen_seconds(self):
        prompt = (
            "公共信息：S1保持同一人物、场景、光线和手持运镜。\n"
            "1-8秒: S1走到长椅旁并说出「前段台词」。\n"
            "8-12秒，S1停下并说出「中段台词」。\n"
            "12-20秒: S1坐下，保持动作连续，不新增对白。"
        )

        plan = _h3_addguide_prompt_frame_plan(20, prompt)

        self.assertEqual(plan, [288, 192])
        self.assertEqual([frames / 24 for frames in plan], [12.0, 8.0])

        continuation = _h3_addguide_stage_brief(
            prompt,
            12,
            20,
            localize_timeline=True,
        )
        self.assertIn("[0–8秒｜本段时间窗]", continuation)
        self.assertIn("保持动作连续", continuation)
        self.assertNotIn("前段台词", continuation)
        self.assertNotIn("中段台词", continuation)

    def test_addguide_rebases_the_continuation_timeline_to_zero(self):
        prompt = (
            "公共信息：S1穿白色针织连衣裙，保持同一城市街道、光线和手持运镜。\n\n"
            "[0-15s｜主采样阶段]\nS1快步向前并说出「前段唯一台词」。\n\n"
            "[15-20s｜AddGuide1阶段]\nS1逐渐减速、回头并说出「后段唯一台词」。"
        )

        continuation = _h3_addguide_stage_brief(
            prompt,
            15,
            20,
            localize_timeline=True,
        )

        self.assertIn("[公共连续性信息]", continuation)
        self.assertIn("[0–5秒｜本段时间窗]", continuation)
        self.assertIn("后段唯一台词", continuation)
        self.assertNotIn("[15–20", continuation)
        self.assertNotIn("前段唯一台词", continuation)

    def test_official_h3_shot_timeline_does_not_leak_old_stage_or_duration_claims(self):
        prompt = (
            "subject_definitions:\nSubject: Female protagonist.\n\n"
            "summary:\nA continuous park scene.\n\n"
            "retention_analysis:\nKeep the same identity and setting.\n\n"
            "detailed_description:\n"
            "[Shot 1] From 0.00 to 7.50 seconds,. Wide setup: first action.\n"
            "[Shot 2] At 00:07.500, from 7.50 to 15.00 seconds,. Close setup: second action.\n"
            "verbatim_voice_timing:\n"
            "S1 says exactly once: <d>[Chinese]FIRST LINE</d>.\n"
            "S1 says exactly once: <d>[Chinese]SECOND LINE</d>.\n"
            "Use the official MiniMax-H3 field contract. "
            "The final shot reaches the target video's final frame at 15.00 seconds."
        )

        continuation = _h3_addguide_stage_brief(
            prompt,
            15,
            20,
            localize_timeline=True,
        )

        self.assertIn("[0–5秒｜本段时间窗]", continuation)
        self.assertIn("[公共连续性信息]", continuation)
        self.assertNotIn("first action", continuation)
        self.assertNotIn("second action", continuation)
        self.assertNotIn("FIRST LINE", continuation)
        self.assertNotIn("SECOND LINE", continuation)
        self.assertNotIn("target video's final frame", continuation)

    def test_official_h3_unstamped_voice_lines_follow_their_storyboard_blocks(self):
        prompt = (
            "公共连续性：同一人物与场景。\n"
            "[Shot 1] From 0.00 to 15.00 seconds, opening action.\n"
            "[Shot 2] At 00:15.000, from 15.00 to 20.00 seconds, continuation action.\n"
            "verbatim_voice_timing:\n"
            "S1 says exactly once: <d>[Chinese]OPENING LINE</d>.\n"
            "S1 says exactly once: <d>[Chinese]CONTINUATION LINE</d>."
        )

        continuation = _h3_addguide_stage_brief(
            prompt,
            15,
            20,
            localize_timeline=True,
        )

        self.assertIn("continuation action", continuation)
        self.assertIn("CONTINUATION LINE", continuation)
        self.assertNotIn("opening action", continuation)
        self.assertNotIn("OPENING LINE", continuation)
        self.assertIn("[0–5秒｜本段时间窗]", continuation)

    def test_all_regular_addguide_workflows_use_local_prompt_duration_and_scope(self):
        prompt = (
            "全局连续性：S1保持身份、服装、城市街道与同一方向的手持运镜。\n"
            "[0-15s] 前段唯一动作：S1快步向前并说出「前段唯一台词」。\n"
            "[15-20s] 后段唯一动作：S1逐渐减速、回头并说出「后段唯一台词」。"
        )
        for name in sorted(MINIMAX_H3_ADD_GUIDE_WORKFLOWS):
            with self.subTest(workflow=name):
                fields = {
                    "136::__multi_reference_images": '[]',
                    "136::__multi_reference_videos": "[]",
                    "136::__multi_reference_audios": "[]",
                    "136::__h3_mode": "t2v",
                    "136::__duration_seconds": "20",
                    "600::creative_brief": prompt,
                }
                workflow = _load(ROOT / "data/workflows/DGX Spark" / name)
                apply_multi_reference_image_mode_to_workflow(workflow, fields, name)

                self.assertEqual(validate_api_prompt(workflow), [])
                continuation = next(
                    node for node in workflow.values()
                    if node.get("class_type") == "EZ_H3_MultimodalPromptDirector"
                    and node.get("_meta", {}).get("title", "").endswith("第2段")
                )
                continuation_prompt = continuation["inputs"]["creative_brief"]
                self.assertEqual(continuation["inputs"]["duration"], 5.0)
                self.assertEqual(continuation["_meta"]["h3_addguide_prompt_scope"], "stage_local")
                self.assertIn("[0–5秒｜本段时间窗]", continuation_prompt)
                self.assertIn("后段唯一台词", continuation_prompt)
                self.assertNotIn("[15–20", continuation_prompt)
                self.assertNotIn("前段唯一动作", continuation_prompt)
                self.assertNotIn("前段唯一台词", continuation_prompt)
                self.assertNotIn("covering the global timeline", continuation_prompt)
                self.assertIn("local timeline", continuation_prompt)

                stage_plan = json.loads(fields["__h3_addguide_stage_prompt_plan"])
                self.assertEqual(stage_plan[1]["source_window"], [15.0, 20.0])
                self.assertEqual(stage_plan[1]["local_window"], [0.0, 5.0])
                self.assertEqual(stage_plan[1]["director_duration"], 5.0)
                self.assertEqual(stage_plan[1]["prompt_scope"], "stage_local")

    def test_all_regular_addguide_workflows_rebase_fifteen_plus_ten_plus_ten(self):
        prompt = (
            "公共信息：同一人物、场景、光线和运动方向持续一致。\n"
            "[0-15s] 主采样阶段：动作A，只说「台词A」。\n"
            "[15-25s] AddGuide1阶段：动作B，只说「台词B」。\n"
            "[25-35s] AddGuide2阶段：动作C，只说「台词C」。"
        )
        for name in sorted(MINIMAX_H3_ADD_GUIDE_WORKFLOWS):
            with self.subTest(workflow=name):
                workflow = _load(ROOT / "data/workflows/DGX Spark" / name)
                fields = {
                    "136::__multi_reference_images": "[]",
                    "136::__multi_reference_videos": "[]",
                    "136::__multi_reference_audios": "[]",
                    "136::__h3_mode": "t2v",
                    "136::__duration_seconds": "35",
                    "600::creative_brief": prompt,
                }

                apply_multi_reference_image_mode_to_workflow(workflow, fields, name)

                for node_id, expected_action, forbidden_actions in (
                    ("1020", "动作A", ("动作B", "动作C")),
                    ("1040", "动作B", ("动作A", "动作C")),
                    ("1060", "动作C", ("动作A", "动作B")),
                ):
                    with self.subTest(stage=node_id):
                        director = workflow[node_id]
                        stage_prompt = director["inputs"]["creative_brief"]
                        self.assertEqual(
                            director["inputs"]["duration"],
                            15.0 if node_id == "1020" else 10.0,
                        )
                        self.assertEqual(
                            director["_meta"]["h3_addguide_prompt_scope"],
                            "stage_local",
                        )
                        self.assertIn(expected_action, stage_prompt)
                        self.assertIn(
                            "[0–15秒｜本段时间窗]"
                            if node_id == "1020"
                            else "[0–10秒｜本段时间窗]",
                            stage_prompt,
                        )
                        for forbidden in forbidden_actions:
                            self.assertNotIn(forbidden, stage_prompt)
                        self.assertNotIn("covering the global timeline", stage_prompt)

                stage_plan = json.loads(fields["__h3_addguide_stage_prompt_plan"])
                self.assertEqual(
                    [item["local_window"] for item in stage_plan],
                    [[0.0, 15.0], [0.0, 10.0], [0.0, 10.0]],
                )

    def test_uncen_kijai_variants_expand_to_real_addguide_chains(self):
        expected_models = (
            "minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors",
            "minimax_h3_ref2va_pruned_fp8_scaled.safetensors",
            "minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors",
        )
        expected_lora_counts = (2, 2, 1)
        for name, expected_model, expected_lora_count in zip(
            UNCEN_ADDGUIDE_WORKFLOW_NAMES,
            expected_models,
            expected_lora_counts,
        ):
            with self.subTest(workflow=name):
                workflow = _load(ROOT / "data/workflows/DGX Spark" / name)
                config = _load(ROOT / "data/wf_configs" / name)
                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(workflow["127"]["inputs"]["unet_name"], expected_model)
                self.assertEqual(workflow["128"]["inputs"]["clip_name"], "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors")
                self.assertEqual(workflow["123"]["inputs"]["sampler_name"], "res_multistep")
                self.assertEqual(workflow["124"]["inputs"]["steps"], 8)
                self.assertEqual((workflow["136"]["inputs"]["width"], workflow["136"]["inputs"]["height"]), (864, 480))
                self.assertEqual(
                    sum(node["class_type"] == "LoraLoaderModelOnly" for node in workflow.values()),
                    expected_lora_count,
                )
                self.assertEqual(strict_preferred_instance_name(name), "H3AddGuide")

                fields = {
                    "136::__multi_reference_images": '["benchmark/identity.png"]',
                    "136::__reference_audio": "benchmark/voice.wav",
                    "136::__multi_reference_videos": "[]",
                    "136::__multi_reference_audios": "[]",
                    "136::__h3_mode": "reference",
                    "136::__duration_seconds": "20",
                    # Use the compact one-line timeline syntax users commonly
                    # paste from a generated script.  The old parser treated
                    # this as untimed and sent the whole 20-second story to
                    # both H3 stages.
                    "600::creative_brief": (
                        "全局连续性：S1穿白色针织连衣裙，保持脸部、身材比例、服装、"
                        "早晨城市街道和同一方向的手持运镜。\n"
                        "[0-15s] 前段唯一动作标记：S1快步向前并说出「前段唯一台词」。\n"
                        "[15-20s] 后段唯一动作标记：S1逐渐减速、回头并说出「后段唯一台词」。"
                    ),
                }
                width_field = next(field for field in config["fields"] if field["key"] == "136::width")
                height_field = next(field for field in config["fields"] if field["key"] == "136::height")
                self.assertEqual((width_field["value"], height_field["value"]), (864, 480))
                apply_multi_reference_image_mode_to_workflow(workflow, fields, name)
                apply_h3_duration_to_frames(workflow, fields, name)

                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(fields["__h3_addguide_segment_plan"], "[15.0, 5.0]")
                self.assertEqual(
                    sum(node["class_type"] == "MiniMaxH3AddGuide" for node in workflow.values()),
                    1,
                )
                self.assertEqual(workflow["1021"]["class_type"], "MiniMaxH3ReferenceToVideo")
                self.assertEqual(workflow["950"]["inputs"]["audio"], "benchmark/voice.wav")
                self.assertEqual(workflow["1020"]["inputs"]["audio_1"], ["950", 0])
                self.assertEqual(workflow["1021"]["inputs"]["ref_audios.ref_audio_0"], ["950", 0])
                self.assertEqual(workflow["1042"]["class_type"], "MiniMaxH3AddGuide")
                continuation_prompt = workflow["1040"]["inputs"]["creative_brief"]
                self.assertIn("全局连续性", continuation_prompt)
                self.assertIn("后段唯一动作标记", continuation_prompt)
                self.assertNotIn("前段唯一动作标记", continuation_prompt)
                self.assertNotIn("「前段唯一台词」", continuation_prompt)
                self.assertNotIn("[0-15s]", continuation_prompt)
                self.assertIn("「后段唯一台词」", continuation_prompt)
                self.assertIn("Never repeat dialogue", continuation_prompt)
                self.assertEqual(workflow["1041"]["inputs"]["prompt"], ["1040", 0])
                self.assertEqual(workflow["3000"]["inputs"]["length"], 480)
                self.assertEqual(workflow["3003"]["class_type"], "SaveVideo")

    def test_lora_variants_use_exact_short_schedule_without_triple_patches(self):
        cases = (
            (WORKFLOW_PATH, "minimax_h3_fl2va_int8_convrot.safetensors", 4, "minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors"),
            (EIGHT_WORKFLOW_PATH, "minimax_h3_fl2va_int8_convrot.safetensors", 8, "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"),
            (HYBRID_EIGHT_WORKFLOW_PATH, "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors", 8, "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"),
            (HYBRID_FOUR_WORKFLOW_PATH, "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors", 4, "minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors"),
        )
        for path, model_name, steps, lora_name in cases:
            with self.subTest(workflow=path.name):
                workflow = _load(path)
                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(workflow["127"]["inputs"]["unet_name"], model_name)
                self.assertEqual(workflow["138"]["inputs"]["lora_name"], lora_name)
                self.assertEqual(workflow["139"]["inputs"]["model"], ["138", 0])
                self.assertEqual(workflow["124"]["inputs"]["steps"], steps)
                self.assertEqual(workflow["123"]["inputs"]["sampler_name"], "euler")
                self.assertEqual(workflow["126"]["inputs"]["conditioning"], ["137", 0])
                node_types = {node["class_type"] for node in workflow.values()}
                self.assertTrue({"PathchSageAttentionKJ", "SolAttnPatch", "EasyCache"}.isdisjoint(node_types))

    def test_all_product_addguide_variants_expand_to_two_stages_at_twenty_seconds(self):
        cases = (
            (WORKFLOW_NAME, WORKFLOW_PATH),
            (EIGHT_WORKFLOW_NAME, EIGHT_WORKFLOW_PATH),
            (TRIPLE_WORKFLOW_NAME, TRIPLE_WORKFLOW_PATH),
            (HYBRID_WORKFLOW_NAME, HYBRID_WORKFLOW_PATH),
            (HYBRID_EIGHT_WORKFLOW_NAME, HYBRID_EIGHT_WORKFLOW_PATH),
            (HYBRID_FOUR_WORKFLOW_NAME, HYBRID_FOUR_WORKFLOW_PATH),
        )
        for name, path in cases:
            with self.subTest(workflow=name):
                workflow = _load(path)
                fields = {
                    "136::__multi_reference_images": "[]",
                    "136::__multi_reference_videos": "[]",
                    "136::__multi_reference_audios": "[]",
                    "136::__h3_mode": "t2v",
                    "136::__duration_seconds": 20,
                    "136::__audio_mode": "native",
                    "600::creative_brief": "A person speaks while walking through a courtyard.",
                    "136::width": 576,
                    "136::height": 320,
                }
                apply_multi_reference_image_mode_to_workflow(workflow, fields, name)
                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(sum(node["class_type"] == "MiniMaxH3AddGuide" for node in workflow.values()), 1)

    def test_hybrid_expands_into_real_addguide_chain_for_long_video(self):
        workflow = _load(HYBRID_WORKFLOW_PATH)
        fields = {
            "136::__multi_reference_images": "[]",
            "136::__multi_reference_videos": "[]",
            "136::__multi_reference_audios": "[]",
            "136::__h3_mode": "t2v",
            "136::__duration_seconds": 30,
            "136::__audio_mode": "native",
            "600::creative_brief": "A person walks through a sunlit courtyard and speaks naturally.",
            "136::width": 576,
            "136::height": 320,
        }

        apply_multi_reference_image_mode_to_workflow(
            workflow, fields, HYBRID_WORKFLOW_NAME
        )

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(
            sum(node["class_type"] == "MiniMaxH3AddGuide" for node in workflow.values()),
            2,
        )
        addguide_nodes = [
            node for node in workflow.values()
            if node.get("class_type") == "MiniMaxH3AddGuide"
        ]
        for node in addguide_nodes:
            self.assertIn("image", node["inputs"])
            self.assertIn("audio", node["inputs"])
        self.assertEqual(
            sum(
                node.get("_meta", {}).get("h3_addguide_chain_stage")
                for node in workflow.values()
                if node.get("_meta", {}).get("h3_addguide_chain_stage")
            ),
            6,
        )

    def test_static_graph_is_valid_and_addguide_is_between_conditioning_and_sampler(self):
        workflow = _load_workflow()

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["137"]["class_type"], "MiniMaxH3AddGuide")
        self.assertEqual(workflow["137"]["inputs"]["positive"], ["136", 0])
        self.assertEqual(workflow["137"]["inputs"]["latent"], ["136", 1])
        self.assertEqual(workflow["126"]["inputs"]["conditioning"], ["137", 0])
        self.assertEqual(workflow["125"]["inputs"]["latent_image"], ["136", 1])
        self.assertEqual(workflow["136"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(workflow["127"]["inputs"]["unet_name"], "minimax_h3_fl2va_int8_convrot.safetensors")
        self.assertEqual(
            workflow["138"]["inputs"]["lora_name"],
            "minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors",
        )
        self.assertEqual(workflow["138"]["inputs"]["strength_model"], 1.0)
        self.assertEqual(workflow["139"]["class_type"], "MiniMaxH3SigmaShift")
        self.assertEqual(workflow["139"]["inputs"]["model"], ["138", 0])
        self.assertEqual(workflow["139"]["inputs"]["shift_video"], 12.0)
        self.assertEqual(workflow["139"]["inputs"]["shift_audio"], 3.0)
        self.assertEqual(workflow["123"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(workflow["124"]["inputs"]["model"], ["139", 0])
        self.assertEqual(workflow["124"]["inputs"]["scheduler"], "simple")
        self.assertEqual(workflow["124"]["inputs"]["steps"], 4)
        self.assertEqual(workflow["125"]["inputs"]["sampler"], ["123", 0])
        self.assertEqual(workflow["125"]["inputs"]["sigmas"], ["124", 0])
        self.assertEqual(workflow["126"]["inputs"]["model"], ["139", 0])
        self.assertEqual(workflow["145"]["inputs"]["audio"], ["121", 0])
        self.assertNotIn("image", workflow["137"]["inputs"])
        self.assertNotIn("audio", workflow["137"]["inputs"])
        node_types = {node["class_type"] for node in workflow.values()}
        self.assertTrue(
            {"PathchSageAttentionKJ", "SolAttnPatch", "EasyCache"}.isdisjoint(
                node_types
            )
        )

    def test_native20_triple_branch_has_all_three_acceleration_layers(self):
        workflow = _load(TRIPLE_WORKFLOW_PATH)

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertNotIn("LoraLoaderBypassModelOnly", {
            node["class_type"] for node in workflow.values()
        })
        self.assertEqual(workflow["139"]["inputs"]["model"], ["127", 0])
        self.assertEqual(workflow["143"]["inputs"]["model"], ["139", 0])
        self.assertEqual(workflow["142"]["inputs"]["model"], ["143", 0])
        self.assertEqual(workflow["142"]["inputs"]["sink_conditioning"], "exact_kv_and_rows")
        self.assertEqual(workflow["144"]["inputs"]["model"], ["142", 0])
        self.assertEqual(workflow["123"]["inputs"]["sampler_name"], "res_multistep")
        self.assertEqual(workflow["124"]["inputs"]["model"], ["144", 0])
        self.assertEqual(workflow["124"]["inputs"]["steps"], 20)
        self.assertEqual(workflow["126"]["inputs"]["model"], ["144", 0])
        self.assertEqual(workflow["126"]["inputs"]["conditioning"], ["137", 0])

    def test_twenty_second_single_first_frame_builds_two_stage_chain(self):
        for name, path in (
            (WORKFLOW_NAME, WORKFLOW_PATH),
            (TRIPLE_WORKFLOW_NAME, TRIPLE_WORKFLOW_PATH),
        ):
            with self.subTest(workflow=name):
                workflow = _load(path)
                fields = {
                    "136::__multi_reference_images": json.dumps(["opening.png"]),
                    "136::__multi_reference_videos": "[]",
                    "136::__multi_reference_audios": "[]",
                    "136::__h3_mode": "i2v",
                    "600::creative_brief": "0-15s walk forward; 15-20s stop and look back.",
                    "136::__duration_seconds": "20",
                }

                apply_multi_reference_image_mode_to_workflow(workflow, fields, name)

                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(workflow["900"]["inputs"]["image"], "opening.png")
                self.assertEqual(workflow["1021"]["class_type"], "MiniMaxH3ImageToVideo")
                self.assertEqual(workflow["1021"]["inputs"]["first_frame"], ["900", 0])
                self.assertEqual(workflow["1021"]["inputs"]["length"], 362)
                self.assertEqual(workflow["1028"]["inputs"], {
                    "image": ["1030", 0], "batch_index": -39, "length": 39,
                })
                self.assertEqual(workflow["1029"]["inputs"]["audio"], ["1031", 0])
                self.assertEqual(workflow["1029"]["inputs"]["duration"], 39 / 24)
                self.assertEqual(workflow["1041"]["inputs"]["length"], 175)
                self.assertEqual(workflow["1040"]["inputs"]["task_mode"], "Ref2VA")
                self.assertEqual(workflow["1040"]["inputs"]["video_1"], ["1028", 0])
                self.assertEqual(workflow["1042"]["class_type"], "MiniMaxH3AddGuide")
                self.assertEqual(workflow["1042"]["inputs"]["image"], ["1028", 0])
                self.assertEqual(workflow["1042"]["inputs"]["audio"], ["1029", 0])
                self.assertEqual(workflow["1050"]["inputs"], {
                    "image": ["1046", 0], "batch_index": 39, "length": 120,
                })
                self.assertEqual(workflow["1051"]["inputs"]["start_index"], 39 / 24)
                self.assertEqual(workflow["1051"]["inputs"]["duration"], 5.0)
                self.assertEqual(workflow["3000"]["inputs"]["length"], 480)
                self.assertEqual(workflow["3001"]["inputs"]["duration"], 20.0)
                self.assertEqual(fields["136::__multi_reference_images"], '["opening.png"]')
                self.assertEqual(fields["136::__duration_seconds"], "20")

    def test_explicit_no_background_music_forces_ambient_only_for_every_stage(self):
        workflow = _load_workflow()
        fields = {
            "136::__multi_reference_images": json.dumps(["opening.png"]),
            "136::__multi_reference_videos": "[]",
            "136::__multi_reference_audios": "[]",
            "136::__h3_mode": "i2v",
            "136::__duration_seconds": "20",
            "136::__audio_mode": "native",
            "600::creative_brief": (
                "1-12秒：人物走到长椅旁并说出「前段台词」。\n"
                "12-20秒：人物保持动作连续，不新增对白。\n"
                "无背景音乐。"
            ),
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        self.assertEqual(fields["__audio_mode"], "ambient_only")
        self.assertEqual(fields["136::__audio_mode"], "ambient_only")
        director_prompts = [
            node["inputs"]["creative_brief"]
            for node in workflow.values()
            if node.get("class_type") == "EZ_H3_MultimodalPromptDirector"
        ]
        self.assertEqual(len(director_prompts), 2)
        self.assertTrue(all("environment sound and music" not in prompt for prompt in director_prompts))
        self.assertTrue(all("music phase" not in prompt for prompt in director_prompts))
        self.assertTrue(all(node["inputs"]["audio_mode"] == "ambient_only" for node in workflow.values() if node.get("class_type") == "EZ_H3_MultimodalPromptDirector"))

    def test_multimode_opening_supports_text_multi_image_and_video_reference(self):
        cases = (
            ({}, "MiniMaxH3ImageToVideo", 0, 1),
            (
                {"136::__multi_reference_images": json.dumps(["a.png", "b.png"])},
                "MiniMaxH3ReferenceToVideo",
                2,
                3,
            ),
            (
                {"136::__multi_reference_videos": json.dumps(["motion.mp4"])},
                "MiniMaxH3ReferenceToVideo",
                1,
                5,
            ),
        )
        for media, opening_class, reference_count, stage_count in cases:
            with self.subTest(opening_class=opening_class, media=media):
                fields = {
                    "600::creative_brief": "Follow the global timeline naturally.",
                    "136::__duration_seconds": {1: "15", 3: "40", 5: "60"}[stage_count],
                    **media,
                }
                workflow = _load_workflow()
                apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(workflow["1021"]["class_type"], opening_class)
                self.assertEqual(
                    sum(node["class_type"] == "MiniMaxH3AddGuide" for node in workflow.values()),
                    stage_count - 1,
                )
                if opening_class == "MiniMaxH3ReferenceToVideo":
                    reference_inputs = workflow["1021"]["inputs"]
                    populated = [
                        key for key in reference_inputs
                        if key.startswith(("ref_images.", "ref_videos."))
                    ]
                    self.assertEqual(len(populated), reference_count)

    def test_addguide_rejects_incompatible_mode_or_duration(self):
        for fields, message in (
            (
                {
                    "136::__h3_mode": "t2v",
                    "136::__multi_reference_images": json.dumps(["source.png"]),
                    "600::creative_brief": "Continue.",
                    "136::__duration_seconds": "20",
                },
                "文生视频模式不能同时上传参考素材",
            ),
            (
                {
                    "136::__h3_mode": "i2v",
                    "136::__multi_reference_images": json.dumps(["one.png", "two.png"]),
                    "600::creative_brief": "Continue.",
                    "136::__duration_seconds": "20",
                },
                "单图首帧模式需要且只能使用 1 张参考图",
            ),
            (
                {
                    "600::creative_brief": "Continue.",
                    "136::__duration_seconds": "17",
                },
                "总时长必须是",
            ),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    apply_multi_reference_image_mode_to_workflow(
                        _load_workflow(), fields, WORKFLOW_NAME
                    )

    def test_fifteen_seconds_uses_the_h3_grid(self):
        workflow = _load_workflow()
        fields = {"136::__duration_seconds": "15"}
        apply_h3_duration_to_frames(workflow, fields, WORKFLOW_NAME)

        self.assertEqual(_h3_seconds_to_frames(15), 362)
        self.assertEqual(workflow["132"]["inputs"]["value"], 15.0)
        self.assertEqual(_h3_frame_count(fields, WORKFLOW_NAME), 362)

    def test_product_duration_presets_split_at_fifteen_seconds(self):
        self.assertEqual(H3_ADD_GUIDE_DURATION_PRESETS, (5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60))
        self.assertEqual(H3_ADD_GUIDE_GUIDE_FRAMES, 39)
        self.assertEqual(h3_addguide_segment_frame_plan(5), [120])
        self.assertEqual(h3_addguide_segment_frame_plan(10), [240])
        self.assertEqual(h3_addguide_segment_frame_plan(15), [360])
        self.assertEqual(h3_addguide_segment_frame_plan(20), [360, 120])
        self.assertEqual(h3_addguide_segment_frame_plan(25), [360, 240])
        self.assertEqual(h3_addguide_segment_frame_plan(30), [360, 323, 37])
        self.assertEqual(h3_addguide_segment_frame_plan(40), [360, 323, 277])
        self.assertEqual(h3_addguide_segment_frame_plan(45), [360, 323, 323, 74])
        self.assertEqual(h3_addguide_segment_frame_plan(50), [360, 323, 323, 194])
        self.assertEqual(h3_addguide_segment_frame_plan(60), [360, 323, 323, 323, 111])
        self.assertEqual(h3_addguide_segment_plan(15), [15.0])
        self.assertEqual(h3_addguide_segment_plan(20), [15.0, 5.0])
        self.assertEqual(h3_addguide_segment_plan(25), [15.0, 10.0])

    def test_story_timeline_uses_scene_boundaries_and_stage_local_briefs(self):
        prompt = (
            "全局设定。\n\n"
            "[0-8秒｜镜头A]\n独自行走。旁白：「第一句」\n\n"
            "[8-15秒｜镜头B]\n查看手机。旁白：「第二句」\n\n"
            "[15-23秒｜镜头C]\n学弟开口：「学长！」\n\n"
            "[23-30秒｜镜头D]\n两人停下。\n\n"
            "[30-38秒｜镜头E]\n走廊旁白：「第三句」\n\n"
            "[38-45秒｜镜头F]\n夕阳旁白：「第四句」"
        )
        self.assertEqual(
            _h3_addguide_prompt_frame_plan(45, prompt),
            [360, 192, 168, 192, 168],
        )
        stage_two = _h3_addguide_stage_brief(prompt, 15, 23)
        self.assertIn("学弟开口：「学长！」", stage_two)
        self.assertNotIn("第一句", stage_two)
        self.assertNotIn("第三句", stage_two)
        stage_five = _h3_addguide_stage_brief(prompt, 38, 45)
        self.assertIn("夕阳旁白：「第四句」", stage_five)
        self.assertNotIn("学长！", stage_five)

    def test_continuation_briefs_do_not_emit_unavailable_static_picture_tokens(self):
        prompt = (
            "<Picture 1> defines S1. <Picture 2> defines S3. <Picture 3> defines background classmates.\n\n"
            "[0–15秒｜S1]\nS1 walks.\n\n"
            "[15–23秒｜S3]\nS3 enters and speaks."
        )
        stage = _h3_addguide_stage_brief(prompt, 15, 23)
        self.assertNotIn("<Picture 1>", stage)
        self.assertNotIn("<Picture 2>", stage)
        self.assertNotIn("<Picture 3>", stage)
        self.assertIn("S1's static protagonist character card", stage)
        self.assertIn("S3's static supporting-character card", stage)
        self.assertIn("the static classmates ensemble card", stage)

    def test_config_and_required_nodes_register_the_official4_contract(self):
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        fields = {field["key"]: field for field in config["fields"]}
        self.assertEqual(fields["136::__multi_reference_images"]["max"], 9)
        self.assertEqual(fields["136::__multi_reference_videos"]["max"], 3)
        self.assertEqual(fields["136::__multi_reference_audios"]["max"], 3)
        self.assertEqual(fields["136::__duration_seconds"]["presets"], [5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60])
        self.assertEqual(fields["136::__duration_seconds"]["max"], 60)
        self.assertEqual(fields["136::__h3_mode"]["value"], "auto")
        self.assertEqual(fields["124::steps"]["value"], 4)
        self.assertEqual(
            fields["138::lora_name"]["value"],
            "minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors",
        )
        self.assertIn(
            "loras/minimax_h3_fl2v_turbo_4step_v1.1_768p_comfyui_bf16.safetensors",
            config["required_models"],
        )

        parsed = parse_workflow(str(WORKFLOW_PATH), wf_name=WORKFLOW_NAME)
        parsed_fields = {field["key"]: field for field in parsed["fields"]}
        self.assertEqual(parsed_fields["136::__multi_reference_images"]["max"], 9)
        self.assertEqual(parsed_fields["136::__duration_seconds"]["presets"], [5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60])

        required = _workflow_required_h3_nodes(str(WORKFLOW_PATH))
        self.assertIn("MiniMaxH3AddGuide", required)
        self.assertIn("MiniMaxH3ImageToVideo", required)
        self.assertIn("MiniMaxH3SigmaShift", required)
        self.assertNotIn("MiniMaxH3DualClockSamplerT8", required)
        self.assertEqual(
            strict_preferred_instance_name(WORKFLOW_NAME),
            "H3AddGuide",
        )

    def test_h3_addguide_instance_points_to_the_official_main_lane(self):
        nodes = _load(ROOT / "config/nodes.json")
        instances = [
            instance
            for node in nodes
            for instance in node.get("instances", [])
            if instance.get("name") == "H3AddGuide"
        ]

        self.assertEqual(len(instances), 1)
        self.assertEqual(instances[0]["port"], 8196)
        self.assertEqual(instances[0]["service"], "comfyui-h3-addguide-test")
        self.assertEqual(
            instances[0]["output_dir"],
            "/home/sjcta/software/ComfyUI-Project/ComfyUI-h3-addguide-test-runtime/output",
        )
        self.assertFalse(instances[0]["shared"])


if __name__ == "__main__":
    unittest.main()
