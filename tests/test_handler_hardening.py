import importlib.util
from pathlib import Path
import unittest


HANDLERS = Path(__file__).resolve().parents[1] / "scripts" / "bridge" / "handlers"


def load(name):
    spec = importlib.util.spec_from_file_location(
        "hardening_" + name,
        HANDLERS / (name + ".py"),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


st_objects = load("st_objects")
apply_st_change = load("apply_st_change")
build_project = load("build_project")
save_project = load("save_project")


class Document:
    def __init__(self, owner, text=""):
        self.owner = owner
        self.text = text
        self.distort_from = None
        self.distort_to = None
        self.failure = None

    def replace(self, text):
        if self.failure is not None:
            raise self.failure
        if text == self.distort_from:
            text = self.distort_to
        self.text = text
        self.owner.mark_dirty()


class Object:
    next_guid = 1

    def __init__(self, name, declaration=None, implementation=None):
        self.name = name
        self.guid = "guid-%d" % Object.next_guid
        Object.next_guid += 1
        self.type = "MockObject"
        self.parent = None
        self._project = None
        self._children = []
        self.has_textual_declaration = declaration is not None
        self.has_textual_implementation = implementation is not None
        self.rebuild_count = 0
        if declaration is not None:
            self.textual_declaration = Document(self, declaration)
        if implementation is not None:
            self.textual_implementation = Document(self, implementation)

    def bind(self, project):
        self._project = project
        for child in self._children:
            child.bind(project)

    def mark_dirty(self):
        if self._project is not None:
            self._project.dirty = True

    def get_name(self, _qualified):
        return self.name

    def get_children(self, _recursive):
        return list(self._children)

    def add(self, child):
        child.parent = self
        child.bind(self._project)
        self._children.append(child)
        self.mark_dirty()
        return child

    def remove(self):
        self.parent._children.remove(self)
        self.parent.mark_dirty()

    def create_program(self, name):
        return self.add(Object(name, "PROGRAM %s" % name, ""))

    def create_function_block(self, name):
        return self.add(Object(name, "FUNCTION_BLOCK %s" % name, ""))

    def create_function(self, name, return_type):
        return self.add(Object(name, "FUNCTION %s : %s" % (name, return_type), ""))

    def create_method(self, name, return_type=None):
        suffix = " : %s" % return_type if return_type else ""
        return self.add(Object(name, "METHOD %s%s" % (name, suffix), ""))

    def rebuild(self):
        self.rebuild_count += 1
        if self._project is not None and self._project.rebuild_hook is not None:
            self._project.rebuild_hook()


class Project:
    def __init__(self):
        self.path = r"C:\test\CodesysTestPRG.project"
        self.active_application = Object("Application")
        self.active_application.bind(self)
        self.dirty = False
        self.saved = 0
        self.keep_dirty_after_save = False
        self.check_count = 0
        self.check_hook = None
        self.rebuild_hook = None

    def save(self):
        self.saved += 1
        if not self.keep_dirty_after_save:
            self.dirty = False

    def check_all_pool_objects(self):
        self.check_count += 1
        if self.check_hook is not None:
            self.check_hook()


def create(project, kind, name, return_type=None, parent="Application", implementation=""):
    args = {
        "operation": "create",
        "parentPath": parent,
        "name": name,
        "objectType": kind,
        "implementation": implementation,
    }
    if return_type is not None:
        args["returnType"] = return_type
    return st_objects.run(project, args)


class SelectorAndIoTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()

    def test_guid_and_path_must_identify_the_same_object(self):
        first = create(self.project, "PRG", "CodexTest_First")["object"]
        second = create(self.project, "PRG", "CodexTest_Second")["object"]
        with self.assertRaisesRegex(ValueError, "selector mismatch"):
            st_objects.run(self.project, {
                "operation": "read",
                "guid": first["guid"],
                "path": second["path"],
            })
        matched = st_objects.run(self.project, {
            "operation": "read",
            "guid": "{%s}" % first["guid"].upper(),
            "path": first["path"],
            "objectType": "PRG",
        })
        self.assertEqual(matched["object"]["guid"], first["guid"])

    def test_duplicate_path_is_rejected_even_when_guid_is_present(self):
        first = self.project.active_application.add(
            Object("CodexTest_Duplicate", "PROGRAM CodexTest_Duplicate", "")
        )
        self.project.active_application.add(
            Object("CodexTest_Duplicate", "PROGRAM CodexTest_Duplicate", "")
        )
        with self.assertRaisesRegex(ValueError, "path is ambiguous"):
            st_objects.run(self.project, {
                "operation": "read",
                "guid": first.guid,
                "path": "Application.CodexTest_Duplicate",
            })

    def test_expected_object_type_is_checked_for_read_and_update(self):
        current = create(self.project, "PRG", "CodexTest_PRG")["object"]
        for operation in ("read", "update"):
            with self.assertRaisesRegex(ValueError, "Object type mismatch"):
                st_objects.run(self.project, {
                    "operation": operation,
                    "guid": current["guid"],
                    "path": current["path"],
                    "objectType": "FUNCTION_BLOCK",
                    "expectedHash": current["contentHash"],
                })

    def test_document_object_string_is_never_accepted_as_source(self):
        class OpaqueDocument:
            def __str__(self):
                return "PROGRAM LeakedFromObjectString"

        obj = Object("Opaque")
        obj.has_textual_declaration = True
        obj.textual_declaration = OpaqueDocument()
        with self.assertRaisesRegex(ValueError, "Cannot read textual_declaration"):
            st_objects.common.read_document(obj, "textual_declaration")
        self.assertIsNone(
            st_objects.common.read_document(obj, "textual_declaration", False)
        )

    def test_type_inference_skips_leading_comments_and_pragmas(self):
        obj = Object(
            "CodexTest_FB",
            "(* generated *)\n{attribute 'qualified_only'}\nFUNCTION_BLOCK CodexTest_FB",
            "",
        )
        self.assertEqual(st_objects.common.infer_type(obj), "FUNCTION_BLOCK")

    def test_function_requires_return_type_with_custom_declaration(self):
        with self.assertRaisesRegex(ValueError, "returnType is required"):
            st_objects.run(self.project, {
                "operation": "create",
                "parentPath": "Application",
                "name": "CodexTest_FN",
                "objectType": "FUNCTION",
                "declaration": "FUNCTION CodexTest_FN : INT",
                "implementation": "CodexTest_FN := 1;",
            })
        self.assertEqual(self.project.active_application.get_children(False), [])

    def test_created_type_mismatch_is_removed(self):
        with self.assertRaisesRegex(ValueError, "changed object type") as raised:
            st_objects.run(self.project, {
                "operation": "create",
                "parentPath": "Application",
                "name": "CodexTest_PRG",
                "objectType": "PRG",
                "declaration": "FUNCTION_BLOCK CodexTest_PRG",
                "implementation": "",
            })
        self.assertTrue(raised.exception.rolledBack)
        self.assertEqual(self.project.active_application.get_children(False), [])

    def test_update_readback_mismatch_restores_original_text(self):
        current = create(
            self.project,
            "FUNCTION_BLOCK",
            "CodexTest_FB",
            implementation="x := 0;",
        )["object"]
        self.project.save()
        _, obj, _ = st_objects.common.find_object(
            self.project,
            current["path"],
            current["guid"],
            True,
        )
        obj.textual_implementation.distort_from = "x := 1;"
        obj.textual_implementation.distort_to = "x := 999;"
        with self.assertRaisesRegex(ValueError, "did not retain") as raised:
            st_objects.run(self.project, {
                "operation": "update",
                "guid": current["guid"],
                "path": current["path"],
                "objectType": "FUNCTION_BLOCK",
                "expectedHash": current["contentHash"],
                "implementation": "x := 1;",
            })
        self.assertTrue(raised.exception.rolledBack)
        restored = st_objects.run(self.project, {
            "operation": "read",
            "guid": current["guid"],
            "path": current["path"],
        })["object"]
        self.assertEqual(restored["implementation"], "x := 0;")
        self.assertEqual(restored["contentHash"], current["contentHash"])


class DeleteTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.fb = create(self.project, "FUNCTION_BLOCK", "CodexTest_FB")["object"]
        self.method = create(
            self.project,
            "METHOD",
            "CodexTest_Method",
            "BOOL",
            self.fb["path"],
        )["object"]
        self.project.save()

    def test_method_delete_checks_hash_and_saves_success(self):
        saved_before = self.project.saved
        with self.assertRaisesRegex(ValueError, "expectedHash is required"):
            st_objects.run(self.project, {
                "operation": "delete",
                "guid": self.method["guid"],
                "path": self.method["path"],
                "objectType": "METHOD",
            })
        self.assertEqual(self.project.saved, saved_before)
        with self.assertRaisesRegex(ValueError, "content_conflict"):
            st_objects.run(self.project, {
                "operation": "delete",
                "guid": self.method["guid"],
                "path": self.method["path"],
                "objectType": "METHOD",
                "expectedHash": "stale",
            })
        self.assertEqual(self.project.saved, saved_before)
        result = st_objects.run(self.project, {
            "operation": "delete",
            "guid": self.method["guid"],
            "path": self.method["path"],
            "objectType": "METHOD",
            "expectedHash": self.method["contentHash"],
        })
        self.assertEqual(result["operation"], "deleted")
        self.assertTrue(result["saveRequested"])
        self.assertTrue(result["saved"])
        self.assertFalse(result["projectDirtyAfter"])
        with self.assertRaisesRegex(ValueError, "not found"):
            st_objects.run(self.project, {
                "operation": "read",
                "guid": self.method["guid"],
            })

    def test_non_method_delete_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Only METHOD"):
            st_objects.run(self.project, {
                "operation": "delete",
                "guid": self.fb["guid"],
                "path": self.fb["path"],
                "objectType": "FUNCTION_BLOCK",
                "expectedHash": self.fb["contentHash"],
            })


class Severity:
    FatalError = 1
    Error = 2
    Warning = 4
    Information = 8
    Text = 16


class Message:
    def __init__(self, severity, text, obj=None):
        self.severity = severity
        self.prefix = "C"
        self.number = "0001"
        self.text = text
        self.object = obj
        self.position = "(1,1)"


class DiagnosticObject:
    def __init__(self, name, path, guid):
        self.name = name
        self.path = path
        self.guid = guid

    def get_name(self, qualified):
        # CODESYS get_name(True) requests a localized name; it is not a
        # qualified project path.  Path resolution must use the GUID/tree.
        return self.name

    def get_children(self, _recursive):
        return []


class BuildCommand:
    def __init__(self, execute_error=None):
        self.tokens = ["project", "checkallapplicationobjects"]
        self.guid = build_project.CHECK_ALL_APPLICATION_GUID
        self.name = "Check all Application Objects"
        self.execute_error = execute_error
        self.execute_hook = None
        self.execute_count = 0

    def execute(self):
        self.execute_count += 1
        if self.execute_error is not None:
            raise self.execute_error
        if self.execute_hook is not None:
            self.execute_hook()


class BuildCommands:
    def __init__(self, command=None, missing=False):
        self.command = command or BuildCommand()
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
        clear_resets=False,
        commands=None,
    ):
        self.messages = list(messages or [])
        self.clear_error = clear_error
        self.read_error = read_error
        self.clear_resets = clear_resets
        self.cleared = 0
        self.commands = commands or BuildCommands()

    def clear_messages(self, _category):
        self.cleared += 1
        if self.clear_error is not None:
            raise self.clear_error
        if self.clear_resets:
            self.messages = []

    def get_message_objects(self, _category, _mask):
        if self.read_error is not None:
            raise self.read_error
        return list(self.messages)


class BuildApplication:
    def __init__(self, rebuild_error=None):
        self.rebuild_error = rebuild_error
        self.rebuild_count = 0
        self._children = []

    def get_name(self, _qualified):
        return "Application"

    def get_children(self, _recursive):
        return list(self._children)

    def rebuild(self):
        self.rebuild_count += 1
        if self.rebuild_error is not None:
            raise self.rebuild_error


class BuildProject:
    def __init__(self, application=None, dirty=False, check_error=None):
        self.path = r"C:\test\CodesysTestPRG.project"
        self.active_application = application or BuildApplication()
        self.dirty = dirty
        self.saved = 0
        self.keep_dirty_after_save = False
        self.check_error = check_error
        self.check_count = 0

    def save(self):
        self.saved += 1
        if not self.keep_dirty_after_save:
            self.dirty = False

    def check_all_pool_objects(self):
        self.check_count += 1
        if self.check_error is not None:
            raise self.check_error


class DataTargetCommon:
    """Small stand-in for data_common used to verify Build domain routing."""

    def __init__(self, description):
        self.description = dict(description)
        self.calls = []
        self.target = Object(self.description["name"], self.description["source"])
        self.target.guid = self.description["guid"]

    def find_object(
        self,
        project,
        path=None,
        guid=None,
        supported_only=False,
        expected_type=None,
    ):
        self.calls.append({
            "path": path,
            "guid": guid,
            "supportedOnly": supported_only,
            "expectedType": expected_type,
        })
        if path != self.description["path"] or guid != self.description["guid"]:
            raise ValueError("data selector mismatch")
        if expected_type != self.description["objectType"]:
            raise ValueError("data object type mismatch")
        return project.active_application, self.target, path.split(".")

    def describe(self, _target, _parts):
        return dict(self.description)


class BuildHandlerTests(unittest.TestCase):
    def setUp(self):
        self.original_scriptengine = build_project.scriptengine
        self.original_data_common = build_project.data_common

    def tearDown(self):
        build_project.scriptengine = self.original_scriptengine
        build_project.data_common = self.original_data_common

    def configure(self, runtime_system):
        class ScriptEngine:
            system = runtime_system
            Severity = Severity

        build_project.scriptengine = ScriptEngine

    def test_warning_is_success_and_dirty_project_is_saved(self):
        runtime = RuntimeSystem([Message(Severity.Warning, "intentional warning")])
        self.configure(runtime)
        project = BuildProject(dirty=True)
        result = build_project.run(project, {})
        self.assertTrue(result["buildSucceeded"])
        self.assertEqual(result["warningCount"], 1)
        self.assertEqual(result["errorCount"], 0)
        self.assertTrue(result["diagnosticsAvailable"])
        self.assertTrue(result["diagnosticsReliable"])
        self.assertTrue(result["projectDirtyBefore"])
        self.assertFalse(result["projectDirtyAfter"])
        self.assertEqual(project.saved, 1)
        self.assertEqual(runtime.commands.command.execute_count, 1)
        self.assertEqual(project.active_application.rebuild_count, 1)
        self.assertEqual(
            result["buildMode"],
            "check_all_application_objects_then_application_rebuild",
        )
        self.assertTrue(result["coverage"]["allApplicationObjectsClaimed"])
        self.assertEqual(
            result["coverage"]["applicationObjects"]["scope"],
            "all_objects_of_active_application",
        )
        self.assertEqual(
            result["limitation"]["commandInterface"],
            "fixed_internal_command",
        )
        self.assertEqual(
            result["diagnostics"][0]["stages"],
            ["check_all_application_objects", "active_application_rebuild"],
        )

    def test_diagnostic_preserves_raw_text_and_qualified_object_path(self):
        diagnostic_object = DiagnosticObject(
            "CodexTest_PRG",
            "Application.CodexTest_PRG",
            "diagnostic-guid",
        )
        runtime = RuntimeSystem([
            Message(Severity.Warning, "compiler supplied text", diagnostic_object)
        ])
        self.configure(runtime)
        project = BuildProject()
        project.active_application._children.append(diagnostic_object)
        result = build_project.run(project, {})
        diagnostic = result["diagnostics"][0]
        self.assertEqual(diagnostic["rawDiagnosticText"], "compiler supplied text")
        self.assertEqual(diagnostic["objectPath"], "Application.CodexTest_PRG")
        self.assertEqual(diagnostic["objectName"], "CodexTest_PRG")
        self.assertEqual(diagnostic["objectGuid"], "diagnostic-guid")

    def test_compiler_error_raises_with_failed_build_result(self):
        runtime = RuntimeSystem([Message(Severity.Error, "intentional error")])
        self.configure(runtime)
        with self.assertRaisesRegex(ValueError, "compiler error") as raised:
            build_project.run(BuildProject(), {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertEqual(result["errorCount"], 1)
        self.assertEqual(raised.exception.diagnostics[0]["text"], "intentional error")
        self.assertEqual(result["stages"][0]["name"], "check_all_application_objects")
        self.assertEqual(result["stages"][0]["status"], "compiler_errors")

    def test_check_all_command_exception_fails_closed_before_rebuild(self):
        command = BuildCommand(RuntimeError("check command failed"))
        runtime = RuntimeSystem(commands=BuildCommands(command))
        self.configure(runtime)
        project = BuildProject()
        with self.assertRaisesRegex(ValueError, "check command failed") as raised:
            build_project.run(project, {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertEqual(command.execute_count, 1)
        self.assertEqual(project.active_application.rebuild_count, 0)
        self.assertEqual(result["buildMode"], "check_all_application_objects")

    def test_missing_check_all_command_fails_closed_before_rebuild(self):
        self.configure(RuntimeSystem(commands=BuildCommands(missing=True)))
        project = BuildProject()
        with self.assertRaisesRegex(RuntimeError, "missing command") as raised:
            build_project.run(project, {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertEqual(result["buildMode"], "not_started")
        self.assertEqual(project.active_application.rebuild_count, 0)

    def test_check_all_command_must_preserve_dirty_state_for_ordinary_build(self):
        runtime = RuntimeSystem()
        self.configure(runtime)
        project = BuildProject()
        runtime.commands.command.execute_hook = lambda: setattr(
            project,
            "dirty",
            True,
        )

        with self.assertRaisesRegex(ValueError, "dirty state changed") as raised:
            build_project.run(project, {})

        stage = raised.exception.buildResult["stages"][0]
        self.assertFalse(stage["projectDirtyUnchanged"])
        self.assertEqual(project.active_application.rebuild_count, 0)

    def test_message_read_failure_is_indeterminate_not_success(self):
        self.configure(RuntimeSystem(read_error=RuntimeError("message API failed")))
        with self.assertRaisesRegex(RuntimeError, "indeterminate") as raised:
            build_project.run(BuildProject(), {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["diagnosticsAvailable"])
        self.assertFalse(result["diagnosticsReliable"])
        self.assertEqual(result["diagnostics"], [])
        self.assertIn("message API failed", result["diagnosticReadError"])
        self.assertEqual(result["stages"][0]["name"], "check_all_application_objects")

    def test_application_rebuild_message_read_failure_is_not_success(self):
        class FailSecondRead(RuntimeSystem):
            def __init__(self):
                RuntimeSystem.__init__(self)
                self.read_count = 0

            def get_message_objects(self, category, mask):
                self.read_count += 1
                if self.read_count == 2:
                    raise RuntimeError("rebuild messages unavailable")
                return RuntimeSystem.get_message_objects(self, category, mask)

        runtime = FailSecondRead()
        self.configure(runtime)
        project = BuildProject()
        with self.assertRaisesRegex(RuntimeError, "indeterminate") as raised:
            build_project.run(project, {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertEqual(runtime.commands.command.execute_count, 1)
        self.assertEqual(project.active_application.rebuild_count, 1)
        self.assertEqual(result["stages"][-1]["name"], "active_application_rebuild")
        self.assertEqual(result["stages"][-1]["status"], "diagnostic_read_failed")
        self.assertIn("rebuild messages unavailable", result["diagnosticReadError"])

    def test_message_clear_failure_is_indeterminate_not_success(self):
        self.configure(RuntimeSystem(clear_error=RuntimeError("clear failed")))
        project = BuildProject()
        with self.assertRaisesRegex(RuntimeError, "indeterminate") as raised:
            build_project.run(project, {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["diagnosticsAvailable"])
        self.assertFalse(result["diagnosticsReliable"])
        self.assertIn("clear failed", result["diagnosticClearError"])
        self.assertEqual(project.active_application.rebuild_count, 0)

    def test_rebuild_exception_keeps_structured_context_with_empty_messages(self):
        self.configure(RuntimeSystem())
        project = BuildProject(BuildApplication(RuntimeError("localized build failure")))
        with self.assertRaisesRegex(ValueError, "localized build failure") as raised:
            build_project.run(project, {"save": False})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertIn("localized build failure", result["buildException"])
        self.assertEqual(result["diagnostics"], [])
        self.assertTrue(result["diagnosticsAvailable"])
        self.assertTrue(result["diagnosticsReliable"])
        self.assertGreaterEqual(result["durationMs"], 0)
        self.assertEqual(result["stages"][-1]["name"], "active_application_rebuild")

    def test_method_target_is_read_back_without_parent_anchor_or_mutation(self):
        runtime = RuntimeSystem(clear_resets=True)
        self.configure(runtime)
        project = Project()
        project.check_hook = lambda: setattr(runtime, "messages", [])
        project.rebuild_hook = lambda: setattr(runtime, "messages", [])
        create(project, "FUNCTION_BLOCK", "CodexTest_FB")
        method = create(
            project,
            "METHOD",
            "CodexTest_Method",
            parent="Application.CodexTest_FB",
        )["object"]
        project.save()

        result = build_project.run(project, {"save": False}, {
            "guid": method["guid"],
            "path": method["path"],
            "objectType": method["objectType"],
            "parentPath": method["parentPath"],
            "contentHash": method["contentHash"],
        })

        self.assertTrue(result["buildSucceeded"])
        self.assertEqual(result["targetedCompile"]["target"]["guid"], method["guid"])
        self.assertEqual(result["targetedCompile"]["readback"]["guid"], method["guid"])
        self.assertTrue(result["targetedCompile"]["selectorValidated"])
        self.assertTrue(result["targetedCompile"]["readbackVerified"])
        self.assertFalse(result["targetedCompile"]["projectPropertiesMutated"])
        self.assertEqual(
            result["coverage"]["targetedApplicationObject"]["scope"],
            "exact_selector_with_all_application_objects_check",
        )
        self.assertEqual(
            result["coverage"]["targetedApplicationObject"]["status"],
            "covered_by_check_all_application_objects",
        )
        self.assertTrue(
            result["coverage"]["targetedApplicationObject"]["compileCoverageProven"]
        )
        self.assertFalse(project.dirty)
        self.assertEqual(project.active_application.rebuild_count, 1)

    def test_four_supported_target_types_are_covered_without_property_mutation(self):
        runtime = RuntimeSystem(clear_resets=True)
        self.configure(runtime)
        project = Project()
        prg = create(project, "PRG", "CodexTest_PRG")["object"]
        fb = create(project, "FUNCTION_BLOCK", "CodexTest_FB")["object"]
        function = create(
            project,
            "FUNCTION",
            "CodexTest_FN",
            return_type="INT",
        )["object"]
        method = create(
            project,
            "METHOD",
            "CodexTest_Method",
            parent=fb["path"],
        )["object"]
        project.save()

        for target in (prg, fb, function, method):
            result = build_project.run(project, {"save": False}, {
                "guid": target["guid"],
                "path": target["path"],
                "objectType": target["objectType"],
                "parentPath": target["parentPath"],
                "contentHash": target["contentHash"],
            })
            coverage = result["coverage"]["targetedApplicationObject"]
            self.assertEqual(
                coverage["status"],
                "covered_by_check_all_application_objects",
            )
            self.assertTrue(coverage["compileCoverageProven"])
            self.assertFalse(coverage["projectPropertiesMutated"])

        source = (HANDLERS / "build_project.py").read_text(encoding="utf-8")
        self.assertNotIn("link_always", source)
        self.assertNotIn("build_properties", source)
        self.assertEqual(runtime.commands.command.execute_count, 4)
        self.assertFalse(project.dirty)

    def test_data_target_is_exactly_validated_read_back_and_covered(self):
        runtime = RuntimeSystem(clear_resets=True)
        self.configure(runtime)
        project = BuildProject()
        description = {
            "guid": "data-guid-1",
            "path": "Application.CodexTest_Struct",
            "name": "CodexTest_Struct",
            "objectType": "STRUCTURE",
            "parentPath": "Application",
            "source": "TYPE CodexTest_Struct : STRUCT END_STRUCT END_TYPE",
            "contentHash": "data-hash-1",
        }
        common = DataTargetCommon(description)
        build_project.data_common = common
        selector = {
            "domain": "data",
            "guid": description["guid"],
            "path": description["path"],
            "objectType": description["objectType"],
            "parentPath": description["parentPath"],
            "contentHash": description["contentHash"],
        }

        result = build_project.run(project, {"save": False}, selector)

        self.assertTrue(result["buildSucceeded"])
        self.assertEqual(result["targetedCompile"]["domain"], "data")
        self.assertEqual(result["targetedCompile"]["target"]["domain"], "data")
        self.assertEqual(result["targetedCompile"]["readback"], {
            "domain": "data",
            "guid": description["guid"],
            "path": description["path"],
            "name": description["name"],
            "objectType": description["objectType"],
            "parentPath": description["parentPath"],
            "contentHash": description["contentHash"],
        })
        coverage = result["coverage"]["targetedApplicationObject"]
        self.assertEqual(coverage["domain"], "data")
        self.assertEqual(
            coverage["scope"],
            "exact_data_selector_with_all_application_objects_check",
        )
        self.assertEqual(
            coverage["status"],
            "covered_by_check_all_application_objects",
        )
        self.assertTrue(coverage["compileCoverageProven"])
        self.assertFalse(coverage["projectPropertiesMutated"])
        self.assertEqual(len(common.calls), 2)
        self.assertTrue(all(row["supportedOnly"] for row in common.calls))
        self.assertTrue(all(
            row["expectedType"] == "STRUCTURE" for row in common.calls
        ))
        self.assertEqual(runtime.commands.command.execute_count, 1)
        self.assertEqual(project.active_application.rebuild_count, 1)
        self.assertFalse(project.dirty)

    def test_data_target_parent_and_hash_mismatch_fail_before_compile(self):
        runtime = RuntimeSystem(clear_resets=True)
        self.configure(runtime)
        project = BuildProject()
        description = {
            "guid": "data-guid-2",
            "path": "Application.CodexTest_GVL",
            "name": "CodexTest_GVL",
            "objectType": "GVL",
            "parentPath": "Application",
            "source": "VAR_GLOBAL END_VAR",
            "contentHash": "data-hash-2",
        }
        build_project.data_common = DataTargetCommon(description)
        selector = {
            "domain": "data",
            "guid": description["guid"],
            "path": description["path"],
            "objectType": description["objectType"],
            "parentPath": "Application.Wrong",
            "contentHash": description["contentHash"],
        }

        with self.assertRaisesRegex(RuntimeError, "parentPath changed") as raised:
            build_project.run(project, {"save": False}, selector)

        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertEqual(result["buildMode"], "not_started")
        self.assertEqual(runtime.commands.command.execute_count, 0)
        self.assertEqual(project.active_application.rebuild_count, 0)

        selector["parentPath"] = description["parentPath"]
        selector["contentHash"] = "stale-hash"
        with self.assertRaisesRegex(RuntimeError, "contentHash changed"):
            build_project.run(project, {"save": False}, selector)
        self.assertEqual(runtime.commands.command.execute_count, 0)

    def test_data_domain_rejects_noncanonical_domain_and_object_type(self):
        description = {
            "guid": "data-guid-3",
            "path": "Application.CodexTest_Data",
            "name": "CodexTest_Data",
            "objectType": "STRUCTURE",
            "parentPath": "Application",
            "source": "TYPE CodexTest_Data : STRUCT END_STRUCT END_TYPE",
            "contentHash": "data-hash-3",
        }
        common = DataTargetCommon(description)
        build_project.data_common = common
        project = BuildProject()
        selector = {
            "domain": "Data",
            "guid": description["guid"],
            "path": description["path"],
            "objectType": description["objectType"],
            "parentPath": description["parentPath"],
            "contentHash": description["contentHash"],
        }
        with self.assertRaisesRegex(ValueError, "domain must be one of"):
            build_project.resolve_target(project, selector)
        selector["domain"] = "data"
        for object_type in ("DUT", "PRG"):
            selector["objectType"] = object_type
            with self.assertRaisesRegex(ValueError, "Unsupported data target"):
                build_project.resolve_target(project, selector)
        self.assertEqual(common.calls, [])

    def test_target_readback_change_fails_closed_and_never_claims_success(self):
        runtime = RuntimeSystem(clear_resets=True)
        self.configure(runtime)
        project = Project()
        current = create(project, "PRG", "CodexTest_PRG")["object"]
        project.save()
        _, target_object, _ = st_objects.common.find_object(
            project,
            current["path"],
            current["guid"],
            True,
        )
        project.check_hook = lambda: setattr(runtime, "messages", [])
        project.rebuild_hook = lambda: target_object.textual_implementation.replace(
            "changed during rebuild"
        )

        with self.assertRaisesRegex(ValueError, "clean saved project") as raised:
            build_project.run(project, {"save": False}, {
                "guid": current["guid"],
                "path": current["path"],
                "objectType": current["objectType"],
                "parentPath": current["parentPath"],
                "contentHash": current["contentHash"],
            })

        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertFalse(result["targetedCompile"]["readbackVerified"])
        self.assertFalse(result["finalProjectClean"])
        self.assertEqual(result["stages"][-1]["name"], "target_selector_readback")
        self.assertFalse(result["stages"][-1]["succeeded"])

    def test_external_target_selector_is_rejected_before_build(self):
        with self.assertRaisesRegex(ValueError, "only from apply_st_change"):
            build_project.run(BuildProject(), {"targetSelector": {}})

    def test_save_false_preserves_dirty_state(self):
        self.configure(RuntimeSystem())
        project = BuildProject(dirty=True)
        result = build_project.run(project, {"save": False})
        self.assertTrue(result["projectDirtyBefore"])
        self.assertTrue(result["projectDirtyAfter"])
        self.assertEqual(project.saved, 0)

    def test_build_does_not_start_when_save_leaves_project_dirty(self):
        self.configure(RuntimeSystem())
        application = BuildApplication()
        project = BuildProject(application, dirty=True)
        project.keep_dirty_after_save = True
        with self.assertRaisesRegex(RuntimeError, "build was not started") as raised:
            build_project.run(project, {})
        result = raised.exception.buildResult
        self.assertFalse(result["buildSucceeded"])
        self.assertEqual(result["buildMode"], "not_started")
        self.assertTrue(result["projectDirtyAfter"])
        self.assertFalse(result["diagnosticsAvailable"])
        self.assertEqual(application.rebuild_count, 0)


class SaveHandlerTests(unittest.TestCase):
    def test_save_reports_dirty_transition(self):
        project = BuildProject(dirty=True)
        result = save_project.run(project, {})
        self.assertTrue(result["saved"])
        self.assertTrue(result["projectDirtyBefore"])
        self.assertFalse(result["projectDirtyAfter"])

    def test_save_rejects_project_that_remains_dirty(self):
        project = BuildProject(dirty=True)
        project.keep_dirty_after_save = True
        with self.assertRaisesRegex(RuntimeError, "remains dirty") as raised:
            save_project.run(project, {})
        self.assertTrue(raised.exception.saveResult["saved"])
        self.assertTrue(raised.exception.saveResult["projectDirtyAfter"])


class ApplyTransactionTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.original_build = apply_st_change.build_project.run
        self.original_build_scriptengine = apply_st_change.build_project.scriptengine
        self.original_restore = apply_st_change.restore_update

    def tearDown(self):
        apply_st_change.build_project.run = self.original_build
        apply_st_change.build_project.scriptengine = self.original_build_scriptengine
        apply_st_change.restore_update = self.original_restore

    def configure_real_build(self, runtime_system):
        class ScriptEngine:
            system = runtime_system
            Severity = Severity

        apply_st_change.build_project.scriptengine = ScriptEngine

    def change(self, name="CodexTest_PRG"):
        return {
            "changeOperation": "create",
            "change": {
                "parentPath": "Application",
                "name": name,
                "objectType": "PRG",
                "implementation": "",
            },
        }

    def test_compile_failure_rolls_back_saves_rebuilds_and_verifies(self):
        calls = [0]
        failed = {
            "buildSucceeded": False,
            "diagnostics": [{"severity": "Error", "text": "intentional"}],
        }
        recovered = {"buildSucceeded": True, "diagnostics": []}

        def build(_project, _args, _target=None):
            calls[0] += 1
            return failed if calls[0] == 1 else recovered

        apply_st_change.build_project.run = build
        with self.assertRaisesRegex(ValueError, "rolled back") as raised:
            apply_st_change.run(self.project, self.change())
        self.assertTrue(raised.exception.rolledBack)
        self.assertIs(raised.exception.buildResult, failed)
        self.assertIs(raised.exception.rollbackBuild, recovered)
        self.assertFalse(self.project.dirty)
        self.assertEqual(self.project.active_application.get_children(False), [])

    def test_pool_diagnostic_for_exact_target_deletes_create_and_rebuilds_rollback(self):
        runtime = RuntimeSystem(clear_resets=True)
        self.configure_real_build(runtime)

        def check_pool_object():
            bad = None
            for child in self.project.active_application.get_children(False):
                if child.name == "CodexTest_UnusedBad":
                    bad = child
                    break
            if bad is not None:
                runtime.messages = [
                    Message(Severity.Error, "Unknown type MissingType", bad)
                ]
            else:
                runtime.messages = []

        runtime.commands.command.execute_hook = check_pool_object
        self.project.rebuild_hook = lambda: setattr(runtime, "messages", [])
        change = self.change("CodexTest_UnusedBad")
        change["change"]["declaration"] = (
            "PROGRAM CodexTest_UnusedBad\n"
            "VAR\n"
            "    badValue : MissingType;\n"
            "END_VAR"
        )

        with self.assertRaisesRegex(ValueError, "rolled back") as raised:
            apply_st_change.run(self.project, change)

        self.assertTrue(raised.exception.rolledBack)
        failed = raised.exception.buildResult
        self.assertFalse(failed["buildSucceeded"])
        self.assertEqual(
            failed["diagnostics"][0]["stages"],
            ["check_all_application_objects"],
        )
        self.assertEqual(
            failed["coverage"]["targetedApplicationObject"]["status"],
            "failed_in_check_all_application_objects",
        )
        self.assertTrue(
            failed["coverage"]["targetedApplicationObject"]["compileCoverageProven"]
        )
        self.assertTrue(failed["coverage"]["allApplicationObjectsClaimed"])
        self.assertTrue(raised.exception.rollbackBuild["buildSucceeded"])
        self.assertEqual(runtime.commands.command.execute_count, 2)
        self.assertEqual(self.project.active_application.rebuild_count, 1)
        self.assertEqual(self.project.active_application.get_children(False), [])
        self.assertFalse(self.project.dirty)

    def test_failed_rollback_build_is_preserved_and_not_confirmed(self):
        calls = [0]
        failed_change = {
            "buildSucceeded": False,
            "diagnostics": [{"severity": "Error", "text": "change failed"}],
        }
        failed_rollback = {
            "buildSucceeded": False,
            "diagnostics": [{"severity": "Error", "text": "baseline failed"}],
        }

        def build(_project, _args, _target=None):
            calls[0] += 1
            return failed_change if calls[0] == 1 else failed_rollback

        apply_st_change.build_project.run = build
        with self.assertRaisesRegex(ValueError, "rollback was not confirmed") as raised:
            apply_st_change.run(self.project, self.change())
        self.assertFalse(raised.exception.rolledBack)
        self.assertIs(raised.exception.rollbackBuild, failed_rollback)
        self.assertIn("Rollback build", raised.exception.rollbackError)

    def test_restore_failure_is_reported_separately(self):
        created = create(
            self.project,
            "FUNCTION_BLOCK",
            "CodexTest_FB",
            implementation="x := 0;",
        )["object"]
        self.project.save()

        def failed_build(_project, _args, _target=None):
            return {
                "buildSucceeded": False,
                "diagnostics": [{"severity": "Error", "text": "intentional"}],
            }

        def failed_restore(_project, _change):
            raise RuntimeError("restore API failed")

        apply_st_change.build_project.run = failed_build
        apply_st_change.restore_update = failed_restore
        with self.assertRaisesRegex(ValueError, "rollback was not confirmed") as raised:
            apply_st_change.run(self.project, {
                "changeOperation": "update",
                "change": {
                    "guid": created["guid"],
                    "path": created["path"],
                    "objectType": "FUNCTION_BLOCK",
                    "expectedHash": created["contentHash"],
                    "implementation": "x := 1;",
                },
            })
        self.assertFalse(raised.exception.rolledBack)
        self.assertIn("restore API failed", raised.exception.rollbackError)
        self.assertIsNone(raised.exception.rollbackBuild)

    def test_internal_write_rollback_is_saved_and_rebuilt(self):
        current = create(
            self.project,
            "FUNCTION_BLOCK",
            "CodexTest_FB",
            implementation="x := 0;",
        )["object"]
        self.project.save()
        _, obj, _ = apply_st_change.st_objects.common.find_object(
            self.project,
            current["path"],
            current["guid"],
            True,
        )
        obj.textual_implementation.distort_from = "x := 1;"
        obj.textual_implementation.distort_to = "x := 999;"
        recovered = {"buildSucceeded": True, "diagnostics": []}
        apply_st_change.build_project.run = lambda _project, _args, _target=None: recovered
        with self.assertRaisesRegex(ValueError, "rolled back") as raised:
            apply_st_change.run(self.project, {
                "changeOperation": "update",
                "change": {
                    "guid": current["guid"],
                    "path": current["path"],
                    "objectType": "FUNCTION_BLOCK",
                    "expectedHash": current["contentHash"],
                    "implementation": "x := 1;",
                },
            })
        self.assertTrue(raised.exception.rolledBack)
        self.assertIs(raised.exception.rollbackBuild, recovered)
        self.assertFalse(self.project.dirty)

    def test_warning_build_succeeds_without_rollback(self):
        warning_build = {
            "buildSucceeded": True,
            "diagnostics": [{"severity": "Warning", "text": "intentional"}],
        }
        apply_st_change.build_project.run = lambda _project, _args, _target=None: warning_build
        result = apply_st_change.run(self.project, self.change("CodexTest_Warning"))
        self.assertIs(result["build"], warning_build)
        self.assertEqual(result["diagnostics"][0]["severity"], "Warning")
        self.assertFalse(result["projectDirtyAfter"])
        self.assertEqual(len(self.project.active_application.get_children(False)), 1)

    def test_save_that_remains_dirty_prevents_success_and_unconfirmed_rollback(self):
        self.project.keep_dirty_after_save = True
        with self.assertRaisesRegex(ValueError, "rollback was not confirmed") as raised:
            apply_st_change.run(self.project, self.change("CodexTest_Dirty"))
        self.assertFalse(raised.exception.rolledBack)
        self.assertIn("remains dirty", raised.exception.rollbackError)
        self.assertEqual(self.project.active_application.get_children(False), [])
        self.assertTrue(self.project.dirty)


if __name__ == "__main__":
    unittest.main()
