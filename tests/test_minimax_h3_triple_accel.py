import copy
import json
import unittest
from pathlib import Path

import app
from modules.multi_reference_workflow import apply_multi_reference_image_mode_to_workflow
from modules.minimax_h3_workflow import apply_h3_audio_mode, apply_h3_duration_to_frames
from modules.job_runner import _is_minimax_h3_workflow, _workflow_track_timeout
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx_h3_triple_accel_tir2v.json"
WORKFLOW_PATH = ROOT / "data/workflows/DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data/wf_configs" / WORKFLOW_NAME


def _workflow():
    return json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))


class MiniMaxH3TripleAccelerationTests(unittest.TestCase):
    def _apply(self, fields):
        workflow = _workflow()
        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
        self.assertEqual(validate_api_prompt(workflow), [])
        return workflow

    def test_triple_acceleration_name_is_h3_tracking_lane(self):
        job = {"fields": {}}
        self.assertTrue(_is_minimax_h3_workflow(WORKFLOW_NAME, job))
        self.assertGreaterEqual(_workflow_track_timeout(job, WORKFLOW_NAME), 90 * 60)

    def test_t2v_selects_fl2va_int8_clip_and_removes_reference_graph(self):
        workflow = self._apply(
            {
                "136::__h3_mode": "t2v",
                "136::__multi_reference_images": "[]",
            }
        )

        self.assertEqual(workflow["136"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(
            workflow["127"]["inputs"]["unet_name"],
            "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        )
        self.assertEqual(
            workflow["128"]["inputs"]["clip_name"],
            "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
        )
        self.assertNotIn("first_frame", workflow["136"]["inputs"])
        self.assertNotIn("137", workflow)
        self.assertNotIn("VHS_VideoCombine", {node["class_type"] for node in workflow.values()})

    def test_duration_and_audio_controls_reach_the_final_t2v_node(self):
        workflow = self._apply(
            {
                "136::__h3_mode": "t2v",
                "136::__multi_reference_images": "[]",
            }
        )
        apply_h3_duration_to_frames(workflow, {"136::__duration_seconds": "10"})
        apply_h3_audio_mode(workflow, {"136::__audio_mode": "silent"})
        self.assertEqual(workflow["136"]["inputs"]["length"], ["131", 1])
        self.assertEqual(workflow["132"]["inputs"]["value"], 10.0)
        prompt = workflow["138"]["inputs"]["value"]
        self.assertIn("overall_soundscape: N/A", prompt)
        self.assertIn("non_diegetic_music: N/A", prompt)

    def test_dimensions_use_the_triple_accel_field_prefix_and_quality_bucket(self):
        workflow = _workflow()
        fields = {
            "136::__multi_reference_images": "[]",
            "136::__h3_resolution_quality": "2MP",
            "136::width": 1376,
            "136::height": 768,
        }
        # This mirrors the API preflight's ordinary field injection before
        # the mode and size mutators run.
        workflow["136"]["inputs"]["width"] = fields["136::width"]
        workflow["136"]["inputs"]["height"] = fields["136::height"]
        apply_multi_reference_image_mode_to_workflow(workflow, fields, WORKFLOW_NAME)
        self.assertEqual(
            app._sync_minimax_h3_dimensions(WORKFLOW_NAME, workflow, fields),
            (1920, 1088),
        )
        self.assertEqual(fields["136::width"], 1920)
        self.assertEqual(fields["136::height"], 1088)
        self.assertEqual(workflow["136"]["inputs"]["width"], 1920)
        self.assertEqual(workflow["136"]["inputs"]["height"], 1088)

    def test_uses_gb10_compatible_sage_attention3(self):
        workflow = self._apply(
            {
                "136::__h3_mode": "t2v",
                "136::__multi_reference_images": "[]",
            }
        )
        self.assertEqual(workflow["143"]["inputs"]["sage_attention"], "sageattn3")

    def test_i2v_uses_one_reference_as_center_cropped_first_frame(self):
        workflow = self._apply(
            {
                "136::__h3_mode": "i2v",
                "136::__multi_reference_images": json.dumps(["first.png"]),
                "136::width": 1376,
                "136::height": 768,
            }
        )

        self.assertEqual(workflow["136"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(workflow["136"]["inputs"]["first_frame"], ["150", 0])
        self.assertEqual(workflow["150"]["class_type"], "ImageScale")
        self.assertEqual(workflow["150"]["inputs"]["crop"], "center")
        self.assertEqual(workflow["150"]["inputs"]["width"], 1376)
        self.assertEqual(workflow["150"]["inputs"]["height"], 768)
        self.assertEqual(workflow["137"]["inputs"]["image"], "first.png")
        self.assertNotIn("audio_vae", workflow["136"]["inputs"])
        self.assertNotIn("ref_images.ref_image_0", workflow["136"]["inputs"])

    def test_r2v_keeps_reference_model_and_supports_five_images(self):
        refs = [f"ref-{index}.png" for index in range(1, 6)]
        workflow = self._apply(
            {
                "136::__h3_mode": "r2v",
                "136::__multi_reference_images": json.dumps(refs),
            }
        )

        self.assertEqual(workflow["136"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertEqual(
            workflow["127"]["inputs"]["unet_name"],
            "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        )
        for index, ref in enumerate(refs):
            self.assertEqual(
                workflow["136"]["inputs"][f"ref_images.ref_image_{index}"],
                ["137" if index == 0 else str(100 + index + 1), 0],
            )
            if index > 0:
                self.assertEqual(workflow[str(100 + index + 1)]["inputs"]["image"], ref)
        self.assertNotIn("150", workflow)

    def test_auto_routes_without_media_to_t2v(self):
        t2v = self._apply({"136::__multi_reference_images": "[]"})
        self.assertEqual(t2v["136"]["class_type"], "MiniMaxH3ImageToVideo")

    def test_auto_routes_single_image_by_prompt_intent(self):
        i2v = self._apply(
            {
                "136::__multi_reference_images": json.dumps(["reference.png"]),
                "136::prompt": "让这张图动起来，人物自然走向镜头",
            }
        )
        r2v = self._apply(
            {
                "136::__multi_reference_images": json.dumps(["reference.png"]),
                "136::prompt": "参考图中人物的脸部、服装和外观，生成她在街头行走的视频",
            }
        )
        self.assertEqual(i2v["136"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(i2v["136"]["inputs"]["first_frame"], ["150", 0])
        self.assertEqual(r2v["136"]["class_type"], "MiniMaxH3ReferenceToVideo")

    def test_auto_routes_multiple_images_or_optional_media_to_r2v(self):
        r2v = self._apply(
            {
                "136::__multi_reference_images": json.dumps(["a.png", "b.png"]),
            }
        )
        video_r2v = self._apply(
            {
                "136::__reference_video": "source.mp4",
            }
        )
        audio_r2v = self._apply(
            {
                "136::__multi_reference_images": json.dumps(["a.png"]),
                "136::__reference_audio": "source.wav",
            }
        )
        self.assertEqual(r2v["136"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertEqual(video_r2v["136"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertEqual(audio_r2v["136"]["class_type"], "MiniMaxH3ReferenceToVideo")

    def test_r2v_wires_all_reference_media_and_no_stale_slots(self):
        workflow = self._apply(
            {
                "136::__multi_reference_images": json.dumps(["image.png"]),
                "136::__reference_video": "source.mp4",
                "136::__reference_audio": "music.wav",
            }
        )
        inputs = workflow["136"]["inputs"]
        self.assertEqual(inputs["ref_images.ref_image_0"], ["137", 0])
        self.assertEqual(inputs["ref_videos.ref_video_0"], ["211", 0])
        self.assertEqual(inputs["ref_video_audios.ref_video_audio_0"], ["211", 1])
        self.assertEqual(inputs["ref_audios.ref_audio_0"], ["310", 0])
        self.assertEqual(workflow["210"]["inputs"]["file"], "source.mp4")
        self.assertEqual(workflow["310"]["inputs"]["audio"], "music.wav")
        self.assertNotIn("ref_images.ref_image_1", inputs)
        self.assertNotIn("102", workflow)

    def test_explicit_mode_rejects_incompatible_media(self):
        with self.assertRaisesRegex(ValueError, "T2V 模式"):
            self._apply(
                {
                    "136::__h3_mode": "t2v",
                    "136::__multi_reference_images": json.dumps(["reference.png"]),
                }
            )
        with self.assertRaisesRegex(ValueError, "只能使用 1 张"):
            self._apply(
                {
                    "136::__h3_mode": "i2v",
                    "136::__multi_reference_images": json.dumps(["a.png", "b.png"]),
                }
            )

    def test_registered_config_hides_mode_and_keeps_native_output(self):
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        fields = {field["key"]: field for field in config["fields"]}
        self.assertNotIn("136::__h3_mode", fields)
        self.assertIn("系统自动选择 T2V / I2V / R2V", fields["136::__multi_reference_images"]["hint"])
        self.assertIn("SaveVideo", {node["class_type"] for node in _workflow().values()})


if __name__ == "__main__":
    unittest.main()
