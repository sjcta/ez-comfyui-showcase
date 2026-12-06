import json
import unittest
from pathlib import Path

from modules.job_runner import _apply_fastvideo_output_path, _workflow_required_h3_nodes
from modules.minimax_h3_workflow import apply_h3_audio_mode, apply_h3_duration_to_frames
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_NAME = "mmx-h3-fasth3-preview-v1.json"
WORKFLOW_PATH = ROOT / "data" / "workflows" / "DGX Spark" / WORKFLOW_NAME
CONFIG_PATH = ROOT / "data" / "wf_configs" / WORKFLOW_NAME


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class FastH3PreviewV1WorkflowTests(unittest.TestCase):
    def test_workflow_uses_official_fastvideo_and_vhs_nodes(self):
        workflow = _load_json(WORKFLOW_PATH)
        self.assertEqual(validate_api_prompt(workflow), [])
        self.assertEqual(
            {node["class_type"] for node in workflow.values()},
            {"VideoGenerator", "InferenceArgs", "VHS_LoadVideoPath", "VHS_VideoCombine"},
        )
        self.assertEqual(
            workflow["1"]["inputs"]["model_path"],
            "FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree",
        )
        self.assertEqual(workflow["1"]["inputs"]["embedded_cfg_scale"], 1)
        self.assertEqual(workflow["2"]["inputs"]["num_inference_steps"], 5)
        self.assertEqual(workflow["2"]["inputs"]["num_frames"], 124)
        self.assertEqual(workflow["2"]["inputs"]["image_path"], "-99999")
        self.assertEqual(workflow["3"]["inputs"]["video"], ["1", 0])
        self.assertEqual(workflow["4"]["inputs"]["images"], ["3", 0])
        self.assertEqual(workflow["4"]["inputs"]["audio"], ["3", 2])

    def test_job_runner_probes_fastvideo_and_vhs_dependencies(self):
        self.assertEqual(
            set(_workflow_required_h3_nodes(str(WORKFLOW_PATH))),
            {"VideoGenerator", "InferenceArgs", "VHS_LoadVideoPath", "VHS_VideoCombine"},
        )

    def test_editor_config_exposes_prompt_and_safe_experiment_defaults(self):
        config = _load_json(CONFIG_PATH)
        fields = {field["key"]: field for field in config["fields"]}
        self.assertEqual(fields["1::prompt"]["type"], "textarea")
        self.assertEqual(fields["2::seed"]["type"], "seed")
        self.assertEqual(fields["2::num_inference_steps"]["value"], 5)
        self.assertEqual(fields["2::guidance_scale"]["value"], 1)
        self.assertEqual(fields["1::embedded_cfg_scale"]["value"], 1)
        self.assertFalse(fields["1::embedded_cfg_scale"]["visible"])
        self.assertEqual(fields["2::image_path"]["value"], "-99999")
        self.assertFalse(fields["2::image_path"]["visible"])
        self.assertFalse(fields["1::model_path"]["visible"])

    def test_video_settings_map_to_fastvideo_runtime_nodes(self):
        workflow = _load_json(WORKFLOW_PATH)
        field_values = {
            "1::__duration_seconds": "10",
            "2::num_frames": 124,
            "1::__audio_mode": "silent",
        }
        apply_h3_duration_to_frames(workflow, field_values, WORKFLOW_NAME)
        apply_h3_audio_mode(workflow, field_values)
        self.assertEqual(workflow["2"]["inputs"]["num_frames"], 243)
        self.assertEqual(field_values["2::num_frames"], 243)
        self.assertIn("overall_soundscape: N/A", workflow["1"]["inputs"]["prompt"])
        self.assertIn("non_diegetic_music: N/A", workflow["1"]["inputs"]["prompt"])

    def test_fastvideo_output_path_follows_selected_runtime(self):
        workflow = _load_json(WORKFLOW_PATH)
        instance = {
            "name": "FastH3",
            "fastvideo_output_dir": "/srv/ComfyUI-fasth3-v1/output/fasth3_v1",
        }

        _apply_fastvideo_output_path(workflow, instance)

        self.assertEqual(
            workflow["1"]["inputs"]["output_path"],
            "/srv/ComfyUI-fasth3-v1/output/fasth3_v1",
        )


if __name__ == "__main__":
    unittest.main()
