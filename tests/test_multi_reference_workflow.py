import copy
import json
import unittest
from pathlib import Path

from modules.multi_reference_workflow import (
    IMAGE_REFERENCE_MODE_FIELD,
    MINIMAX_H3_REFERENCE_AUDIO_FIELD,
    MINIMAX_H3_REFERENCE_VIDEO_FIELD,
    MULTI_REFERENCE_IMAGES_FIELD,
    apply_multi_reference_image_mode_to_workflow,
)
from modules.workflow_validation import validate_api_prompt


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"


def _load_workflow(name: str) -> dict:
    return json.loads((WORKFLOW_DIR / name).read_text(encoding="utf-8"))


def _multi_fields(primary_node: str) -> dict:
    return {
        f"{primary_node}::{IMAGE_REFERENCE_MODE_FIELD}": "multi",
        f"{primary_node}::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["a.png", "b.png", "c.png"]),
    }


class MultiReferenceWorkflowTests(unittest.TestCase):
    def test_minimax_h3_t8_defaults_to_i2va_for_legacy_single_reference(self):
        name = "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json"
        wf = _load_workflow(name)
        fields = {f"6::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["t8-one.png"])}

        apply_multi_reference_image_mode_to_workflow(wf, fields, name)

        self.assertEqual(wf["37"]["inputs"]["image"], "t8-one.png")
        self.assertEqual(wf["6"]["inputs"]["first_frame"], ["39", 0])
        self.assertEqual(wf["39"]["class_type"], "ImageScale")
        self.assertEqual(wf["39"]["inputs"]["image"], ["37", 0])
        self.assertEqual(wf["39"]["inputs"]["width"], ["16", 0])
        self.assertEqual(wf["39"]["inputs"]["height"], ["16", 1])
        self.assertEqual(wf["39"]["inputs"]["crop"], "center")
        self.assertEqual(json.loads(fields[MULTI_REFERENCE_IMAGES_FIELD]), ["t8-one.png"])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_t8_first_last_frames_share_canvas_without_stretching(self):
        name = "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json"
        wf = _load_workflow(name)
        fields = {
            f"6::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["first.png", "last.png"]),
            "6::__h3_mode": "first_last",
        }

        apply_multi_reference_image_mode_to_workflow(wf, fields, name)

        self.assertEqual(wf["6"]["inputs"]["first_frame"], ["39", 0])
        self.assertEqual(wf["6"]["inputs"]["last_frame"], ["40", 0])
        self.assertEqual(wf["39"]["inputs"]["image"], ["37", 0])
        self.assertEqual(wf["40"]["inputs"]["image"], ["38", 0])
        for node_id in ("39", "40"):
            self.assertEqual(wf[node_id]["inputs"]["width"], ["16", 0])
            self.assertEqual(wf[node_id]["inputs"]["height"], ["16", 1])
            self.assertEqual(wf[node_id]["inputs"]["crop"], "center")
        self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_t8_rejects_missing_reference_in_default_i2va_mode(self):
        name = "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json"
        wf = _load_workflow(name)
        fields = {f"6::{MULTI_REFERENCE_IMAGES_FIELD}": "[]"}

        with self.assertRaisesRegex(ValueError, "T8 单图首帧模式需要且只能使用 1 张参考图"):
            apply_multi_reference_image_mode_to_workflow(wf, fields, name)

    def test_minimax_h3_accepts_text_only(self):
        wf = _load_workflow("i2v_minimax_h3_uncen_int8_convrot.json")
        fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": "[]"}

        apply_multi_reference_image_mode_to_workflow(
            wf, fields, "i2v_minimax_h3_uncen_int8_convrot.json"
        )

        self.assertEqual(wf["20"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertNotIn("audio_vae", wf["20"]["inputs"])
        self.assertNotIn("ref_image_size", wf["20"]["inputs"])
        self.assertNotIn("ref_images.ref_image_0", wf["20"]["inputs"])
        self.assertNotIn("10", wf)
        self.assertIn("4", wf)  # Generated native audio still needs the audio VAE decoder.
        self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_all_variants_allow_text_only_in_config(self):
        for path in sorted(CONFIG_DIR.glob("i2v_minimax_h3*.json")):
            with self.subTest(workflow=path.name):
                config = json.loads(path.read_text(encoding="utf-8"))
                field = next(
                    item for item in config["fields"]
                    if item.get("key", "").endswith(f"::{MULTI_REFERENCE_IMAGES_FIELD}")
                )
                if path.name == "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json":
                    self.assertEqual(field.get("min"), 0)
                    self.assertEqual(field.get("max"), 9)
                    self.assertIn("I2VA", field.get("hint", ""))
                    continue
                self.assertEqual(field.get("min"), 0)
                hint = field.get("hint", "")
                self.assertTrue(
                    "不上传参考素材时按纯文字生成" in hint
                    or "无参考素材时，请在模式中选择文生视频" in hint
                )

    def test_minimax_h3_all_variants_switch_to_official_text_node(self):
        for path in sorted(WORKFLOW_DIR.glob("i2v_minimax_h3*.json")):
            with self.subTest(workflow=path.name):
                wf = json.loads(path.read_text(encoding="utf-8"))
                if path.name == "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json":
                    fields = {f"6::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["t8-one.png"])}
                    apply_multi_reference_image_mode_to_workflow(wf, fields, path.name)
                    self.assertEqual(wf["6"]["class_type"], "MiniMaxH3AudioConditioningT8")
                    self.assertEqual(wf["6"]["inputs"]["first_frame"], ["39", 0])
                    self.assertEqual(wf["39"]["inputs"]["crop"], "center")
                    self.assertEqual(validate_api_prompt(wf), [])
                    continue
                fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": "[]"}
                apply_multi_reference_image_mode_to_workflow(wf, fields, path.name)
                self.assertEqual(wf["20"]["class_type"], "MiniMaxH3ImageToVideo")
                self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_accepts_one_reference_image(self):
        wf = _load_workflow("i2v_minimax_h3_uncen_int8_convrot.json")
        fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["h3-one.png"])}

        apply_multi_reference_image_mode_to_workflow(
            wf, fields, "i2v_minimax_h3_uncen_int8_convrot.json"
        )

        self.assertEqual(wf["10"]["inputs"]["image"], "h3-one.png")
        self.assertEqual(wf["20"]["inputs"]["ref_images.ref_image_0"], ["10", 0])
        self.assertNotIn("ref_images.ref_image_1", wf["20"]["inputs"])
        self.assertNotIn("102", wf)
        self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_wires_five_reference_images(self):
        workflow_path = ROOT / "data" / "workflows" / "DGX Spark" / "i2v_minimax_h3_uncen_int8_convrot.json"
        wf = json.loads(workflow_path.read_text(encoding="utf-8"))
        refs = [f"h3-{idx}.png" for idx in range(1, 6)]
        fields = {f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(refs)}

        apply_multi_reference_image_mode_to_workflow(
            wf, fields, "i2v_minimax_h3_uncen_int8_convrot.json"
        )

        self.assertEqual(wf["10"]["inputs"]["image"], "h3-1.png")
        h3_inputs = wf["20"]["inputs"]
        for index in range(5):
            self.assertIn(f"ref_images.ref_image_{index}", h3_inputs)
        for index in range(2, 6):
            self.assertEqual(wf[str(100 + index)]["inputs"]["image"], f"h3-{index}.png")

    def test_minimax_h3_wires_reference_video_soundtrack_and_standalone_audio(self):
        wf = _load_workflow("i2v_minimax_h3_uncen_int8_convrot.json")
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["image.png"]),
            f"20::{MINIMAX_H3_REFERENCE_VIDEO_FIELD}": "video.mp4",
            f"20::{MINIMAX_H3_REFERENCE_AUDIO_FIELD}": "music.wav",
        }

        apply_multi_reference_image_mode_to_workflow(
            wf, fields, "i2v_minimax_h3_uncen_int8_convrot.json"
        )

        self.assertEqual(wf["210"]["class_type"], "LoadVideo")
        self.assertEqual(wf["210"]["inputs"]["file"], "video.mp4")
        self.assertEqual(wf["211"]["class_type"], "GetVideoComponents")
        self.assertEqual(wf["211"]["inputs"]["video"], ["210", 0])
        self.assertEqual(wf["310"]["class_type"], "LoadAudio")
        self.assertEqual(wf["310"]["inputs"]["audio"], "music.wav")
        h3_inputs = wf["20"]["inputs"]
        self.assertEqual(h3_inputs["ref_videos.ref_video_0"], ["211", 0])
        self.assertEqual(h3_inputs["ref_video_audios.ref_video_audio_0"], ["211", 1])
        self.assertEqual(h3_inputs["ref_audios.ref_audio_0"], ["310", 0])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_accepts_video_without_reference_image(self):
        wf = _load_workflow("i2v_minimax_h3_uncen_int8_convrot.json")
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": "[]",
            f"20::{MINIMAX_H3_REFERENCE_VIDEO_FIELD}": "video-only.mp4",
        }

        apply_multi_reference_image_mode_to_workflow(
            wf, fields, "i2v_minimax_h3_uncen_int8_convrot.json"
        )

        self.assertNotIn("10", wf)
        self.assertNotIn("ref_images.ref_image_0", wf["20"]["inputs"])
        self.assertEqual(wf["20"]["inputs"]["ref_videos.ref_video_0"], ["211", 0])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_minimax_h3_rejects_audio_as_the_only_reference(self):
        wf = _load_workflow("i2v_minimax_h3_uncen_int8_convrot.json")
        fields = {
            f"20::{MULTI_REFERENCE_IMAGES_FIELD}": "[]",
            f"20::{MINIMAX_H3_REFERENCE_AUDIO_FIELD}": "audio-only.wav",
        }

        with self.assertRaisesRegex(ValueError, "参考音频不能单独使用"):
            apply_multi_reference_image_mode_to_workflow(
                wf, fields, "i2v_minimax_h3_uncen_int8_convrot.json"
            )

    def test_qwen_edit_plus_limits_multi_references_to_two_images(self):
        wf = _load_workflow("i2i-Qwen-Edit-v2511.json")
        fields = _multi_fields("41")

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i-Qwen-Edit-v2511.json")

        self.assertEqual(wf["41"]["inputs"]["image"], "a.png")
        self.assertEqual(wf["922"]["inputs"]["image"], "b.png")
        self.assertEqual(wf["170:151"]["inputs"]["image2"], ["932", 0])
        self.assertNotIn("image3", wf["170:151"]["inputs"])
        self.assertNotIn("image2", wf["44"]["inputs"])
        self.assertNotIn("923", wf)
        self.assertEqual(json.loads(fields[MULTI_REFERENCE_IMAGES_FIELD]), ["a.png", "b.png"])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_firered_connects_multi_references_to_positive_and_negative_encoders(self):
        wf = _load_workflow("i2i-FireRed-Edit-8step.json")
        fields = _multi_fields("143")

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i-FireRed-Edit-8step.json")

        self.assertEqual(wf["143"]["inputs"]["image"], "a.png")
        for node_id in ("117", "118"):
            self.assertEqual(wf[node_id]["inputs"]["image2"], ["922", 0])
            self.assertEqual(wf[node_id]["inputs"]["image3"], ["923", 0])
        self.assertEqual(wf["922"]["class_type"], "LoadImage")
        self.assertEqual(wf["923"]["class_type"], "LoadImage")
        self.assertNotIn("932", wf)
        self.assertNotIn("933", wf)
        self.assertEqual(wf["922"]["inputs"]["image"], "b.png")
        self.assertEqual(wf["923"]["inputs"]["image"], "c.png")
        self.assertEqual(validate_api_prompt(wf), [])

    def test_firered_single_reference_removes_legacy_multi_reference_nodes(self):
        wf = _load_workflow("i2i-FireRed-Edit-8step.json")
        wf["117"]["inputs"]["image2"] = ["922", 0]
        wf["118"]["inputs"]["image3"] = ["923", 0]
        wf["922"] = {"class_type": "LoadImage", "inputs": {"image": "old-2.png"}}
        wf["923"] = {"class_type": "LoadImage", "inputs": {"image": "old-3.png"}}
        wf["932"] = {"class_type": "FluxKontextImageScale", "inputs": {"image": ["922", 0]}}
        wf["933"] = {"class_type": "FluxKontextImageScale", "inputs": {"image": ["923", 0]}}
        fields = {"143::__image_reference_mode": "single"}

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i-FireRed-Edit-8step.json")

        for node_id in ("117", "118"):
            self.assertNotIn("image2", wf[node_id]["inputs"])
            self.assertNotIn("image3", wf[node_id]["inputs"])
        for node_id in ("922", "923", "932", "933"):
            self.assertNotIn(node_id, wf)
        self.assertEqual(validate_api_prompt(wf), [])

    def test_qwen_rapid_limits_multi_references_to_two_images(self):
        wf = _load_workflow("i2i-Qwen-Rapid.json")
        fields = _multi_fields("78")

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i-Qwen-Rapid.json")

        self.assertEqual(wf["78"]["inputs"]["image"], "a.png")
        self.assertEqual(wf["922"]["class_type"], "LoadImage")
        self.assertEqual(wf["922"]["inputs"]["image"], "b.png")
        self.assertEqual(wf["115:111"]["inputs"]["image2"], ["922", 0])
        self.assertNotIn("image3", wf["115:111"]["inputs"])
        self.assertNotIn("923", wf)
        self.assertNotIn("932", wf)
        self.assertEqual(json.loads(fields[MULTI_REFERENCE_IMAGES_FIELD]), ["a.png", "b.png"])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_qwen_image_21_variants_wire_two_ordered_references(self):
        names = (
            "i2i_qwen_image_21_bf16.json",
            "i2i_qwen_image_21_gguf.json",
            "i2i_qwen_image_21_viggle_turbo_bf16.json",
        )
        for name in names:
            with self.subTest(workflow=name):
                wf = _load_workflow(name)
                fields = _multi_fields("1")

                apply_multi_reference_image_mode_to_workflow(wf, fields, name)

                self.assertEqual(wf["1"]["inputs"]["image"], "a.png")
                self.assertEqual(wf["922"]["inputs"]["image"], "b.png")
                self.assertEqual(wf["5"]["inputs"]["images.image_1"], ["1", 0])
                self.assertEqual(wf["5"]["inputs"]["images.image_2"], ["922", 0])
                self.assertEqual(json.loads(fields[MULTI_REFERENCE_IMAGES_FIELD]), ["a.png", "b.png"])
                self.assertEqual(validate_api_prompt(wf), [])

    def test_qwen_image_21_single_mode_removes_second_reference(self):
        name = "i2i_qwen_image_21_bf16.json"
        wf = _load_workflow(name)
        wf["5"]["inputs"]["images.image_2"] = ["922", 0]
        wf["922"] = {"class_type": "LoadImage", "inputs": {"image": "old.png"}}
        fields = {f"1::{IMAGE_REFERENCE_MODE_FIELD}": "single"}

        apply_multi_reference_image_mode_to_workflow(wf, fields, name)

        self.assertNotIn("images.image_2", wf["5"]["inputs"])
        self.assertNotIn("922", wf)
        self.assertEqual(validate_api_prompt(wf), [])

    def test_flux2_chains_reference_latents_for_multi_reference_mode(self):
        wf = _load_workflow("i2i_flux2_dev_turbo_q4km.json")
        fields = _multi_fields("40")

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i_flux2_dev_turbo_q4km.json")

        self.assertEqual(wf["40"]["inputs"]["image"], "a.png")
        self.assertEqual(wf["140"]["inputs"]["image"], "b.png")
        self.assertEqual(wf["145"]["inputs"]["image"], "c.png")
        self.assertEqual(wf["143"]["inputs"]["conditioning"], ["44", 0])
        self.assertEqual(wf["148"]["inputs"]["conditioning"], ["143", 0])
        self.assertEqual(wf["22"]["inputs"]["conditioning"], ["148", 0])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_flux2_removes_stale_third_reference_nodes_when_only_two_images_are_used(self):
        wf = _load_workflow("i2i_flux2_dev_turbo_q4km.json")
        fields = {
            f"40::{IMAGE_REFERENCE_MODE_FIELD}": "multi",
            f"40::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["a.png", "b.png"]),
        }

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i_flux2_dev_turbo_q4km.json")

        self.assertEqual(wf["40"]["inputs"]["image"], "a.png")
        self.assertEqual(wf["140"]["inputs"]["image"], "b.png")
        self.assertEqual(wf["22"]["inputs"]["conditioning"], ["143", 0])
        for node_id in ("145", "146", "147", "148"):
            self.assertNotIn(node_id, wf)
        self.assertEqual(validate_api_prompt(wf), [])

    def test_krea2_ostris_edit_connects_multi_references_to_edit_encoders(self):
        wf = _load_workflow("i2i_krea2_ostris_detail_enhancer_test.json")
        fields = {
            f"106::{IMAGE_REFERENCE_MODE_FIELD}": "multi",
            f"106::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["a.png", "b.png", "c.png"]),
        }

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i_krea2_ostris_detail_enhancer_test.json")

        self.assertEqual(wf["106"]["inputs"]["image"], "a.png")
        self.assertEqual(wf["922"]["class_type"], "LoadImage")
        self.assertEqual(wf["923"]["class_type"], "LoadImage")
        self.assertEqual(wf["922"]["inputs"]["image"], "b.png")
        self.assertEqual(wf["923"]["inputs"]["image"], "c.png")
        for node_id in ("108", "109"):
            self.assertEqual(wf[node_id]["inputs"]["image2"], ["922", 0])
            self.assertEqual(wf[node_id]["inputs"]["image3"], ["923", 0])
        self.assertEqual(validate_api_prompt(wf), [])

    def test_ltx_msr_v2_maps_last_reference_to_background(self):
        wf = _load_workflow("i2v_ltx23_msr_test.json")
        refs = ["subject-1.png", "subject-2.png", "subject-3.png", "subject-4.png", "background.png"]
        fields = {
            f"320:286::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(refs),
        }

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2v_ltx23_msr_test.json")

        msr_inputs = wf["320:286"]["inputs"]
        for index, load_id in enumerate(("269", "270", "271", "273"), start=1):
            self.assertEqual(wf[load_id]["inputs"]["image"], refs[index - 1])
            self.assertEqual(msr_inputs[str(index)], [load_id, 0])
        self.assertEqual(wf["272"]["inputs"]["image"], "background.png")
        self.assertEqual(msr_inputs["background"], ["272", 0])
        self.assertEqual(msr_inputs["frame_count"], "65")
        self.assertEqual(wf["320:285"]["inputs"]["lora_name"], "ltx/LTX-2.3-Licon-MSR-V2.safetensors")
        self.assertEqual(validate_api_prompt(wf), [])

    def test_ltx_msr_v2_removes_unused_subject_slots(self):
        wf = _load_workflow("i2v_ltx23_msr_test.json")
        wf["320:301"]["inputs"]["value"] = 1
        fields = {
            f"320:286::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["subject.png", "background.png"]),
        }

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2v_ltx23_msr_test.json")

        self.assertEqual(wf["320:286"]["inputs"]["1"], ["269", 0])
        self.assertEqual(wf["320:286"]["inputs"]["background"], ["272", 0])
        for slot in ("2", "3", "4"):
            self.assertNotIn(slot, wf["320:286"]["inputs"])
        for node_id in ("270", "271", "273"):
            self.assertNotIn(node_id, wf)
        self.assertEqual(wf["320:286"]["inputs"]["frame_count"], "25")
        self.assertEqual(validate_api_prompt(wf), [])

    def test_ltx_msr_v2_requires_subject_and_background(self):
        wf = _load_workflow("i2v_ltx23_msr_test.json")
        fields = {
            f"320:286::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["only-subject.png"]),
        }

        with self.assertRaisesRegex(ValueError, "最后一张必须是背景图"):
            apply_multi_reference_image_mode_to_workflow(wf, fields, "i2v_ltx23_msr_test.json")

    def test_single_reference_mode_removes_extra_qwen_image_links(self):
        wf = _load_workflow("i2i-Qwen-Edit-v2511.json")
        wf = copy.deepcopy(wf)
        wf["170:151"]["inputs"]["image2"] = ["932", 0]
        fields = {f"41::{IMAGE_REFERENCE_MODE_FIELD}": "single"}

        apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i-Qwen-Edit-v2511.json")

        self.assertNotIn("image2", wf["170:151"]["inputs"])
        for node_id in ("922", "923", "932", "933"):
            self.assertNotIn(node_id, wf)
        self.assertEqual(validate_api_prompt(wf), [])

    def test_multi_reference_mode_requires_at_least_two_images(self):
        wf = _load_workflow("i2i_flux2_dev_turbo_q4km.json")
        fields = {
            f"40::{IMAGE_REFERENCE_MODE_FIELD}": "multi",
            f"40::{MULTI_REFERENCE_IMAGES_FIELD}": json.dumps(["only-one.png"]),
        }

        with self.assertRaises(ValueError):
            apply_multi_reference_image_mode_to_workflow(wf, fields, "i2i_flux2_dev_turbo_q4km.json")

    def test_supported_configs_expose_single_multi_switch_fields(self):
        expected = {
            "i2i-Qwen-Edit-v2511.json": ("41", 2),
            "i2i-FireRed-Edit-8step.json": ("143", 3),
            "i2i_flux2_dev_turbo_q4km.json": ("40", 3),
            "i2i-Qwen-Rapid.json": ("78", 2),
            "i2i-Qwen-Rapid-Q2.json": ("78", 2),
            "i2i-Qwen-Rapid-seedVR2-4k.json": ("78", 2),
            "i2i_krea2_ostris_detail_enhancer_test.json": ("106", 3),
            "i2i_qwen_image_21_bf16.json": ("1", 2),
            "i2i_qwen_image_21_gguf.json": ("1", 2),
            "i2i_qwen_image_21_viggle_turbo_bf16.json": ("1", 2),
        }
        for name, (primary, max_refs) in expected.items():
            with self.subTest(name=name):
                config = json.loads((CONFIG_DIR / name).read_text(encoding="utf-8"))
                fields = config.get("fields", [])
                keys = [item.get("key") for item in fields]
                self.assertIn(f"{primary}::{IMAGE_REFERENCE_MODE_FIELD}", keys)
                self.assertIn(f"{primary}::{MULTI_REFERENCE_IMAGES_FIELD}", keys)
                multi_field = next(item for item in fields if item.get("key") == f"{primary}::{MULTI_REFERENCE_IMAGES_FIELD}")
                self.assertEqual(multi_field.get("max"), max_refs)

    def test_ltx_msr_config_exposes_two_to_five_ordered_references(self):
        config = json.loads((CONFIG_DIR / "i2v_ltx23_msr_test.json").read_text(encoding="utf-8"))
        multi_field = next(item for item in config["fields"] if item.get("type") == "multi_image_refs")

        self.assertEqual(multi_field["min"], 2)
        self.assertEqual(multi_field["max"], 5)
        self.assertIn("最后一张固定作为背景图", multi_field["hint"])
        self.assertFalse(any(item.get("type") == "image" for item in config["fields"]))
