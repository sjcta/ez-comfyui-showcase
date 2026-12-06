import json
import io
import importlib.util
import tempfile
import unittest
import wave
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import AsyncMock, patch

from modules.minimax_music3_local import (
    INSTRUMENTAL_TAG_SECONDS,
    MAX_DURATION_SECONDS,
    MODEL_ID,
    WORKFLOW_FILENAME,
    is_music3_workflow,
    instrumental_lyrics,
    normalize_request,
    normalize_comfy_request,
    prepare_comfy_workflow,
    check_comfy_runtime_object_info,
    validate_audio,
    validate_wav,
)
from modules.audio_postprocess import _ffmpeg_args, _resolve_ffmpeg_binary


ROOT = Path(__file__).resolve().parents[1]


def _load_music3_worker():
    worker_path = ROOT / "deploy" / "minimax-music3" / "worker.py"
    spec = importlib.util.spec_from_file_location("minimax_music3_worker_test", worker_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class MiniMaxMusic3LocalContractTests(unittest.TestCase):
    def test_workflow_identity_is_exact(self):
        self.assertTrue(is_music3_workflow(WORKFLOW_FILENAME))
        self.assertTrue(is_music3_workflow(f"/tmp/{WORKFLOW_FILENAME}"))
        self.assertFalse(is_music3_workflow("minimax_music3_cloud.json"))

    def test_request_keeps_description_and_lyrics_separate(self):
        payload = normalize_request(
            {
                "1::music_description": "Acoustic pop, 96 BPM",
                "1::lyrics": "[Verse]\nMorning light",
                "1::duration_seconds": 999,
                "1::rights_confirmed": True,
            },
            seed=-1,
        )
        self.assertEqual(payload["model"], MODEL_ID)
        self.assertEqual(payload["instructions"], "Acoustic pop, 96 BPM")
        self.assertEqual(payload["input"], "[Verse]\nMorning light")
        self.assertEqual(payload["audio_duration"], MAX_DURATION_SECONDS)
        self.assertEqual(payload["seed"], 2**32 - 1)
        self.assertEqual(payload["response_format"], "mp3")
        self.assertEqual(payload["vocal_mode"], "vocal")
        self.assertFalse(payload["stream"])

    def test_music3_defaults_are_sixty_seconds_and_mp3(self):
        payload = normalize_request(
            {
                "13::music_description": "Instrumental ambient piano",
                "13::vocal_mode": "instrumental",
                "35::rights_confirmed": True,
            },
            seed=7,
        )
        self.assertEqual(payload["audio_duration"], 60.0)
        self.assertEqual(payload["response_format"], "mp3")

    def test_vocal_mode_requires_lyrics(self):
        with self.assertRaisesRegex(ValueError, "歌词"):
            normalize_request(
                {
                    "1::music_description": "Acoustic pop",
                    "1::vocal_mode": "vocal",
                    "1::rights_confirmed": True,
                },
                7,
            )

    def test_instrumental_mode_discards_stale_lyrics(self):
        payload = normalize_request(
            {
                "1::music_description": "Cinematic instrumental",
                "1::vocal_mode": "instrumental",
                "1::lyrics": "stale vocal lyrics",
                "1::output_format": "ogg",
                "1::rights_confirmed": True,
            },
            7,
        )
        tags = payload["input"].splitlines()
        self.assertGreaterEqual(len(tags), 6)
        self.assertTrue(all(tag == "[instrumental]" for tag in tags))
        self.assertEqual(payload["vocal_mode"], "instrumental")
        self.assertIn("Instrumental only.", payload["instructions"])
        self.assertIn("No vocals", payload["instructions"])
        self.assertIn("approximately 60 seconds", payload["instructions"])
        self.assertEqual(payload["response_format"], "ogg")

    def test_instrumental_sections_scale_with_requested_duration(self):
        short = instrumental_lyrics(10).splitlines()
        long = instrumental_lyrics(60).splitlines()
        self.assertEqual(len(short), 6)
        self.assertGreater(len(long), len(short))
        self.assertEqual(len(long), 35)

    def test_output_formats_are_validated(self):
        validate_audio(b"ID3\x04\x00\x00", "mp3")
        validate_audio(b"OggS\x00\x02", "ogg")
        with self.assertRaisesRegex(ValueError, "输出格式"):
            normalize_request(
                {
                    "1::music_description": "Acoustic",
                    "1::vocal_mode": "instrumental",
                    "1::output_format": "flac",
                    "1::rights_confirmed": True,
                },
                7,
            )

    def test_rights_confirmation_is_required(self):
        with self.assertRaisesRegex(ValueError, "合法使用权"):
            normalize_request(
                {"1::music_description": "Acoustic", "1::lyrics": "[Instrumental]"},
                7,
            )

    def test_wav_contract_rejects_json_error_body(self):
        with self.assertRaisesRegex(RuntimeError, "有效 WAV"):
            validate_wav(b'{"detail":"failed"}')

    def test_workflow_and_ui_config_are_registered_files(self):
        workflow = json.loads((ROOT / "data/workflows/DGX Spark" / WORKFLOW_FILENAME).read_text("utf-8"))
        config = json.loads((ROOT / "data/wf_configs" / WORKFLOW_FILENAME).read_text("utf-8"))
        self.assertEqual(workflow["13"]["class_type"], "MiniMaxMusic3TextEncode")
        self.assertEqual(workflow["15"]["class_type"], "EmptyMiniMaxMusic3LatentAudio")
        self.assertEqual(workflow["35"]["class_type"], "SaveAudioAdvanced")
        keys = {field["key"] for field in config["fields"]}
        self.assertEqual(
            keys,
            {
                "13::music_description",
                "13::vocal_mode",
                "13::lyrics",
                "13::duration_seconds",
                "35::output_format",
                "35::rights_confirmed",
                "9::seed",
                "6::unet_name",
            },
        )
        values = {field["key"]: field.get("value") for field in config["fields"]}
        self.assertEqual(values["13::duration_seconds"], 60)
        self.assertEqual(values["35::output_format"], "mp3")
        import app
        parsed = app.parse_workflow(
            str(ROOT / "data/workflows/DGX Spark" / WORKFLOW_FILENAME),
            WORKFLOW_FILENAME,
        )
        self.assertGreaterEqual(len(parsed["fields"]), 8)

    def test_comfy_workflow_maps_instrumental_mode_and_intermediate_format(self):
        workflow = json.loads((ROOT / "data/workflows/DGX Spark" / WORKFLOW_FILENAME).read_text("utf-8"))
        fields = {
            "13::music_description": "cinematic ambient piano",
            "13::vocal_mode": "instrumental",
            "13::lyrics": "stale vocal text",
            "13::duration_seconds": 42,
            "35::output_format": "ogg",
            "35::rights_confirmed": True,
        }
        payload = prepare_comfy_workflow(workflow, fields, 123)
        self.assertEqual(payload["max_duration"], 42.0)
        self.assertEqual(workflow["13"]["inputs"]["seed"], 123)
        self.assertIn("No vocals", workflow["13"]["inputs"]["caption"])
        self.assertTrue(all(line == "[instrumental]" for line in workflow["13"]["inputs"]["lyrics"].splitlines()))
        self.assertEqual(workflow["35"]["inputs"]["format"], "flac")

    def test_runtime_preflight_fails_closed_without_music3_nodes(self):
        with self.assertRaisesRegex(RuntimeError, "MiniMax-Music3 节点"):
            check_comfy_runtime_object_info({"KSampler": {}})

    def test_ogg_export_uses_available_native_vorbis_encoder(self):
        args = _ffmpeg_args("in.flac", "out.ogg", 10, "ogg")
        self.assertIn("vorbis", args)
        self.assertIn("-strict", args)
        self.assertNotIn("libvorbis", args)

    def test_music3_export_trims_tail_silence_without_padding(self):
        args = _ffmpeg_args("in.flac", "out.mp3", 10, "mp3")
        audio_filter = args[args.index("-af") + 1]
        self.assertIn("atrim=duration=10.000", audio_filter)
        self.assertIn("silenceremove", audio_filter)
        self.assertIn("stop_mode=all", audio_filter)
        self.assertNotIn("apad", audio_filter)

    def test_music3_postprocess_resolves_explicit_ffmpeg_outside_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            ffmpeg = Path(tmp) / "ffmpeg"
            ffmpeg.write_bytes(b"#!/bin/sh\n")
            ffmpeg.chmod(0o755)
            with patch.dict("os.environ", {"EZ_COMFYUI_FFMPEG": str(ffmpeg)}, clear=False), \
                    patch("modules.audio_postprocess.shutil.which", return_value=None):
                self.assertEqual(_resolve_ffmpeg_binary(), str(ffmpeg))

    def test_bf16_deployment_spec_and_compatibility_aliases_are_tracked(self):
        spec = json.loads((ROOT / "deploy/minimax-music3/model-spec-bf16.json").read_text("utf-8"))
        package = spec["packages"][0]
        self.assertEqual(package["precision"], "bf16")
        self.assertNotIn("strip_prefix", package)
        self.assertIn("language_model_bf16.gguf", package["files"])
        self.assertNotIn("language_model_q4_0.gguf", package["files"])
        service = (ROOT / "deploy/minimax-music3/minimax-music3.service").read_text("utf-8")
        self.assertIn("model-spec-bf16.json", service)
        self.assertIn("language_model_q4_0.gguf", service)
        self.assertIn("rvq_depth_decoder_q8_0.gguf", service)
        self.assertIn("transformer_q4_0.gguf", service)

    def test_frontend_keeps_lyrics_out_of_generic_prompt_and_blocks_image_optimizer(self):
        source = (ROOT / "static/js/modules/generate.js").read_text("utf-8")
        self.assertIn("field === 'lyrics'", source)
        self.assertIn("MiniMax-Music3 使用“音乐描述 + 歌词”双输入", source)
        self.assertIn("_syncMusic3VocalModeUi", source)
        self.assertIn("music3-vocal-mode-control", source)
        self.assertIn("data-music3-mode", source)
        self.assertLess(
            source.index("if (_isMusic3VocalModeField(f))"),
            source.index("} else if (_isPromptLikeField(f))"),
            "Music3 vocal_mode must be routed before the generic TextEncode prompt branch",
        )
        worker = (ROOT / "deploy/minimax-music3/worker.py").read_text("utf-8")
        self.assertIn('"minimax-music3-bf16"', worker)
        self.assertIn('"mp3": ("audio/mpeg"', worker)
        self.assertIn('"ogg": ("audio/ogg"', worker)

    def test_music3_uses_caption_rewriter_instead_of_h3(self):
        import app

        source = (ROOT / "static/js/modules/generate.js").read_text("utf-8")
        self.assertIn("minimax_music3", source)
        self.assertIn("return runPromptOptimizeChoice('strategy', 'minimax_music3')", source)
        self.assertIn("if (_isMusic3WorkflowName(base)) return false", source)
        self.assertEqual(
            app._resolve_auto_prompt_strategy("minimax_music3_local.json", {}, {}),
            app.PROMPT_STRATEGY_MINIMAX_MUSIC3,
        )
        self.assertFalse(app._is_minimax_h3_workflow("minimax_music3_local.json"))
        self.assertTrue(app._is_minimax_music3_workflow("minimax_music3_local.json"))

    def test_music3_hides_visual_prompt_tools(self):
        source = (ROOT / "static/js/modules/generate.js").read_text("utf-8")
        self.assertIn("var music3Prompt = _isMusic3LocalWorkflow();", source)
        self.assertIn("var promptCameraBtnHtml = music3Prompt ? ''", source)
        self.assertIn("var promptInterrogateBtnHtml = music3Prompt ? ''", source)
        self.assertIn("if (_isMusic3LocalWorkflow()) return String(prompt || '').replace", source)

    def test_music3_caption_has_official_sections_and_keeps_lyrics_separate(self):
        import app

        workflow = {
            "13": {"class_type": "MiniMaxMusic3TextEncode", "inputs": {}},
        }
        fields = {
            "13::text": "cinematic ambient piano at sunrise",
            "13::vocal_mode": "instrumental",
            "13::lyrics": "[intro]\nprivate lyric words\n[chorus]\nmore words",
            "13::duration_seconds": 60,
            "__user_prompt": "cinematic ambient piano at sunrise",
        }
        out = app._apply_prompt_strategy_to_fields(
            workflow,
            fields,
            "minimax_music3_local.json",
            app.PROMPT_STRATEGY_MINIMAX_MUSIC3,
            allow_llm=False,
        )
        caption = out["13::text"]
        self.assertEqual(
            [line for line in caption.splitlines() if line.startswith("### ")],
            ["### Global Metadata", "### Vocal Details", "### Arrangement"],
        )
        self.assertIn("no lead vocal", caption.lower())
        self.assertNotIn("private lyric words", caption)
        self.assertIn("[intro]", caption)
        self.assertEqual(out["__prompt_strategy_analysis_version"], app.PROMPT_STRATEGY_MINIMAX_MUSIC3_VERSION)

    def test_worker_fits_wav_to_requested_duration(self):
        worker = _load_music3_worker()
        source = io.BytesIO()
        with wave.open(source, "wb") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(1000)
            handle.writeframes(b"\x01\x00\x02\x00" * 1000)
        fitted = worker._fit_wav_duration(source.getvalue(), 2.5)
        with wave.open(io.BytesIO(fitted), "rb") as handle:
            self.assertEqual(handle.getframerate(), 1000)
            self.assertEqual(handle.getnframes(), 2500)
            self.assertEqual(len(handle.readframes(2500)), 2500 * 2 * 2)


class _QueueDoneProbe:
    def __init__(self):
        self.done = 0

    def task_done(self):
        self.done += 1


class MiniMaxMusic3LocalRunnerTests(unittest.IsolatedAsyncioTestCase):
    def test_node_command_retry_is_limited_to_ssh_transport_errors(self):
        import app

        results = [
            CompletedProcess([], 255, "", "Connection reset by peer"),
            CompletedProcess([], 0, "active\n", ""),
        ]
        with patch.object(app, "_run_node_command", side_effect=results) as runner, patch.object(app.time, "sleep"):
            result = app._run_node_command_with_retry(
                {"connection": "remote-ssh"},
                ["systemctl", "--user", "is-active", "comfyui-ltx25"],
            )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(runner.call_count, 2)

    def test_ready_remote_tts_service_skips_ssh_start(self):
        import app

        spec = {
            "service": "minimax-music3.service",
            "port": 18215,
            "engine": "minimax_music3",
            "label": "MiniMax-Music3",
            "require_model_complete": True,
        }
        node = {"id": "dgx", "host": "10.10.10.75", "connection": "remote-ssh"}
        with patch.multiple(
            app,
            _get_node_by_id=lambda _node_id: node,
            _tts_service_spec=lambda _name: spec,
            _tts_health_payload=lambda _node, _spec: {"ok": True, "engines": ["minimax_music3"], "model_complete": True},
            _run_node_command_with_retry=lambda *_args, **_kwargs: self.fail("healthy service must not invoke SSH"),
        ):
            app._start_tts_workflow_service_sync("minimax_music3_local.json", {"_node_id": "dgx"})

    def test_resource_prepare_skips_only_confirmed_inactive_instance(self):
        import app

        node = {"id": "dgx"}
        instances = [
            {"name": "A", "url": "http://a", "_node_id": "dgx", "service": "comfyui-a"},
            {"name": "LTX25", "url": "http://ltx", "_node_id": "dgx", "service": "comfyui-ltx25"},
        ]
        freed = []
        with patch.multiple(
            app,
            _get_generation_instances=lambda: instances,
            _get_instance_queue_counts=lambda url: {"running": 0, "pending": 0, "total": 999 if url.endswith("ltx") else 0},
            _instance_service_state_sync=lambda _node, inst: "inactive" if inst["name"] == "LTX25" else "active",
            comfyui_post=lambda path, body, url: freed.append((path, body, url)),
            add_log=lambda *_args, **_kwargs: None,
        ):
            app._prepare_minimax_music3_resources_sync(node)
        self.assertEqual([item[2] for item in freed], ["http://a"])

    def test_resource_prepare_keeps_unknown_queue_fail_closed(self):
        import app

        instances = [{"name": "LTX25", "url": "http://ltx", "_node_id": "dgx", "service": "comfyui-ltx25"}]
        with patch.multiple(
            app,
            _get_generation_instances=lambda: instances,
            _get_instance_queue_counts=lambda _url: {"running": 0, "pending": 0, "total": 999},
            _instance_service_state_sync=lambda *_args: "active",
        ):
            with self.assertRaisesRegex(RuntimeError, "无法确认 LTX25"):
                app._prepare_minimax_music3_resources_sync({"id": "dgx"})

    async def test_independent_runner_writes_audio_history_without_comfy_submission(self):
        import app

        job_id = "job_music3_contract"
        fields = {
            "13::music_description": "Warm acoustic pop",
            "13::vocal_mode": "instrumental",
            "13::lyrics": "stale lyrics",
            "13::duration_seconds": 10,
            "35::output_format": "ogg",
            "35::rights_confirmed": True,
        }
        jobs = {job_id: {"id": job_id, "status": "queued", "user_id": "u1"}}
        history = []
        queue = _QueueDoneProbe()
        wav = b"RIFF" + (36).to_bytes(4, "little") + b"WAVE" + b"\0" * 32
        with tempfile.TemporaryDirectory() as output_dir, patch.multiple(
            app,
            jobs=jobs,
            history=history,
            OUTPUT_DIR=output_dir,
            _job_queue=queue,
            _minimax_music3_target=lambda _preferred="": (
                {"id": "dgx", "host": "127.0.0.1", "connection": "remote-ssh", "name": "DGX Spark"},
                {"name": "A", "_node_id": "dgx"},
            ),
            _prepare_minimax_music3_resources_sync=lambda _node: None,
            _start_tts_workflow_service_sync=lambda *_args, **_kwargs: None,
            generate_minimax_music3_audio=lambda *_args, **_kwargs: wav,
            save_jobs=lambda: None,
            save_history=lambda: None,
            _insert_generation=lambda *_args, **_kwargs: None,
            add_log=lambda *_args, **_kwargs: None,
            broadcast=AsyncMock(),
        ):
            await app._run_minimax_music3_job(
                job_id,
                str(ROOT / "data/workflows/DGX Spark" / WORKFLOW_FILENAME),
                fields,
                7,
                "u1",
            )
        self.assertEqual(jobs[job_id]["status"], "done")
        self.assertEqual(jobs[job_id]["media_type"], "audio")
        self.assertEqual(history[0]["workflow"], WORKFLOW_FILENAME)
        self.assertTrue(history[0]["filename"].endswith(".ogg"))
        self.assertEqual(queue.done, 1)


if __name__ == "__main__":
    unittest.main()
