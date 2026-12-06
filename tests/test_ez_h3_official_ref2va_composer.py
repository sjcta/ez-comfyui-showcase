import importlib.util
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODE_PATH = ROOT / "deploy/comfyui/ComfyUI-EZ-H3-Official-Composer/nodes.py"
SPEC = importlib.util.spec_from_file_location("ez_h3_official_composer", NODE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class OfficialRef2VAComposerTests(unittest.TestCase):
    def test_wraps_analyzed_promptor_draft_in_the_official_section_order(self):
        composer = MODULE.EZ_H3_OfficialRef2VAComposer()
        vision = json.dumps(
            {
                "<Picture 1>": "A quiet clinic viewed through an open doorway, with a desk and bright window.",
                "<Picture 2>": "A woman with long dark hair, a black dress, and knee-high boots.",
                "_media_keys": ["<Picture 1>", "<Picture 2>"],
            }
        )
        draft = """[Shot 1] The camera enters the clinic as <Picture 2> walks toward the desk.
[Shot 2] At 00:07.000, she pauses beside the window and looks back.
Audio: Low room tone, soft footsteps, and fabric movement.
Music: Restrained solo piano at a slow tempo."""

        result = composer.compose(draft, vision, 15.0, 2)[0]

        section_positions = [result.index(name) for name in (
            "subject_definitions:",
            "summary:",
            "retention_analysis:",
            "detailed_description:",
            "overall_soundscape:",
            "non_diegetic_music:",
        )]
        self.assertEqual(section_positions, sorted(section_positions))
        self.assertIn("<Subject 1>", result)
        self.assertIn("<Subject 2>", result)
        self.assertIn("fully_preserved", result)
        self.assertIn("[Shot 2] At 00:07.000", result)
        self.assertIn("15.00 seconds", result)
        self.assertIn("The final frame of this H3 sampling stage occurs at 15.00 seconds.", result)
        self.assertNotIn("The final shot reaches the target video's final frame", result)
        self.assertIn("overall_soundscape:\nLow room tone", result)
        self.assertIn("non_diegetic_music:\nRestrained solo piano", result)
        self.assertNotIn("Audio:", result)
        self.assertNotIn("Music:", result)

    def test_refuses_partial_vision_coverage(self):
        composer = MODULE.EZ_H3_OfficialRef2VAComposer()
        with self.assertRaisesRegex(ValueError, "expected 2 analyzed"):
            composer.compose(
                "[Shot 1] A usable draft.",
                json.dumps({"<Picture 1>": "Only one image was analyzed."}),
                5.0,
                2,
            )


if __name__ == "__main__":
    unittest.main()
