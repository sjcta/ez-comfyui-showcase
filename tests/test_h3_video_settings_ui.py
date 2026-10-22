from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class H3VideoSettingsUiTests(unittest.TestCase):
    def test_h3_uses_mode_and_four_video_setting_tiles_with_popovers(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn('data-h3-video-settings', generate_js)
        self.assertIn('视频设置', generate_js)
        for setting in ("mode", "size", "quality", "duration", "audio"):
            self.assertIn(f'data-h3-setting-toggle="{setting}"', generate_js)
            self.assertIn(f'data-h3-setting-panel="{setting}"', generate_js)
        self.assertIn('data-type="h3_mode"', generate_js)
        self.assertIn('class="h3-mode-btn', generate_js)
        self.assertIn('data-type="h3_promptor_mode"', generate_js)
        self.assertIn('class="h3-promptor-mode-btn', generate_js)
        self.assertIn('自动优化（Promptor）', generate_js)
        self.assertIn('手动优化', generate_js)
        self.assertIn('first_last', generate_js)
        self.assertIn('全能多参考', generate_js)
        self.assertIn('sizeSectionHtml({ popover: true })', generate_js)
        self.assertIn('data-type="latent_width"', generate_js)
        self.assertIn('data-type="latent_height"', generate_js)
        self.assertIn("options.popover", generate_js)
        self.assertIn('class="ratio-custom size-custom-row"', generate_js)
        self.assertIn('function h3QualityControlHtml()', generate_js)
        self.assertLess(generate_js.index('class="h3-setting-popover-layer"'), generate_js.index('class="h3-setting-rail"'))
        self.assertIn("container.classList.toggle('has-h3-video-settings'", generate_js)
        self.assertIn('.h3-setting-rail', css)
        self.assertIn('grid-template-columns: repeat(6, minmax(0, 1fr));', css)
        self.assertIn('data-h3-setting-toggle="mode"]', css)
        self.assertIn('data-h3-setting-toggle="size"]', css)
        self.assertIn('grid-template-columns: repeat(4, minmax(0, 1fr));', css)
        self.assertIn('#quickFormFields.has-h3-video-settings { padding-bottom: 0; }', css)
        self.assertIn('bottom: 8px;', css)
        self.assertIn('transform: translateY(4px);', css)
        self.assertIn('.h3-setting-popover.open', css)
        self.assertIn('.h3-promptor-mode-control', css)

    def test_mobile_size_presets_fit_one_row_without_dimensions(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("grid-template-columns: repeat(7, minmax(0, 1fr));", css)
        self.assertIn(".size-preset-grid .size-preset-pixels {\n    display: none;", css)
        self.assertIn("min-height: 52px;", css)

    def test_h3_director_console_is_not_registered(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        app_py = (ROOT / "app.py").read_text()

        self.assertNotIn('openDirectorConsole', generate_js)
        self.assertNotIn('closeDirectorConsole', generate_js)
        self.assertNotIn('modules.director', app_py)
        self.assertNotIn('/api/director', app_py)
