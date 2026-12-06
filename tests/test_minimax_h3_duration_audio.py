import json
import unittest
from pathlib import Path

from modules.minimax_h3_workflow import (
    _h3_seconds_to_frames,
    apply_h3_audio_mode,
    apply_h3_duration_to_frames,
)

ROOT = Path(__file__).resolve().parents[1]
WF_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CFG_DIR = ROOT / "data" / "wf_configs"

H3_WORKFLOWS = [
    "i2v_minimax_h3_uncen_int8_convrot.json",
    "i2v_minimax_h3_uncen_te_speed_int8_convrot.json",
    "i2v_minimax_h3_turbo_4step_dual_clock_int8.json",
]


def _load_wf(name: str) -> dict:
    return json.loads((WF_DIR / name).read_text(encoding="utf-8"))


def _load_cfg(name: str) -> dict:
    return json.loads((CFG_DIR / name).read_text(encoding="utf-8"))


class H3SecondsToFramesTests(unittest.TestCase):
    def test_official_examples(self):
        # Mirrors Comfy-Org/workflow_templates reference values.
        self.assertEqual(_h3_seconds_to_frames(5), 124)
        self.assertEqual(_h3_seconds_to_frames(8), 192)
        self.assertEqual(_h3_seconds_to_frames(15), 362)

    def test_mid_and_fractional(self):
        self.assertEqual(_h3_seconds_to_frames(1), 39)
        self.assertEqual(_h3_seconds_to_frames(10), 243)
        self.assertEqual(_h3_seconds_to_frames(7.5), 192)

    def test_grid_is_17k_plus_5(self):
        for sec in (1, 5, 10, 15):
            frames = _h3_seconds_to_frames(sec)
            self.assertEqual((frames - 5) % 17, 0, f"{sec}s -> {frames} not 17k+5")

    def test_no_internal_clamp(self):
        # Clamping lives in apply_h3_duration_to_frames, not here.
        self.assertEqual(_h3_seconds_to_frames(0), 5)


class ApplyH3DurationTests(unittest.TestCase):
    def setUp(self):
        self.wf = _load_wf("i2v_minimax_h3_uncen_int8_convrot.json")

    def _ref_length(self):
        for nid, node in self.wf.items():
            if node.get("class_type") in {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}:
                return node["inputs"]["length"]
        raise AssertionError("no MiniMax H3 video node")

    def test_seconds_converted_to_frames(self):
        apply_h3_duration_to_frames(self.wf, {"20::__duration_seconds": 10})
        self.assertEqual(self._ref_length(), 243)

    def test_triple_accel_node_prefix_is_supported(self):
        workflow = _load_wf("mmx_h3_triple_accel_tir2v.json")
        apply_h3_duration_to_frames(workflow, {"136::__duration_seconds": 10})
        self.assertEqual(workflow["136"]["inputs"]["length"], ["131", 1])
        self.assertEqual(workflow["132"]["inputs"]["value"], 10.0)

    def test_clamps_to_min(self):
        apply_h3_duration_to_frames(self.wf, {"20::__duration_seconds": 0})
        self.assertEqual(self._ref_length(), 39)  # clamped to 1s

    def test_clamps_to_max(self):
        apply_h3_duration_to_frames(self.wf, {"20::__duration_seconds": 20})
        self.assertEqual(self._ref_length(), 362)  # clamped to 15s

    def test_missing_field_keeps_default(self):
        before = self._ref_length()
        apply_h3_duration_to_frames(self.wf, {})
        self.assertEqual(self._ref_length(), before)

    def test_non_h3_workflow_is_noop(self):
        fake = {"1": {"class_type": "KSampler", "inputs": {"steps": 20}}}
        # Should not raise and should not mutate.
        apply_h3_duration_to_frames(fake, {"20::__duration_seconds": 10})
        self.assertNotIn("length", fake["1"]["inputs"])

    def test_all_h3_workflows_accept_seconds(self):
        for name in H3_WORKFLOWS:
            wf = _load_wf(name)
            apply_h3_duration_to_frames(wf, {"20::__duration_seconds": 15})
            found = False
            for nid, node in wf.items():
                if node.get("class_type") in {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}:
                    self.assertEqual(node["inputs"]["length"], 362, name)
                    found = True
            self.assertTrue(found, name)


class ApplyH3AudioModeTests(unittest.TestCase):
    def setUp(self):
        self.wf = _load_wf("i2v_minimax_h3_uncen_int8_convrot.json")

    def _ref_prompt(self):
        for nid, node in self.wf.items():
            if node.get("class_type") in {"MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"}:
                return node["inputs"]["prompt"]
        raise AssertionError("no MiniMax H3 video node")

    def test_native_leaves_prompt_untouched(self):
        before = self._ref_prompt()
        apply_h3_audio_mode(self.wf, {"20::__audio_mode": "native"})
        self.assertEqual(self._ref_prompt(), before)

    def test_ambient_only_injects_non_diegetic_na(self):
        apply_h3_audio_mode(self.wf, {"20::__audio_mode": "ambient_only"})
        p = self._ref_prompt()
        self.assertIn("non_diegetic_music: N/A", p)
        self.assertNotIn("overall_soundscape: N/A", p)

    def test_triple_accel_node_prefix_is_supported(self):
        workflow = _load_wf("mmx_h3_triple_accel_tir2v.json")
        apply_h3_audio_mode(workflow, {"136::__audio_mode": "silent"})
        prompt = workflow["138"]["inputs"]["value"]
        self.assertIn("overall_soundscape: N/A", prompt)
        self.assertIn("non_diegetic_music: N/A", prompt)

    def test_silent_injects_both(self):
        apply_h3_audio_mode(self.wf, {"20::__audio_mode": "silent"})
        p = self._ref_prompt()
        self.assertIn("overall_soundscape: N/A", p)
        self.assertIn("non_diegetic_music: N/A", p)

    def test_idempotent(self):
        apply_h3_audio_mode(self.wf, {"20::__audio_mode": "silent"})
        apply_h3_audio_mode(self.wf, {"20::__audio_mode": "silent"})
        p = self._ref_prompt()
        self.assertEqual(p.count("non_diegetic_music: N/A"), 1)
        self.assertEqual(p.count("overall_soundscape: N/A"), 1)

    def test_unknown_mode_is_noop(self):
        before = self._ref_prompt()
        apply_h3_audio_mode(self.wf, {"20::__audio_mode": "bogus"})
        self.assertEqual(self._ref_prompt(), before)


class H3ConfigFieldsTests(unittest.TestCase):
    def test_duration_and_audio_fields_present_in_all_configs(self):
        for name in H3_WORKFLOWS:
            cfg = _load_cfg(name)
            by_key = {f["key"]: f for f in cfg["fields"]}
            self.assertIn("20::__duration_seconds", by_key, name)
            self.assertIn("20::__audio_mode", by_key, name)
            self.assertIn("20::length", by_key, name)

            dur = by_key["20::__duration_seconds"]
            self.assertEqual(dur["type"], "h3_duration")
            self.assertTrue(dur.get("visible"))
            self.assertIn(5, dur.get("presets", []))

            aud = by_key["20::__audio_mode"]
            self.assertEqual(aud["type"], "h3_audio_mode")
            self.assertTrue(aud.get("visible"))
            self.assertTrue(any(o.get("value") == "native" for o in aud.get("options", [])))

            length = by_key["20::length"]
            self.assertFalse(length.get("visible"), f"{name}: length should be hidden")

    def test_triple_accel_uses_its_actual_h3_node_prefix(self):
        cfg = _load_cfg("mmx_h3_triple_accel_tir2v.json")
        keys = {field["key"] for field in cfg["fields"]}
        self.assertIn("136::__duration_seconds", keys)
        self.assertIn("136::__audio_mode", keys)


if __name__ == "__main__":
    unittest.main()
