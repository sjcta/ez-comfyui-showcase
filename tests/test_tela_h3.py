import ast
import json
import unittest
from pathlib import Path

from modules.h3_catalog import H3_KEEP_WORKFLOWS, catalog_update, is_h3_generation_workflow
from modules.minimax_h3_workflow import _h3_seconds_to_frames
from modules.tela_client import (
    BLOCKED_PORTS,
    KNOTS_25,
    TelaError,
    TelaServeClient,
    assert_tela_base_url,
    build_job_spec,
    frames_for_seconds,
    is_tela_workflow,
)


ROOT = Path(__file__).resolve().parents[1]


class TelaJobSpecTests(unittest.TestCase):
    def test_text_only_uses_fl2va_int8_and_25_step_euler(self):
        spec = build_job_spec({"1::prompt": "一只狐狸走过雪林"}, 7)
        self.assertEqual(spec.route, "fl2va_t2v")
        self.assertEqual(spec.model, "minimax_h3_fl2va_pruned_int8_convrot.safetensors")
        self.assertEqual(spec.sampler, "euler")
        self.assertEqual(spec.audio, "generate")
        self.assertIn("lora=none", spec.options)
        self.assertIn(f"knots={KNOTS_25}", spec.options)
        self.assertIn("shift=6/3", spec.options)
        self.assertIn("quant=dit=int8", spec.options)
        blob = json.dumps(spec.request_json())
        for forbidden in ("w4a8", "w4a4", "nvfp4", "int4", ":8188", ":8193", ":8201"):
            self.assertNotIn(forbidden, blob)

    def test_reference_media_uses_ref2va_and_clamps_video_audio(self):
        spec = build_job_spec({
            "1::prompt": "保持人物身份",
            "1::__h3_mode": "auto",
            "1::__multi_reference_images": ["a.png", "b.png"],
            "1::__multi_reference_videos": ["one.mp4", "two.mp4", "three.mp4"],
            "1::__multi_reference_audios": ["one.wav", "two.wav"],
        }, 3)
        self.assertEqual(spec.route, "ref2va")
        self.assertEqual(spec.model, "minimax_h3_ref2va_int8_convrot.safetensors")
        self.assertEqual(spec.videos, ["one.mp4"])
        self.assertEqual(spec.audios, ["one.wav"])
        self.assertEqual(spec.images, ["a.png", "b.png"])
        self.assertEqual(spec.audio, "forced")
        self.assertIn("shift=12/3", spec.options)
        self.assertTrue(spec.clamped)

    def test_explicit_first_frame_stays_on_fl2va(self):
        spec = build_job_spec({
            "1::prompt": "从这张图开始走动",
            "1::__h3_mode": "i2v",
            "1::__multi_reference_images": ["start.png"],
        }, 1)
        self.assertEqual(spec.route, "fl2va_first")
        self.assertTrue(spec.uses_keyframes)
        payload = spec.request_json(first_frame="/remote/start.png")
        self.assertEqual(payload["first_frame"], "/remote/start.png")
        self.assertNotIn("refs", payload)

    def test_frames_follow_the_h3_grid(self):
        self.assertEqual(frames_for_seconds(5), _h3_seconds_to_frames(5))
        self.assertEqual(frames_for_seconds(10), 243)
        self.assertEqual(frames_for_seconds(15), 362)

    def test_comfy_ports_are_rejected(self):
        for port in (8188, 8193, 8201, 8190):
            self.assertIn(port, BLOCKED_PORTS)
            with self.assertRaises(TelaError):
                assert_tela_base_url(f"http://10.10.10.75:{port}")
            with self.assertRaises(TelaError):
                TelaServeClient(f"http://127.0.0.1:{port}")
        self.assertEqual(assert_tela_base_url("http://10.10.10.75:8765"), "http://10.10.10.75:8765")

    def test_workflow_identity(self):
        self.assertTrue(is_tela_workflow("data/workflows/DGX Spark/mmx-h3-tela-int8.json"))
        self.assertFalse(is_tela_workflow("mmx-h3-add-ez-fl2va-ref2va-ess-20step.json"))


class TelaCatalogTests(unittest.TestCase):
    def test_only_three_h3_workflows_stay_enabled(self):
        manifest = json.loads((ROOT / "data" / "wf_meta.json").read_text(encoding="utf-8"))
        active = {
            name
            for name, entry in manifest.items()
            if is_h3_generation_workflow(name) and entry.get("enabled", True)
        }
        self.assertEqual(active, set(H3_KEEP_WORKFLOWS))
        self.assertTrue(manifest["mmx_h3_ltx25_upscale.json"]["enabled"])
        self.assertTrue(manifest["minimax_music3_local.json"]["enabled"])
        for name in (
            "mmx-h3-add-ez-hybrid-lora-4step.json",
            "mmx-h3-fasth3-v2-8step.json",
            "mmx-h3-fasth3-vsa-ez-learned-twopass-ref2va-test.json",
        ):
            self.assertFalse(manifest[name]["enabled"])
        config = json.loads((ROOT / "data" / "wf_configs" / "mmx-h3-tela-int8.json").read_text(encoding="utf-8"))
        maxima = {field["key"]: field.get("max") for field in config["fields"]}
        self.assertEqual(maxima["1::__multi_reference_videos"], 1)
        self.assertEqual(maxima["1::__multi_reference_audios"], 1)

    def test_catalog_policy_updates_existing_sqlite_rows(self):
        self.assertEqual(catalog_update("mmx-h3-add-ez-hybrid-lora-4step.json", 1, "旧名称"), (0, "旧名称"))
        self.assertIsNone(catalog_update("mmx-h3-add-ez-hybrid-lora-4step.json", 0, "旧名称"))
        enabled, name = catalog_update("mmx-h3-tela-int8.json", 0, "旧名称")
        self.assertEqual(enabled, 1)
        self.assertIn("Tela", name)
        self.assertIsNone(catalog_update("mmx_h3_ltx25_upscale.json", 1, "LTX2.5 2x 视频放大"))
        self.assertIsNone(catalog_update("minimax_music3_local.json", 1, "MiniMax-Music3 ComfyUI 音乐生成"))

    def test_frontend_clamps_h3_contract_to_config_max(self):
        source = (ROOT / "static" / "js" / "modules" / "generate.js").read_text(encoding="utf-8")
        self.assertIn("data-config-max-videos", source)
        self.assertIn("data-config-max-audios", source)
        self.assertIn("contract.videos = Math.min(contract.videos, Math.max(0, configVideos))", source)
        self.assertIn("contract.audios = Math.min(contract.audios, Math.max(0, configAudios))", source)

    def test_runner_does_not_send_tela_jobs_through_comfy(self):
        source = (ROOT / "modules" / "job_runner.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        run = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "JobRunner")
        run_fn = next(node for node in run.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "run")
        text = ast.get_source_segment(source, run_fn) or ""
        self.assertIn("is_tela_workflow", text)
        self.assertLess(text.index("is_tela_workflow"), text.index("_run_attempt"))
        attempt = next(node for node in run.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "_run_attempt")
        attempt_text = ast.get_source_segment(source, attempt) or ""
        self.assertIn("不能进入 ComfyUI", attempt_text)


if __name__ == "__main__":
    unittest.main()
