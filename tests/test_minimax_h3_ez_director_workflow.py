import json
import unittest
from pathlib import Path

from modules.minimax_h3_workflow import apply_h3_latent_upscale_scale
from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx_h3_triple_accel_ez_h3_director_ref2va.json"
WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data/wf_configs" / WORKFLOW_NAME


def _workflow():
    return json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))


class MiniMaxH3EZDirectorWorkflowTests(unittest.TestCase):
    def _apply(self, fields):
        workflow = _workflow()
        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
        self.assertEqual(validate_api_prompt(workflow), [])
        return workflow

    def test_static_graph_is_valid_and_has_no_promptor(self):
        workflow = _workflow()
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(workflow["600"]["class_type"], "EZ_H3_MultimodalPromptDirector")
        self.assertEqual(workflow["600"]["inputs"]["max_tokens"], 2400)
        self.assertEqual(workflow["150"]["inputs"]["model"], ["127", 0])
        self.assertNotIn("601", workflow)
        self.assertEqual(workflow["136"]["inputs"]["prompt"], ["600", 0])

    def test_lbh_upscaler_follows_two_stage_av_latent_sample_architecture(self):
        workflow = _workflow()

        self.assertEqual(workflow["150"]["class_type"], "MiniMaxH3SigmaShift")
        self.assertEqual(workflow["150"]["inputs"]["shift_video"], 12.0)
        self.assertEqual(workflow["150"]["inputs"]["shift_audio"], 3.0)
        self.assertEqual(workflow["124"]["inputs"]["model"], ["150", 0])
        self.assertEqual(workflow["124"]["inputs"]["steps"], 20)
        self.assertEqual(workflow["124"]["inputs"]["scheduler"], "simple")
        self.assertEqual(workflow["151"]["class_type"], "SplitSigmas")
        self.assertEqual(workflow["151"]["inputs"], {"sigmas": ["124", 0], "step": 12})
        self.assertEqual(workflow["125"]["inputs"]["sigmas"], ["151", 0])
        self.assertEqual(workflow["152"]["class_type"], "LTXVSeparateAVLatent")
        self.assertEqual(workflow["152"]["inputs"]["av_latent"], ["125", 1])
        self.assertEqual(workflow["153"]["class_type"], "MinimaxH3LatentUpscaler3D")
        self.assertEqual(workflow["153"]["inputs"]["latent"], ["152", 0])
        self.assertEqual(workflow["154"]["class_type"], "LTXVConcatAVLatent")
        self.assertEqual(workflow["154"]["inputs"]["video_latent"], ["153", 0])
        self.assertEqual(workflow["154"]["inputs"]["audio_latent"], ["152", 1])
        self.assertEqual(workflow["156"]["class_type"], "SamplerCustomAdvanced")
        self.assertEqual(workflow["156"]["inputs"]["sigmas"], ["151", 1])
        self.assertEqual(workflow["156"]["inputs"]["latent_image"], ["154", 0])
        # The first-stage denoised estimate is not a finished audio latent. Keep
        # the upscaled video branch, but complete the remaining sigmas at native
        # resolution without injecting noise a second time for the audio branch.
        self.assertEqual(workflow["157"]["class_type"], "DisableNoise")
        self.assertEqual(workflow["158"]["class_type"], "SamplerCustomAdvanced")
        self.assertEqual(workflow["158"]["inputs"]["noise"], ["157", 0])
        self.assertEqual(workflow["158"]["inputs"]["sigmas"], ["151", 1])
        self.assertEqual(workflow["158"]["inputs"]["latent_image"], ["125", 0])
        self.assertEqual(workflow["121"]["inputs"]["samples"], ["158", 0])
        self.assertEqual(workflow["122"]["inputs"]["samples"], ["156", 0])
        for removed in ("142", "143", "144", "610", "611"):
            self.assertNotIn(removed, workflow)

    def test_config_exposes_only_supported_lbh_scales_and_locks_schedule(self):
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        fields = {field["key"]: field for field in config["fields"]}

        self.assertEqual(
            fields["153::model_name"]["value"],
            "minimax_h3_latent_upscaler_3d_fp16.safetensors",
        )
        self.assertFalse(fields["153::model_name"]["visible"])
        self.assertEqual(fields["153::__h3_upscale_scale"]["options"], ["1.5x", "2x", "2.5x"])
        self.assertEqual(fields["153::__h3_upscale_scale"]["value"], "2x")
        self.assertFalse(fields["124::steps"]["visible"])
        self.assertEqual(fields["124::steps"]["value"], 20)
        self.assertFalse(fields["151::step"]["visible"])
        self.assertEqual(fields["151::step"]["value"], 12)

    def test_scale_selector_maps_to_numeric_dynamic_combo_input(self):
        for selected, expected in (("1.5x", 1.5), ("2x", 2.0), ("2.5x", 2.5)):
            with self.subTest(selected=selected):
                workflow = _workflow()
                result = apply_h3_latent_upscale_scale(
                    workflow,
                    {"153::__h3_upscale_scale": selected},
                    WORKFLOW_NAME,
                )
                self.assertEqual(result, expected)
                self.assertEqual(workflow["153"]["inputs"]["mode"], "scale by multiplier")
                self.assertEqual(workflow["153"]["inputs"]["mode.scale"], expected)

        with self.assertRaisesRegex(ValueError, "1.5x、2x 或 2.5x"):
            apply_h3_latent_upscale_scale(
                _workflow(),
                {"153::__h3_upscale_scale": "3x"},
                WORKFLOW_NAME,
            )

    def test_scale_selector_rejects_only_unsafe_pixel_frame_combinations(self):
        safe_workflow = _workflow()
        self.assertEqual(
            apply_h3_latent_upscale_scale(
                safe_workflow,
                {
                    "136::width": 864,
                    "136::height": 480,
                    "136::__duration_seconds": "5",
                    "153::__h3_upscale_scale": "2x",
                },
                WORKFLOW_NAME,
            ),
            2.0,
        )
        self.assertEqual(
            apply_h3_latent_upscale_scale(
                _workflow(),
                {
                    "136::width": 864,
                    "136::height": 480,
                    "136::__duration_seconds": "1",
                    "153::__h3_upscale_scale": "2.5x",
                },
                WORKFLOW_NAME,
            ),
            2.5,
        )
        with self.assertRaisesRegex(ValueError, "稳定显存预算"):
            apply_h3_latent_upscale_scale(
                _workflow(),
                {
                    "136::width": 864,
                    "136::height": 480,
                    "136::__duration_seconds": "5",
                    "153::__h3_upscale_scale": "2.5x",
                },
                WORKFLOW_NAME,
            )

        self.assertEqual(
            apply_h3_latent_upscale_scale(
                _workflow(),
                {
                    "136::width": 480,
                    "136::height": 864,
                    "136::__duration_seconds": "15",
                    "153::__h3_upscale_scale": "1.5x",
                },
                WORKFLOW_NAME,
            ),
            1.5,
        )
        with self.assertRaisesRegex(
            ValueError,
            r"960x1664 / 362 帧.*最多约 8 秒.*请选择 5 秒预设",
        ):
            apply_h3_latent_upscale_scale(
                _workflow(),
                {
                    "136::width": 640,
                    "136::height": 1120,
                    "136::__duration_seconds": "15",
                    "153::__h3_upscale_scale": "1.5x",
                },
                WORKFLOW_NAME,
            )

    def test_config_exposes_nine_images_three_videos_and_three_audio(self):
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        fields = {field["key"]: field for field in config["fields"]}
        self.assertEqual(fields["136::__multi_reference_images"]["max"], 9)
        self.assertEqual(fields["136::__multi_reference_videos"]["max"], 3)
        self.assertEqual(fields["136::__multi_reference_audios"]["max"], 3)
        self.assertIn("600::creative_brief", fields)
        self.assertNotIn("136::prompt", fields)
        self.assertNotIn("136::__h3_promptor_mode", fields)

    def test_director_receives_all_media_and_native_h3_keeps_references(self):
        refs = [f"ref-{index}.png" for index in range(1, 10)]
        videos = [f"video-{index}.mp4" for index in range(1, 4)]
        audios = [f"audio-{index}.wav" for index in range(1, 4)]
        workflow = self._apply(
            {
                "136::__multi_reference_images": json.dumps(refs),
                "136::__multi_reference_videos": json.dumps(videos),
                "136::__multi_reference_audios": json.dumps(audios),
                "600::creative_brief": "Use @图片1~9, @视频1~3 and @音频1~3 according to their declared roles.",
                "136::__duration_seconds": "7",
                "136::__audio_mode": "ambient_only",
            }
        )

        director = workflow["600"]
        h3_inputs = workflow["136"]["inputs"]
        self.assertEqual(director["class_type"], "EZ_H3_MultimodalPromptDirector")
        self.assertEqual(director["inputs"]["max_tokens"], 2400)
        self.assertEqual(director["inputs"]["task_mode"], "Ref2VA")
        self.assertEqual(director["inputs"]["duration"], 7.0)
        self.assertEqual(director["inputs"]["audio_mode"], "ambient_only")
        self.assertEqual(h3_inputs["prompt"], ["600", 0])
        for index in range(9):
            load_id = "10" if index == 0 else str(102 + index - 1)
            self.assertEqual(h3_inputs[f"ref_images.ref_image_{index}"], [load_id, 0])
            self.assertEqual(director["inputs"][f"image_{index + 1}"], [load_id, 0])
        for index in range(3):
            load_id = str(210 + index * 2)
            component_id = str(211 + index * 2)
            self.assertEqual(h3_inputs[f"ref_videos.ref_video_{index}"], [component_id, 0])
            self.assertEqual(h3_inputs[f"ref_video_audios.ref_video_audio_{index}"], [component_id, 1])
            self.assertEqual(director["inputs"][f"video_{index + 1}"], [load_id, 0])
            self.assertEqual(h3_inputs[f"ref_audios.ref_audio_{index}"], [str(310 + index), 0])
            self.assertEqual(director["inputs"][f"audio_{index + 1}"], [str(310 + index), 0])

    def test_audio_only_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "参考音频不能单独使用"):
            self._apply(
                {
                    "136::__multi_reference_images": "[]",
                    "136::__multi_reference_audios": json.dumps(["music.wav"]),
                    "600::creative_brief": "A quiet scene.",
                }
            )


if __name__ == "__main__":
    unittest.main()
