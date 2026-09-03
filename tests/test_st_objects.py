import importlib.util
from pathlib import Path
import unittest


HANDLERS = Path(__file__).resolve().parents[1] / "scripts" / "bridge" / "handlers"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HANDLERS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


st_objects = load("st_objects")
apply_st_change = load("apply_st_change")


class Document:
    def __init__(self, text=""):
        self.text = text

    def replace(self, text):
        self.text = text


class Object:
    next_guid = 1

    def __init__(self, name, declaration=None, implementation=None):
        self.name = name
        self.guid = "guid-%d" % Object.next_guid
        Object.next_guid += 1
        self.type = "MockObject"
        self._children = []
        self.has_textual_declaration = declaration is not None
        self.has_textual_implementation = implementation is not None
        if declaration is not None:
            self.textual_declaration = Document(declaration)
        if implementation is not None:
            self.textual_implementation = Document(implementation)
        self.parent = None

    def get_name(self, _qualified):
        return self.name

    def get_children(self, _recursive):
        return list(self._children)

    def add(self, child):
        child.parent = self
        self._children.append(child)
        return child

    def remove(self):
        self.parent._children.remove(self)

    def create_program(self, name):
        return self.add(Object(name, "PROGRAM %s" % name, ""))

    def create_function_block(self, name):
        return self.add(Object(name, "FUNCTION_BLOCK %s" % name, ""))

    def create_function(self, name, return_type):
        return self.add(Object(name, "FUNCTION %s : %s" % (name, return_type), ""))

    def create_method(self, name, return_type=None):
        suffix = " : %s" % return_type if return_type else ""
        return self.add(Object(name, "METHOD %s%s" % (name, suffix), ""))


class Project:
    def __init__(self):
        self.path = r"C:\test\CodesysTestPRG.project"
        self.active_application = Object("Application")
        self.dirty = False
        self.saved = 0

    def save(self):
        self.saved += 1
        self.dirty = False


class StObjectTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()

    def create(self, kind, name, return_type=None, parent="Application"):
        args = {
            "operation": "create",
            "parentPath": parent,
            "name": name,
            "objectType": kind,
            "implementation": "%s := %s;" % (name, name) if kind == "FUNCTION" else "",
        }
        if return_type:
            args["returnType"] = return_type
        return st_objects.run(self.project, args)

    def test_create_all_supported_types_and_list(self):
        self.create("PRG", "CodexTest_PRG")
        self.create("FUNCTION_BLOCK", "CodexTest_FB")
        self.create("FUNCTION", "CodexTest_FN", "INT")
        self.create("METHOD", "CodexTest_Method", "BOOL", "Application.CodexTest_FB")
        result = st_objects.run(self.project, {"operation": "list"})
        self.assertEqual(
            {row["objectType"] for row in result["objects"]},
            {"PRG", "FUNCTION_BLOCK", "FUNCTION", "METHOD"},
        )

    def test_create_is_idempotent_and_detects_conflict(self):
        created = self.create("PRG", "CodexTest_PRG")
        second = self.create("PRG", "CodexTest_PRG")
        self.assertEqual(created["operation"], "created")
        self.assertEqual(second["operation"], "unchanged")
        with self.assertRaisesRegex(ValueError, "conflict"):
            st_objects.run(self.project, {
                "operation": "create",
                "parentPath": "Application",
                "name": "CodexTest_PRG",
                "objectType": "PRG",
                "implementation": "Different := TRUE;",
            })
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.create("PRG", "codextest_prg")
        self.assertEqual(len(self.project.active_application._children), 1)

    def test_update_requires_matching_hash_and_round_trips(self):
        created = self.create("FUNCTION_BLOCK", "CodexTest_FB")
        current = created["object"]
        updated = st_objects.run(self.project, {
            "operation": "update",
            "guid": current["guid"],
            "expectedHash": current["contentHash"],
            "implementation": "x := x + 1;",
        })
        self.assertEqual(updated["operation"], "updated")
        self.assertEqual(updated["object"]["implementation"], "x := x + 1;")
        with self.assertRaisesRegex(ValueError, "content_conflict"):
            st_objects.run(self.project, {
                "operation": "update",
                "guid": current["guid"],
                "expectedHash": current["contentHash"],
                "implementation": "x := 0;",
            })

    def test_update_and_apply_update_require_expected_hash(self):
        created = self.create("FUNCTION_BLOCK", "CodexTest_FB")
        current = created["object"]

        with self.assertRaisesRegex(ValueError, "expectedHash is required"):
            st_objects.run(self.project, {
                "operation": "update",
                "guid": current["guid"],
                "implementation": "x := 1;",
            })

        with self.assertRaisesRegex(ValueError, "expectedHash is required"):
            apply_st_change.run(self.project, {
                "changeOperation": "update",
                "change": {
                    "guid": current["guid"],
                    "implementation": "x := 2;",
                },
            })

        reread = st_objects.run(self.project, {
            "operation": "read",
            "guid": current["guid"],
        })["object"]
        self.assertEqual(reread["contentHash"], current["contentHash"])
        self.assertEqual(reread["implementation"], current["implementation"])

    def test_content_hash_normalizes_codesys_line_endings(self):
        common = st_objects.common
        self.assertEqual(
            common.content_hash("A\r\nB\r", "C\r\n"),
            common.content_hash("A\nB\n", "C\n"),
        )

    def test_update_can_append_declaration_and_implementation(self):
        created = self.create("FUNCTION_BLOCK", "CodexTest_FB")
        current = created["object"]
        updated = st_objects.run(self.project, {
            "operation": "update",
            "guid": current["guid"],
            "expectedHash": current["contentHash"],
            "appendDeclaration": "\nVAR\n    xExtra : BOOL;\nEND_VAR",
            "appendImplementation": "\nxExtra := TRUE;",
        })
        self.assertIn("xExtra : BOOL", updated["object"]["declaration"])
        self.assertTrue(updated["object"]["implementation"].endswith("xExtra := TRUE;"))

    def test_rejects_invalid_name_and_wrong_parent(self):
        with self.assertRaisesRegex(ValueError, "Invalid IEC identifier"):
            self.create("PRG", "bad-name")
        folder = self.project.active_application.add(Object("Folder"))
        with self.assertRaisesRegex(ValueError, "active Application"):
            self.create("PRG", "CodexTest_PRG", parent="Application.Folder")

    def test_apply_rolls_back_created_object_when_build_fails(self):
        original_build = apply_st_change.build_project.run
        calls = [0]

        def failed_build(_project, _args, _target=None):
            calls[0] += 1
            if calls[0] > 1:
                return {
                    "buildSucceeded": True,
                    "diagnostics": [],
                }
            return {
                "buildSucceeded": False,
                "diagnostics": [{"severity": "Error", "text": "intentional"}],
            }

        apply_st_change.build_project.run = failed_build
        try:
            with self.assertRaisesRegex(ValueError, "rolled back") as raised:
                apply_st_change.run(self.project, {
                    "changeOperation": "create",
                    "change": {
                        "parentPath": "Application",
                        "name": "CodexTest_Bad",
                        "objectType": "PRG",
                        "implementation": "invalid := ;",
                    },
                })
            self.assertTrue(raised.exception.rolledBack)
            names = [child.name for child in self.project.active_application._children]
            self.assertNotIn("CodexTest_Bad", names)
        finally:
            apply_st_change.build_project.run = original_build


if __name__ == "__main__":
    unittest.main()
