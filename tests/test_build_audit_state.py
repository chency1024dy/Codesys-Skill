import importlib.util
from pathlib import Path
import unittest


SKILL = Path(__file__).resolve().parents[1]
HANDLERS = SKILL / "scripts" / "bridge" / "handlers"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_project = load(HANDLERS / "build_project.py", "audit_build_project")
project_state = load(HANDLERS / "project_state.py", "audit_project_state")
install_bridge = load(SKILL / "scripts" / "install_bridge.py", "audit_install_bridge")


class Severity:
    FatalError = 1
    Error = 2
    Warning = 4
    Information = 8
    Text = 16


class Message:
    def __init__(self, severity, text):
        self.severity = severity
        self.prefix = "C"
        self.number = "0373"
        self.text = text
        self.object = None
        self.position = "(1,1)"


class Command:
    def __init__(self, execute_error=None):
        self.tokens = ["project", "checkallapplicationobjects"]
        self.guid = build_project.CHECK_ALL_APPLICATION_GUID
        self.name = "Check all Application Objects"
        self.execute_error = execute_error
        self.execute_count = 0

    def execute(self):
        self.execute_count += 1
        if self.execute_error is not None:
            raise self.execute_error


class Commands:
    def __init__(self, command=None, missing=False):
        self.command = command or Command()
        self.missing = missing

    def __getitem__(self, key):
        if self.missing:
            raise KeyError("missing command")
        if isinstance(key, tuple):
            if key != ("project", "checkallapplicationobjects"):
                raise KeyError(key)
        elif str(key).strip("{}").lower() != str(
            build_project.CHECK_ALL_APPLICATION_GUID
        ).strip("{}").lower():
            raise KeyError(key)
        return self.command


class RuntimeSystem:
    def __init__(
        self,
        messages=None,
        clear_error=None,
        read_error=None,
        commands=None,
    ):
        self.messages = list(messages or [])
        self.clear_error = clear_error
        self.read_error = read_error
        self.clear_count = 0
        self.commands = commands or Commands()

    def clear_messages(self, _category):
        self.clear_count += 1
        if self.clear_error is not None:
            raise self.clear_error

    def get_message_objects(self, _category, _mask):
        if self.read_error is not None:
            raise self.read_error
        return list(self.messages)


class Application:
    def __init__(self, rebuild_error=None):
        self.guid = "application-guid"
        self.rebuild_error = rebuild_error
        self.rebuild_count = 0

    def get_name(self, _qualified):
        return "Application"

    def rebuild(self):
        self.rebuild_count += 1
        if self.rebuild_error is not None:
            raise self.rebuild_error


class ProjectSettings:
    def __init__(self, version):
        self.version = version

    def get_compilerversion(self):
        return self.version


class Project:
    def __init__(self, dirty=False, application=None, check_error=None):
        self.path = r"C:\test\CodesysTestPRG.project"
        self.dirty = dirty
        self.active_application = application or Application()
        self.project_settings = ProjectSettings("3.5.22.20")
        self.save_count = 0
        self.keep_dirty_after_save = False
        self.check_count = 0
        self.check_error = check_error

    def save(self):
        self.save_count += 1
        if not self.keep_dirty_after_save:
            self.dirty = False

    def check_all_pool_objects(self):
        self.check_count += 1
        if self.check_error is not None:
            raise self.check_error


class BuildAuditTests(unittest.TestCase):
    def setUp(self):
        self.original_scriptengine = build_project.scriptengine

    def tearDown(self):
        build_project.scriptengine = self.original_scriptengine

    def configure(self, runtime):
        class ScriptEngine:
            system = runtime
            Severity = Severity

        build_project.scriptengine = ScriptEngine

    def test_warning_is_success_with_current_build_audit(self):
        runtime = RuntimeSystem([Message(Severity.Warning, "intentional warning")])
        self.configure(runtime)

        result = build_project.run(Project(), {})

        self.assertTrue(result["buildSucceeded"])
        self.assertTrue(result["buildInvocationSucceeded"])
        self.assertEqual(
            result["buildMode"],
            "check_all_application_objects_then_application_rebuild",
        )
        self.assertEqual(result["warningCount"], 1)
        self.assertEqual(result["applicationGuid"], "application-guid")
        self.assertEqual(result["diagnosticProvenance"], "current_build")
        self.assertTrue(result["diagnosticsAvailable"])
        self.assertTrue(result["diagnosticsReliable"])
        self.assertTrue(result["buildStartedAtUtc"].endswith("Z"))
        self.assertTrue(result["buildCompletedAtUtc"].endswith("Z"))
        self.assertGreaterEqual(result["durationMs"], 0)
        self.assertTrue(result["coverage"]["allApplicationObjectsClaimed"])
        self.assertEqual(
            result["coverage"]["applicationObjects"]["commandTokens"],
            ["project", "checkallapplicationobjects"],
        )

    def test_compiler_error_preserves_completed_invocation_audit(self):
        self.configure(RuntimeSystem([Message(Severity.Error, "syntax error")]))

        with self.assertRaisesRegex(ValueError, "compiler error") as raised:
            build_project.run(Project(), {})

        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["buildInvocationSucceeded"])
        self.assertEqual(result["errorCount"], 1)
        self.assertEqual(result["diagnosticProvenance"], "current_build")
        self.assertIsNone(result["buildException"])

    def test_clear_failure_still_builds_but_provenance_is_mixed(self):
        runtime = RuntimeSystem(clear_error=RuntimeError("clear failed"))
        self.configure(runtime)
        project = Project()

        with self.assertRaisesRegex(RuntimeError, "indeterminate") as raised:
            build_project.run(project, {})

        result = raised.exception.buildResult
        self.assertEqual(project.active_application.rebuild_count, 0)
        self.assertFalse(result["buildInvocationSucceeded"])
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["diagnosticsAvailable"])
        self.assertFalse(result["diagnosticsReliable"])
        self.assertEqual(result["diagnosticProvenance"], "unavailable")
        self.assertIn("clear failed", result["diagnosticClearError"])

    def test_read_failure_is_unavailable_and_never_success(self):
        runtime = RuntimeSystem(read_error=RuntimeError("read failed"))
        self.configure(runtime)
        project = Project()

        with self.assertRaisesRegex(RuntimeError, "indeterminate") as raised:
            build_project.run(project, {})

        result = raised.exception.buildResult
        self.assertEqual(project.active_application.rebuild_count, 0)
        self.assertFalse(result["buildInvocationSucceeded"])
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["diagnosticsAvailable"])
        self.assertFalse(result["diagnosticsReliable"])
        self.assertEqual(result["diagnosticProvenance"], "unavailable")
        self.assertIn("read failed", result["diagnosticReadError"])

    def test_rebuild_exception_keeps_full_context(self):
        self.configure(RuntimeSystem())
        project = Project(application=Application(RuntimeError("rebuild failed")))

        with self.assertRaisesRegex(ValueError, "rebuild failed") as raised:
            build_project.run(project, {})

        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["buildInvocationSucceeded"])
        self.assertIn("rebuild failed", result["buildException"])
        self.assertEqual(result["applicationGuid"], "application-guid")
        self.assertEqual(result["diagnosticProvenance"], "current_build")
        self.assertIsNotNone(result["buildStartedAtUtc"])
        self.assertIsNotNone(result["buildCompletedAtUtc"])
        self.assertGreaterEqual(result["durationMs"], 0)

    def test_dirty_project_is_saved_before_build(self):
        self.configure(RuntimeSystem())
        project = Project(dirty=True)

        result = build_project.run(project, {})

        self.assertEqual(project.save_count, 1)
        self.assertTrue(result["savedBeforeBuild"])
        self.assertTrue(result["projectDirtyBefore"])
        self.assertFalse(result["projectDirtyAfter"])
        self.assertTrue(result["buildInvocationSucceeded"])

    def test_save_that_remains_dirty_has_not_started_a_build(self):
        self.configure(RuntimeSystem())
        project = Project(dirty=True)
        project.keep_dirty_after_save = True

        with self.assertRaisesRegex(RuntimeError, "build was not started") as raised:
            build_project.run(project, {})

        result = raised.exception.buildResult
        self.assertTrue(result["savedBeforeBuild"])
        self.assertFalse(result["buildInvocationSucceeded"])
        self.assertIsNone(result["buildStartedAtUtc"])
        self.assertIsNone(result["buildCompletedAtUtc"])
        self.assertEqual(result["durationMs"], 0)
        self.assertEqual(result["diagnosticProvenance"], "unavailable")
        self.assertFalse(result["diagnosticsAvailable"])
        self.assertFalse(result["diagnosticsReliable"])
        self.assertEqual(project.active_application.rebuild_count, 0)

    def test_missing_fixed_command_fails_closed_before_rebuild(self):
        self.configure(RuntimeSystem(commands=Commands(missing=True)))
        project = Project()

        with self.assertRaisesRegex(RuntimeError, "missing command"):
            build_project.run(project, {})

        self.assertEqual(project.active_application.rebuild_count, 0)

    def test_fixed_token_lookup_must_match_fixed_command_guid(self):
        command = Command()
        command.guid = "{00000000-0000-0000-0000-000000000000}"
        self.configure(RuntimeSystem(commands=Commands(command)))
        project = Project()

        with self.assertRaisesRegex(RuntimeError, "GUID.*does not exactly match"):
            build_project.run(project, {})

        self.assertEqual(project.active_application.rebuild_count, 0)

    def test_fixed_command_execution_exception_fails_closed(self):
        command = Command(RuntimeError("command failed"))
        self.configure(RuntimeSystem(commands=Commands(command)))
        project = Project()

        with self.assertRaisesRegex(ValueError, "command failed") as raised:
            build_project.run(project, {})

        self.assertEqual(command.execute_count, 1)
        self.assertEqual(project.active_application.rebuild_count, 0)
        self.assertEqual(
            raised.exception.buildResult["stages"][0]["name"],
            "check_all_application_objects",
        )

    def test_information_and_text_messages_are_completion_evidence(self):
        runtime = RuntimeSystem([
            Message(Severity.Information, "check completed"),
            Message(Severity.Text, "0 errors"),
        ])
        self.configure(runtime)

        result = build_project.run(Project(), {})

        evidence = result["completionEvidence"][0]
        self.assertEqual(evidence["informationCount"], 1)
        self.assertEqual(evidence["textCount"], 1)
        self.assertEqual(evidence["basis"], "information_or_text_messages")


class ProjectStateTests(unittest.TestCase):
    def test_state_is_read_only_and_reports_compiler_and_application(self):
        project = Project(dirty=True)

        result = project_state.run(project, {})

        self.assertEqual(result["projectPath"], project.path)
        self.assertTrue(result["dirty"])
        self.assertEqual(result["activeApplication"], {
            "name": "Application",
            "guid": "application-guid",
        })
        self.assertEqual(result["compilerVersion"], "3.5.22.20")
        self.assertEqual(project.save_count, 0)
        self.assertEqual(project.active_application.rebuild_count, 0)
        self.assertTrue(project.dirty)

    def test_compiler_version_is_optional(self):
        project = Project()
        del project.project_settings

        result = project_state.run(project, {})

        self.assertIsNone(result["compilerVersion"])

    def test_installer_bundles_project_state_handler(self):
        self.assertIn(
            Path("handlers/project_state.py"),
            install_bridge.BRIDGE_FILES,
        )


if __name__ == "__main__":
    unittest.main()
