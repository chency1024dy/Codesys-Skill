from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from tests.test_host_scripts import REPO_ROOT, load_module


class CapabilityProbeTests(unittest.TestCase):
    def test_probe_helper_prefers_first_supported_method(self) -> None:
        module = load_module("capability_probe", "scripts/codesys/_capability_probe.py")

        class FakeObject:
            def scan(self):
                return "scan"

        method = module.first_supported_method(FakeObject(), ("missing", "scan", "other"))

        self.assertEqual(method, "scan")

    def test_normalized_summary_payload_contains_capability_name(self) -> None:
        module = load_module("capability_probe", "scripts/codesys/_capability_probe.py")

        payload = module.capability_summary(
            "online_scan",
            available=True,
            details={"targets": 0},
        )

        self.assertEqual(payload["kind"], "capability_summary")
        self.assertEqual(payload["capability"], "online_scan")
        self.assertTrue(payload["available"])
        self.assertEqual(payload["details"], {"targets": 0})


class RunCodesysScriptMetadataTests(unittest.TestCase):
    def test_run_codesys_script_dry_run_reports_script_path(self) -> None:
        script_path = REPO_ROOT / "scripts" / "host" / "run_codesys_script.py"
        relative_target = Path("scripts") / "codesys" / "inspect_environment.py"
        expected_target = str((REPO_ROOT / relative_target).resolve())

        completed = subprocess.run(
            [
                sys.executable,
                str(script_path),
                "--exe",
                r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe",
                "--script",
                str(relative_target),
                "--dry-run",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["script_path"], expected_target)


class OnlineScanTargetsTests(unittest.TestCase):
    def test_online_scan_summary_reports_unavailable_entrypoint(self) -> None:
        module = load_module("online_scan_targets", "scripts/codesys/online_scan_targets.py")

        summary = module.scan_summary(None, [])

        self.assertEqual(summary["kind"], "online_scan_summary")
        self.assertFalse(summary["online_available"])
        self.assertEqual(summary["target_count"], 0)

    def test_online_scan_collects_targets_from_supported_method(self) -> None:
        module = load_module("online_scan_targets", "scripts/codesys/online_scan_targets.py")

        class FakeTarget:
            name = "PLC_A"
            address = "192.168.1.10"

        class FakeOnline:
            def scan_devices(self):
                return [FakeTarget()]

        targets = module.collect_targets(FakeOnline())

        self.assertEqual(targets[0]["kind"], "online_target")
        self.assertEqual(targets[0]["name"], "PLC_A")
        self.assertEqual(targets[0]["address"], "192.168.1.10")


class OnlineSessionControlTests(unittest.TestCase):
    def test_online_session_parse_requires_explicit_action(self) -> None:
        module = load_module("online_login_start_stop", "scripts/codesys/online_login_start_stop.py")

        with self.assertRaises(ValueError):
            module.parse_script_args(["online_login_start_stop.py"])

    def test_online_session_summary_includes_action_and_target(self) -> None:
        module = load_module("online_login_start_stop", "scripts/codesys/online_login_start_stop.py")

        summary = module.session_summary(
            "login",
            success=False,
            target="Application",
            message="online entrypoint is unavailable",
        )

        self.assertEqual(summary["kind"], "online_session_summary")
        self.assertEqual(summary["action"], "login")
        self.assertFalse(summary["success"])
        self.assertEqual(summary["target"], "Application")
        self.assertIn("unavailable", summary["message"])

    def test_online_session_prefers_online_application_handle(self) -> None:
        module = load_module("online_login_start_stop", "scripts/codesys/online_login_start_stop.py")

        class FakeProject:
            active_application = object()

        class FakeProjects:
            primary = FakeProject()

        class FakeOnlineApplication:
            def __init__(self):
                self.logged_in = False

            def login(self):
                self.logged_in = True

        class FakeOnline:
            def __init__(self):
                self.online_application = FakeOnlineApplication()

            def create_online_application(self, application):
                return self.online_application

        online = FakeOnline()

        success, message = module.run_session_action(online, FakeProjects(), "login")

        self.assertTrue(success)
        self.assertEqual(message, "action executed")
        self.assertTrue(online.online_application.logged_in)


if __name__ == "__main__":
    unittest.main()
