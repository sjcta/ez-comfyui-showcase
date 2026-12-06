import json
import sqlite3
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"

UPSCALE_MODELS = {
    "upscale_4x_ultrasharp_v2.json": "4x-UltraSharpV2.safetensors",
    "upscale_real_esrgan_x4plus.json": "RealESRGAN_x4plus.pth",
    "upscale_nomos8k_hat_l.json": "4xNomos8kHAT-L_otf.pth",
    "upscale_foolhardy_remacri.json": "4x_foolhardy_Remacri.safetensors",
}
SEEDVR2_WORKFLOW = "upscale_seedvr2_7b_fp8.json"
SEEDVR2_MODEL = "seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class UpscaleWorkflowContractTests(unittest.TestCase):
    def test_classic_upscalers_have_one_runnable_image_chain(self):
        for filename, model_name in UPSCALE_MODELS.items():
            with self.subTest(filename=filename):
                workflow = load_json(WORKFLOW_DIR / filename)
                self.assertEqual(workflow["10"]["class_type"], "LoadImage")
                self.assertEqual(workflow["11"]["class_type"], "UpscaleModelLoader")
                self.assertEqual(workflow["11"]["inputs"]["model_name"], model_name)
                self.assertEqual(workflow["12"]["inputs"]["upscale_model"], ["11", 0])
                self.assertEqual(workflow["12"]["inputs"]["image"], ["10", 0])
                self.assertEqual(workflow["13"]["inputs"]["images"], ["12", 0])

                config = load_json(CONFIG_DIR / filename)
                self.assertEqual(config["workflow"], filename)
                fields = {field["key"]: field for field in config["fields"]}
                self.assertEqual(fields["10::image"]["zone"], "user_input")
                self.assertFalse(fields["11::model_name"]["visible"])
                self.assertFalse(any(field["type"] == "seed" for field in config["fields"]))

    def test_seedvr2_fp8_uses_the_declared_7b_model_and_safe_controls(self):
        workflow = load_json(WORKFLOW_DIR / SEEDVR2_WORKFLOW)
        self.assertEqual(workflow["14"]["inputs"]["model"], SEEDVR2_MODEL)
        self.assertEqual(workflow["10"]["inputs"]["image"], ["17", 0])
        self.assertEqual(workflow["15"]["inputs"]["images"], ["10", 0])
        self.assertEqual(workflow["10"]["inputs"]["max_resolution"], 4096)

        config = load_json(CONFIG_DIR / SEEDVR2_WORKFLOW)
        fields = {field["key"]: field for field in config["fields"]}
        self.assertEqual(fields["10::seed"]["zone"], "user_input")
        self.assertEqual(fields["10::seed"]["label"], "随机种子")
        self.assertEqual(fields["10::seed"]["min"], 0)
        self.assertEqual(fields["10::seed"]["max"], 4294967295)
        self.assertEqual(fields["10::resolution"]["max"], 4096)
        self.assertEqual(fields["10::color_correction"]["type"], "select")
        self.assertEqual(fields["10::color_correction"]["options"][0], "lab")
        for key in (
            "10::max_resolution",
            "10::temporal_overlap",
            "10::prepend_frames",
            "10::input_noise_scale",
            "10::latent_noise_scale",
            "10::enable_debug",
        ):
            self.assertFalse(fields[key]["visible"], key)

    def test_metadata_and_sqlite_mirrors_publish_all_five_as_new(self):
        filenames = [*UPSCALE_MODELS, SEEDVR2_WORKFLOW]
        metadata = load_json(ROOT / "data" / "wf_meta.json")
        sort_orders = []
        for filename in filenames:
            entry = metadata[filename]
            self.assertTrue(entry["enabled"])
            self.assertTrue(entry["shared"])
            self.assertTrue(entry["is_new"])
            sort_orders.append(entry["sort_order"])
        self.assertEqual(sorted(sort_orders), list(range(-20, -15)))

        with sqlite3.connect(ROOT / "data" / "generation.db") as connection:
            rows = connection.execute(
                "SELECT filename, enabled, shared, is_new, sort_order "
                "FROM workflow_meta WHERE filename IN (?, ?, ?, ?, ?)",
                filenames,
            ).fetchall()
            config_rows = dict(
                connection.execute(
                    "SELECT workflow_filename, config_json FROM workflow_editor_config "
                    "WHERE config_scope='global' AND user_id='' "
                    "AND workflow_filename IN (?, ?, ?, ?, ?)",
                    filenames,
                ).fetchall()
            )
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(row[1:4] == (1, 1, 1) for row in rows))
        self.assertEqual(set(config_rows), set(filenames))
        for filename in filenames:
            self.assertEqual(json.loads(config_rows[filename]), load_json(CONFIG_DIR / filename))

    def test_download_script_pins_every_artifact(self):
        script = (ROOT / "deploy" / "dgx-comfyui-v027" / "download_upscale_models.sh").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("REPLACE_AFTER_FIRST_DOWNLOAD", script)
        self.assertIn("releases/download/v0.1.0/RealESRGAN_x4plus.pth", script)
        self.assertIn("4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1", script)
        self.assertIn("4261d18fd9c331f4c8f14b475c9148bd8c3f1512240ace55fe31a179e0a960b0", script)

    def test_frontend_distinguishes_real_seed_from_deterministic_upscalers(self):
        generate_js = (ROOT / "static" / "js" / "modules" / "generate.js").read_text(encoding="utf-8")
        self.assertIn("else if (f.type === 'seed')", generate_js)
        self.assertIn("var isDeterministicModelUpscaler", generate_js)
        self.assertIn("该模型为确定性放大，不包含随机采样", generate_js)
        self.assertIn("if (seedInput && !seedRandomEnabled && manualSeed === null)", generate_js)
        self.assertIn("if (seedInput && !seedRandomEnabled) requestBody.seed = manualSeed", generate_js)


if __name__ == "__main__":
    unittest.main()
