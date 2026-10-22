from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ProviderHubUiContractTests(unittest.TestCase):
    def test_device_manager_has_api_tab_and_connection_modal(self):
        html = (ROOT / "static/index.html").read_text(encoding="utf-8")
        self.assertIn('id="deviceMgrTabApi"', html)
        self.assertIn('id="providerConnectionModal"', html)
        self.assertIn('id="cloudGenerationModal"', html)
        self.assertIn('id="cloudReferenceImage"', html)
        self.assertIn('id="cloudImageParams"', html)
        self.assertIn('id="cloudSpeechParams"', html)
        self.assertIn('id="cloudVideoMode"', html)
        self.assertIn('id="cloudH3ReferenceVideo"', html)
        self.assertIn('id="cloudH3ReferenceAudio"', html)
        self.assertIn('id="cloudMusicParams"', html)
        self.assertIn('class="provider-consent-box"', html)
        self.assertIn('class="provider-capability-note"', html)
        self.assertIn('class="provider-endpoint-hint"', html)
        self.assertIn('name="api_key"', html)
        self.assertIn('id="providerKeyDetection"', html)
        self.assertNotIn('id="providerKeyTabPayg"', html)
        self.assertNotIn('name="payg_api_key"', html)
        self.assertNotIn('name="token_plan_api_key"', html)

    def test_provider_ui_renders_detected_region_and_key_family(self):
        nodes = (ROOT / "static/js/modules/nodes.js").read_text(encoding="utf-8")
        self.assertIn("function _providerAuthLabel(mode)", nodes)
        self.assertIn("function _providerRegionLabel(region)", nodes)
        self.assertIn("conn.auth_mode", nodes)
        self.assertIn("conn.auth_modes", nodes)
        self.assertIn("function openProviderConnectionEditor(connectionId)", nodes)
        self.assertIn("function previewProviderKeyKind(value)", nodes)
        self.assertIn("PROVIDER_CAPABILITIES", nodes)
        self.assertIn("Token Plan（原 Coding Plan）", nodes)
        self.assertIn("function _providerTokenPlanEntitlement", nodes)
        self.assertIn("当前 Token Plan 未返回视频权益", nodes)
        self.assertIn("function _providerCapabilityDenial", nodes)
        self.assertIn("已有 Token Plan 接入点", nodes)
        self.assertIn("function _providerTestMessage(data)", nodes)
        self.assertIn("conn.region", nodes)

    def test_cloud_module_is_loaded_and_never_stores_api_key(self):
        loader = (ROOT / "static/js/module_loader.js").read_text(encoding="utf-8")
        cloud = (ROOT / "static/js/modules/cloud.js").read_text(encoding="utf-8")
        self.assertIn("modules/cloud.js?v=' + version", loader)
        self.assertIn("/api/generations", cloud)
        self.assertNotIn("localStorage", cloud)
        self.assertNotIn("api_key", cloud)

    def test_provider_ui_lists_h3_and_music_and_validates_modes(self):
        nodes = (ROOT / "static/js/modules/nodes.js").read_text(encoding="utf-8")
        cloud = (ROOT / "static/js/modules/cloud.js").read_text(encoding="utf-8")
        workflows = (ROOT / "static/js/modules/workflows.js").read_text(encoding="utf-8")
        app_js = (ROOT / "static/js/app.js").read_text(encoding="utf-8")
        history = (ROOT / "static/js/modules/history.js").read_text(encoding="utf-8")
        poll_manager = (ROOT / "static/js/modules/poll_manager.js").read_text(encoding="utf-8")
        self.assertIn("MiniMax-H3", nodes)
        self.assertIn("music-3.0", nodes)
        self.assertIn("2026-08-20", nodes)
        self.assertIn("H3 不在 Token Plan 覆盖范围", (ROOT / "static/index.html").read_text(encoding="utf-8"))
        self.assertIn("function updateH3Mode", cloud)
        self.assertIn("reference_audio", cloud)
        self.assertIn("lyrics_optimizer", cloud)
        self.assertIn("card.capability === 'text_to_music'", workflows)
        self.assertIn("isMusic ? '音乐'", workflows)
        self.assertIn("/api/me/cloud-jobs/", app_js)
        self.assertIn("pauseCloudJob", app_js)
        self.assertIn("cancelCloudJob", app_js)
        self.assertIn("retryCloudJob", app_js)
        self.assertIn("/api/me/cloud-jobs/${encodeURIComponent(jobId)}/retry", app_js)
        self.assertIn("isCloudJob ? 'CW.retryCloudJob' : 'CW.retryJob'", history)
        self.assertIn("requestVisibleConfirm", app_js)
        self.assertIn("_confirmResolve", app_js)
        self.assertIn("isCloudJob", history)
        self.assertIn("云端提交中", history)
        self.assertIn("const cloudRemoteActive = isCloudJob && ['submitting', 'generating', 'downloading'].includes", history)
        self.assertIn("job.filename", poll_manager)
        self.assertIn("historyRefreshNeedsRender = true", poll_manager)
        self.assertIn("window.CW.loadHistory || window.CW.loadHistoryNoRender", poll_manager)

    def test_provider_capabilities_can_be_disabled_and_reenabled_in_place(self):
        nodes = (ROOT / "static/js/modules/nodes.js").read_text(encoding="utf-8")
        css = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
        self.assertIn("function setProviderCardEnabled(cardId, enabled, button)", nodes)
        self.assertIn("method: 'PATCH'", nodes)
        self.assertIn("body: JSON.stringify({enabled: !!enabled})", nodes)
        self.assertIn("availability.card", nodes)
        self.assertIn("云端生成卡片已停用；连接与历史任务保持不变", nodes)
        self.assertIn(".provider-capability-toggle.is-on", css)
        self.assertIn(".provider-capability-row.is-disabled", css)
        self.assertIn(".provider-card-footer { justify-content: flex-end; flex-wrap: wrap;", css)

    def test_provider_usage_stats_are_compact_content_width_pills(self):
        css = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
        self.assertIn(".provider-usage-strip { display: flex; flex-wrap: wrap;", css)
        self.assertIn("width: fit-content; max-width: 100%", css)
        self.assertIn("min-height: 22px", css)
        self.assertIn("border-radius: 999px", css)
        self.assertNotIn(".provider-usage-strip { display: grid; grid-template-columns: repeat(4, 1fr)", css)

    def test_docs_record_multimodal_public_api_boundary(self):
        docs = (ROOT / "docs/API_PROVIDER_HUB_PRODUCT_PLAN.md").read_text(encoding="utf-8")
        spec = (ROOT / "docs/API_PROVIDER_HUB_IMPLEMENTATION_SPEC.md").read_text(encoding="utf-8")
        self.assertIn("MiniMax-Hailuo-2.3", docs)
        self.assertIn("Image 01", docs)
        self.assertIn("Speech 2.8 HD", docs)
        self.assertIn("EZ_PROVIDER_SECRET_KEY", spec)


if __name__ == "__main__":
    unittest.main()
