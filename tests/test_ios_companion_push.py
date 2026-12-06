import plistlib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IOS_ROOT = ROOT / "ios" / "EZComfyUICompanion"
SOURCE_ROOT = IOS_ROOT / "EZComfyUICompanion"


class IOSCompanionPushTests(unittest.TestCase):
    def test_app_registers_with_apns_and_handles_notification_taps(self):
        source = (SOURCE_ROOT / "EZComfyUICompanionApp.swift").read_text("utf-8")
        for expected in (
            "registerForRemoteNotifications()",
            "didRegisterForRemoteNotificationsWithDeviceToken",
            "didFailToRegisterForRemoteNotificationsWithError",
            "didReceive response: UNNotificationResponse",
            "@UIApplicationDelegateAdaptor(AppDelegate.self)",
        ):
            self.assertIn(expected, source)

    def test_webview_bridges_token_and_open_event_to_web_session(self):
        source = (SOURCE_ROOT / "BrowserViewModel.swift").read_text("utf-8")
        self.assertIn("window.__EZ_NATIVE_PUSH__", source)
        self.assertIn("ezNativePushToken", source)
        self.assertIn("window.__EZ_PENDING_PUSH__", source)
        self.assertIn("ezNativePushOpened", source)
        self.assertIn("openPendingPushDeepLink()", source)

    def test_native_apns_registration_disables_legacy_job_polling(self):
        source = (SOURCE_ROOT / "BrowserViewModel.swift").read_text("utf-8")
        self.assertIn("guard nativePushRegistration() == nil else", source)
        self.assertIn("jobNotificationTimer?.invalidate()", source)
        self.assertIn("self?.stopJobNotificationPolling()", source)

    def test_push_entitlement_uses_build_environment(self):
        with (SOURCE_ROOT / "EZComfyUICompanion.entitlements").open("rb") as handle:
            entitlements = plistlib.load(handle)
        self.assertEqual(entitlements["aps-environment"], "$(APS_ENVIRONMENT)")
        project = (IOS_ROOT / "EZComfyUICompanion.xcodeproj" / "project.pbxproj").read_text("utf-8")
        self.assertIn("com.apple.Push", project)
        self.assertIn("APS_ENVIRONMENT = development;", project)
        self.assertIn("APS_ENVIRONMENT = production;", project)
        self.assertIn("CODE_SIGN_ENTITLEMENTS = EZComfyUICompanion/EZComfyUICompanion.entitlements;", project)

    def test_web_auth_binds_and_unbinds_native_installation(self):
        source = (ROOT / "static" / "js" / "modules" / "auth.js").read_text("utf-8")
        self.assertIn("ezNativePushToken", source)
        self.assertIn("/api/push/devices", source)
        self.assertIn("_disableNativePushDevice().then", source)

    def test_notification_tap_can_open_a_completed_job(self):
        source = (ROOT / "static" / "js" / "modules" / "history.js").read_text("utf-8")
        self.assertIn("ezNativePushOpened", source)
        self.assertIn("openNativePushTarget", source)
        self.assertIn("openHistoryLB(item, null, lightboxItems)", source)

    def test_notification_tap_waits_for_auth_and_does_not_reload_history_early(self):
        history_source = (ROOT / "static" / "js" / "modules" / "history.js").read_text("utf-8")
        handler_start = history_source.index("function openNativePushTarget")
        handler_end = history_source.index("window.CW.openNativePushTarget", handler_start)
        handler = history_source[handler_start:handler_end]
        self.assertIn("window.__EZ_PENDING_PUSH__ = detail", handler)
        self.assertIn("CW.auth.getCurrentUser()", handler)
        self.assertIn("getHistoryDetail(jobId)", handler)
        self.assertNotIn("loadHistory()", handler)

        loader_source = (ROOT / "static" / "js" / "module_loader.js").read_text("utf-8")
        self.assertIn("Promise.resolve(historyReady).finally", loader_source)
        self.assertIn("window.CW.openNativePushTarget(pendingPush)", loader_source)

    def test_launch_agent_carries_apns_configuration_locations(self):
        source = (ROOT / "quick-start.sh").read_text("utf-8")
        for expected in (
            "EZ_APNS_KEY_FILE",
            "EZ_APNS_KEY_ID",
            "EZ_APNS_TEAM_ID",
            "EZ_APNS_BUNDLE_ID",
        ):
            self.assertIn(expected, source)

    def test_restart_preserves_existing_apns_configuration(self):
        source = (ROOT / "quick-start.sh").read_text("utf-8")
        self.assertIn("read_existing_plist_value", source)
        for expected in (
            'APNS_KEY_FILE="$(read_existing_plist_value EZ_APNS_KEY_FILE)"',
            'APNS_KEY_ID="$(read_existing_plist_value EZ_APNS_KEY_ID)"',
            'APNS_TEAM_ID="$(read_existing_plist_value EZ_APNS_TEAM_ID)"',
            'APNS_BUNDLE_ID="$(read_existing_plist_value EZ_APNS_BUNDLE_ID)"',
        ):
            self.assertIn(expected, source)
        self.assertIn("validate_apns_config", source)
        self.assertIn("Refusing to start with push delivery silently disabled.", source)


if __name__ == "__main__":
    unittest.main()
