import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.comfyui_upload import prepare_h3_reference_videos


class H3ReferenceVideoPrepareTests(unittest.TestCase):
    def test_normalizes_native_rate_video_to_h3_runtime_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            input_dir = Path(tmp)
            source = input_dir / "user/clip.mov"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"source-video")
            workflow = {
                "20": {
                    "class_type": "MiniMaxH3ReferenceToVideo",
                    "inputs": {"width": 480, "height": 864, "length": 243},
                },
                "210": {"class_type": "LoadVideo", "inputs": {"file": "user/clip.mov"}},
            }
            commands = []

            def fake_run(command, **kwargs):
                commands.append(command)
                if "-show_entries" in command:
                    return subprocess.CompletedProcess(
                        command,
                        0,
                        stdout=json.dumps(
                            {
                                "streams": [
                                    {
                                        "codec_type": "video",
                                        "width": 1206,
                                        "height": 2622,
                                        "avg_frame_rate": "60000/1001",
                                    }
                                ],
                                "format": {"duration": "7.205"},
                            }
                        ),
                        stderr="",
                    )
                Path(command[-1]).write_bytes(b"normalized-video")
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with patch("modules.comfyui_upload.subprocess.run", side_effect=fake_run):
                prepared = prepare_h3_reference_videos(
                    workflow,
                    str(input_dir),
                    ffmpeg_bin="/usr/bin/true",
                    ffprobe_bin="/usr/bin/true",
                )

            self.assertEqual(len(prepared), 1)
            self.assertEqual(prepared[0]["fps"], 24)
            self.assertEqual((prepared[0]["width"], prepared[0]["height"]), (416, 928))
            self.assertEqual(prepared[0]["frames"], 158)
            runtime_name = workflow["210"]["inputs"]["file"]
            self.assertIn("_h3ref_24fps_416x928_158f_", runtime_name)
            self.assertTrue((input_dir / runtime_name).is_file())
            ffmpeg_command = commands[1]
            self.assertIn("fps=24,scale=416:928:flags=lanczos", ffmpeg_command)
            self.assertEqual(ffmpeg_command[ffmpeg_command.index("-frames:v") + 1], "158")

    def test_leaves_non_h3_video_workflows_unchanged(self):
        workflow = {
            "1": {"class_type": "LoadVideo", "inputs": {"file": "clip.mp4"}},
            "2": {"class_type": "SomeOtherVideoNode", "inputs": {}},
        }
        self.assertEqual(prepare_h3_reference_videos(workflow, "/tmp"), [])
        self.assertEqual(workflow["1"]["inputs"]["file"], "clip.mp4")


if __name__ == "__main__":
    unittest.main()
