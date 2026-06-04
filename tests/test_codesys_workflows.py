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


class LibraryInspectionTests(unittest.TestCase):
    def test_library_reference_record_marks_placeholders(self) -> None:
        module = load_module("list_library_references", "scripts/codesys/list_library_references.py")

        class FakeLibrary:
            name = "Standard"
            version = "3.5.17.0"
            namespace = "Standard"
            is_placeholder = False
            is_managed = True

        record = module.library_reference_record(FakeLibrary(), "Application/Library Manager", 0)

        self.assertEqual(record["kind"], "library_reference")
        self.assertEqual(record["name"], "Standard")
        self.assertEqual(record["version"], "3.5.17.0")
        self.assertFalse(record["placeholder"])
        self.assertTrue(record["resolved"])

    def test_placeholder_summary_counts_unresolved_placeholders(self) -> None:
        module = load_module("check_library_placeholders", "scripts/codesys/check_library_placeholders.py")

        records = [
            {"kind": "library_placeholder", "resolved": False},
            {"kind": "library_placeholder", "resolved": True},
        ]

        summary = module.placeholder_summary(records)

        self.assertEqual(summary["kind"], "library_placeholder_summary")
        self.assertEqual(summary["placeholder_count"], 2)
        self.assertEqual(summary["unresolved_count"], 1)


class DeviceInspectionTests(unittest.TestCase):
    def test_device_topology_record_includes_marker_flags(self) -> None:
        module = load_module("export_device_topology", "scripts/codesys/export_device_topology.py")

        class FakeDevice:
            guid = "guid-device"
            type = "device-type"
            is_device = True

            def get_name(self):
                return "Device"

        record = module.device_record(FakeDevice(), "Device", "", 0)

        self.assertEqual(record["kind"], "device_node")
        self.assertEqual(record["name"], "Device")
        self.assertTrue(record["markers"]["is_device"])

    def test_device_parameter_record_reads_id_name_and_value(self) -> None:
        module = load_module("export_device_parameters", "scripts/codesys/export_device_parameters.py")

        class FakeParameter:
            id = 1000
            name = "Baudrate"
            value = "115200"

        record = module.parameter_record(FakeParameter(), "Device", 0)

        self.assertEqual(record["kind"], "device_parameter")
        self.assertEqual(record["id"], 1000)
        self.assertEqual(record["name"], "Baudrate")
        self.assertEqual(record["value"], "115200")

    def test_io_mapping_summary_reports_absent_mappings(self) -> None:
        module = load_module("export_io_mapping", "scripts/codesys/export_io_mapping.py")

        summary = module.io_mapping_summary([])

        self.assertEqual(summary["kind"], "io_mapping_summary")
        self.assertEqual(summary["mapping_count"], 0)


class ProjectLifecycleTests(unittest.TestCase):
    def test_compare_summary_distinguishes_unsupported_api(self) -> None:
        module = load_module("compare_projects", "scripts/codesys/compare_projects.py")

        summary = module.compare_summary(
            "left.project",
            "right.project",
            supported=False,
            differences_detected=None,
            message="compare_to is unavailable",
        )

        self.assertEqual(summary["kind"], "project_compare_summary")
        self.assertFalse(summary["supported"])
        self.assertIsNone(summary["differences_detected"])
        self.assertIn("unavailable", summary["message"])

    def test_xml_export_summary_reports_output_path(self) -> None:
        module = load_module("export_plcopenxml", "scripts/codesys/export_plcopenxml.py")

        summary = module.export_summary(
            "plcopenxml",
            "Demo.project",
            "artifacts/export.xml",
            supported=True,
            success=True,
            message="exported",
        )

        self.assertEqual(summary["kind"], "project_export_summary")
        self.assertEqual(summary["format"], "plcopenxml")
        self.assertEqual(summary["output_path"], "artifacts/export.xml")
        self.assertTrue(summary["success"])

    def test_import_xml_requires_output_project_path(self) -> None:
        module = load_module("import_plcopenxml", "scripts/codesys/import_plcopenxml.py")

        with self.assertRaises(ValueError):
            module.parse_script_args(["import_plcopenxml.py", "Demo.project", "export.xml"])

    def test_runtime_summary_reports_artifact_count(self) -> None:
        module = load_module("export_runtime_files", "scripts/codesys/export_runtime_files.py")

        summary = module.runtime_summary(
            "Demo.project",
            "artifacts/runtime",
            supported=True,
            success=True,
            artifacts=["Application.bootproject"],
            message="generated",
        )

        self.assertEqual(summary["kind"], "runtime_export_summary")
        self.assertTrue(summary["success"])
        self.assertEqual(summary["artifact_count"], 1)

    def test_open_archive_summary_reports_saved_copy(self) -> None:
        module = load_module("open_project_archive", "scripts/codesys/open_project_archive.py")

        summary = module.open_archive_summary(
            "Demo.projectarchive",
            "Demo_from_archive.project",
            success=True,
            message="opened",
        )

        self.assertEqual(summary["kind"], "project_archive_summary")
        self.assertEqual(summary["archive_path"], "Demo.projectarchive")
        self.assertEqual(summary["output_project_path"], "Demo_from_archive.project")
        self.assertTrue(summary["success"])


class TaskAndSecurityWorkflowTests(unittest.TestCase):
    def test_task_configuration_summary_counts_tasks(self) -> None:
        module = load_module("export_task_configuration", "scripts/codesys/export_task_configuration.py")

        summary = module.task_configuration_summary([{"kind": "task"}])

        self.assertEqual(summary["kind"], "task_configuration_summary")
        self.assertEqual(summary["task_count"], 1)

    def test_task_record_reads_priority_interval_and_watchdog(self) -> None:
        module = load_module("export_task_configuration", "scripts/codesys/export_task_configuration.py")

        class Watchdog:
            enabled = True
            time = 10
            time_unit = "ms"

        class FakeTask:
            name = "MainTask"
            priority = 1
            interval = "T#10ms"
            watchdog = Watchdog()

        record = module.task_record(FakeTask(), "Device/Task Configuration", 0)

        self.assertEqual(record["kind"], "task")
        self.assertEqual(record["name"], "MainTask")
        self.assertEqual(record["priority"], 1)
        self.assertEqual(record["watchdog"]["enabled"], True)

    def test_permission_summary_reports_supported_state(self) -> None:
        module = load_module("export_project_permissions", "scripts/codesys/export_project_permissions.py")

        summary = module.permission_summary(supported=True, records=[{"kind": "permission"}])

        self.assertEqual(summary["kind"], "project_permission_summary")
        self.assertTrue(summary["supported"])
        self.assertEqual(summary["permission_count"], 1)

    def test_project_user_record_reads_name_and_groups(self) -> None:
        module = load_module("export_project_users", "scripts/codesys/export_project_users.py")

        class FakeUser:
            name = "Engineer"
            groups = ["Developers"]

        record = module.user_record(FakeUser(), 0)

        self.assertEqual(record["kind"], "project_user")
        self.assertEqual(record["name"], "Engineer")
        self.assertEqual(record["groups"], ["Developers"])

    def test_manage_device_users_requires_explicit_action_for_mutation(self) -> None:
        module = load_module("manage_device_users", "scripts/codesys/manage_device_users.py")

        with self.assertRaises(ValueError):
            module.parse_script_args(["manage_device_users.py", "download"])

    def test_manage_device_users_allows_read_only_list_by_default(self) -> None:
        module = load_module("manage_device_users", "scripts/codesys/manage_device_users.py")

        action, confirmed = module.parse_script_args(["manage_device_users.py"])

        self.assertEqual(action, "list")
        self.assertFalse(confirmed)


class GenerationAndReleaseWorkflowTests(unittest.TestCase):
    def test_create_pou_parse_requires_source_output_container_and_name(self) -> None:
        module = load_module("create_pou", "scripts/codesys/create_pou.py")

        with self.assertRaises(ValueError):
            module.parse_script_args(["create_pou.py", "Demo.project", "Demo_copy.project", "Application"])

    def test_create_pou_parse_rejects_in_place_output(self) -> None:
        module = load_module("create_pou", "scripts/codesys/create_pou.py")

        with self.assertRaises(ValueError):
            module.parse_script_args(["create_pou.py", "Demo.project", "Demo.project", "Application", "NewPou"])

    def test_creation_summary_includes_created_object_metadata(self) -> None:
        module = load_module("create_pou", "scripts/codesys/create_pou.py")

        summary = module.creation_summary(
            "pou",
            "Demo.project",
            "Demo_copy.project",
            "Application",
            "NewPou",
            supported=True,
            success=True,
            created_path="Application/NewPou",
            created_guid="guid-pou",
            message="created",
        )

        self.assertEqual(summary["kind"], "object_creation_summary")
        self.assertEqual(summary["object_kind"], "pou")
        self.assertEqual(summary["object_name"], "NewPou")
        self.assertEqual(summary["created_path"], "Application/NewPou")
        self.assertEqual(summary["created_guid"], "guid-pou")
        self.assertTrue(summary["success"])

    def test_create_gvl_summary_uses_object_kind(self) -> None:
        module = load_module("create_gvl", "scripts/codesys/create_gvl.py")

        summary = module.creation_summary(
            "gvl",
            "Demo.project",
            "Demo_copy.project",
            "Application",
            "NewGVL",
            supported=False,
            success=False,
            message="creation API is unavailable",
        )

        self.assertEqual(summary["kind"], "object_creation_summary")
        self.assertEqual(summary["object_kind"], "gvl")
        self.assertFalse(summary["supported"])
        self.assertIn("unavailable", summary["message"])

    def test_create_dut_summary_uses_object_kind(self) -> None:
        module = load_module("create_dut", "scripts/codesys/create_dut.py")

        summary = module.creation_summary(
            "dut",
            "Demo.project",
            "Demo_copy.project",
            "Application",
            "NewDUT",
            supported=True,
            success=False,
            message="failed",
        )

        self.assertEqual(summary["kind"], "object_creation_summary")
        self.assertEqual(summary["object_kind"], "dut")
        self.assertFalse(summary["success"])

    def test_export_docs_summary_reports_artifacts(self) -> None:
        module = load_module("export_docs", "scripts/codesys/export_docs.py")

        summary = module.export_docs_summary(
            "Demo.project",
            "artifacts/docs",
            supported=True,
            success=True,
            artifacts=["artifacts/docs/index.html"],
            message="exported",
        )

        self.assertEqual(summary["kind"], "documentation_export_summary")
        self.assertEqual(summary["output_dir"], "artifacts/docs")
        self.assertEqual(summary["artifact_count"], 1)
        self.assertTrue(summary["success"])


if __name__ == "__main__":
    unittest.main()
