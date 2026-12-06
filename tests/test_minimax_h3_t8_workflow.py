import json
import copy
import unittest
from pathlib import Path

from app import _sync_minimax_h3_dimensions, parse_workflow
from modules.instance_picker import strict_preferred_instance_name
from modules.job_runner import _workflow_required_h3_nodes
from modules.minimax_h3_workflow import apply_h3_audio_mode, apply_h3_duration_to_frames
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json"
T8_MATRIX = {
    "mmx-h3-add-T8-fl2va-ref2va-lora-4step.json": ("minimax_h3_fl2va_int8_convrot.safetensors", 4, True),
    "mmx-h3-add-T8-fl2va-ref2va-ess-20step.json": ("minimax_h3_fl2va_int8_convrot.safetensors", 20, False),
    "mmx-h3-add-T8-hybrid-lora-4step.json": ("minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors", 4, True),
    "mmx-h3-add-T8-hybrid-lora-8step.json": ("minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors", 8, True),
    "mmx-h3-add-T8-hybrid-ess-20step.json": ("minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors", 20, False),
}


def _load(relative_path: str) -> dict:
    return json.loads((ROOT / relative_path).read_text(encoding="utf-8"))


class MiniMaxH3T8WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = _load(f"data/workflows/DGX Spark/{WORKFLOW_NAME}")
        self.config = _load(f"data/wf_configs/{WORKFLOW_NAME}")

    def test_attachment_graph_is_preserved_with_local_model_mapping(self):
        self.assertEqual(
            self.workflow["1"]["inputs"]["unet_name"],
            "minimax_h3_fl2va_int8_convrot.safetensors",
        )
        self.assertEqual(
            self.workflow["2"]["inputs"]["lora_name"],
            "minimax_h3_turbo_v4_step600_ema_comfyui.safetensors",
        )
        self.assertEqual(self.workflow["2"]["inputs"]["model"], ["1", 0])
        self.assertEqual(
            self.workflow["3"]["inputs"]["clip_name"],
            "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
        )
        self.assertEqual(self.workflow["6"]["class_type"], "MiniMaxH3AudioConditioningT8")
        self.assertEqual(self.workflow["7"]["class_type"], "MiniMaxH3DualClockSamplerT8")
        self.assertEqual(self.workflow["7"]["inputs"]["steps"], 8)
        self.assertEqual(self.workflow["7"]["inputs"]["shift_video"], 12)
        self.assertEqual(self.workflow["7"]["inputs"]["shift_audio"], 3)
        self.assertEqual(self.workflow["6"]["inputs"]["first_frame"], ["39", 0])
        self.assertEqual(self.workflow["39"]["class_type"], "ImageScale")
        self.assertEqual(self.workflow["39"]["inputs"]["crop"], "center")
        self.assertEqual(self.workflow["12"]["inputs"]["audio"], ["11", 1])
        self.assertEqual(self.workflow["15"]["inputs"]["values.a"], ["14", 0])
        self.assertEqual(validate_api_prompt(self.workflow), [])

    def test_registration_contract_and_h3_route(self):
        field_map = {field["key"]: field for field in self.config["fields"]}
        self.assertEqual(field_map["6::__multi_reference_images"]["min"], 0)
        self.assertEqual(field_map["6::__multi_reference_images"]["max"], 9)
        self.assertFalse(field_map["37::image"]["visible"])
        self.assertEqual(field_map["6::__h3_mode"]["value"], "i2v")
        self.assertEqual(
            [item["value"] for item in field_map["6::__h3_mode"]["options"]],
            ["auto", "t2v", "i2v", "first_last", "last_frame", "reference", "hybrid"],
        )
        self.assertEqual(
            field_map["16::aspect_ratio"]["options"],
            [
                "9:16 (Portrait Widescreen)",
                "3:4 (Portrait Standard)",
                "1:1 (Square)",
                "4:3 (Standard)",
                "16:9 (Widescreen)",
                "21:9 (Ultrawide)",
            ],
        )
        self.assertEqual(field_map["6::__multi_reference_videos"]["max"], 3)
        self.assertEqual(field_map["6::__multi_reference_audios"]["max"], 3)
        self.assertEqual(field_map["16::__h3_resolution_quality"]["value"], "0.7MP")
        self.assertEqual(
            field_map["14::__duration_seconds"]["presets"],
            [5, 10, 15, 20, 25, 30, 40, 60],
        )
        self.assertEqual(field_map["14::__duration_seconds"]["max"], 60)
        self.assertEqual(field_map["6::__audio_mode"]["value"], "native")
        self.assertEqual(field_map["14::value"]["value"], 5)
        self.assertFalse(field_map["14::value"]["visible"])
        self.assertFalse(field_map["16::aspect_ratio"]["visible"])
        self.assertFalse(field_map["16::megapixels"]["visible"])
        self.assertEqual(field_map["16::aspect_ratio"]["value"], "9:16 (Portrait Widescreen)")
        self.assertEqual(field_map["9::noise_seed"]["type"], "seed")
        self.assertIn(
            "loras/minimax_h3_turbo_v4_step600_ema_comfyui.safetensors",
            self.config["required_models"],
        )
        self.assertIn("frame_interpolation/rife426.pth", self.config["required_models"])
        self.assertIn(WORKFLOW_NAME, _load("data/wf_meta.json"))
        self.assertTrue(_load("data/wf_meta.json")[WORKFLOW_NAME]["enabled"])
        self.assertEqual(strict_preferred_instance_name(WORKFLOW_NAME), "H3AddGuide")

    def test_five_missing_t8_matrix_variants_are_real_graphs_and_registered(self):
        metadata = _load("data/wf_meta.json")
        for name, (model, steps, has_lora) in T8_MATRIX.items():
            with self.subTest(name=name):
                workflow = _load(f"data/workflows/DGX Spark/{name}")
                config = _load(f"data/wf_configs/{name}")
                self.assertEqual(workflow["1"]["inputs"]["unet_name"], model)
                self.assertEqual(workflow["7"]["inputs"]["steps"], steps)
                self.assertEqual(validate_api_prompt(workflow), [])
                self.assertEqual(strict_preferred_instance_name(name), "H3AddGuide")
                self.assertTrue(metadata[name]["enabled"])
                self.assertEqual(config["workflow"], name)
                if has_lora:
                    self.assertIn("2", workflow)
                    self.assertEqual(workflow["7"]["inputs"]["model"], ["2", 0])
                    if name == "mmx-h3-add-T8-hybrid-lora-8step.json":
                        self.assertEqual(
                            workflow["2"]["inputs"]["lora_name"],
                            "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
                        )
                else:
                    self.assertNotIn("2", workflow)
                    self.assertEqual(workflow["17"]["class_type"], "PathchSageAttentionKJ")
                    self.assertEqual(workflow["21"]["class_type"], "SolAttnPatch")
                    self.assertEqual(workflow["22"]["class_type"], "EasyCache")
                    self.assertEqual(workflow["7"]["inputs"]["model"], ["22", 0])

    def test_parsed_fields_expose_the_user_inputs(self):
        parsed = parse_workflow(
            str(ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME),
            wf_name=WORKFLOW_NAME,
        )
        field_map = {(field["node_id"], field["field"]): field for field in parsed["fields"]}
        self.assertNotEqual(parsed["model"], "rife426.pth")
        self.assertEqual(field_map[("6", "__multi_reference_images")]["min"], 0)
        self.assertEqual(field_map[("6", "__multi_reference_images")]["max"], 9)
        self.assertEqual(field_map[("37", "image")]["type"], "image")
        self.assertEqual(field_map[("36", "prompt")]["type"], "textarea")
        self.assertEqual(field_map[("14", "value")]["type"], "number")
        self.assertEqual(field_map[("16", "aspect_ratio")]["type"], "select")
        self.assertEqual(field_map[("9", "noise_seed")]["type"], "seed")
        self.assertEqual(field_map[("16", "__h3_width")]["role"], "width")
        self.assertEqual(field_map[("16", "__h3_height")]["role"], "height")
        self.assertEqual(field_map[("14", "__duration_seconds")]["type"], "h3_duration")
        self.assertEqual(field_map[("6", "__audio_mode")]["type"], "h3_audio_mode")

    def test_t8_task_types_and_multiple_reference_media_are_wired(self):
        from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow

        def apply(mode, refs=None, videos=None, audios=None):
            wf = copy.deepcopy(self.workflow)
            fields = {
                "6::__h3_mode": mode,
                "6::__multi_reference_images": json.dumps(refs or []),
                "6::__multi_reference_videos": json.dumps(videos or []),
                "6::__multi_reference_audios": json.dumps(audios or []),
            }
            apply_multi_reference_image_mode_to_workflow(wf, fields, WORKFLOW_NAME)
            return wf

        i2v = apply("i2v", ["first.png"])
        self.assertEqual(i2v["6"]["inputs"]["task_type"], "I2VA")
        self.assertEqual(i2v["6"]["inputs"]["first_frame"], ["39", 0])

        fl2v = apply("first_last", ["first.png", "last.png"])
        self.assertEqual(fl2v["6"]["inputs"]["task_type"], "FL2VA")
        self.assertEqual(fl2v["6"]["inputs"]["first_frame"], ["39", 0])
        self.assertEqual(fl2v["6"]["inputs"]["last_frame"], ["40", 0])

        reference = apply("reference", [f"ref-{i}.png" for i in range(1, 5)], ["ref.mp4"], ["ref.wav"])
        inputs = reference["6"]["inputs"]
        self.assertEqual(inputs["task_type"], "Ref2VA")
        for index in range(4):
            self.assertIn(f"ref_images.ref_image_{index}", inputs)
        self.assertEqual(inputs["ref_videos.ref_video_0"], ["211", 0])
        self.assertEqual(inputs["ref_video_audios.ref_video_audio_0"], ["211", 1])
        self.assertEqual(inputs["ref_audios.ref_audio_0"], ["310", 0])
        self.assertEqual(validate_api_prompt(reference), [])

    def test_video_settings_map_back_to_t8_native_nodes(self):
        wf = copy.deepcopy(self.workflow)
        fields = {
            "16::__h3_resolution_quality": "1MP",
            "16::__h3_width": 1376,
            "16::__h3_height": 768,
            "14::__duration_seconds": "10",
            "6::__audio_mode": "silent",
        }

        width, height = _sync_minimax_h3_dimensions(WORKFLOW_NAME, wf, fields)
        apply_h3_duration_to_frames(wf, fields)
        apply_h3_audio_mode(wf, fields)

        self.assertEqual((width, height), (1376, 768))
        self.assertEqual(wf["16"]["inputs"]["aspect_ratio"], "16:9 (Widescreen)")
        self.assertEqual(wf["16"]["inputs"]["megapixels"], 1.0)
        self.assertEqual(wf["14"]["inputs"]["value"], 10.0)
        self.assertIn("overall_soundscape: N/A", wf["36"]["inputs"]["prompt"])

    def test_t8_reports_resolution_selectors_exact_07mp_portrait_canvas(self):
        wf = copy.deepcopy(self.workflow)
        fields = {
            "16::__h3_resolution_quality": "0.7MP",
            "16::__h3_width": 640,
            "16::__h3_height": 1120,
        }

        self.assertEqual(
            _sync_minimax_h3_dimensions(WORKFLOW_NAME, wf, fields),
            (640, 1152),
        )
        self.assertEqual(fields["16::__h3_width"], 640)
        self.assertEqual(fields["16::__h3_height"], 1152)
        self.assertEqual(wf["16"]["inputs"]["aspect_ratio"], "9:16 (Portrait Widescreen)")
        self.assertEqual(wf["16"]["inputs"]["megapixels"], 0.7)

    def test_t8_21_9_uses_official_32_aligned_pixel_bucket(self):
        wf = copy.deepcopy(self.workflow)
        fields = {
            "16::__h3_resolution_quality": "2MP",
            "16::__h3_width": 2208,
            "16::__h3_height": 960,
        }

        self.assertEqual(
            _sync_minimax_h3_dimensions(WORKFLOW_NAME, wf, fields),
            (2208, 960),
        )
        self.assertEqual(wf["16"]["inputs"]["aspect_ratio"], "21:9 (Ultrawide)")
        self.assertEqual(wf["16"]["inputs"]["megapixels"], 2.0)

    def test_required_nodes_reflect_the_preserved_attachment_graph(self):
        required = _workflow_required_h3_nodes(
            str(ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME)
        )
        self.assertIn("MiniMaxH3AudioConditioningT8", required)
        self.assertIn("MiniMaxH3DualClockSamplerT8", required)
        self.assertIn("MiniMaxH3AVDecodeT8", required)
        self.assertIn("MiniMaxH3MemoryEfficientSageAttentionPatch", required)
        self.assertIn("MiniMaxH3AddGuide", required)
        self.assertIn("FrameInterpolationModelLoader", required)
        self.assertIn("FrameInterpolate", required)

    def test_twenty_seconds_builds_two_t8_stages_with_av_addguide(self):
        from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow

        workflow = copy.deepcopy(self.workflow)
        fields = {
            "6::__h3_mode": "i2v",
            "6::__multi_reference_images": json.dumps(["opening.png"]),
            "36::prompt": "0-15s move forward; 15-20s stop naturally.",
            "14::__duration_seconds": "20",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
        apply_h3_duration_to_frames(workflow, fields, WORKFLOW_NAME)

        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["4021"]["class_type"], "MiniMaxH3AudioConditioningT8")
        self.assertEqual(workflow["4021"]["inputs"]["first_frame"], ["39", 0])
        self.assertEqual(workflow["4021"]["inputs"]["length"], 362)
        self.assertEqual(workflow["4041"]["inputs"]["task_type"], "T2VA")
        self.assertEqual(workflow["4041"]["inputs"]["length"], 175)
        self.assertEqual(workflow["4042"]["class_type"], "MiniMaxH3AddGuide")
        self.assertEqual(workflow["4042"]["inputs"]["image"], ["4028", 0])
        self.assertEqual(workflow["4042"]["inputs"]["audio"], ["4029", 0])
        self.assertEqual(workflow["4045"]["inputs"]["conditioning"], ["4042", 0])
        self.assertEqual(workflow["4043"]["inputs"]["steps"], 8)
        self.assertEqual(workflow["4050"]["inputs"]["batch_index"], 39)
        self.assertEqual(workflow["4050"]["inputs"]["length"], 120)
        self.assertEqual(workflow["4051"]["inputs"]["start_index"], 39 / 24)
        self.assertEqual(workflow["4051"]["inputs"]["duration"], 5.0)
        self.assertEqual(workflow["6000"]["inputs"]["length"], 480)
        self.assertEqual(workflow["6001"]["inputs"]["duration"], 20.0)
        self.assertEqual(workflow["6010"]["inputs"]["model_name"], "rife426.pth")
        repair_nodes = [
            node for node in workflow.values()
            if str(node.get("_meta", {}).get("title", "")).startswith("T8 重建异常帧")
        ]
        self.assertEqual(len(repair_nodes), 19)
        self.assertEqual(
            [node["_meta"]["title"].rsplit(" ", 1)[-1] for node in repair_nodes],
            [str(frame) for frame in range(28, 480, 24)],
        )
        self.assertNotEqual(workflow["6002"]["inputs"]["images"], ["6000", 0])
        self.assertEqual(workflow["6002"]["inputs"]["fps"], 24.0)

    def test_all_t8_addguide_workflows_use_stage_local_prompt_timelines(self):
        from modules.multi_reference_workflow import (
            MINIMAX_H3_T8_WORKFLOWS,
            apply_multi_reference_image_mode_to_workflow,
        )

        prompt = (
            "公共连续性：同一人物、服装、城市街道、光线和运动方向保持一致。\n"
            "[0-15s] 前段唯一动作：人物快步向前并说出「前段唯一台词」。\n"
            "[15-20s] 后段唯一动作：人物逐渐减速、回头并说出「后段唯一台词」。"
        )
        for name in sorted(MINIMAX_H3_T8_WORKFLOWS):
            with self.subTest(workflow=name):
                workflow = _load(f"data/workflows/DGX Spark/{name}")
                fields = {
                    "6::__h3_mode": "t2v",
                    "6::__multi_reference_images": "[]",
                    "6::__multi_reference_videos": "[]",
                    "6::__multi_reference_audios": "[]",
                    "36::prompt": prompt,
                    "14::__duration_seconds": "20",
                }

                apply_multi_reference_image_mode_to_workflow(workflow, fields, name)

                stages = sorted(
                    (
                        node["_meta"]["h3_addguide_chain_stage"],
                        node,
                    )
                    for node in workflow.values()
                    if node.get("class_type") == "MiniMaxH3AudioConditioningT8"
                )
                self.assertEqual(len(stages), 2)
                first_prompt = stages[0][1]["inputs"]["prompt"]
                continuation_prompt = stages[1][1]["inputs"]["prompt"]
                self.assertIn("前段唯一动作", first_prompt)
                self.assertIn("前段唯一台词", first_prompt)
                self.assertIn("[0–5秒｜本段时间窗]", continuation_prompt)
                self.assertIn("后段唯一动作", continuation_prompt)
                self.assertIn("后段唯一台词", continuation_prompt)
                self.assertNotIn("前段唯一动作", continuation_prompt)
                self.assertNotIn("前段唯一台词", continuation_prompt)
                self.assertNotIn("[15–20", continuation_prompt)
                self.assertEqual(
                    stages[1][1]["_meta"]["h3_addguide_prompt_scope"],
                    "stage_local",
                )
                stage_plan = json.loads(fields["__h3_addguide_stage_prompt_plan"])
                self.assertEqual(
                    [item["local_window"] for item in stage_plan],
                    [[0.0, 15.0], [0.0, 5.0]],
                )

    def test_short_t8_uses_nodes_available_on_isolated_addguide_runtime(self):
        from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow

        workflow = copy.deepcopy(self.workflow)
        fields = {
            "6::__h3_mode": "i2v",
            "6::__multi_reference_images": json.dumps(["opening.png"]),
            "36::prompt": "A continuous five-second tracking shot.",
            "14::__duration_seconds": "5",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        self.assertNotIn("12", workflow)
        self.assertNotIn("36", workflow)
        self.assertEqual(
            workflow["6"]["inputs"]["prompt"],
            "A continuous five-second tracking shot.",
        )
        self.assertEqual(workflow["6002"]["class_type"], "CreateVideo")
        self.assertEqual(workflow["6000"]["inputs"]["length"], 120)
        self.assertEqual(workflow["6001"]["inputs"]["duration"], 5.0)
        self.assertEqual(workflow["6010"]["inputs"]["model_name"], "rife426.pth")
        repair_nodes = [
            node for node in workflow.values()
            if str(node.get("_meta", {}).get("title", "")).startswith("T8 重建异常帧")
        ]
        self.assertEqual(len(repair_nodes), 4)
        self.assertNotEqual(workflow["6002"]["inputs"]["images"], ["6000", 0])
        self.assertEqual(workflow["6002"]["inputs"]["audio"], ["6001", 0])
        self.assertEqual(workflow["6002"]["inputs"]["fps"], 24.0)
        self.assertEqual(workflow["6003"]["class_type"], "SaveVideo")
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_sixty_seconds_builds_five_t8_stages_and_four_addguides(self):
        from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow

        workflow = copy.deepcopy(self.workflow)
        fields = {
            "6::__h3_mode": "t2v",
            "6::__multi_reference_images": "[]",
            "36::prompt": "A continuous sixty-second tracking shot.",
            "14::__duration_seconds": "60",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)

        node_types = [node["class_type"] for node in workflow.values()]
        self.assertEqual(node_types.count("MiniMaxH3AudioConditioningT8"), 5)
        self.assertEqual(node_types.count("MiniMaxH3DualClockSamplerT8"), 5)
        self.assertEqual(node_types.count("MiniMaxH3AVDecodeT8"), 5)
        self.assertEqual(node_types.count("MiniMaxH3AddGuide"), 4)
        self.assertEqual(workflow["6000"]["inputs"]["length"], 1440)
        repair_nodes = [
            node for node in workflow.values()
            if str(node.get("_meta", {}).get("title", "")).startswith("T8 重建异常帧")
        ]
        self.assertEqual(len(repair_nodes), 59)
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_long_t8_applies_non_native_audio_mode_to_every_stage(self):
        from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow

        workflow = copy.deepcopy(self.workflow)
        fields = {
            "6::__h3_mode": "t2v",
            "6::__multi_reference_images": "[]",
            "36::prompt": "A silent continuous tracking shot.",
            "14::__duration_seconds": "20",
            "6::__audio_mode": "silent",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
        apply_h3_audio_mode(workflow, fields)

        prompts = [
            node["inputs"]["prompt"]
            for node in workflow.values()
            if node["class_type"] == "MiniMaxH3AudioConditioningT8"
        ]
        self.assertEqual(len(prompts), 2)
        for prompt in prompts:
            self.assertIn("overall_soundscape: N/A", prompt)
            self.assertIn("non_diegetic_music: N/A", prompt)


if __name__ == "__main__":
    unittest.main()
