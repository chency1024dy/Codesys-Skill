from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, relative_path: str):
    module_path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class FindCodesysInstallTests(unittest.TestCase):
    def test_iter_installations_reports_hcpworks3_and_standard_install(self) -> None:
        module = load_module("find_codesys_install", "scripts/host/find_codesys_install.py")

        hcpworks3_exe = Path(r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe")
        standard_root = Path(r"C:\Program Files\CODESYS 3.5.17.0")
        standard_exe = standard_root / "CODESYS" / "Common" / "CODESYS.exe"

        def fake_exists(path: Path) -> bool:
            return path in {
                Path(r"C:\Program Files"),
                Path(r"C:\Program Files (x86)"),
                hcpworks3_exe,
                standard_exe,
            }

        def fake_glob(path: Path, pattern: str):
            if path == Path(r"C:\Program Files") and pattern == "CODESYS*":
                return [standard_root]
            return []

        with mock.patch.object(module.Path, "exists", autospec=True, side_effect=fake_exists):
            with mock.patch.object(module.Path, "glob", autospec=True, side_effect=fake_glob):
                installations = module.iter_installations()

        self.assertEqual(installations[0]["kind"], "hcpworks3")
        self.assertTrue(installations[0]["exists"])
        self.assertIn(
            {
                "kind": "codesys",
                "exe": str(standard_exe),
                "exists": True,
            },
            installations,
        )

    def test_iter_installations_discovers_non_default_hcpworks3_versions(self) -> None:
        module = load_module("find_codesys_install", "scripts/host/find_codesys_install.py")

        hcpworks3_root = Path(r"C:\Program Files\HCPWorks3_V1.4.0")
        hcpworks3_exe = hcpworks3_root / "CODESYS" / "Common" / "HCPWorks3.exe"

        def fake_exists(path: Path) -> bool:
            return path in {
                Path(r"C:\Program Files"),
                hcpworks3_exe,
            }

        def fake_glob(path: Path, pattern: str):
            if path == Path(r"C:\Program Files") and pattern == "HCPWorks3*":
                return [hcpworks3_root]
            return []

        with mock.patch.object(module.Path, "exists", autospec=True, side_effect=fake_exists):
            with mock.patch.object(module.Path, "glob", autospec=True, side_effect=fake_glob):
                installations = module.iter_installations()

        self.assertIn(
            {
                "kind": "hcpworks3",
                "exe": str(hcpworks3_exe),
                "exists": True,
            },
            installations,
        )


class RunCodesysScriptTests(unittest.TestCase):
    def test_build_command_quotes_profile_values_for_codesys_parser(self) -> None:
        module = load_module("run_codesys_script", "scripts/host/run_codesys_script.py")
        args = module.build_parser().parse_args(
            [
                "--exe",
                r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe",
                "--profile",
                "HCP Works3 V1.3.0",
                "--script",
                "scripts\\codesys\\inspect_environment.py",
            ]
        )

        command = module.build_command(args)

        self.assertIn('--profile="HCP Works3 V1.3.0"', command)

    def test_build_windows_command_line_preserves_profile_quotes(self) -> None:
        module = load_module("run_codesys_script", "scripts/host/run_codesys_script.py")
        command = [
            r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe",
            '--profile="HCP Works3 V1.3.0"',
            r"--runscript=C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\scripts\codesys\inspect_environment.py",
            "--scriptargs:hello world",
            "--noUI",
        ]

        command_line = module.build_windows_command_line(command)

        self.assertIn('"C:\\Program Files\\HCPWorks3_V1.3.0\\CODESYS\\Common\\HCPWorks3.exe"', command_line)
        self.assertIn('--profile="HCP Works3 V1.3.0"', command_line)
        self.assertIn('--runscript="C:\\Users\\CHENCHANGYI\\Documents\\Codex\\Codesys_CLI\\scripts\\codesys\\inspect_environment.py"', command_line)
        self.assertIn('--scriptargs:"hello world"', command_line)

    def test_dry_run_emits_absolute_runscript_path(self) -> None:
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
                "--scriptargs",
                "hello world",
                "--no-ui",
                "--dry-run",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertIn(f"--runscript={expected_target}", payload["command"])
        self.assertIn("--scriptargs:hello world", payload["command"])
        self.assertIn("--noUI", payload["command"])


class OpenCodesysProjectTests(unittest.TestCase):
    def test_build_command_opens_project_through_scriptengine(self) -> None:
        module = load_module("open_codesys_project", "scripts/host/open_codesys_project.py")
        args = module.build_parser().parse_args(
            [
                "--exe",
                r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe",
                "--profile",
                "HCP Works3 V1.3.0",
                "--project",
                r"C:\Users\CHENCHANGYI\Desktop\PLCPrgDemo\RobotTest.project",
            ]
        )

        command = module.build_command(args)

        self.assertIn('--profile="HCP Works3 V1.3.0"', command)
        self.assertTrue(any(arg.startswith("--runscript=") for arg in command))
        self.assertIn(
            r"--scriptargs:C:\Users\CHENCHANGYI\Desktop\PLCPrgDemo\RobotTest.project",
            command,
        )
        self.assertNotIn(
            r"--project=C:\Users\CHENCHANGYI\Desktop\PLCPrgDemo\RobotTest.project",
            command,
        )

    def test_build_windows_command_line_quotes_script_path_and_project_arg(self) -> None:
        module = load_module("open_codesys_project", "scripts/host/open_codesys_project.py")
        command = [
            r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe",
            '--profile="HCP Works3 V1.3.0"',
            r"--runscript=C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\scripts\codesys\open_project_in_ide.py",
            r"--scriptargs:C:\Users\CHENCHANGYI\Desktop\PLCPrgDemo\RobotTest.project",
        ]

        command_line = module.build_windows_command_line(command)

        self.assertIn('--profile="HCP Works3 V1.3.0"', command_line)
        self.assertIn(
            '--runscript="C:\\Users\\CHENCHANGYI\\Documents\\Codex\\Codesys_CLI\\scripts\\codesys\\open_project_in_ide.py"',
            command_line,
        )
        self.assertIn(
            '--scriptargs:"C:\\Users\\CHENCHANGYI\\Desktop\\PLCPrgDemo\\RobotTest.project"',
            command_line,
        )

    def test_build_elevated_powershell_command_preserves_scriptengine_args(self) -> None:
        module = load_module("open_codesys_project", "scripts/host/open_codesys_project.py")
        command = [
            r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe",
            '--profile="HCP Works3 V1.3.0"',
            r"--runscript=C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\scripts\codesys\open_project_in_ide.py",
            r"--scriptargs:C:\Users\CHENCHANGYI\Desktop\PLCPrgDemo\RobotTest.project",
        ]

        powershell_command = module.build_elevated_powershell_command(command)

        self.assertIn("-Verb RunAs", powershell_command)
        self.assertIn("--runscript=C:\\Users\\CHENCHANGYI\\Documents\\Codex\\Codesys_CLI\\scripts\\codesys\\open_project_in_ide.py", powershell_command)
        self.assertIn("--scriptargs:C:\\Users\\CHENCHANGYI\\Desktop\\PLCPrgDemo\\RobotTest.project", powershell_command)


class AnalyzeProjectTreeTests(unittest.TestCase):
    def test_build_object_record_extracts_core_fields_and_marker_flags(self) -> None:
        module = load_module("analyze_project_tree", "scripts/codesys/analyze_project_tree.py")

        class FakeObject:
            guid = "guid-1"
            type = "type-1"
            is_folder = False
            is_application = True
            has_textual_declaration = True
            has_textual_implementation = False

            def get_name(self):
                return "PLC_PRG"

        record = module.build_object_record(FakeObject(), "Application/PLC_PRG", "Application", 2)

        self.assertEqual(record["kind"], "object")
        self.assertEqual(record["name"], "PLC_PRG")
        self.assertEqual(record["path"], "Application/PLC_PRG")
        self.assertEqual(record["parent_path"], "Application")
        self.assertEqual(record["depth"], 2)
        self.assertEqual(record["guid"], "guid-1")
        self.assertEqual(record["type"], "type-1")
        self.assertTrue(record["markers"]["is_application"])
        self.assertTrue(record["markers"]["has_textual_declaration"])
        self.assertFalse(record["markers"]["has_textual_implementation"])

    def test_close_project_prefers_explicit_no_save_argument(self) -> None:
        module = load_module("analyze_project_tree", "scripts/codesys/analyze_project_tree.py")

        class FakeProject:
            def __init__(self):
                self.calls = []

            def close(self, *args):
                self.calls.append(args)

        project = FakeProject()

        module.close_project(project)

        self.assertEqual(project.calls, [(False,)])


class ExtractTextualCodeTests(unittest.TestCase):
    def test_safe_filename_uses_guid_and_sanitized_path(self) -> None:
        module = load_module("extract_textual_code", "scripts/codesys/extract_textual_code.py")

        filename = module.safe_filename("Device/Application/FB_RobotCtrl", "abc-123")

        self.assertEqual(filename, "abc-123_Device_Application_FB_RobotCtrl.json")

    def test_textual_payload_includes_available_documents(self) -> None:
        module = load_module("extract_textual_code", "scripts/codesys/extract_textual_code.py")

        class Document:
            text = "PROGRAM PLC_PRG\nEND_PROGRAM"

        class FakeObject:
            guid = "guid-1"
            type = "type-1"
            has_textual_declaration = True
            has_textual_implementation = False
            textual_declaration = Document()

            def get_name(self):
                return "PLC_PRG"

        payload = module.build_textual_payload(FakeObject(), "Application/PLC_PRG", "Application")

        self.assertEqual(payload["name"], "PLC_PRG")
        self.assertEqual(payload["path"], "Application/PLC_PRG")
        self.assertEqual(payload["declaration"], "PROGRAM PLC_PRG\nEND_PROGRAM")
        self.assertIsNone(payload["implementation"])


class BuildApplicationTests(unittest.TestCase):
    def test_has_error_messages_detects_error_severity(self) -> None:
        module = load_module("build_application", "scripts/codesys/build_application.py")

        messages = [
            {"severity": "Warning", "message": "library warning"},
            {"severity": "Error", "message": "compile failed"},
        ]

        self.assertTrue(module.has_error_messages(messages))

    def test_build_summary_marks_success_without_errors(self) -> None:
        module = load_module("build_application", "scripts/codesys/build_application.py")

        summary = module.build_summary("build", "Application", [{"severity": "Warning"}])

        self.assertEqual(summary["kind"], "build_summary")
        self.assertEqual(summary["action"], "build")
        self.assertEqual(summary["application"], "Application")
        self.assertFalse(summary["has_errors"])


class CollectBuildMessagesTests(unittest.TestCase):
    def test_normalize_json_build_message_line(self) -> None:
        module = load_module("collect_build_messages", "scripts/codesys/collect_build_messages.py")
        line = json.dumps(
            {
                "kind": "build_message",
                "severity": "Error",
                "message": "Compile failed",
                "object": "PLC_PRG",
                "line": 12,
            }
        )

        messages = module.normalize_lines([line])

        self.assertEqual(messages[0]["severity"], "Error")
        self.assertEqual(messages[0]["message"], "Compile failed")
        self.assertEqual(messages[0]["object"], "PLC_PRG")
        self.assertEqual(messages[0]["line"], 12)

    def test_normalize_hcpworks3_library_error_line(self) -> None:
        module = load_module("collect_build_messages", "scripts/codesys/collect_build_messages.py")
        line = "库管理器: Error: 不能打开库'#SM3_Robotics'.(原因:未将对象引用设置到对象的实例。)"

        messages = module.normalize_lines([line])

        self.assertEqual(messages[0]["severity"], "Error")
        self.assertEqual(messages[0]["object"], "库管理器")
        self.assertIn("#SM3_Robotics", messages[0]["message"])


class ReviewProjectCodeTests(unittest.TestCase):
    def test_review_finds_direct_io_access(self) -> None:
        module = load_module("review_project_code", "scripts/codesys/review_project_code.py")
        payload = {
            "name": "PLC_PRG",
            "path": "Application/PLC_PRG",
            "declaration": "PROGRAM PLC_PRG\nVAR\nEND_VAR",
            "implementation": "xOut AT %QX0.0 := TRUE;",
        }

        findings = module.review_payload(payload)

        self.assertTrue(any(finding["rule"] == "unsafe_direct_io_writes" for finding in findings))

    def test_render_report_includes_explicit_no_findings_result(self) -> None:
        module = load_module("review_project_code", "scripts/codesys/review_project_code.py")

        report = module.render_report("Demo.project", [], [])

        self.assertIn("# CODESYS Read-Only Code Review", report)
        self.assertIn("No findings", report)


class PatchWorkflowTests(unittest.TestCase):
    def test_patch_text_replaces_expected_old_text(self) -> None:
        module = load_module("patch_textual_code", "scripts/codesys/patch_textual_code.py")

        new_text, summary = module.apply_text_replacement(
            "a := 1;\nb := 2;",
            "a := 1;",
            "// comment\na := 1;",
        )

        self.assertEqual(new_text, "// comment\na := 1;\nb := 2;")
        self.assertEqual(summary["replacement_count"], 1)

    def test_patch_text_requires_old_text(self) -> None:
        module = load_module("patch_textual_code", "scripts/codesys/patch_textual_code.py")

        with self.assertRaises(ValueError):
            module.apply_text_replacement("a := 1;", "missing", "new")

    def test_patch_and_rebuild_summary_reports_error_state(self) -> None:
        module = load_module("patch_and_rebuild", "scripts/codesys/patch_and_rebuild.py")

        summary = module.workflow_summary(
            "archive.projectarchive",
            "patched.project",
            {"changed": True},
            [{"severity": "Error", "message": "compile failed"}],
        )

        self.assertEqual(summary["kind"], "patch_rebuild_summary")
        self.assertTrue(summary["build_has_errors"])

    def test_patch_and_rebuild_classifies_syntax_errors(self) -> None:
        module = load_module("patch_and_rebuild", "scripts/codesys/patch_and_rebuild.py")

        self.assertEqual(module.classify_message("syntax error: unexpected END_IF"), "st_syntax_error")


if __name__ == "__main__":
    unittest.main()
