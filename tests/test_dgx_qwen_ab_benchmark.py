import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_dgx_qwen_ab.py"
SPEC = importlib.util.spec_from_file_location("benchmark_dgx_qwen_ab", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class DGXQwenABBenchmarkTests(unittest.TestCase):
    def test_extract_json_accepts_fenced_response(self):
        parsed = MODULE._extract_json('result\n```json\n{"red_circles": 3}\n```')
        self.assertEqual(parsed, {"red_circles": 3})

    def test_text_quality_scorers(self):
        self.assertEqual(MODULE._score_exact_lines("FAST\nSMALL\nSTABLE")[0], 1.0)
        json_text = (
            '{"scene":"小红书封面","subject":"蓝色玻璃瓶",'
            '"style":"干净背景，柔和光线","text":"夏日补水",'
            '"constraints":"保留瓶身标签"}'
        )
        self.assertEqual(MODULE._score_json_transform(json_text)[0], 1.0)
        self.assertEqual(MODULE._score_math("48 + 24 + 72 = 144")[0], 1.0)

    def test_vlm_scorers(self):
        shapes = '{"red_circles":3,"blue_squares":2,"green_triangles":1}'
        self.assertEqual(MODULE._score_vlm_shapes(shapes)[0], 1.0)
        spatial = (
            '{"above":"yellow_star","below":"purple_rectangle",'
            '"left":"orange_circle","right":"black_square"}'
        )
        self.assertEqual(MODULE._score_vlm_spatial(spatial)[0], 1.0)
        self.assertEqual(MODULE._score_vlm_ocr("EZ-8008\n314159")[0], 1.0)

    def test_build_vlm_fixtures(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixtures = MODULE.build_vlm_fixtures(Path(temp_dir))
            self.assertEqual(set(fixtures), {"shapes", "spatial", "ocr"})
            for path in fixtures.values():
                self.assertTrue(path.exists())
                self.assertGreater(path.stat().st_size, 1_000)


if __name__ == "__main__":
    unittest.main()
