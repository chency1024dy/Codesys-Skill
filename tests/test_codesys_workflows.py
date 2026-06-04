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


if __name__ == "__main__":
    unittest.main()
