import json
import tempfile
import unittest
from pathlib import Path

import app


class WorkflowVideoCategoryTests(unittest.TestCase):
    def _write_workflow(self, payload):
        handle = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
        json.dump(payload, handle)
        handle.close()
        self.addCleanup(Path(handle.name).unlink, missing_ok=True)
        return handle.name

    def test_auto_detection_uses_video_families(self):
        h3_path = self._write_workflow({
            "1": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {}},
            "2": {"class_type": "CreateVideo", "inputs": {}},
        })
        ltx_path = self._write_workflow({
            "1": {"class_type": "EmptyLTXVLatentVideo", "inputs": {}},
            "2": {"class_type": "SaveVideo", "inputs": {}},
        })
        other_path = self._write_workflow({
            "1": {"class_type": "WanSCAILToVideo", "inputs": {}},
            "2": {"class_type": "CreateVideo", "inputs": {}},
        })

        self.assertEqual(app._auto_detect_tags(h3_path)[0], app.WORKFLOW_VIDEO_MMX_H3)
        self.assertEqual(app._auto_detect_tags(ltx_path)[0], app.WORKFLOW_VIDEO_LTX)
        self.assertEqual(app._auto_detect_tags(other_path)[0], app.WORKFLOW_VIDEO_OTHER)

    def test_legacy_video_primary_tags_are_replaced(self):
        self.assertEqual(
            app._canonical_video_tags("mmx-h3-fasth3-vsa-sol-ez-4step.json", ["文生图"]),
            [app.WORKFLOW_VIDEO_MMX_H3],
        )
        self.assertEqual(
            app._canonical_video_tags("i2v_ltx23_msr_test.json", ["视频制作", "图生视频", "测试"]),
            [app.WORKFLOW_VIDEO_LTX, "图生视频", "测试"],
        )

    def test_image_upscaler_nodes_do_not_make_image_workflows_video(self):
        self.assertEqual(
            app._workflow_video_category(
                "character_card_multi_model_image.json",
                class_types=["SeedVR2VideoUpscaler", "SaveImage"],
            ),
            "",
        )
        self.assertEqual(
            app._workflow_video_category(
                "i2i-Qwen-SeedVR2.json",
                class_types=["SeedVR2VideoUpscaler", "SaveImage"],
            ),
            "",
        )

    def test_workflow_tabs_filter_only_by_primary_category(self):
        workflows_js = (Path(__file__).resolve().parents[1] / "static/js/modules/workflows.js").read_text()
        self.assertIn("el.style.display = cat === tab ? '' : 'none';", workflows_js)
        self.assertIn("must not duplicate test/video cards into image", workflows_js)


if __name__ == "__main__":
    unittest.main()
