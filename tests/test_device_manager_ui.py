from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DeviceManagerUiContractTests(unittest.TestCase):
    def test_device_and_provider_lists_share_one_scroll_container(self):
        html = (ROOT / "static/index.html").read_text(encoding="utf-8")
        css = (ROOT / "static/css/style.css").read_text()
        scroll_start = html.index('id="accessPointListContainer"')
        scroll_end = html.index('</div>\n      <div id="deviceToast"', scroll_start)
        scroll_markup = html[scroll_start:scroll_end]
        self.assertIn('id="deviceAccessPointSection"', scroll_markup)
        self.assertIn('id="providerAccessPointSection"', scroll_markup)
        self.assertIn('id="deviceListContainer"', scroll_markup)
        self.assertIn('id="providerListContainer"', scroll_markup)
        unified_rule = re.search(r"\.access-point-scroll\s*\{[^}]+\}", css, re.S)
        self.assertIsNotNone(unified_rule)
        self.assertIn("overflow-y: auto", unified_rule.group(0))
        self.assertIn("overflow-x: hidden", unified_rule.group(0))
        for selector in ("#deviceListContainer", ".provider-list"):
            rule = re.search(re.escape(selector) + r"\s*\{[^}]+\}", css, re.S)
            self.assertIsNotNone(rule)
            self.assertNotIn("overflow-y: auto", rule.group(0))
            self.assertNotIn("flex: 1", rule.group(0))

    def test_cards_use_compact_density_and_provider_capabilities_use_two_columns(self):
        css = (ROOT / "static/css/style.css").read_text()
        self.assertIn("#deviceMgr .device-instance-row", css)
        self.assertIn("min-height: 34px", css)
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", css)
        self.assertIn("min-height: 50px", css)

    def test_access_point_tabs_hide_whole_sections(self):
        css = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
        nodes_js = (ROOT / "static/js/modules/nodes.js").read_text(encoding="utf-8")
        self.assertIn(".access-point-section[hidden] { display: none !important; }", css)
        self.assertIn("deviceSection.hidden = _accessPointTab === 'api';", nodes_js)
        self.assertIn("providerSection.hidden = _accessPointTab === 'device';", nodes_js)
        self.assertIn("devicePane.dataset.accessPointTab = _accessPointTab;", nodes_js)

    def test_instance_labels_match_product_resource_zones(self):
        nodes_js = (ROOT / "static/js/modules/nodes.js").read_text(encoding="utf-8")
        self.assertIn("var PRODUCT_INSTANCE_NAMES = { A: 'P1', B: 'P2', H3: 'V' };", nodes_js)
        self.assertIn("_instanceDisplayName(inst)", nodes_js)


if __name__ == "__main__":
    unittest.main()
