from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class StatusUiContractTests(unittest.TestCase):
    def test_vram_status_filters_raw_ssh_errors(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()

        self.assertIn("function _safeVramMessage", status_js)
        self.assertIn("connection\\s+closed", status_js)
        self.assertIn("port\\s+\\d+", status_js)
        self.assertIn("VRAM 暂不可用", status_js)
        self.assertIn("_safeVramMessage(gpu)", status_js)
        self.assertNotIn("gpu && gpu.message ? gpu.message", status_js)

    def test_statusbar_vram_gap_is_compact(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn(".sb-vram { display: flex; align-items: center; gap: 5px;", css)
        self.assertIn(".sb-vram-track { flex: 0 1 250px; width: 250px;", css)

    def test_statusbar_has_no_vram_meteor_effect(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertNotIn(".statusbar::after", css)
        self.assertNotIn("statusbarFlow", css)
        self.assertNotIn("--status-flow", css)

    def test_mobile_statusbar_keeps_service_button_beside_vram(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn(".statusbar { display: grid; grid-template-columns: minmax(118px, 45vw) minmax(154px, 1fr); align-items: center;", css)
        self.assertIn(".sb-vram { display: grid; width: 100%;", css)
        self.assertIn("grid-template-columns: 31px minmax(72px, 1fr);", css)
        self.assertIn("grid-template-areas: \"label track\" \"text text\";", css)
        self.assertIn(".sb-vram-label { grid-area: label; width: 31px;", css)
        self.assertIn(".sb-vram-text { grid-area: text; white-space: nowrap; overflow: visible;", css)
        self.assertIn(".sb-services { grid-column: 2; justify-self: end; align-self: center; width: auto; max-width: 100%; min-width: 0;", css)
        self.assertIn(".svc-label { display: none; }", css)
        self.assertIn(".svc-btn { width: fit-content; max-width: 100%; min-width: 0;", css)
        self.assertIn(".svc-btn.running { min-width: 0; width: fit-content; max-width: 100%;", css)
        self.assertIn(".svc-state { min-width: 0; max-width: none; overflow: visible;", css)
        self.assertIn(".svc-state .svc-inst-dot { width: 7px; height: 7px; flex-basis: 7px; }", css)
        self.assertIn(".svc-btn.running .svc-state { max-width: none; overflow: visible; text-overflow: clip; white-space: nowrap; }", css)

    def test_mobile_toast_starts_below_statusbar(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn(".toast-container {\n    top: 96px;", css)
        self.assertIn(".toast-container.has-prompt-result-active {\n    top: 96px;", css)
        self.assertIn("@keyframes toastInMobile", css)
        self.assertIn("animation: toastInMobile .25s ease, toastOut .4s ease 3.6s forwards;", css)
        self.assertNotIn("top: 83px", css)

    def test_standard_toasts_do_not_block_gallery_actions(self):
        css = (ROOT / "static/css/style.css").read_text()

        toast_block = css[css.index(".toast {") : css.index(".toast::before")]
        self.assertIn("pointer-events: none;", toast_block)
        self.assertIn(".toast-close {\n  pointer-events: auto;\n}", css)
        self.assertIn(".prompt-result-toast {\n  pointer-events: auto;", css)
        self.assertIn(".toast.is-persistent {\n  pointer-events: auto;", css)

    def test_status_poll_sends_current_device_target(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()

        self.assertIn("new URLSearchParams()", status_js)
        self.assertIn("target_node_id", status_js)
        self.assertIn("target_instance", status_js)

    def test_service_button_keeps_state_text_compact(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("const pendingInst = (target && (target.queue_pending || 0) > 0)", status_js)
        self.assertIn("|| runningInst || pendingInst", status_js)
        self.assertIn("function _setComfyStateText", status_js)
        self.assertIn("_setComfyStateText(comfyState, stateText, stateHtml)", status_js)
        self.assertIn("function _sortInstancesForDisplay", status_js)
        self.assertIn("function _instanceSummaryText", status_js)
        self.assertIn("meta = { text: name + ': off', stateText: '关闭', cls: 'off' }", status_js)
        self.assertNotIn("prompt_aux", status_js)
        self.assertNotIn("PROMPT' ? 'P'", status_js)
        self.assertIn("meta.indicator = 'busy'", status_js)
        self.assertIn("meta.indicator = 'resident'", status_js)
        self.assertIn("meta.indicator = 'standby'", status_js)
        self.assertIn("svc-inst-dot", status_js)
        self.assertIn(".svc-state .svc-inst.resident .svc-inst-dot { background: var(--green);", css)
        self.assertIn(".svc-state .svc-inst.standby .svc-inst-dot { background: var(--yellow);", css)
        self.assertIn(".svc-state .svc-inst.busy .svc-inst-dot { background: var(--red);", css)
        self.assertIn("@property --resource-dot-opacity", css)
        self.assertIn("animation: resourceBusyPulse 1s ease-in-out infinite;", css)
        self.assertIn("opacity: var(--resource-dot-opacity);", css)
        self.assertIn("animation: none;", css)
        self.assertNotIn("resourceBusyDotPulse", css)
        self.assertIn("GPU ${util}%", status_js)
        self.assertIn("util >= 70", status_js)
        self.assertIn("util >= 95", status_js)
        self.assertIn("function _runningInstanceSummaries", status_js)
        self.assertIn("function _runningStateText", status_js)
        self.assertIn("return item.label + ': ' + (item.text || (item.pct + '%'))", status_js)
        self.assertIn(".join(' | ')", status_js)
        self.assertNotIn("showTargetName", status_js)
        self.assertNotIn("targetName + ' ' + stateText", status_js)

    def test_service_button_preserves_multi_instance_progress_on_job_updates(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()
        poll_js = (ROOT / "static/js/modules/poll_manager.js").read_text()

        self.assertIn("var _lastRunningSummaries = []", status_js)
        self.assertIn("function _activeJobStatesByInstance", status_js)
        self.assertIn("function _mergeRunningSummaries", status_js)
        self.assertIn("_rememberRunningSummaries(runningSummaries, anyRunning || localRunning)", status_js)
        self.assertIn("var runningSummaries = _mergeRunningSummaries(_lastRunningSummaries, _activeJobStatesByInstance())", status_js)
        self.assertIn("var _lastStatusInstances = []", status_js)
        self.assertIn("var _lastStatusZones = []", status_js)
        self.assertIn("_lastStatusInstances = insts.slice()", status_js)
        self.assertIn("if (statusInstances.length)", status_js)
        self.assertIn("_instanceSummaryHtml(items)", status_js)
        self.assertIn("if (window.CW.syncComfyServiceButton) window.CW.syncComfyServiceButton();", poll_js)

    def test_status_prefers_product_resource_zones(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()
        html = (ROOT / "static/index.html").read_text()

        self.assertIn("d.resource_zones || insts", status_js)
        self.assertIn("_syncOpenResourcePopup(d.resource_zones || [])", status_js)
        self.assertIn("function _renderResourceZoneCards(zones)", status_js)
        self.assertIn("if (_renderResourceZoneCards(zones)) return", status_js)
        self.assertIn("VLM / P / A / V \\u8d44\\u6e90\\u5b9e\\u4f8b\\u5217\\u8868", status_js)
        self.assertIn("resourceOrder = { LLM: 0, P: 1, A: 2, V: 3 }", status_js)
        self.assertIn("VLM / P / A / V 资源实例", html)
        self.assertNotIn('class="svc-led" id="comfyLed"', html)
        self.assertIn('<span class="svc-inst-label">VLM:</span><span class="svc-inst-dot"></span>', html)
        self.assertIn("resource-zone-dot", status_js)
        self.assertIn("resource-zone-state", status_js)

    def test_service_button_labels_untracked_remote_running_without_zero_percent(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()

        self.assertIn("remote_untracked_running", status_js)
        self.assertIn("progress_known === false", status_js)
        self.assertIn("'未追踪任务中'", status_js)
        self.assertIn("item.text || (item.pct + '%')", status_js)
        self.assertIn("if ((summaries || []).length === 1 && summaries[0].text) return summaries[0].text", status_js)
        self.assertNotIn("外部任务", status_js)

    def test_instance_cards_do_not_offer_manual_target_selection(self):
        status_js = (ROOT / "static/js/modules/status.js").read_text()

        self.assertNotIn("当前目标", status_js)
        self.assertNotIn("设为目标", status_js)
        self.assertNotIn("setTargetInstance", status_js)

    def test_instance_popup_does_not_show_explanatory_note(self):
        index_html = (ROOT / "static/index.html").read_text()

        self.assertNotIn("inst-popup-note", index_html)
        self.assertNotIn("集中查看实例状态", index_html)
        self.assertNotIn("实例卡片状态语义保持不变", index_html)


if __name__ == "__main__":
    unittest.main()
