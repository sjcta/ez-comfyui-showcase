import json
import unittest
from pathlib import Path

from modules.multi_reference_workflow import (
    MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER,
    apply_multi_reference_image_mode_to_workflow,
    finalize_minimax_h3_promptor_all_in_one,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
NAME = "i2v_minimax_h3_promptor_allinone_ref2va_int8.json"


class MiniMaxH3PromptorAllInOneTests(unittest.TestCase):
    def _load(self):
        return json.loads((ROOT / "data/workflows/DGX Spark" / NAME).read_text())

    def test_wires_eight_images_three_videos_and_three_audio_inputs(self):
        workflow = self._load()
        fields = {
            "20::__multi_reference_images": json.dumps([f"image-{i}.png" for i in range(8)]),
            "20::__multi_reference_videos": json.dumps([f"video-{i}.mp4" for i in range(3)]),
            "20::__multi_reference_audios": json.dumps([f"audio-{i}.wav" for i in range(3)]),
            "20::__duration_seconds": "15",
            "20::prompt": "A subject walks through a rainy neon street.",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, NAME)

        self.assertEqual(workflow["20"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertEqual(
            workflow["601"]["inputs"]["task_type"],
            "Reference-to-Video-Audio (Ref2VA)",
        )
        self.assertEqual(workflow["20"]["inputs"]["prompt"], ["601", 0])
        self.assertEqual(workflow["601"]["inputs"]["vision_context"], ["600", 0])
        self.assertEqual(workflow["601"]["inputs"]["reference_images"], "8")
        self.assertEqual(workflow["601"]["inputs"]["duration"], 15.0)
        self.assertEqual(workflow["601"]["inputs"]["reference_videos"], "3")
        self.assertEqual(workflow["601"]["inputs"]["reference_audios"], "3")
        for index in range(8):
            self.assertIn(f"ref_images.ref_image_{index}", workflow["20"]["inputs"])
            self.assertIn(f"ref_images.image_{index}", workflow["600"]["inputs"])
        for index in range(3):
            self.assertEqual(
                workflow["20"]["inputs"][f"ref_videos.ref_video_{index}"],
                [str(211 + index * 2), 0],
            )
            self.assertEqual(
                workflow["600"]["inputs"][f"ref_videos.video_{index}"],
                [str(210 + index * 2), 0],
            )
            self.assertEqual(
                workflow["20"]["inputs"][f"ref_audios.ref_audio_{index}"],
                [str(310 + index), 0],
            )
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_promptor_uses_local_qwen38_for_vision_and_prompt_generation(self):
        workflow = self._load()
        apply_multi_reference_image_mode_to_workflow(
            workflow,
            {
                "20::__multi_reference_images": json.dumps(["actor.png"]),
                "20::prompt": "Preserve the actor identity.",
            },
            NAME,
        )

        self.assertEqual(workflow["600"]["inputs"]["provider"], MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER)
        self.assertEqual(workflow["601"]["inputs"]["provider"], MINIMAX_H3_LOCAL_PROMPTOR_PROVIDER)

    def test_text_only_switches_h3_to_t2v_but_keeps_promptor_chain(self):
        workflow = self._load()
        apply_multi_reference_image_mode_to_workflow(
            workflow,
            {
                "20::__multi_reference_images": "[]",
                "20::__multi_reference_videos": "[]",
                "20::__multi_reference_audios": "[]",
            },
            NAME,
        )

        self.assertEqual(workflow["20"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(workflow["601"]["inputs"]["task_type"], "Auto")
        self.assertEqual(workflow["20"]["inputs"]["prompt"], ["601", 0])
        self.assertNotIn("10", workflow)
        self.assertNotIn("210", workflow)
        self.assertNotIn("310", workflow)
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_audio_only_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "参考音频不能单独使用"):
            apply_multi_reference_image_mode_to_workflow(
                self._load(),
                {
                    "20::__multi_reference_images": "[]",
                    "20::__multi_reference_videos": "[]",
                    "20::__multi_reference_audios": json.dumps(["audio.wav"]),
                },
                NAME,
            )

    def test_finalizer_restores_reference_and_promptor_links(self):
        workflow = self._load()
        fields = {
            "20::__multi_reference_images": json.dumps(["first.png", "second.png"]),
            "20::prompt": "Preserve both declared reference images.",
        }
        apply_multi_reference_image_mode_to_workflow(workflow, fields, NAME)

        # Simulate the production failure observed in the submitted history:
        # a valid graph with the second dynamic slot and Promptor link lost.
        workflow["20"]["inputs"]["prompt"] = "the original prompt"
        workflow["20"]["inputs"].pop("ref_images.ref_image_1", None)
        workflow["600"]["inputs"].pop("ref_images.image_1", None)

        finalize_minimax_h3_promptor_all_in_one(workflow, fields, NAME)

        self.assertEqual(workflow["20"]["inputs"]["prompt"], ["601", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_1"], ["102", 0])
        self.assertEqual(workflow["600"]["inputs"]["ref_images.image_1"], ["102", 0])
        self.assertEqual(workflow["601"]["inputs"]["reference_images"], "2")
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_manual_mode_bypasses_promptor_and_keeps_raw_prompt(self):
        workflow = self._load()
        fields = {
            "20::__h3_promptor_mode": "manual",
            "20::__multi_reference_images": json.dumps(["scene.png", "actor.png"]),
            "20::prompt": "Use the scene and actor references exactly as provided.",
        }

        apply_multi_reference_image_mode_to_workflow(workflow, fields, NAME)
        finalize_minimax_h3_promptor_all_in_one(workflow, fields, NAME)

        self.assertEqual(fields["20::__h3_promptor_mode"], "manual")
        self.assertNotIn("600", workflow)
        self.assertNotIn("601", workflow)
        self.assertNotIn("602", workflow)
        self.assertEqual(
            workflow["20"]["inputs"]["prompt"],
            "Use the scene and actor references exactly as provided.",
        )
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_1"], ["102", 0])
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_explicit_first_last_mode_uses_keyframe_node(self):
        workflow = self._load()
        fields = {
            "20::__h3_mode": "first_last",
            "20::__multi_reference_images": json.dumps(["first.png", "last.png"]),
            "20::prompt": "Move from the first composition to the last composition.",
        }

        finalize_minimax_h3_promptor_all_in_one(workflow, fields, NAME)

        self.assertEqual(workflow["20"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(workflow["20"]["inputs"]["first_frame"], ["10", 0])
        self.assertEqual(workflow["20"]["inputs"]["last_frame"], ["102", 0])
        self.assertNotIn("ref_images.ref_image_0", workflow["20"]["inputs"])
        self.assertEqual(workflow["601"]["inputs"]["task_type"], "First-and-Last-Frame-to-Video (FL2VA)")
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_explicit_reference_mode_keeps_all_references_out_of_keyframes(self):
        workflow = self._load()
        fields = {
            "20::__h3_mode": "reference",
            "20::__multi_reference_images": json.dumps(["first.png", "second.png"]),
            "20::prompt": "Use both images as persistent references.",
        }

        finalize_minimax_h3_promptor_all_in_one(workflow, fields, NAME)

        self.assertEqual(workflow["20"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertNotIn("first_frame", workflow["20"]["inputs"])
        self.assertNotIn("last_frame", workflow["20"]["inputs"])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])
        self.assertEqual(workflow["20"]["inputs"]["ref_images.ref_image_1"], ["102", 0])
        self.assertEqual(workflow["601"]["inputs"]["task_type"], "Reference-to-Video-Audio (Ref2VA)")
        self.assertEqual(validate_api_prompt(workflow), [])

    def test_text_mode_rejects_uploaded_references(self):
        with self.assertRaisesRegex(ValueError, "文生视频模式不能同时上传参考素材"):
            finalize_minimax_h3_promptor_all_in_one(
                self._load(),
                {
                    "20::__h3_mode": "t2v",
                    "20::__multi_reference_images": json.dumps(["reference.png"]),
                },
                NAME,
            )


if __name__ == "__main__":
    unittest.main()
