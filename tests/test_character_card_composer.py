import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
COMPOSER_PATH = (
    ROOT
    / "deploy"
    / "comfyui"
    / "ComfyUI-EZ-Character-Card"
    / "ez_character_card"
    / "composer.py"
)
LAYOUT_PATH = COMPOSER_PATH.with_name("character_card_layout.json")
SPEC = importlib.util.spec_from_file_location("ez_character_card_composer", COMPOSER_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class CharacterCardComposerTests(unittest.TestCase):
    def test_layout_is_valid_and_uses_declared_canvas(self):
        layout = MODULE.load_layout(LAYOUT_PATH)
        self.assertEqual(layout["canvas"]["width"], 4096)
        self.assertEqual(layout["canvas"]["height"], 5900)
        self.assertTrue(layout["canvas"]["auto_height"])
        self.assertEqual(len({slot["name"] for slot in layout["slots"]}), len(layout["slots"]))
        body_slots = [slot for slot in layout["slots"] if slot["name"] in {"hero", "body_45", "body_90"}]
        face_slots = [slot for slot in layout["slots"] if slot["name"].startswith("face_")]
        prop_slots = [slot for slot in layout["slots"] if slot["name"].startswith("prop_")]
        self.assertEqual(len(body_slots), 3)
        self.assertEqual(len(face_slots), 3)
        self.assertEqual(len(prop_slots), 4)
        self.assertTrue(all(slot["w"] * 16 == slot["h"] * 9 for slot in body_slots))
        self.assertTrue(all(slot["w"] * 4 == slot["h"] * 3 for slot in face_slots))
        self.assertTrue(all(slot.get("margin_px", 0) == 0 for slot in body_slots + face_slots))
        self.assertTrue(all(slot["w"] == 1296 and slot["h"] == 2304 for slot in body_slots))
        self.assertTrue(all(slot["w"] == 1296 and slot["h"] == 1728 for slot in face_slots))
        self.assertTrue(all(slot["fit"] == "face_closeup" for slot in face_slots))
        self.assertEqual(min(slot["x"] for slot in body_slots + face_slots), 50)
        self.assertEqual(max(slot["x"] + slot["w"] for slot in body_slots + face_slots), 4042)
        self.assertEqual(layout["canvas"]["background"], "#FFFFFF")

    def test_full_body_and_detail_rows_share_the_same_view_order(self):
        layout = MODULE.load_layout(LAYOUT_PATH)
        body_slots = sorted(
            (slot for slot in layout["slots"] if slot["name"] in {"hero", "body_45", "body_90"}),
            key=lambda slot: slot["x"],
        )
        face_slots = sorted(
            (slot for slot in layout["slots"] if slot["name"].startswith("face_")),
            key=lambda slot: slot["x"],
        )
        self.assertEqual([slot["name"] for slot in body_slots], ["hero", "body_45", "body_90"])
        self.assertEqual(
            [slot["name"] for slot in face_slots],
            ["face_front", "face_45", "face_90"],
        )
        self.assertEqual([slot["x"] for slot in body_slots], [slot["x"] for slot in face_slots])
        self.assertEqual(
            [slot["label"] for slot in body_slots],
            ["BODY · FRONT", "BODY · SIDE 45°", "BODY · SIDE 90°"],
        )
        self.assertEqual(
            [slot["label"] for slot in face_slots],
            ["HEAD · FRONT", "HEAD · SIDE 45°", "HEAD · SIDE 90°"],
        )

    def test_portrait_fast_layout_uses_the_same_template(self):
        path = LAYOUT_PATH.with_name("character_card_layout_portrait_3x4.json")
        layout = MODULE.load_layout(path)
        self.assertEqual((layout["canvas"]["width"], layout["canvas"]["height"]), (4096, 5900))
        body_slots = [slot for slot in layout["slots"] if slot["name"] in {"hero", "body_45", "body_90"}]
        face_slots = [slot for slot in layout["slots"] if slot["name"].startswith("face_")]
        self.assertEqual(len(body_slots), 3)
        self.assertTrue(all(slot["w"] * 16 == slot["h"] * 9 for slot in body_slots))
        self.assertTrue(all(slot["w"] * 4 == slot["h"] * 3 for slot in face_slots))
        self.assertTrue(all(slot.get("margin_px", 0) == 0 for slot in body_slots + face_slots))

    def test_cover_crop_preserves_target_size(self):
        source = Image.new("RGB", (400, 1200), "#AA3355")
        result = MODULE.cover_crop(source, 352, 280, focal_y=0.25)
        self.assertEqual(result.size, (352, 280))

    def test_contain_fit_preserves_entire_portrait_with_side_padding(self):
        source = Image.new("RGB", (400, 1200), "#AA3355")
        result = MODULE.contain_fit(source, 1104, 560, background="#FFFFFF")
        self.assertEqual(result.size, (1104, 560))
        self.assertEqual(result.getpixel((552, 280)), (170, 51, 85))
        self.assertEqual(result.getpixel((20, 280)), (255, 255, 255))

    def test_subject_contain_trims_plain_background_without_cutting_subject(self):
        source = Image.new("RGB", (500, 800), "#DDDDDD")
        for x in range(180, 320):
            for y in range(80, 760):
                source.putpixel((x, y), (30, 60, 120))
        bbox = MODULE.detect_subject_bbox(source)
        self.assertEqual(bbox, (180, 80, 320, 760))
        result = MODULE.subject_contain_fit(source, 320, 900, background="#FFFFFF", padding=0.05)
        self.assertEqual(result.size, (320, 900))
        self.assertEqual(result.getpixel((160, 450)), (30, 60, 120))

    def test_face_closeup_fit_preserves_target_size_and_focuses_upper_subject(self):
        source = Image.new("RGB", (400, 600), "#FFFFFF")
        for x in range(100, 300):
            for y in range(50, 520):
                source.putpixel((x, y), (30, 60, 120))
        result = MODULE.face_closeup_fit(source, 300, 400)
        self.assertEqual(result.size, (300, 400))
        self.assertLess(result.getpixel((150, 20))[0], 250)

    def test_compose_renders_images_palette_and_placeholders(self):
        layout = MODULE.load_layout(LAYOUT_PATH)
        hero = Image.new("RGB", (512, 768), "#CC3344")
        face = Image.new("RGB", (512, 512), "#3366CC")
        card = MODULE.compose_character_card(
            layout,
            {"hero": hero, "face_front": face},
            title="TEST CHARACTER",
            notes="Identity and outfit review required.",
        )
        self.assertEqual(card.size, (4096, 5900))
        self.assertEqual(card.getpixel((500, 2500))[0] > 150, True)
        self.assertEqual(card.getpixel((1542, 1000)), (255, 255, 255))
        self.assertNotEqual(card.getpixel((735, 5280)), (255, 255, 255))
        self.assertEqual(card.getpixel((49, 1000)), (255, 255, 255))

    def test_palette_row_expands_from_actual_layout_scale(self):
        layout = MODULE.load_layout(LAYOUT_PATH)
        resolved = MODULE.resolve_layout_for_content(layout)
        palette = next(slot for slot in resolved["slots"] if slot["name"] == "palette")
        self.assertEqual(palette["h"], 600)
        self.assertEqual(resolved["canvas"]["height"], 5900)

        compact = {
            "canvas": {"width": 2048, "height": 100, "auto_height": True},
            "slots": [
                {"name": "hero", "x": 25, "y": 25, "w": 648, "h": 1152},
                {"name": "palette", "kind": "palette", "x": 25, "y": 100, "w": 1998, "h": 1, "auto_height": True},
            ],
        }
        compact_resolved = MODULE.resolve_layout_for_content(compact)
        compact_palette = next(slot for slot in compact_resolved["slots"] if slot["name"] == "palette")
        self.assertEqual(compact_palette["h"], 300)
        self.assertEqual(compact_resolved["canvas"]["height"], 1557)

    def test_subject_contain_composition_keeps_fifty_pixel_white_margin(self):
        layout = {
            "canvas": {"width": 160, "height": 160, "background": "#FFFFFF"},
            "slots": [{"name": "hero", "label": "HERO", "x": 0, "y": 0, "w": 160, "h": 160,
                       "fit": "subject_contain", "margin_px": 50}],
        }
        card = MODULE.compose_character_card(layout, {"hero": Image.new("RGB", (160, 160), "#CC3344")})
        self.assertEqual(card.getpixel((49, 80)), (255, 255, 255))
        self.assertEqual(card.getpixel((50, 80)), (204, 51, 68))

    def test_layout_report_flags_subject_touching_source_edge(self):
        layout = MODULE.load_layout(LAYOUT_PATH)
        source = Image.new("RGB", (200, 300), "#DDDDDD")
        for x in range(0, 100):
            for y in range(20, 280):
                source.putpixel((x, y), (20, 40, 80))
        report = MODULE.build_layout_report(layout, {"hero": source})
        self.assertTrue(any("hero" in warning and "touches" in warning for warning in report["warnings"]))

    def test_cli_layout_can_override_canvas_without_code_changes(self):
        spec = {
            "canvas": {"width": 320, "height": 240, "background": "#FFFFFF"},
            "slots": [{"name": "hero", "label": "HERO", "x": 10, "y": 80, "w": 300, "h": 150}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            layout_path = Path(tmp) / "layout.json"
            layout_path.write_text(json.dumps(spec), encoding="utf-8")
            loaded = MODULE.load_layout(layout_path)
            card = MODULE.compose_character_card(loaded, {"hero": Image.new("RGB", (10, 10), "black")})
            self.assertEqual(card.size, (320, 240))


if __name__ == "__main__":
    unittest.main()
