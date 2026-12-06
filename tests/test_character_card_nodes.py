import importlib.util
import sys
import unittest
from pathlib import Path

import torch


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "deploy" / "comfyui" / "ComfyUI-EZ-Character-Card"
SPEC = importlib.util.spec_from_file_location(
    "ez_character_card_test_package",
    PACKAGE / "__init__.py",
    submodule_search_locations=[str(PACKAGE)],
)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class CharacterCardNodeTests(unittest.TestCase):
    def test_prompt_builder_produces_views_and_one_pass_sheet_prompts(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterCardPromptBuilder"]()
        outputs = node.build("silver-haired explorer in a navy coat", "anime", "bad anatomy")
        self.assertEqual(len(outputs), 15)
        self.assertIn("pure solid white background (#FFFFFF)", outputs[0])
        self.assertIn("正面0度", outputs[0])
        self.assertIn("三分之四", outputs[1])
        self.assertIn("侧面90度", outputs[2])
        self.assertIn("头部定妆特写中的正面0度", outputs[3])
        self.assertIn("侧面45度", outputs[4])
        self.assertIn("侧面90度", outputs[5])
        self.assertIn("2×2", outputs[6])
        self.assertEqual(outputs[7], "bad anatomy")
        self.assertIn("exactly THREE equal 9:16 cells", outputs[8])
        self.assertIn("exactly FOUR equal 3:4 portraits", outputs[9])
        self.assertIn("wrong number of views", outputs[10])
        self.assertIn("same single character", outputs[11])
        self.assertIn("THREE equal 9:16", outputs[12])
        self.assertIn("THREE equal 3:4", outputs[13])
        self.assertIn("four separate panels", outputs[14])

        positive_outputs = outputs[:7] + outputs[8:10] + outputs[12:15]
        for prompt in positive_outputs:
            lowered = prompt.lower()
            for forbidden in (" no ", " not ", "without", "never", "do not"):
                self.assertNotIn(forbidden, lowered, prompt)

    def test_qwen_angle_prompt_builder_uses_validated_screen_direction_mapping(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterQwenAnglePromptBuilder"]()
        outputs = node.build("same identity anchor")
        self.assertEqual(len(outputs), 6)
        self.assertIn("three-quarter body view", outputs[0])
        self.assertIn("45 degrees", outputs[0])
        self.assertIn("strict profile body view", outputs[1])
        self.assertIn("front view eye-level close-up", outputs[2])
        self.assertIn("three-quarter face close-up", outputs[3])
        self.assertIn("strict profile close-up", outputs[4])
        self.assertIn("four separate panels", outputs[5])
        for prompt in outputs:
            lowered = prompt.lower()
            for forbidden in (" no ", " not ", "without", "never", "do not"):
                self.assertNotIn(forbidden, lowered, prompt)

    def test_lazy_switch_requests_only_selected_adapter(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterLazyImageSwitch"]()
        self.assertEqual(node.check_lazy_status("FireRed Image Edit 1.1"), ["firered"])
        image = torch.zeros((1, 8, 8, 3), dtype=torch.float32)
        self.assertEqual(node.check_lazy_status("FireRed Image Edit 1.1", firered=image), [])
        self.assertIs(node.select("FireRed Image Edit 1.1", firered=image)[0], image)

    def test_pose_templates_return_expected_tensor_shapes(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterPoseTemplates"]()
        left, right, back, strip = node.render(256, 384)
        self.assertEqual(tuple(left.shape), (1, 384, 256, 3))
        self.assertEqual(tuple(right.shape), (1, 384, 256, 3))
        self.assertEqual(tuple(back.shape), (1, 384, 256, 3))
        self.assertEqual(tuple(strip.shape), (1, 384, 768, 3))
        self.assertGreater(float(left.max()), 0.5)
        self.assertFalse(torch.equal(left, right))

    def test_strip_splitter_preserves_three_exact_cells(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterStripSplitter"]()
        strip = torch.zeros((1, 20, 31, 3), dtype=torch.float32)
        left, center, right = node.split(strip)
        self.assertEqual(tuple(left.shape), (1, 20, 10, 3))
        self.assertEqual(tuple(center.shape), (1, 20, 10, 3))
        self.assertEqual(tuple(right.shape), (1, 20, 11, 3))

    def test_dual_strip_splitter_preserves_two_equal_cells(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterDualStripSplitter"]()
        strip = torch.zeros((1, 20, 21, 3), dtype=torch.float32)
        first, second = node.split(strip)
        self.assertEqual(tuple(first.shape), (1, 20, 10, 3))
        self.assertEqual(tuple(second.shape), (1, 20, 11, 3))

    def test_four_strip_splitter_preserves_four_exact_cells(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterFourStripSplitter"]()
        strip = torch.zeros((1, 20, 34, 3), dtype=torch.float32)
        first, second, third, fourth = node.split(strip)
        self.assertEqual(tuple(first.shape), (1, 20, 8, 3))
        self.assertEqual(tuple(second.shape), (1, 20, 9, 3))
        self.assertEqual(tuple(third.shape), (1, 20, 8, 3))
        self.assertEqual(tuple(fourth.shape), (1, 20, 9, 3))

    def test_four_grid_splitter_preserves_row_major_cells(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterFourGridSplitter"]()
        sheet = torch.zeros((1, 21, 22, 3), dtype=torch.float32)
        top_left, top_right, bottom_left, bottom_right = node.split(sheet)
        self.assertEqual(tuple(top_left.shape), (1, 10, 11, 3))
        self.assertEqual(tuple(top_right.shape), (1, 10, 11, 3))
        self.assertEqual(tuple(bottom_left.shape), (1, 11, 11, 3))
        self.assertEqual(tuple(bottom_right.shape), (1, 11, 11, 3))

    def test_hero_selector_is_lazy_and_independent_from_view_engine(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterLazyHeroSwitch"]()
        self.assertEqual(node.check_lazy_status("Krea2 Turbo"), ["krea2"])
        image = torch.zeros((1, 8, 8, 3), dtype=torch.float32)
        self.assertEqual(node.check_lazy_status("Krea2 Turbo", krea2=image), [])
        self.assertIs(node.select("Krea2 Turbo", krea2=image)[0], image)

    def test_geometry_gate_fails_closed_on_inconsistent_body_scale(self):
        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterGeometryGate"]()

        def subject(top, bottom):
            image = torch.full((1, 100, 60, 3), 0.86, dtype=torch.float32)
            image[:, top:bottom, 20:40, :] = 0.1
            return image

        hero = subject(5, 95)
        body_45 = subject(5, 95)
        body_90 = subject(25, 75)
        face = subject(10, 90)
        with self.assertRaisesRegex(ValueError, "body heights"):
            node.review(
                hero, body_45, body_90, face, face, face, face, face, face, face,
                strict=True, body_height_tolerance=0.15,
            )

    def test_geometry_gate_keeps_edge_heuristic_as_diagnostic(self):
        import json

        node = MODULE.NODE_CLASS_MAPPINGS["EZ_CharacterGeometryGate"]()

        def subject_touches_edge():
            image = torch.full((1, 100, 60, 3), 0.86, dtype=torch.float32)
            image[:, 0:95, 0:25, :] = 0.1
            return image

        image = subject_touches_edge()
        result = node.review(
            image, image, image, image, image, image, image, image, image, image,
            strict=True, body_height_tolerance=0.15,
        )
        report = json.loads(result[-1])
        self.assertTrue(report["passed"])
        self.assertTrue(report["diagnostics"])


if __name__ == "__main__":
    unittest.main()
