import asyncio
import os
import tempfile
import time
import unittest
from unittest import mock

import app
from modules.job_runner import JobRunner


class _FakeResponse:
    status = 200

    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self._payload


class RemoteOutputDownloadTests(unittest.TestCase):
    def test_download_does_not_reuse_stale_local_file_with_same_name(self):
        prompt_id = "prompt-abc"
        filename = "i2i-output_00001_.png"
        history = {
            prompt_id: {
                "prompt": [
                    1,
                    prompt_id,
                    {"9": {"class_type": "SaveImage"}},
                    {"client_id": "client"},
                    ["9"],
                ],
                "outputs": {
                    "9": {
                        "images": [
                            {"filename": filename, "subfolder": "", "type": "output"},
                        ],
                    },
                },
            }
        }

        with tempfile.TemporaryDirectory() as tmp:
            stale = os.path.join(tmp, filename)
            with open(stale, "wb") as f:
                f.write(b"stale")

            with mock.patch.object(app, "comfyui_get", return_value=history), \
                    mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b"fresh")):
                downloaded = app._download_remote_images_sync(
                    "job-test",
                    prompt_id,
                    "http://comfy.test",
                    tmp,
                )

            self.assertEqual(len(downloaded), 1)
            self.assertNotEqual(downloaded[0], stale)
            self.assertIn(os.path.join(".remote_downloads", prompt_id), downloaded[0])
            with open(downloaded[0], "rb") as f:
                self.assertEqual(f.read(), b"fresh")
            with open(stale, "rb") as f:
                self.assertEqual(f.read(), b"stale")

    def test_audio_save_output_does_not_request_thumbnail(self):
        async def run_case():
            jobs = {
                "job-audio": {
                    "id": "job-audio",
                    "status": "downloading",
                    "created_at_ts": time.time() - 10,
                    "instance_was_running": True,
                }
            }
            history = []
            broadcasts = []
            inserted = []
            with tempfile.TemporaryDirectory() as tmp:
                source_dir = os.path.join(tmp, "remote")
                output_dir = os.path.join(tmp, "outputs")
                os.makedirs(source_dir, exist_ok=True)
                os.makedirs(output_dir, exist_ok=True)
                audio_src = os.path.join(source_dir, "voxcpm2_tts_00001.flac")
                with open(audio_src, "wb") as f:
                    f.write(b"fLaC")

                make_thumbnail = mock.Mock(return_value="unexpected_thumb.jpg")
                get_image_size = mock.Mock(return_value=(999, 999))

                async def fake_broadcast(payload):
                    broadcasts.append(payload)

                runner = JobRunner(
                    inst_mgr=mock.Mock(),
                    jobs=jobs,
                    history=history,
                    broadcast_fn=fake_broadcast,
                    add_log_fn=lambda *_args, **_kwargs: None,
                    save_jobs_fn=lambda: None,
                    save_history_fn=lambda: None,
                    make_thumbnail_fn=make_thumbnail,
                    get_image_size_fn=get_image_size,
                    comfyui_up_fn=lambda _url: True,
                    comfyui_get_fn=lambda _path, _url: {},
                    download_images_fn=lambda *_args: [audio_src],
                    vllm_running_fn=lambda: False,
                    stop_vllm_fn=lambda: None,
                    start_vllm_fn=lambda: None,
                    get_node_by_id_fn=lambda _node_id: {"name": "DGX Spark"},
                    run_instance_action_fn=lambda *_args: True,
                    instance_semas={},
                    instance_group={},
                    instance_last_active={},
                    output_dir=output_dir,
                    history_dir=tmp,
                    input_dir=tmp,
                    insert_gen_fn=lambda record, *_args, **_kwargs: inserted.append(record),
                )

                await runner._save_output(
                    job_id="job-audio",
                    prompt_id="prompt-audio",
                    instance={"name": "A", "url": "http://comfy.test", "_node_id": "dgx"},
                    workflow_path=os.path.join(tmp, "tts_voxcpm2.json"),
                    field_values={"1::text": "hello"},
                    seed=123,
                    elapsed=2.5,
                    img_width=0,
                    img_height=0,
                    user_id="u1",
                )

            return jobs, history, broadcasts, inserted, make_thumbnail, get_image_size

        jobs, history, broadcasts, inserted, make_thumbnail, get_image_size = asyncio.run(run_case())

        make_thumbnail.assert_not_called()
        get_image_size.assert_not_called()
        self.assertEqual(history[0]["media_type"], "audio")
        self.assertEqual(history[0]["thumb"], "")
        self.assertTrue(history[0]["filename"].endswith(".flac"))
        self.assertEqual(inserted[0]["instance"], "A")
        self.assertEqual(inserted[0]["device"], "DGX Spark")
        self.assertEqual(inserted[0]["status"], "done")
        self.assertTrue(inserted[0]["completed_at"])
        self.assertEqual(inserted[0]["performance"]["durations"]["execution_sec"], 2.5)
        self.assertFalse(inserted[0]["performance"]["cold_start"])
        self.assertGreaterEqual(inserted[0]["performance"]["durations"]["total_sec"], 10)
        self.assertEqual(jobs["job-audio"]["status"], "done")
        self.assertEqual(jobs["job-audio"]["instance"], "A")
        self.assertIn("performance", jobs["job-audio"])
        self.assertTrue(broadcasts)


if __name__ == "__main__":
    unittest.main()
