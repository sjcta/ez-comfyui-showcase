import asyncio
import unittest

from modules.instance_picker import pick_best_instance, strict_preferred_instance_name


def _instances(
    include_bernini=False,
    include_h3=False,
    include_ltx25=False,
    include_h3_addguide=False,
):
    instances = [
        {"name": "A", "url": "http://127.0.0.1:8190", "sort_order": 1},
        {"name": "B", "url": "http://127.0.0.1:8189", "sort_order": 2},
    ]
    if include_bernini:
        instances.append({"name": "Bernini", "url": "http://127.0.0.1:8192", "sort_order": 3})
    if include_h3:
        instances.append({"name": "H3", "url": "http://127.0.0.1:8193", "sort_order": 4})
    if include_ltx25:
        instances.append({"name": "LTX25", "url": "http://127.0.0.1:8194", "sort_order": 5})
    if include_h3_addguide:
        instances.append({"name": "H3AddGuide", "url": "http://127.0.0.1:8196", "sort_order": 6})
    return instances


class InstancePickerTest(unittest.TestCase):
    def _pick(
        self,
        workflow,
        loads=None,
        groups=None,
        include_bernini=False,
        include_h3=False,
        include_ltx25=False,
        include_h3_addguide=False,
    ):
        loads = loads or {}
        groups = groups or {}
        return asyncio.run(
            pick_best_instance(
                instances=_instances(
                    include_bernini=include_bernini,
                    include_h3=include_h3,
                    include_ltx25=include_ltx25,
                    include_h3_addguide=include_h3_addguide,
                ),
                workflow_name=workflow,
                queue_size_getter=lambda inst: loads.get(inst["name"], 0),
                group_getter=lambda name: groups.get(name, ""),
            )
        )

    def test_i2i_prefers_b_when_instances_are_idle(self):
        picked = self._pick("i2i-FireRed-Edit-1.1.json")
        self.assertEqual(picked["name"], "B")

    def test_i2i_stays_on_b_even_when_b_has_queue_to_keep_lane_stable(self):
        picked = self._pick("i2i-FireRed-Edit-1.1.json", {"B": 1})
        self.assertEqual(picked["name"], "B")

    def test_i2i_keeps_b_even_when_b_queue_is_deeper(self):
        picked = self._pick("i2i-FireRed-Edit-1.1.json", {"B": 2})
        self.assertEqual(picked["name"], "B")

    def test_t2i_prefers_a_when_instances_are_idle(self):
        picked = self._pick("t2i-nunchaku.json")
        self.assertEqual(picked["name"], "A")

    def test_legacy_metadata_t2i_aliases_route_to_a(self):
        for workflow in (
            "Flux2-Klein-Realistic.json",
            "ideogram4_uncen_test.json",
            "character_card_multi_model_text.json",
            "character_card_fast_3shot_text.json",
        ):
            with self.subTest(workflow=workflow):
                self.assertEqual(strict_preferred_instance_name(workflow), "A")
                picked = self._pick(workflow, {"A": 1, "B": 0})
                self.assertEqual(picked["name"], "A")

    def test_legacy_i2i_alias_still_routes_to_b(self):
        for workflow in (
            "i2i-Flux2-Klein-Realistic.json",
            "character_card_multi_model_image.json",
            "character_card_fast_3shot_image.json",
        ):
            with self.subTest(workflow=workflow):
                self.assertEqual(strict_preferred_instance_name(workflow), "B")
                self.assertEqual(self._pick(workflow, {"A": 0, "B": 1})["name"], "B")

    def test_t2i_keeps_a_even_when_a_has_queue(self):
        picked = self._pick("t2i-nunchaku.json", {"A": 1, "B": 0})
        self.assertEqual(picked["name"], "A")

    def test_upscale_prefers_a(self):
        picked = self._pick("SeedVR2_upscale_4k.json", {"A": 1, "B": 0})
        self.assertEqual(picked["name"], "A")

    def test_strict_preferred_instance_keeps_retry_on_i2i_lane(self):
        self.assertEqual(strict_preferred_instance_name("i2i-FireRed-Edit-8step.json"), "B")

    def test_strict_preferred_instance_keeps_retry_on_t2i_lane(self):
        self.assertEqual(strict_preferred_instance_name("t2i-z-image.json"), "A")

    def test_bernini_routes_to_dedicated_instance(self):
        picked = self._pick("t2i_bernini_fp8.json", include_bernini=True)
        self.assertEqual(picked["name"], "Bernini")
        self.assertEqual(strict_preferred_instance_name("t2i_bernini_fp8.json"), "Bernini")

    def test_minimax_h3_routes_to_dedicated_instance(self):
        picked = self._pick("i2v_minimax_h3_uncen_int8_convrot.json", include_h3=True)
        self.assertEqual(picked["name"], "H3")
        self.assertEqual(strict_preferred_instance_name("i2v_minimax_h3_uncen_int8_convrot.json"), "H3")

    def test_fasth3_routes_to_dedicated_instance(self):
        instances = [
            {"name": "FastH3VSA", "url": "http://127.0.0.1:8198", "sort_order": 3},
            {"name": "FastH3", "url": "http://127.0.0.1:8197", "sort_order": 4},
        ]
        picked = asyncio.run(
            pick_best_instance(
                instances,
                workflow_name="mmx-h3-fasth3-preview-v1.json",
                health_check=lambda _inst: True,
            )
        )
        self.assertEqual(picked["name"], "FastH3")
        self.assertEqual(
            strict_preferred_instance_name("mmx-h3-fasth3-preview-v1.json"),
            "FastH3",
        )

    def test_fasth3_v2_requires_its_native_vsa_lane(self):
        workflow = "mmx-h3-fasth3-v2-8step.json"
        legacy = [{"name": "FastH3VSA", "url": "http://127.0.0.1:8198"}]
        v2 = {"name": "FastH3V2", "url": "http://127.0.0.1:8201"}
        self.assertEqual(strict_preferred_instance_name(workflow), "FastH3V2")
        picked = asyncio.run(pick_best_instance(legacy + [v2], workflow_name=workflow))
        self.assertEqual(picked["name"], "FastH3V2")
        with self.assertRaises(RuntimeError):
            asyncio.run(pick_best_instance(legacy, workflow_name=workflow))

    def test_vsa_fasth3_card_uses_its_dedicated_lane(self):
        instances = [
            {"name": "FastH3VSA", "url": "http://127.0.0.1:8198", "sort_order": 3},
            {"name": "FastH3", "url": "http://127.0.0.1:8197", "sort_order": 4},
        ]
        picked = asyncio.run(
            pick_best_instance(
                instances,
                workflow_name="mmx-h3-fasth3-vsa-sol-ez-4step.json",
                health_check=lambda _inst: True,
            )
        )
        self.assertEqual(picked["name"], "FastH3VSA")
        self.assertEqual(
            strict_preferred_instance_name("mmx-h3-fasth3-vsa-sol-ez-4step.json"),
            "FastH3VSA",
        )
        for workflow in (
            "mmx-h3-fasth3-vsa-sol-t8-4step-exp.json",
            "mmx-h3-fasth3-vsa-soloff-ez-4step-test.json",
            "mmx-h3-fasth3-vsa-kijai-ex3-realism-ez-8step-test.json",
            "mmx-h3-fasth3-vsa-kijai-ex1-turbo-realism-8step-test.json",
        ):
            with self.subTest(workflow=workflow):
                self.assertEqual(strict_preferred_instance_name(workflow), "FastH3VSA")

    def test_triple_acceleration_h3_routes_to_dedicated_instance(self):
        picked = self._pick("mmx_h3_triple_accel_tir2v.json", include_h3=True)
        self.assertEqual(picked["name"], "H3")
        self.assertEqual(strict_preferred_instance_name("mmx_h3_triple_accel_tir2v.json"), "H3")

    def test_addguide_h3_routes_to_official_main_instance(self):
        for workflow in (
            "mmx-h3-add-T8-fl2va-ref2va-lora-8step.json",
            "mmx-h3-add-ez-fl2va-ref2va-lora-4step.json",
            "mmx-h3-add-ez-fl2va-ref2va-lora-8step.json",
            "mmx-h3-add-ez-fl2va-ref2va-ess-20step.json",
            "mmx-h3-add-ez-hybrid-ess-20step.json",
            "mmx-h3-add-ez-hybrid-lora-8step.json",
            "mmx-h3-add-ez-hybrid-lora-4step.json",
        ):
            with self.subTest(workflow=workflow):
                picked = self._pick(workflow, include_h3_addguide=True)
                self.assertEqual(picked["name"], "H3AddGuide")
                self.assertEqual(
                    strict_preferred_instance_name(workflow),
                    "H3AddGuide",
                )

    def test_strict_addguide_h3_does_not_fallback_to_old_h3(self):
        with self.assertRaisesRegex(RuntimeError, "Required instance H3AddGuide"):
            self._pick(
                "mmx-h3-add-ez-fl2va-ref2va-lora-4step.json",
                include_h3=True,
            )

    def test_strict_h3_does_not_fallback_to_a_or_b(self):
        with self.assertRaisesRegex(RuntimeError, "Required instance H3"):
            self._pick("mmx_h3_triple_accel_tir2v.json")

    def test_ltx25_routes_to_dedicated_v032_lane(self):
        picked = self._pick("t2v_ltx25_distilled_nvfp4.json", include_ltx25=True)
        self.assertEqual(picked["name"], "LTX25")
        self.assertEqual(strict_preferred_instance_name("t2v_ltx25_distilled_nvfp4.json"), "LTX25")

    def test_strict_ltx25_does_not_fallback_to_a_or_b(self):
        with self.assertRaisesRegex(RuntimeError, "Required instance LTX25"):
            self._pick("t2v_ltx25_distilled_nvfp4.json")

    def test_matching_loaded_group_can_break_tie(self):
        picked = self._pick(
            "other-nunchaku.json",
            {"A": 1, "B": 1},
            {"B": "nunchaku"},
        )
        self.assertEqual(picked["name"], "B")

    def test_flux2_klein_t2i_and_i2i_share_model_group(self):
        picked = self._pick(
            "i2i_flux2_klein.json",
            {"A": 0, "B": 0},
            {"A": "flux2-klein"},
        )

        self.assertEqual(picked["name"], "B")

    def test_flux2_dev_variants_share_model_group(self):
        picked = self._pick(
            "t2i_flux2_dev_q6k.json",
            {"A": 0, "B": 0},
            {"B": "flux2-dev"},
        )

        self.assertEqual(picked["name"], "A")

    def test_fixed_i2i_lane_wins_over_loaded_t2i_model_on_a(self):
        picked = self._pick(
            "i2i-Qwen-Edit-v2511.json",
            {"A": 0, "B": 0},
            {"A": "i2i-qwen"},
        )
        self.assertEqual(picked["name"], "B")

    def test_fixed_t2i_lane_wins_over_loaded_t2i_model_on_b(self):
        picked = self._pick(
            "t2i-z-image-turbo.json",
            {"A": 0, "B": 0},
            {"B": "z-image-turbo"},
        )
        self.assertEqual(picked["name"], "A")

    def test_fixed_lane_does_not_fallback_to_other_instance(self):
        with self.assertRaisesRegex(RuntimeError, "Required instance B"):
            asyncio.run(
                pick_best_instance(
                    instances=[{"name": "A", "url": "http://a"}],
                    workflow_name="i2i-FireRed-Edit-8step.json",
                )
            )


if __name__ == "__main__":
    unittest.main()
