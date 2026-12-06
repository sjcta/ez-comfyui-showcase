import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"
REGISTRY_PATH = ROOT / "data" / "character_card" / "model_adapters.json"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def is_link(value, workflow):
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], str)
        and value[0] in workflow
        and isinstance(value[1], int)
    )


class CharacterCardWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text_name = "character_card_multi_model_text.json"
        self.image_name = "character_card_multi_model_image.json"
        self.text = load_json(WORKFLOW_DIR / self.text_name)
        self.image = load_json(WORKFLOW_DIR / self.image_name)
        self.text_config = load_json(CONFIG_DIR / self.text_name)
        self.image_config = load_json(CONFIG_DIR / self.image_name)
        self.fast_text = load_json(WORKFLOW_DIR / "character_card_fast_3shot_text.json")
        self.fast_image = load_json(WORKFLOW_DIR / "character_card_fast_3shot_image.json")

    def test_every_link_targets_an_existing_node(self):
        for workflow in (self.text, self.image):
            for node in workflow.values():
                for value in node.get("inputs", {}).values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        self.assertTrue(is_link(value, workflow), value)

    def test_only_final_character_card_is_saved(self):
        for workflow in (self.text, self.image):
            save_nodes = [node for node in workflow.values() if node["class_type"] == "SaveImage"]
            self.assertEqual(len(save_nodes), 1)
            source_id = save_nodes[0]["inputs"]["images"][0]
            self.assertEqual(workflow[source_id]["class_type"], "SeedVR2VideoUpscaler")
            upscaler = workflow[source_id]
            composer_id = upscaler["inputs"]["image"][0]
            self.assertEqual(workflow[composer_id]["class_type"], "EZ_CharacterCardComposer")

    def test_character_card_title_is_runtime_generated_by_default(self):
        for workflow in (self.text, self.image):
            composer = next(node for node in workflow.values() if node["class_type"] == "EZ_CharacterCardComposer")
            self.assertEqual(composer["inputs"]["title"], "")
        for config in (self.text_config, self.image_config):
            title_field = next(field for field in config["fields"] if field["key"].endswith("::title"))
            self.assertIn("留空自动生成", title_field["label"])

    def test_composer_receives_all_ten_named_images(self):
        for workflow in (self.text, self.image):
            composer = next(node for node in workflow.values() if node["class_type"] == "EZ_CharacterCardComposer")
            for key in ("hero", "body_45", "body_90", "face_front", "face_45", "face_90", "prop_1", "prop_2", "prop_3", "prop_4"):
                self.assertTrue(is_link(composer["inputs"][key], workflow), key)

    def test_model_switches_are_lazy_adapter_boundaries(self):
        for workflow in (self.text, self.image):
            selectors = [node for node in workflow.values() if node["class_type"] == "EZ_CharacterModelSelector"]
            switches = [node for node in workflow.values() if node["class_type"] == "EZ_CharacterLazyImageSwitch"]
            self.assertEqual(len(selectors), 1)
            self.assertGreaterEqual(len(switches), 9)
            self.assertTrue(all("model_family" in node["inputs"] for node in switches))

    def test_text_and_image_modes_expose_truthful_model_options(self):
        def field(config, suffix):
            return next(item for item in config["fields"] if item["key"].endswith(suffix))

        text_models = field(self.text_config, "::model_family")["options"]
        image_models = field(self.image_config, "::model_family")["options"]
        self.assertEqual(text_models, image_models)
        self.assertEqual(text_models, ["Qwen Image Edit 2511"])
        self.assertEqual(image_models, ["Qwen Image Edit 2511"])
        self.assertNotIn("SD1.5 FaceID + OpenPose", text_models)
        self.assertEqual(field(self.text_config, "::prompt")["zone"], "user_input")
        self.assertEqual(field(self.image_config, "::image")["type"], "image")

    def test_text_mode_separates_hero_model_from_consistency_engine(self):
        hero_field = next(item for item in self.text_config["fields"] if item["key"].endswith("::hero_model"))
        self.assertEqual(
            hero_field["options"],
            [
                "Qwen Image 2512",
                "Flux2 Klein 9B",
                "Flux2 Dev Turbo Q4_K_M",
                "Flux2 Dev Q5_K_M",
                "Flux2 Dev Q6_K",
                "Boogu-Image Base NVFP4",
                "Boogu-Image Turbo NVFP4",
                "Krea2 Base FP8 Scaled",
                "Krea2 Turbo MXFP8",
                "ERNIE-Image",
                "ERNIE-Image Turbo",
                "Z-Image Turbo NVFP4",
                "Z-Image Engineer V6 NVFP4",
                "Ideogram4 NVFP4",
                "Bernini-R Q4_K_M",
            ],
        )
        self.assertEqual(hero_field["label"], "Hero 生成模型")

    def test_all_current_t2i_hero_branches_are_lazy_and_seedvr2_is_last(self):
        expected_keys = {
            "qwen", "flux2_klein", "flux2_dev_q4", "flux2_dev_q5", "flux2_dev_q6",
            "boogu_base", "boogu_turbo", "krea2_base", "krea2_turbo", "ernie", "ernie_turbo",
            "z_image", "z_image_engineer", "ideogram4", "bernini",
        }
        for workflow in (self.text,):
            switch = next(node for node in workflow.values() if node["class_type"] == "EZ_CharacterLazyHeroSwitch")
            self.assertEqual(set(switch["inputs"]) - {"hero_model"}, expected_keys)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "SeedVR2VideoUpscaler"]), 1)
            save = next(node for node in workflow.values() if node["class_type"] == "SaveImage")
            upscaler_id = save["inputs"]["images"][0]
            self.assertEqual(workflow[upscaler_id]["class_type"], "SeedVR2VideoUpscaler")
            self.assertEqual(workflow[upscaler_id]["inputs"]["resolution"], 4096)

    def test_qwen_branch_uses_three_detail_views_and_a_prop_grid(self):
        for workflow in (self.text, self.image):
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterPoseTemplates"]), 0)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterStripSplitter"]), 0)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterFourStripSplitter"]), 0)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterFourGridSplitter"]), 0)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterQwenAnglePromptBuilder"]), 1)
            angle_loras = [
                node for node in workflow.values()
                if node["class_type"] == "LoraLoaderModelOnly"
                and node["inputs"].get("lora_name") == "Qwen-Image-Edit-2511-Multiple-Angles-LoRA.safetensors"
            ]
            self.assertEqual(len(angle_loras), 1)
            view_samplers = [
                node for node in workflow.values()
                if node["class_type"] == "KSampler" and node["_meta"]["title"].startswith("Qwen body_")
                or node["class_type"] == "KSampler" and node["_meta"]["title"].startswith("Qwen face_")
            ]
            self.assertEqual(len(view_samplers), 5)

    def test_qwen_face_views_use_matching_body_references(self):
        for workflow in (self.text, self.image):
            by_title = {node["_meta"]["title"]: (node_id, node) for node_id, node in workflow.items()}
            for face_title, body_title in {
                "Qwen face_45 angle conditioning": "Qwen body_45",
                "Qwen face_90 angle conditioning": "Qwen body_90",
            }.items():
                _, face_node = by_title[face_title]
                body_id, _ = by_title[body_title]
                primary = workflow[face_node["inputs"]["image1"][0]]
                self.assertEqual(primary["class_type"], "FluxKontextImageScale", face_title)
                crop = workflow[primary["inputs"]["image"][0]]
                self.assertEqual(crop["class_type"], "ImageCrop", face_title)
                self.assertEqual(crop["inputs"]["image"][0], body_id, face_title)
                self.assertEqual(crop["inputs"]["width"], 576)
                self.assertEqual(crop["inputs"]["height"], 768)
                auxiliary = workflow[face_node["inputs"]["image2"][0]]
                self.assertEqual(auxiliary["class_type"], "FluxKontextImageScale")
                self.assertEqual(auxiliary["_meta"]["title"], "Normalize Qwen identity reference")

            _, face_front = by_title["Qwen face_front angle conditioning"]
            front_primary = workflow[face_front["inputs"]["image1"][0]]
            front_crop = workflow[front_primary["inputs"]["image"][0]]
            self.assertEqual(front_primary["class_type"], "FluxKontextImageScale")
            self.assertEqual(front_crop["class_type"], "ImageCrop")
            front_source = workflow[front_crop["inputs"]["image"][0]]
            self.assertEqual(front_source["class_type"], "FluxKontextImageScale")
            self.assertEqual(front_source["_meta"]["title"], "Normalize Qwen identity reference")
            self.assertEqual(auxiliary["class_type"], "FluxKontextImageScale")
            self.assertEqual(auxiliary["_meta"]["title"], "Normalize Qwen identity reference")

    def test_qwen_detail_generation_order_matches_final_card(self):
        expected = [
            "Qwen face_front sampler",
            "Qwen face_45 sampler",
            "Qwen face_90 sampler",
        ]
        for workflow in (self.text, self.image):
            actual = [
                node["_meta"]["title"]
                for node in workflow.values()
                if node["class_type"] == "KSampler"
                and node["_meta"]["title"].startswith("Qwen face_")
            ]
            self.assertEqual(actual, expected)

    def test_qwen_prop_grid_is_split_into_four_detail_slots(self):
        for workflow in (self.text, self.image):
            prop_crops = [node for node in workflow.values() if node["class_type"] == "ImageCrop" and "prop detail grid" in node["_meta"]["title"]]
            self.assertEqual(len(prop_crops), 4)
            prop_switches = [node for node in workflow.values() if node["_meta"]["title"].startswith("Select prop_")]
            self.assertEqual(len(prop_switches), 4)
            self.assertEqual({node["inputs"]["qwen"][0] for node in prop_switches}, {next(node_id for node_id, item in workflow.items() if item is crop) for crop in prop_crops})

    def test_prop_sampler_uses_dedicated_non_character_negative_conditioning(self):
        for workflow in (self.text, self.image, self.fast_text, self.fast_image):
            prop_samplers = [
                node for node in workflow.values()
                if node["class_type"] in {"KSampler", "SamplerCustom"}
                and "prop" in node["_meta"]["title"].lower()
            ]
            self.assertEqual(len(prop_samplers), 1)
            negative_id = prop_samplers[0]["inputs"]["negative"][0]
            negative_node = workflow[negative_id]
            self.assertIn("prop-only negative", negative_node["_meta"]["title"].lower())

    def test_prompt_builder_prop_negative_output_is_connected(self):
        for workflow in (self.text, self.image, self.fast_text, self.fast_image):
            prompt_id = next(node_id for node_id, node in workflow.items() if node["class_type"] == "EZ_CharacterCardPromptBuilder")
            output_indexes = {
                value[1]
                for node in workflow.values()
                for value in node.get("inputs", {}).values()
                if is_link(value, workflow) and value[0] == prompt_id
            }
            self.assertIn(15, output_indexes)

    def test_geometry_gate_is_strict_and_precedes_composer(self):
        for workflow in (self.text, self.image):
            gate_id, gate = next(
                (node_id, node) for node_id, node in workflow.items()
                if node["class_type"] == "EZ_CharacterGeometryGate"
            )
            self.assertIs(gate["inputs"]["strict"], True)
            composer = next(node for node in workflow.values() if node["class_type"] == "EZ_CharacterCardComposer")
            self.assertTrue(all(composer["inputs"][key][0] == gate_id for key in (
                "hero", "body_45", "body_90", "face_front", "face_45", "face_90", "prop_1", "prop_2", "prop_3", "prop_4"
            )))

    def test_body_and_head_canvases_use_exact_required_ratios(self):
        for workflow in (self.text, self.image):
            body_canvases = [
                node for node in workflow.values()
                if node["class_type"] == "EmptySD3LatentImage"
                and node.get("inputs", {}).get("width") == 576
                and node.get("inputs", {}).get("height") == 1024
                and node["_meta"]["title"].startswith("Qwen ")
            ]
            face_canvases = [
                node for node in workflow.values()
                if node["class_type"] == "EmptySD3LatentImage"
                and node.get("inputs", {}).get("width") == 768
                and node.get("inputs", {}).get("height") == 1024
                and node["_meta"]["title"].startswith("Qwen face_")
            ]
            self.assertEqual(len(body_canvases), 3 if workflow is self.text else 2)
            self.assertEqual(len(face_canvases), 3)
            prop_canvases = [
                node for node in workflow.values()
                if node["class_type"] == "EmptySD3LatentImage"
                and node.get("inputs", {}).get("width") == 1536
                and node.get("inputs", {}).get("height") == 2048
                and node["_meta"]["title"].startswith("Qwen ")
            ]
            self.assertEqual(len(prop_canvases), 1)

    def test_registry_separates_hero_models_and_consistency_engines(self):
        registry = load_json(REGISTRY_PATH)
        self.assertEqual(registry["architecture"], "hero_model_plus_consistency_engine")
        heroes = {item["id"]: item for item in registry["hero_models"]}
        engines = {item["id"]: item for item in registry["consistency_engines"]}
        excluded = {item["id"]: item for item in registry["not_exposed_in_v2"]}
        self.assertEqual(
            set(heroes),
            {
                "qwen_2512", "flux2_klein", "flux2_dev_q4", "flux2_dev_q5", "flux2_dev_q6",
                "boogu_base_nvfp4", "boogu_turbo_nvfp4", "krea2_base_fp8", "krea2_turbo_mxfp8",
                "ernie", "ernie_turbo", "z_image_nvfp4", "z_image_engineer_v6",
                "ideogram4_nvfp4", "bernini_r_q4km",
            },
        )
        self.assertIn("Hero", engines["qwen"]["identity_lock"])
        self.assertIn("OpenPose strip", engines["firered"]["pose_control"])
        self.assertIn("sd15_faceid", excluded)
        self.assertIn("quality", excluded["sd15_faceid"]["reason"])
        self.assertIn("nunchaku_z_image", excluded)

    def test_fast_workflows_use_the_same_three_view_and_prop_template(self):
        for workflow in (self.fast_text, self.fast_image):
            for node in workflow.values():
                for value in node.get("inputs", {}).values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        self.assertTrue(is_link(value, workflow), value)
            self.assertEqual(
                len([node for node in workflow.values() if node["class_type"] == "KSampler"]),
                3,
            )
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterPoseTemplates"]), 0)
            self.assertEqual(
                len([node for node in workflow.values() if node["class_type"] == "StringConcatenate"]),
                3,
            )
            for node in workflow.values():
                for value in node.get("inputs", {}).values():
                    if isinstance(value, list) and len(value) == 2 and value[0] == "1":
                        self.assertLessEqual(value[1], 15, value)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "EZ_CharacterFourGridSplitter"]), 0)
            self.assertEqual(len([node for node in workflow.values() if node["class_type"] == "ImageCrop" and "prop grid crop cell" in node["_meta"]["title"]]), 4)
            body_strip = [
                node for node in workflow.values()
                if node["class_type"] == "EmptySD3LatentImage"
                and node["inputs"].get("width") == 1728
                and node["inputs"].get("height") == 1024
            ]
            face_strip = [
                node for node in workflow.values()
                if node["class_type"] == "EmptySD3LatentImage"
                and node["inputs"].get("width") == 2304
                and node["inputs"].get("height") == 1024
            ]
            prop_grid = [
                node for node in workflow.values()
                if node["class_type"] == "EmptySD3LatentImage"
                and node["inputs"].get("width") == 1536
                and node["inputs"].get("height") == 2048
            ]
            self.assertEqual(len(body_strip), 1)
            self.assertEqual(len(face_strip), 1)
            self.assertEqual(len(prop_grid), 1)
            composer = next(node for node in workflow.values() if node["class_type"] == "EZ_CharacterCardComposer")
            layout = json.loads(composer["inputs"]["layout_json"])
            self.assertEqual((layout["canvas"]["width"], layout["canvas"]["height"]), (4096, 5900))
            self.assertTrue(layout["canvas"]["auto_height"])
            body_slots = [slot for slot in layout["slots"] if slot["name"] in {"hero", "body_45", "body_90"}]
            self.assertEqual(len(body_slots), 3)
            self.assertTrue(all(slot["w"] * 16 == slot["h"] * 9 for slot in body_slots))


if __name__ == "__main__":
    unittest.main()
