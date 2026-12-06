from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class QuickStartScriptTests(unittest.TestCase):
    def test_restart_reregisters_launchagent_to_reload_plist(self):
        script = (ROOT / "quick-start.sh").read_text()

        self.assertIn("restart_service()", script)
        register_fn = re.search(r"\nregister_service\(\) \{\n(?P<body>.*?)\n\}", script, re.S)
        self.assertIsNotNone(register_fn)
        self.assertIn('launchctl bootout "$DOMAIN/$LABEL"', register_fn.group("body"))
        self.assertIn('launchctl bootstrap "$DOMAIN" "$PLIST_PATH"', register_fn.group("body"))
        self.assertIn("for _attempt in {1..50}", register_fn.group("body"))
        self.assertIn("Timed out waiting", register_fn.group("body"))
        self.assertNotIn("launchctl kickstart", script)

        restart_fn = re.search(r"\nrestart_service\(\) \{\n(?P<body>.*?)\n\}", script, re.S)
        self.assertIsNotNone(restart_fn)
        self.assertIn("write_plist", restart_fn.group("body"))
        self.assertIn("register_service", restart_fn.group("body"))

    def test_stop_only_reports_stopped_after_successful_bootout(self):
        script = (ROOT / "quick-start.sh").read_text()

        stop_fn = re.search(r"\nstop_service\(\) \{\n(?P<body>.*?)\n\}", script, re.S)
        self.assertIsNotNone(stop_fn)
        self.assertIn('if launchctl bootout "$DOMAIN/$LABEL"; then', stop_fn.group("body"))
        self.assertIn('echo "$APP_NAME stopped."', stop_fn.group("body"))
        self.assertIn("return 1", stop_fn.group("body"))

    def test_provider_secret_is_passed_by_file_path_not_plist_value(self):
        script = (ROOT / "quick-start.sh").read_text()

        self.assertIn("EZ_PROVIDER_SECRET_FILE", script)
        self.assertIn("provider-secret", script)
        self.assertIn('"EZ_PROVIDER_SECRET_FILE": provider_secret_file', script)
        self.assertNotIn('"EZ_PROVIDER_SECRET_KEY":', script)

    def test_cloud_worker_is_managed_as_a_companion_launchagent(self):
        script = (ROOT / "quick-start.sh").read_text()
        self.assertIn('WORKER_LABEL="${EZ_CLOUD_WORKER_SERVICE_LABEL:-$LABEL.cloud-worker}"', script)
        self.assertIn('f"{app_dir}/scripts/cloud_worker.py"', script)
        self.assertIn("write_worker_plist", script)
        self.assertIn("register_worker", script)
        self.assertIn('launchctl bootstrap "$DOMAIN" "$WORKER_PLIST_PATH"', script)

    def test_restart_preserves_existing_apns_values_when_shell_env_is_empty(self):
        script = (ROOT / "quick-start.sh").read_text()
        self.assertIn("read_existing_plist_value()", script)
        self.assertIn('read_existing_plist_value EZ_APNS_KEY_ID', script)
        self.assertIn('read_existing_plist_value EZ_APNS_TEAM_ID', script)
        self.assertIn('[[ -n "$APNS_KEY_ID" ]] ||', script)
        self.assertIn('[[ -n "$APNS_TEAM_ID" ]] ||', script)


if __name__ == "__main__":
    unittest.main()
