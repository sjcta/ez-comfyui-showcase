from pathlib import Path
import plistlib
import unittest


ROOT = Path(__file__).resolve().parents[1]
IOS_APP = ROOT / "ios/EZComfyUICompanion/EZComfyUICompanion"


class IOSCompanionPermissionTests(unittest.TestCase):
    def test_voice_input_has_microphone_privacy_and_webkit_permission_prompt(self):
        info_plist = plistlib.loads((IOS_APP / "Info.plist").read_bytes())
        browser_view_model = (IOS_APP / "BrowserViewModel.swift").read_text()

        self.assertIn("NSMicrophoneUsageDescription", info_plist)
        self.assertTrue(info_plist["NSMicrophoneUsageDescription"].strip())
        self.assertIn("requestMediaCapturePermissionFor origin", browser_view_model)
        self.assertIn("decisionHandler(.prompt)", browser_view_model)


if __name__ == "__main__":
    unittest.main()
