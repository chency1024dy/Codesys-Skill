import importlib.util
from pathlib import Path
import unittest


HANDLERS = Path(__file__).resolve().parents[1] / "scripts" / "bridge" / "handlers"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HANDLERS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


data_objects = load("data_objects")
apply_data_change = load("apply_data_change")


MISSING = object()


class Document:
    def __init__(self, text="", retain=True):
        self.text = text
        self.retain = retain
        self.replace_calls = 0

    def replace(self, *args, **kwargs):
        self.replace_calls += 1
        value = kwargs.get("new_text")
        if value is None and args:
            value = args[0]
        if self.retain:
            self.text = value


class UnreadableDocument:
    def __init__(self):
        self.replace_called = False

    @property
    def text(self):
        raise RuntimeError("intentional declaration read failure")

    def get_text(self):
        raise RuntimeError("intentional declaration read failure")

    def replace(self, *args, **kwargs):
        self.replace_called = True


class Object:
    next_guid = 1

    def __init__(
        self,
        name,
        declaration=None,
        implementation=None,
        type_guid=None,
        dut_type=None,
        is_textlist=MISSING,
    ):
        self.name = name
        self.guid = "data-guid-%d" % Object.next_guid
        Object.next_guid += 1
        self.type = type_guid or "MockObject"
        self.type_guid = type_guid
        self.dut_type = dut_type
        if is_textlist is not MISSING:
            self.is_textlist = is_textlist
        self.has_textual_declaration = declaration is not None
        self.has_textual_implementation = implementation is not None
        if declaration is not None:
            self.textual_declaration = Document(declaration)
        if implementation is not None:
            self.textual_implementation = Document(implementation)
        self._children = []
        self.parent = None
        self.create_calls = []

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

    def create_dut(self, name, type=None, baseType=None):
        self.create_calls.append(("dut", name, type, baseType))
        declarations = {
            1: "TYPE %s : STRUCT CodexReserved : BOOL; END_STRUCT END_TYPE" % name,
            2: "TYPE %s : (CodexUndefined := 0); END_TYPE" % name,
            3: "TYPE %s : %s; END_TYPE" % (name, baseType),
            4: "TYPE %s : UNION CodexReserved : BOOL; END_UNION END_TYPE" % name,
        }
        return self.add(Object(
            name,
            declarations[type],
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=type,
        ))

    def create_gvl(self, name):
        self.create_calls.append(("gvl", name, None, None))
        return self.add(Object(
            name,
            "VAR_GLOBAL\nEND_VAR",
            type_guid=data_objects.common.GVL_TYPE_GUID,
        ))


class Project:
    def __init__(self):
        self.path = r"C:\test\CodesysTestPRG.project"
        self.active_application = Object("Application")
        self.dirty = False
        self.saved = 0

    def save(self):
        self.saved += 1
        self.dirty = False


DECLARATIONS = {
    "STRUCTURE": "TYPE CodexTest_Structure :\nSTRUCT\n    Value : INT;\nEND_STRUCT\nEND_TYPE",
    "ENUMERATION": "TYPE CodexTest_Enumeration :\n(\n    Idle := 0,\n    Run := 1\n);\nEND_TYPE",
    "ALIAS": "TYPE CodexTest_Alias : DINT;\nEND_TYPE",
    "UNION": "TYPE CodexTest_Union :\nUNION\n    Signed : DINT;\n    Raw : DWORD;\nEND_UNION\nEND_TYPE",
    "GVL": "VAR_GLOBAL\n    GlobalValue : INT;\nEND_VAR",
}


class DataObjectTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()

    def create(self, kind, name=None, declaration=None, **extra):
        name = name or "CodexTest_" + kind.title()
        args = {
            "operation": "create",
            "parentPath": "Application",
            "name": name,
            "objectType": kind,
            "declaration": declaration or DECLARATIONS[kind],
        }
        if kind == "ALIAS":
            args["baseType"] = "DINT"
        args.update(extra)
        return data_objects.run(self.project, args)

    def test_create_list_and_read_all_supported_data_types(self):
        created = []
        for kind in data_objects.common.SUPPORTED_TYPES:
            created.append(self.create(kind))
        listed = data_objects.run(self.project, {"operation": "list"})
        self.assertEqual(
            {row["objectType"] for row in listed["objects"]},
            set(data_objects.common.SUPPORTED_TYPES),
        )
        for result in created:
            current = data_objects.run(self.project, {
                "operation": "read", "guid": result["object"]["guid"],
            })["object"]
            self.assertEqual(current["contentHash"], result["object"]["contentHash"])
            self.assertEqual(current["path"], result["object"]["path"])
            if current["objectType"] == "ENUMERATION":
                self.assertFalse(current["writeAuthorized"])
                self.assertEqual(
                    current["rejectionCode"], "DUT_SUBTYPE_UNKNOWN"
                )
            else:
                self.assertTrue(current["writeAuthorized"])
            self.assertIn("typeGuid", current)
            self.assertIn("explicitSubtype", current)
            self.assertIn("textListMarkerAvailable", current)
            self.assertIn("isTextList", current)
            self.assertEqual(
                current["declarationKind"], current["objectType"]
            )
            self.assertTrue(current["classificationSource"])

    def test_create_is_idempotent_and_conflicts_case_insensitively(self):
        first = self.create("STRUCTURE")
        second = self.create("STRUCTURE")
        self.assertEqual(first["operation"], "created")
        self.assertEqual(second["operation"], "unchanged")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.create(
                "STRUCTURE",
                name="codextest_structure",
                declaration=(
                    "TYPE codextest_structure : STRUCT Other : BOOL; END_STRUCT END_TYPE"
                ),
            )

    def test_update_requires_current_hash_and_round_trips(self):
        created = self.create("STRUCTURE")
        current = created["object"]
        changed = DECLARATIONS["STRUCTURE"].replace("Value : INT", "Value : DINT")
        updated = data_objects.run(self.project, {
            "operation": "update",
            "guid": current["guid"],
            "path": current["path"],
            "objectType": "STRUCTURE",
            "expectedHash": current["contentHash"],
            "declaration": changed,
        })
        self.assertEqual(updated["operation"], "updated")
        self.assertIn("Value : DINT", updated["object"]["declaration"])
        with self.assertRaisesRegex(ValueError, "content_conflict"):
            data_objects.run(self.project, {
                "operation": "update",
                "guid": current["guid"],
                "expectedHash": current["contentHash"],
                "declaration": DECLARATIONS["STRUCTURE"],
            })
        with self.assertRaisesRegex(ValueError, "expectedHash is required"):
            data_objects.run(self.project, {
                "operation": "update", "guid": current["guid"]
            })

    def test_alias_base_type_is_required_narrow_and_passed_to_create_api(self):
        with self.assertRaisesRegex(ValueError, "baseType is required"):
            self.create("ALIAS", baseType=None)
        with self.assertRaisesRegex(ValueError, "only valid"):
            self.create("STRUCTURE", baseType="DINT")
        with self.assertRaisesRegex(ValueError, "simple IEC type"):
            self.create("ALIAS", baseType="DINT; Bad")
        result = self.create("ALIAS", baseType="Library.TValue")
        call = self.project.active_application.create_calls[-1]
        self.assertEqual(call[3], "Library.TValue")
        self.assertEqual(result["object"]["objectType"], "ALIAS")

    def test_wrong_parent_invalid_name_and_unsupported_kind_are_rejected(self):
        folder = self.project.active_application.add(Object("Folder"))
        with self.assertRaisesRegex(ValueError, "active Application"):
            self.create("STRUCTURE", parentPath="Application.Folder")
        with self.assertRaisesRegex(ValueError, "Invalid IEC identifier"):
            self.create("STRUCTURE", name="bad-name")
        with self.assertRaisesRegex(ValueError, "Unsupported objectType"):
            data_objects.run(self.project, {
                "operation": "create",
                "parentPath": "Application",
                "name": "CodexTest_TextList",
                "objectType": "ENUMERATION_WITH_TEXT_LIST",
            })
        self.assertIsNotNone(folder)

    def test_type_guid_is_authoritative_and_persistent_gvl_is_rejected(self):
        persistent = self.project.active_application.add(Object(
            "PersistentVars",
            "VAR_GLOBAL PERSISTENT\n    SavedCounter : DINT;\nEND_VAR",
            type_guid=(
                data_objects.common.PERSISTENT_VARIABLE_LIST_TYPE_GUID
            ),
        ))
        lookalike = self.project.active_application.add(Object(
            "TextLookalike",
            "VAR_GLOBAL\n    OrdinaryValue : DINT;\nEND_VAR",
            type_guid="00000000-0000-0000-0000-000000000001",
        ))

        self.assertEqual(
            data_objects.common.infer_type(persistent),
            "PERSISTENT_VARIABLE_LIST",
        )
        self.assertIsNone(data_objects.common.infer_type(lookalike))
        listed_paths = {
            row["path"]
            for row in data_objects.run(
                self.project, {"operation": "list"}
            )["objects"]
        }
        self.assertNotIn("Application.PersistentVars", listed_paths)
        self.assertNotIn("Application.TextLookalike", listed_paths)

        for operation in ("read", "update"):
            args = {
                "operation": operation,
                "guid": persistent.guid,
                "path": "Application.PersistentVars",
            }
            if operation == "update":
                args.update({
                    "expectedHash": data_objects.common.content_hash(
                        persistent.textual_declaration.text
                    ),
                    "declaration": (
                        "VAR_GLOBAL PERSISTENT\n"
                        "    SavedCounter : LINT;\n"
                        "END_VAR"
                    ),
                })
            with self.assertRaisesRegex(
                ValueError, "PersistentVariableList is not supported"
            ):
                data_objects.run(self.project, args)
        self.assertIn(
            "SavedCounter : DINT",
            persistent.textual_declaration.text,
        )

    def test_enumeration_with_text_list_is_explicitly_rejected(self):
        text_list_enum = self.project.active_application.add(Object(
            "CodexTest_TextListEnum",
            (
                "TYPE CodexTest_TextListEnum :\n"
                "(Idle := 0, Running := 1);\n"
                "END_TYPE"
            ),
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=5,
        ))
        self.assertEqual(
            data_objects.common.infer_type(text_list_enum),
            "ENUMERATION_WITH_TEXT_LIST",
        )
        current = data_objects.run(self.project, {
            "operation": "read",
            "guid": text_list_enum.guid,
            "path": "Application.CodexTest_TextListEnum",
        })["object"]
        self.assertFalse(current["writeAuthorized"])
        self.assertEqual(
            current["rejectionCode"],
            "ENUMERATION_WITH_TEXT_LIST_UNSUPPORTED",
        )
        with self.assertRaisesRegex(
            ValueError, "EnumerationWithTextList is not supported"
        ):
            data_objects.run(self.project, {
                "operation": "update",
                "guid": text_list_enum.guid,
                "expectedHash": current["contentHash"],
                "declaration": current["declaration"],
            })

    def test_text_list_marker_true_is_always_rejected_without_subtype(self):
        text_list_enum = self.project.active_application.add(Object(
            "CodexTest_MarkerTextList",
            (
                "TYPE CodexTest_MarkerTextList :\n"
                "(Idle := 0, Running := 1);\n"
                "END_TYPE"
            ),
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=None,
            is_textlist=True,
        ))
        classification = data_objects.common.classify_type(text_list_enum)
        self.assertEqual(
            classification["objectType"], "ENUMERATION_WITH_TEXT_LIST"
        )
        self.assertEqual(
            classification["classificationSource"],
            "codesys_text_list_marker",
        )
        self.assertTrue(classification["textListMarkerAvailable"])
        self.assertTrue(classification["isTextList"])
        self.assertFalse(classification["writeAuthorized"])
        current = data_objects.run(self.project, {
            "operation": "read",
            "guid": text_list_enum.guid,
        })["object"]
        self.assertFalse(current["writeAuthorized"])
        self.assertEqual(
            current["rejectionCode"],
            "ENUMERATION_WITH_TEXT_LIST_UNSUPPORTED",
        )

    def test_missing_subtype_authorizes_only_unambiguous_safe_shapes(self):
        declarations = {
            "STRUCTURE": (
                "TYPE NoSubtypeStruct : STRUCT Value : INT; "
                "END_STRUCT END_TYPE"
            ),
            "UNION": (
                "TYPE NoSubtypeUnion : UNION Value : INT; "
                "END_UNION END_TYPE"
            ),
            "ALIAS": "TYPE NoSubtypeAlias : DINT; END_TYPE",
        }
        for kind, declaration in declarations.items():
            obj = self.project.active_application.add(Object(
                {
                    "STRUCTURE": "NoSubtypeStruct",
                    "UNION": "NoSubtypeUnion",
                    "ALIAS": "NoSubtypeAlias",
                }[kind],
                declaration,
                type_guid=data_objects.common.DUT_TYPE_GUID,
                dut_type=None,
            ))
            classification = data_objects.common.classify_type(obj)
            self.assertEqual(classification["objectType"], kind)
            self.assertTrue(classification["writeAuthorized"])
            self.assertFalse(classification["explicitSubtypeAvailable"])
            self.assertFalse(classification["textListMarkerAvailable"])
            self.assertEqual(
                classification["classificationSource"],
                "codesys_type_guid_and_declaration_shape",
            )
            current = data_objects.run(self.project, {
                "operation": "read", "guid": obj.guid,
            })["object"]
            self.assertEqual(current["objectType"], kind)
            self.assertTrue(current["writeAuthorized"])

        normal_enum = self.project.active_application.add(Object(
            "NoSubtypeEnum",
            "TYPE NoSubtypeEnum : (Idle := 0, Run := 1); END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=None,
            is_textlist=False,
        ))
        current = data_objects.run(self.project, {
            "operation": "read", "guid": normal_enum.guid,
        })["object"]
        self.assertEqual(current["objectType"], "ENUMERATION")
        self.assertTrue(current["textListMarkerAvailable"])
        self.assertFalse(current["isTextList"])
        self.assertFalse(current["writeAuthorized"])
        self.assertEqual(
            current["classificationSource"],
            "codesys_type_guid_enum_candidate",
        )
        self.assertEqual(current["rejectionCode"], "DUT_SUBTYPE_UNKNOWN")
        create_calls = list(self.project.active_application.create_calls)
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.create(
                "ENUMERATION",
                name="NoSubtypeEnum",
                declaration=normal_enum.textual_declaration.text,
            )
        self.assertEqual(
            self.project.active_application.create_calls, create_calls
        )

    def test_dut_signal_conflicts_and_marker_failures_never_authorize(self):
        subtype_mismatch = self.project.active_application.add(Object(
            "ConflictingDut",
            "TYPE ConflictingDut : UNION Value : INT; END_UNION END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=1,
            is_textlist=False,
        ))
        classification = data_objects.common.classify_type(subtype_mismatch)
        self.assertEqual(classification["objectType"], "UNION")
        self.assertEqual(
            classification["rejectionCode"], "DUT_SUBTYPE_MISMATCH"
        )
        self.assertFalse(classification["writeAuthorized"])
        self.assertIn(
            "explicit_subtype_declaration_mismatch",
            classification["classificationConflicts"],
        )

        bool_signal = self.project.active_application.add(Object(
            "BooleanSubtype",
            "TYPE BooleanSubtype : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=True,
        ))
        classification = data_objects.common.classify_type(bool_signal)
        self.assertEqual(
            classification["rejectionCode"], "DUT_SUBTYPE_SIGNAL_INVALID"
        )
        self.assertFalse(classification["writeAuthorized"])

        conflicting_signals = self.project.active_application.add(Object(
            "ConflictingSignals",
            "TYPE ConflictingSignals : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=1,
        ))
        conflicting_signals.dutType = 4
        classification = data_objects.common.classify_type(conflicting_signals)
        self.assertEqual(
            classification["rejectionCode"], "DUT_SUBTYPE_SIGNAL_INVALID"
        )
        self.assertFalse(classification["writeAuthorized"])

        type_conflict = self.project.active_application.add(Object(
            "TypeConflict",
            "TYPE TypeConflict : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
        ))
        type_conflict.type_guid = data_objects.common.GVL_TYPE_GUID
        classification = data_objects.common.classify_type(type_conflict)
        self.assertEqual(classification["rejectionCode"], "TYPE_GUID_CONFLICT")
        self.assertFalse(classification["writeAuthorized"])

        wrong_name = self.project.active_application.add(Object(
            "RightName",
            "TYPE WrongName : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
        ))
        classification = data_objects.common.classify_type(wrong_name)
        self.assertEqual(
            classification["rejectionCode"], "DUT_DECLARATION_AMBIGUOUS"
        )
        self.assertFalse(classification["writeAuthorized"])

        unclosed_comment = self.project.active_application.add(Object(
            "UnclosedComment",
            (
                "TYPE UnclosedComment : STRUCT Value : INT; END_STRUCT "
                "END_TYPE (*"
            ),
            type_guid=data_objects.common.DUT_TYPE_GUID,
        ))
        classification = data_objects.common.classify_type(unclosed_comment)
        self.assertEqual(
            classification["rejectionCode"], "DUT_DECLARATION_AMBIGUOUS"
        )
        self.assertFalse(classification["writeAuthorized"])

        text_list_conflict = self.project.active_application.add(Object(
            "ConflictingTextList",
            "TYPE ConflictingTextList : (Idle := 0); END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=5,
            is_textlist=False,
        ))
        classification = data_objects.common.classify_type(text_list_conflict)
        self.assertEqual(
            classification["objectType"], "ENUMERATION_WITH_TEXT_LIST"
        )
        self.assertFalse(classification["writeAuthorized"])

    def test_create_enum_marker_failure_writes_no_source_and_rolls_back(self):
        class MarkerFailureObject(Object):
            @property
            def is_textlist(self):
                raise RuntimeError("intentional marker read failure")

        created = []

        def create_enum(name, type=None, baseType=None):
            obj = MarkerFailureObject(
                name,
                "TYPE %s : (CodexUndefined := 0); END_TYPE" % name,
                type_guid=data_objects.common.DUT_TYPE_GUID,
                dut_type=type,
            )
            created.append(obj)
            return self.project.active_application.add(obj)

        self.project.active_application.create_dut = create_enum
        with self.assertRaisesRegex(ValueError, "subtype is unavailable"):
            self.create("ENUMERATION")
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].textual_declaration.replace_calls, 0)
        self.assertNotIn(created[0], self.project.active_application._children)

        malformed = self.project.active_application.add(Object(
            "MalformedAlias",
            "TYPE MalformedAlias : DINT",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=None,
        ))
        classification = data_objects.common.classify_type(malformed)
        self.assertEqual(classification["objectType"], "DUT")
        self.assertEqual(
            classification["rejectionCode"], "DUT_DECLARATION_AMBIGUOUS"
        )
        self.assertFalse(classification["writeAuthorized"])

        lookalike = self.project.active_application.add(Object(
            "MarkerLookalike",
            "TYPE MarkerLookalike : (Idle := 0); END_TYPE",
            type_guid="00000000-0000-0000-0000-000000000123",
            is_textlist=False,
        ))
        classification = data_objects.common.classify_type(lookalike)
        self.assertIsNone(classification["objectType"])
        self.assertFalse(classification["writeAuthorized"])

        class MarkerFailureObject(Object):
            @property
            def is_textlist(self):
                raise RuntimeError("intentional marker read failure")

        unreadable_marker = self.project.active_application.add(
            MarkerFailureObject(
                "UnreadableMarkerEnum",
                "TYPE UnreadableMarkerEnum : (Idle := 0); END_TYPE",
                type_guid=data_objects.common.DUT_TYPE_GUID,
                dut_type=None,
            )
        )
        classification = data_objects.common.classify_type(unreadable_marker)
        self.assertEqual(classification["objectType"], "ENUMERATION")
        self.assertEqual(
            classification["rejectionCode"], "DUT_SUBTYPE_UNKNOWN"
        )
        self.assertFalse(classification["textListMarkerAvailable"])
        self.assertIn(
            "intentional marker read failure",
            classification["textListMarkerError"],
        )
        self.assertFalse(classification["writeAuthorized"])

    def test_dut_without_stable_subtype_fails_closed(self):
        ambiguous_enum = self.project.active_application.add(Object(
            "CodexTest_UnknownEnumSubtype",
            (
                "TYPE CodexTest_UnknownEnumSubtype :\n"
                "(Idle := 0, Running := 1);\n"
                "END_TYPE"
            ),
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=None,
        ))
        self.assertEqual(
            data_objects.common.infer_type(ambiguous_enum),
            "ENUMERATION",
        )
        listed_paths = {
            row["path"]
            for row in data_objects.run(
                self.project, {"operation": "list"}
            )["objects"]
        }
        self.assertIn(
            "Application.CodexTest_UnknownEnumSubtype", listed_paths
        )
        current = data_objects.run(self.project, {
            "operation": "read",
            "guid": ambiguous_enum.guid,
            "path": "Application.CodexTest_UnknownEnumSubtype",
        })["object"]
        self.assertEqual(current["objectType"], "ENUMERATION")
        self.assertFalse(current["writeAuthorized"])
        self.assertEqual(current["rejectionCode"], "DUT_SUBTYPE_UNKNOWN")
        with self.assertRaisesRegex(ValueError, "subtype is unavailable"):
            data_objects.run(self.project, {
                "operation": "update",
                "guid": ambiguous_enum.guid,
                "expectedHash": current["contentHash"],
                "declaration": current["declaration"],
            })

    def test_gvl_rejects_absolute_addresses_and_duplicate_names(self):
        with self.assertRaisesRegex(ValueError, "absolute addressing"):
            self.create(
                "GVL",
                declaration="VAR_GLOBAL\nValue AT %MW0 : WORD;\nEND_VAR",
            )
        with self.assertRaisesRegex(ValueError, "duplicated case-insensitively"):
            self.create(
                "GVL",
                declaration=(
                    "VAR_GLOBAL\nValue : INT;\nvalue : DINT;\nEND_VAR"
                ),
            )
        # Markers inside comments and strings do not become declarations.
        accepted = self.create(
            "GVL",
            declaration=(
                "VAR_GLOBAL\nValue : STRING := 'AT %MW0';\n"
                "(* value : INT; *)\nEND_VAR"
            ),
        )
        self.assertEqual(accepted["operation"], "created")

    def test_enum_and_gvl_risks_are_explicit(self):
        enum = self.create("ENUMERATION")
        self.assertIn("enum_numeric_contract", {
            row["code"] for row in enum["risks"]
        })
        gvl = self.create(
            "GVL",
            declaration="VAR_GLOBAL RETAIN\nValue : INT;\nEND_VAR",
        )
        self.assertIn("gvl_retain", {row["code"] for row in gvl["risks"]})

    def test_created_object_is_removed_when_codesys_does_not_retain_text(self):
        original = data_objects.common.create_object

        def non_retaining(*args, **kwargs):
            obj, parts, created = original(*args, **kwargs)
            obj.textual_declaration.retain = False
            return obj, parts, created

        data_objects.common.create_object = non_retaining
        try:
            with self.assertRaisesRegex(ValueError, "retain") as raised:
                self.create("STRUCTURE")
            self.assertTrue(raised.exception.rolledBack)
            self.assertEqual(self.project.active_application._children, [])
        finally:
            data_objects.common.create_object = original

    def test_partial_create_api_failure_removes_only_unique_new_guid(self):
        application = self.project.active_application
        existing = application.add(Object(
            "Existing",
            "TYPE Existing : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=1,
        ))

        def add_then_raise(name, type=None, baseType=None):
            application.add(Object(
                name,
                "TYPE %s : STRUCT Value : INT; END_STRUCT END_TYPE" % name,
                type_guid=data_objects.common.DUT_TYPE_GUID,
                dut_type=type,
            ))
            raise RuntimeError("intentional create API failure")

        application.create_dut = add_then_raise
        with self.assertRaisesRegex(
            RuntimeError, "intentional create API failure"
        ) as raised:
            self.create("STRUCTURE")
        self.assertTrue(raised.exception.rolledBack)
        self.assertIsNone(raised.exception.rollbackError)
        self.assertEqual(application._children, [existing])

    def test_create_returning_none_uses_the_unique_new_guid(self):
        application = self.project.active_application

        def add_then_return_none(name, type=None, baseType=None):
            application.add(Object(
                name,
                "TYPE %s : STRUCT Value : INT; END_STRUCT END_TYPE" % name,
                type_guid=data_objects.common.DUT_TYPE_GUID,
                dut_type=type,
            ))
            return None

        application.create_dut = add_then_return_none
        result = self.create("STRUCTURE")
        self.assertEqual(result["operation"], "created")
        self.assertEqual(
            result["object"]["path"],
            "Application.CodexTest_Structure",
        )

    def test_discovery_failure_after_create_rolls_back_on_retry(self):
        application = self.project.active_application
        existing = application.add(Object(
            "Existing",
            "TYPE Existing : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=1,
        ))
        original_get_children = application.get_children
        state = {"fail_next": False}

        def flaky_get_children(recursive):
            if state["fail_next"]:
                state["fail_next"] = False
                raise RuntimeError("intentional discovery failure")
            return original_get_children(recursive)

        def create_then_hide_once(name, type=None, baseType=None):
            application.add(Object(
                name,
                "TYPE %s : STRUCT Value : INT; END_STRUCT END_TYPE" % name,
                type_guid=data_objects.common.DUT_TYPE_GUID,
                dut_type=type,
            ))
            state["fail_next"] = True
            return None

        application.get_children = flaky_get_children
        application.create_dut = create_then_hide_once
        with self.assertRaisesRegex(
            RuntimeError, "child_snapshot_failed"
        ) as raised:
            self.create("STRUCTURE")
        self.assertTrue(raised.exception.rolledBack)
        self.assertEqual(application._children, [existing])

    def test_create_never_deletes_a_preexisting_returned_object(self):
        application = self.project.active_application
        existing = application.add(Object(
            "Existing",
            "TYPE Existing : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=1,
        ))
        application.create_dut = lambda *args, **kwargs: existing
        with self.assertRaisesRegex(
            RuntimeError, "exactly one new child GUID"
        ) as raised:
            self.create("STRUCTURE")
        self.assertTrue(raised.exception.rolledBack)
        self.assertEqual(application._children, [existing])

    def test_ambiguous_create_delta_is_left_for_manual_inspection(self):
        application = self.project.active_application
        existing = application.add(Object(
            "Existing",
            "TYPE Existing : STRUCT Value : INT; END_STRUCT END_TYPE",
            type_guid=data_objects.common.DUT_TYPE_GUID,
            dut_type=1,
        ))

        def add_two_then_raise(name, type=None, baseType=None):
            for suffix in ("", "_Unexpected"):
                child_name = name + suffix
                application.add(Object(
                    child_name,
                    "TYPE %s : STRUCT Value : INT; END_STRUCT END_TYPE"
                    % child_name,
                    type_guid=data_objects.common.DUT_TYPE_GUID,
                    dut_type=type,
                ))
            raise RuntimeError("intentional ambiguous create failure")

        application.create_dut = add_two_then_raise
        with self.assertRaisesRegex(
            RuntimeError, "intentional ambiguous create failure"
        ) as raised:
            self.create("STRUCTURE")
        self.assertFalse(raised.exception.rolledBack)
        self.assertIn("2 new child GUIDs", raised.exception.rollbackError)
        self.assertIs(application._children[0], existing)
        self.assertEqual(
            [child.name for child in application._children[1:]],
            ["CodexTest_Structure", "CodexTest_Structure_Unexpected"],
        )

    def test_source_read_failures_are_explicit_for_list_read_and_update(self):
        unreadable = []
        for name, type_guid, dut_type in (
            ("UnreadableStruct", data_objects.common.DUT_TYPE_GUID, None),
            ("UnreadableGVL", data_objects.common.GVL_TYPE_GUID, None),
        ):
            obj = self.project.active_application.add(Object(
                name,
                "TYPE Placeholder : BOOL; END_TYPE",
                type_guid=type_guid,
                dut_type=dut_type,
            ))
            obj.textual_declaration = UnreadableDocument()
            unreadable.append(obj)

        listed = data_objects.run(self.project, {"operation": "list"})
        errors = {
            row["path"]: row
            for row in listed["objects"]
            if row.get("errorCode") == "source_read_failed"
        }
        self.assertEqual(
            set(errors),
            {
                "Application.UnreadableStruct",
                "Application.UnreadableGVL",
            },
        )
        self.assertEqual(errors["Application.UnreadableStruct"]["objectType"], "DUT")
        self.assertEqual(errors["Application.UnreadableGVL"]["objectType"], "GVL")

        for obj in unreadable:
            for operation in ("read", "update"):
                args = {"operation": operation, "guid": obj.guid}
                if operation == "update":
                    args.update({
                        "expectedHash": "unavailable",
                        "declaration": "VAR_GLOBAL\nEND_VAR",
                    })
                with self.assertRaisesRegex(
                    data_objects.common.DataSourceReadError,
                    "source_read_failed",
                ):
                    data_objects.run(self.project, args)
            self.assertFalse(obj.textual_declaration.replace_called)

    def test_apply_scans_references_saves_builds_and_returns_readback(self):
        consumer = self.project.active_application.add(Object(
            "Consumer",
            "FUNCTION_BLOCK Consumer\nVAR\n    Data : CodexTest_Structure;\nEND_VAR",
            "",
        ))
        original_build = apply_data_change.build_project.run
        captured = []

        def successful_build(_project, _args, target=None):
            captured.append(target)
            return {"buildSucceeded": True, "diagnostics": [], "warningCount": 0}

        apply_data_change.build_project.run = successful_build
        try:
            result = apply_data_change.run(self.project, {
                "changeOperation": "create",
                "change": {
                    "parentPath": "Application",
                    "name": "CodexTest_Structure",
                    "objectType": "STRUCTURE",
                    "declaration": DECLARATIONS["STRUCTURE"],
                },
            })
        finally:
            apply_data_change.build_project.run = original_build
        self.assertTrue(result["build"]["buildSucceeded"])
        self.assertEqual(result["verifiedObject"]["contentHash"], result["change"]["object"]["contentHash"])
        self.assertEqual(captured[0]["domain"], "data")
        self.assertIn("Application.Consumer", {
            row["path"] for row in result["impactAnalysis"]["affectedObjects"]
        })
        self.assertIsNotNone(consumer)

    def test_apply_enum_create_uses_only_transaction_scoped_write_evidence(self):
        original_build = apply_data_change.build_project.run

        def successful_build(_project, _args, target=None):
            return {
                "buildSucceeded": True,
                "diagnostics": [],
                "warningCount": 0,
            }

        apply_data_change.build_project.run = successful_build
        try:
            result = apply_data_change.run(self.project, {
                "changeOperation": "create",
                "change": {
                    "parentPath": "Application",
                    "name": "CodexTest_Enumeration",
                    "objectType": "ENUMERATION",
                    "declaration": DECLARATIONS["ENUMERATION"],
                },
            })
        finally:
            apply_data_change.build_project.run = original_build
        self.assertEqual(
            result["verifiedObject"]["writeAuthorizationScope"],
            "current_create_transaction",
        )
        self.assertTrue(result["verifiedObject"]["writeAuthorized"])
        later = data_objects.run(self.project, {
            "operation": "read",
            "guid": result["verifiedObject"]["guid"],
        })["object"]
        self.assertFalse(later["writeAuthorized"])
        self.assertIsNone(later["writeAuthorizationScope"])
        self.assertEqual(later["rejectionCode"], "DUT_SUBTYPE_UNKNOWN")

    def test_apply_removes_created_object_and_rebuilds_after_failure(self):
        original_build = apply_data_change.build_project.run
        calls = []

        def build(_project, _args, target=None):
            calls.append(target)
            if len(calls) == 1:
                return {
                    "buildSucceeded": False,
                    "diagnostics": [{"severity": "Error", "text": "intentional"}],
                }
            return {"buildSucceeded": True, "diagnostics": []}

        apply_data_change.build_project.run = build
        try:
            with self.assertRaisesRegex(ValueError, "rolled back") as raised:
                apply_data_change.run(self.project, {
                    "changeOperation": "create",
                    "change": {
                        "parentPath": "Application",
                        "name": "CodexTest_Structure",
                        "objectType": "STRUCTURE",
                        "declaration": DECLARATIONS["STRUCTURE"],
                    },
                })
            self.assertTrue(raised.exception.rolledBack)
            self.assertEqual(self.project.active_application._children, [])
            self.assertEqual(len(calls), 2)
            self.assertIsNone(calls[1])
        finally:
            apply_data_change.build_project.run = original_build

    def test_apply_restores_updated_text_and_hash_after_failure(self):
        created = self.create("STRUCTURE")
        before = created["object"]
        original_build = apply_data_change.build_project.run
        calls = [0]

        def build(_project, _args, target=None):
            calls[0] += 1
            return {
                "buildSucceeded": calls[0] > 1,
                "diagnostics": [] if calls[0] > 1 else [{"severity": "Error"}],
            }

        apply_data_change.build_project.run = build
        try:
            with self.assertRaisesRegex(ValueError, "rolled back") as raised:
                apply_data_change.run(self.project, {
                    "changeOperation": "update",
                    "change": {
                        "guid": before["guid"],
                        "path": before["path"],
                        "objectType": "STRUCTURE",
                        "expectedHash": before["contentHash"],
                        "declaration": DECLARATIONS["STRUCTURE"].replace(
                            "Value : INT", "Broken : MissingType"
                        ),
                    },
                })
            self.assertTrue(raised.exception.rolledBack)
            restored = data_objects.run(self.project, {
                "operation": "read", "guid": before["guid"],
            })["object"]
            self.assertEqual(restored["contentHash"], before["contentHash"])
            self.assertEqual(restored["declaration"], before["declaration"])
        finally:
            apply_data_change.build_project.run = original_build


if __name__ == "__main__":
    unittest.main()
