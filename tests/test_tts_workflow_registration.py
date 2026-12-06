import json
from pathlib import Path
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
QWEN_CUSTOM_VOICES = [
    "Vivian / 明亮年轻女声（中文）",
    "Serena / 温暖温柔女声（中文）",
    "Uncle_Fu / 低沉成熟男声（中文）",
    "Dylan / 北京青年男声（中文北京话）",
    "Eric / 成都男声（四川话）",
    "Ryan / 节奏感男声（英文）",
    "Aiden / 美式阳光男声（英文）",
    "Ono_Anna / 轻快日语女声（日语）",
    "Sohee / 温暖韩语女声（韩语）",
]
QWEN_STYLE_PRESETS = [
    "默认自然朗读（无额外风格）",
    "温柔亲切，语速适中。",
    "活泼轻快，有感染力。",
    "沉稳专业，适合知识讲解。",
    "新闻播报，清晰坚定。",
    "旁白解说，冷静克制。",
    "宣传介绍，热情自信。",
    "口语聊天，轻松自然。",
    "睡前故事，柔和慢速。",
    "角色对白，情绪自然，有表演感。",
    "紧张悬疑，压低声线，节奏稍慢。",
    "开心愉悦，语调上扬。",
    "安抚疗愈，声音柔和稳定。",
]
INDEXTTS25_EMOTIONS = [
    "自然（跟随参考音频）",
    "高兴",
    "愤怒",
    "悲伤",
    "恐惧",
    "反感",
    "低落",
    "惊讶",
    "平静",
]
TTS_WORKFLOWS = {
    "tts_qwen_tts.json": {
        "name": "千问3-TTS",
        "engine": "qwen_tts",
        "service_url": "http://127.0.0.1:18210/tts",
        "language_options": ["Auto / 自动", "English / 英文", "Chinese / 中文", "German / 德语", "Italian / 意大利语", "Portuguese / 葡萄牙语", "Spanish / 西班牙语", "Japanese / 日语", "Korean / 韩语", "French / 法语", "Russian / 俄语"],
        "default_voice_mode": "本地预设 Speaker（CustomVoice）",
        "default_voice": "Serena / 温暖温柔女声（中文）",
        "voice_label": "Speaker / 预设发音人（本地 CustomVoice）",
        "voice_options": QWEN_CUSTOM_VOICES,
        "voice_mode_visible": True,
        "voice_mode_options": ["本地预设 Speaker（CustomVoice）", "本地参考音频克隆（Base）"],
        "voice_preset_visible": True,
        "voice_description_visible": True,
    },
    "tts_voxcpm2.json": {
        "name": "VoxCPM2 TTS",
        "engine": "voxcpm2",
        "service_url": "http://127.0.0.1:18212/tts",
        "language_options": ["auto", "Arabic", "Burmese", "Chinese", "Danish", "Dutch", "English", "Finnish", "French", "German", "Greek", "Hebrew", "Hindi", "Indonesian", "Italian", "Japanese", "Khmer", "Korean", "Lao", "Malay", "Norwegian", "Polish", "Portuguese", "Russian", "Spanish", "Swahili", "Swedish", "Tagalog", "Thai", "Turkish", "Vietnamese", "四川话", "粤语", "吴语", "东北话", "河南话", "陕西话", "山东话", "天津话", "闽南话"],
        "default_voice_mode": "声音设计（无参考音频）",
        "default_voice": "VoxCPM2文字描述音色（0样本）",
        "voice_label": "VoxCPM2 音色来源",
        "voice_options": ["VoxCPM2文字描述音色（0样本）", "VoxCPM2无参考原生生成", "VoxCPM2参考音频克隆（中文样本）", "VoxCPM2参考音频克隆（英文样本）", "自定义参考音频"],
        "voice_mode_visible": True,
        "voice_mode_options": ["声音设计（无参考音频）", "可控克隆（参考音频+控制指令）", "极致克隆（参考音频+逐字稿）"],
        "voice_preset_visible": False,
        "voice_description_visible": True,
        "voxcpm2_demo_aligned": True,
    },
    "tts_indextts2.json": {
        "name": "IndexTTS 2.5",
        "engine": "indextts2",
        "service_url": "http://127.0.0.1:18213/tts",
        "language_options": ["自动检测", "中文", "English", "日本語", "Español", "العربية"],
        "default_voice_mode": "上传参考音频克隆",
        "default_voice": "IndexTTS 2.5参考音频克隆（中文样本）",
        "voice_label": "克隆音色参考",
        "voice_options": ["IndexTTS 2.5参考音频克隆（中文样本）", "IndexTTS 2.5参考音频克隆（英文样本）", "自定义参考音频"],
        "voice_mode_visible": False,
        "voice_preset_visible": True,
        "voice_description_visible": True,
    },
    "tts_higgs_audio_v3.json": {
        "name": "Higgs Audio v3 TTS",
        "engine": "higgs_audio_v3",
        "service_url": "http://127.0.0.1:18214/tts",
        "language_options_min_count": 103,
        "language_options_contains": ["Afrikaans", "Chinese", "English", "Welsh"],
        "default_voice_mode": "原生默认",
        "default_voice": "Higgs Zero-shot原生生成",
        "voice_label": "Higgs 音色来源",
        "voice_options": ["Higgs Zero-shot原生生成", "Higgs参考音频克隆（中文样本）", "Higgs参考音频克隆（英文样本）", "自定义参考音频"],
        "voice_mode_visible": True,
        "voice_mode_options": ["原生默认", "上传参考音频克隆"],
        "voice_preset_visible": False,
        "voice_description_visible": False,
    },
}


class TtsWorkflowRegistrationTests(unittest.TestCase):
    def test_indextts_preset_and_custom_reference_contract(self):
        from deploy.services import ez_tts_service

        node_source = (ROOT / "deploy/comfyui/ComfyUI-EZAudioBridge/nodes.py").read_text()
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        self.assertIn('"IndexTTS 2.5参考音频克隆（中文样本）"', node_source)
        self.assertIn('"IndexTTS 2.5参考音频克隆（英文样本）"', node_source)
        self.assertIn("function _isIndexTtsCustomReferenceSelected()", generate_js)
        self.assertIn("选择自定义参考音频后，需要先上传一段参考音频", generate_js)

        uploaded = Path("/tmp/uploaded.wav")
        preset = Path("/tmp/preset.wav")
        base_payload = {
            "language": "中文",
            "voice_input_mode": "上传参考音频克隆",
            "reference_audio": "stale-upload.wav",
        }
        with mock.patch.object(ez_tts_service, "_resolve_uploaded_reference_audio", return_value=uploaded), mock.patch.object(
            ez_tts_service, "_ensure_preset_reference_audio", return_value=preset
        ):
            selected = ez_tts_service._resolve_voice_reference(
                {**base_payload, "voice_preset": "IndexTTS 2.5参考音频克隆（中文样本）"},
                "indextts2",
            )
            custom = ez_tts_service._resolve_voice_reference(
                {**base_payload, "voice_preset": "自定义参考音频"},
                "indextts2",
            )
        self.assertEqual(selected[0], preset)
        self.assertEqual(selected[2], "indextts2_reference_zh")
        self.assertEqual(custom[0], uploaded)
        self.assertEqual(custom[2], "custom_reference")

    def test_large_tts_engines_have_on_demand_service_lifecycle(self):
        app_source = (ROOT / "app.py").read_text()
        runner_source = (ROOT / "modules/job_runner.py").read_text()
        services = {
            "tts_qwen_tts.json": ("ez-tts-qwen.service", "18210", "qwen_tts"),
            "tts_voxcpm2.json": ("ez-tts-voxcpm2.service", "18212", "voxcpm2"),
            "tts_indextts2.json": ("ez-tts-indextts2.service", "18213", "indextts2"),
            "tts_higgs_audio_v3.json": ("ez-tts-higgs.service", "18214", "higgs_audio_v3"),
        }

        for workflow, (unit_name, port, engine) in services.items():
            with self.subTest(workflow=workflow):
                unit = (ROOT / "deploy/systemd" / unit_name).read_text()
                self.assertIn("Restart=on-failure", unit)
                self.assertNotIn("Restart=always", unit)
                self.assertNotIn("WantedBy=", unit)
                self.assertIn(f"EZ_TTS_PORT={port}", unit)
                self.assertIn(f"EZ_TTS_ENABLED_ENGINES={engine}", unit)
                if workflow == "tts_indextts2.json":
                    self.assertIn("EZ_INDEXTTS_VERSION=2.5", unit)
                    self.assertIn("/workspace/tts/index-tts-2.5/checkpoints", unit)
                self.assertIn(workflow, app_source)
                self.assertIn(unit_name, app_source)

        self.assertIn("prepare_workflow_resource_fn=_prepare_tts_workflow_service", app_source)
        self.assertIn("_tts_service_idle_watcher()", app_source)
        self.assertIn("await self._prepare_workflow_resource(workflow_name, instance)", runner_source)

    def test_tts_workflows_are_registered_with_dedicated_audio_bridge_services(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        meta = json.loads((ROOT / "data/wf_meta.json").read_text())

        if "tts_ez_audio_bridge.json" in meta:
            self.assertFalse(meta["tts_ez_audio_bridge.json"]["shared"])

        for filename, spec in TTS_WORKFLOWS.items():
            with self.subTest(filename=filename):
                workflow_path = ROOT / "data/workflows/DGX Spark" / filename
                config_path = ROOT / "data/wf_configs" / filename
                workflow = json.loads(workflow_path.read_text())
                config = json.loads(config_path.read_text())

                self.assertIn(filename, meta)
                self.assertEqual(meta[filename]["name"], spec["name"])
                self.assertIn("语音TTS", meta[filename]["tags"])
                self.assertTrue(meta[filename]["shared"])
                self.assertEqual(workflow["1"]["class_type"], "EZ_TTS_Service")
                self.assertEqual(workflow["1"]["inputs"]["engine"], spec["engine"])
                self.assertEqual(workflow["1"]["inputs"]["service_url"], spec["service_url"])
                self.assertEqual(workflow["1"]["inputs"]["voice_input_mode"], spec["default_voice_mode"])
                self.assertEqual(workflow["1"]["inputs"]["voice_preset"], spec["default_voice"])
                self.assertIn("voice_description", workflow["1"]["inputs"])
                self.assertEqual(workflow["1"]["inputs"]["seed"], 0)
                self.assertEqual(workflow["2"]["class_type"], "SaveAudio")
                self.assertEqual(workflow["2"]["inputs"]["audio"], ["1", 0])

                fields = {item["key"]: item for item in config["fields"]}
                self.assertEqual(fields["1::text"]["zone"], "user_input")
                if "language_options" in spec:
                    self.assertEqual(fields["1::language"]["options"], spec["language_options"])
                else:
                    self.assertGreaterEqual(len(fields["1::language"]["options"]), spec["language_options_min_count"])
                    for option in spec["language_options_contains"]:
                        self.assertIn(option, fields["1::language"]["options"])
                self.assertEqual(fields["1::voice_input_mode"]["visible"], spec["voice_mode_visible"])
                if spec.get("voice_mode_options"):
                    self.assertEqual(fields["1::voice_input_mode"]["options"], spec["voice_mode_options"])
                self.assertEqual(fields["1::voice_preset"]["label"], spec["voice_label"])
                self.assertEqual(fields["1::voice_preset"]["options"], spec["voice_options"])
                self.assertEqual(fields["1::voice_preset"]["visible"], spec["voice_preset_visible"])
                self.assertEqual(fields["1::voice_description"]["visible"], spec["voice_description_visible"])
                if filename == "tts_qwen_tts.json":
                    self.assertEqual(fields["1::text"]["label"], "Input Text / 输入文本")
                    self.assertEqual(fields["1::language"]["label"], "Select Text Language / 选择文本语言")
                    self.assertEqual(fields["1::voice_input_mode"]["label"], "音色来源")
                    self.assertEqual(fields["1::reference_audio"]["label"], "Reference Audio / 参考音频（Base 本地克隆，可选）")
                    self.assertEqual(workflow["1"]["inputs"]["voice_description"], "默认自然朗读（无额外风格）")
                    self.assertEqual(workflow["1"]["inputs"]["voice_style_custom"], "")
                    self.assertEqual(fields["1::voice_description"]["label"], "风格/语气预设（CustomVoice）")
                    self.assertEqual(fields["1::voice_description"]["type"], "select")
                    self.assertEqual(fields["1::voice_description"]["options"], QWEN_STYLE_PRESETS)
                    self.assertEqual(fields["1::voice_style_custom"]["label"], "自定义语气补充（可选）")
                    self.assertEqual(fields["1::voice_style_custom"]["type"], "textarea")
                    self.assertEqual(fields["1::reference_text"]["label"], "Reference Text / 参考音频逐字稿（可选，提升克隆）")
                    self.assertFalse(fields["1::temperature"]["visible"])
                    self.assertFalse(fields["1::top_p"]["visible"])
                    self.assertFalse(fields["1::speed"]["visible"])
                if spec.get("voxcpm2_demo_aligned"):
                    self.assertEqual(fields["1::voice_input_mode"]["label"], "功能模式（官方 Demo 三模式）")
                    self.assertEqual(fields["1::voice_description"]["label"], "Control Instruction（声音/情绪/方言控制）")
                    self.assertEqual(fields["1::reference_text"]["label"], "参考音频逐字稿（极致克隆必填，需逐字一致）")
                    self.assertEqual(workflow["1"]["inputs"]["inference_timesteps"], 30)
                    self.assertEqual(fields["1::inference_timesteps"]["label"], "推理步数（最高音质=30）")
                    self.assertTrue(fields["1::cfg_value"]["visible"])
                    self.assertTrue(fields["1::inference_timesteps"]["visible"])
                    self.assertFalse(fields["1::temperature"]["visible"])
                    self.assertFalse(fields["1::top_p"]["visible"])
                    self.assertFalse(fields["1::speed"]["visible"])
                if filename in {"tts_voxcpm2.json", "tts_indextts2.json", "tts_higgs_audio_v3.json"}:
                    self.assertEqual(fields["1::reference_audio"]["min"], 3)
                    self.assertIn("秒", fields["1::reference_audio"]["hint"])
                if filename == "tts_voxcpm2.json":
                    self.assertEqual(fields["1::reference_audio"]["max"], 30)
                    self.assertIn("极致克隆必须", fields["1::reference_audio"]["hint"])
                    self.assertIn("逐字一致", fields["1::reference_text"]["hint"])
                if filename == "tts_indextts2.json":
                    self.assertEqual(fields["1::reference_audio"]["max"], 15)
                    self.assertEqual(fields["1::reference_audio"]["label"], "上传自定义参考音频")
                    self.assertIn("仅选择“自定义参考音频”时需要上传", fields["1::reference_audio"]["hint"])
                    self.assertIn("前 15 秒", fields["1::reference_audio"]["hint"])
                    self.assertFalse(fields["1::reference_text"]["visible"])
                    self.assertEqual(fields["1::reference_text"]["zone"], "hidden")
                    self.assertEqual(workflow["1"]["inputs"]["voice_description"], INDEXTTS25_EMOTIONS[0])
                    self.assertEqual(fields["1::voice_description"]["type"], "select")
                    self.assertEqual(fields["1::voice_description"]["options"], INDEXTTS25_EMOTIONS)
                    self.assertEqual(workflow["1"]["inputs"]["emotion_strength"], 0.8)
                    self.assertEqual(fields["1::emotion_strength"]["min"], 0)
                    self.assertEqual(fields["1::emotion_strength"]["max"], 1)
                    self.assertEqual(fields["1::speed"]["min"], 0.5)
                    self.assertEqual(fields["1::speed"]["max"], 2)
                if filename == "tts_higgs_audio_v3.json":
                    self.assertEqual(fields["1::reference_audio"]["max"], 30)
                    self.assertIn("不足 1 秒", fields["1::reference_audio"]["hint"])
                    self.assertIn("准确校对", fields["1::reference_text"]["label"])
                self.assertFalse(fields["1::reference_audio"]["required"])
                self.assertEqual(fields["1::engine"]["zone"], "hidden")
                self.assertFalse(fields["1::engine"]["visible"])
                self.assertEqual(fields["1::service_url"]["zone"], "hidden")
                self.assertEqual(fields["1::seed"]["type"], "seed")
                self.assertEqual(fields["1::seed"]["max"], 2147483647)

        self.assertIn("function _isTtsPromptWorkflow(fields)", generate_js)
        self.assertIn("function _initTtsVoiceInputModeControl()", generate_js)
        self.assertIn("function _referenceAudioFieldHtml(f)", generate_js)
        self.assertIn("function _syncRefAudioDurationUi(seconds)", generate_js)
        self.assertIn("function _validateTtsReferenceTranscript()", generate_js)
        self.assertIn("voice_description", generate_js)
        self.assertIn("voice_style_custom", generate_js)
        self.assertIn("qwen tts|voxcpm2 tts|indextts2 tts|higgs audio", generate_js)
        self.assertIn("return !_isTtsPromptWorkflow(fields);", generate_js)

        service_source = (ROOT / "deploy/services/ez_tts_service.py").read_text()
        self.assertIn('clone_kwargs["reference_text"] = ref_text', service_source)
        self.assertNotIn("reference_text=ref_text or DEFAULT_REF_TEXT", service_source)
        self.assertIn("from indextts.infer_v2_5 import IndexTTS2", service_source)
        self.assertIn("duration_factor=duration_factor", service_source)
        self.assertIn("lang=language", service_source)


if __name__ == "__main__":
    unittest.main()
