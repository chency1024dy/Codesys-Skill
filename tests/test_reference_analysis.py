import importlib.util
from pathlib import Path
import time
import unittest
from unittest import mock


HANDLERS = Path(__file__).resolve().parents[1] / "scripts" / "bridge" / "handlers"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HANDLERS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analysis = load("reference_analysis")


class Document:
    def __init__(self, text):
        self.text = text


class Object:
    next_guid = 1

    def __init__(self, name, declaration=None, implementation=None, type_guid=None):
        self.name = name
        self.guid = "reference-guid-%d" % Object.next_guid
        Object.next_guid += 1
        self.type = type_guid or "MockObject"
        self.type_guid = type_guid
        self.has_textual_declaration = declaration is not None
        self.has_textual_implementation = implementation is not None
        if declaration is not None:
            self.textual_declaration = Document(declaration)
        if implementation is not None:
            self.textual_implementation = Document(implementation)
        self._children = []

    def get_name(self, _qualified):
        return self.name

    def get_children(self, _recursive):
        return list(self._children)

    def add(self, child):
        self._children.append(child)
        return child


class Project:
    def __init__(self):
        self.path = r"C:\test\CodesysTestPRG.project"
        self.dirty = False
        self.active_application = Object("Application")


class ReferenceAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        app = self.project.active_application
        self.payload = app.add(Object(
            "TPayload",
            "TYPE TPayload :\nSTRUCT\n    Value : INT;\nEND_STRUCT\nEND_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        self.gvl = app.add(Object(
            "GlobalVars",
            "VAR_GLOBAL\n    GlobalCounter : INT;\nEND_VAR",
            type_guid=analysis.reference_index.data_common.GVL_TYPE_GUID,
        ))
        self.worker = app.add(Object(
            "WorkerFB",
            "FUNCTION_BLOCK WorkerFB\nVAR\nEND_VAR",
            "",
        ))
        self.method = self.worker.add(Object(
            "Run",
            "METHOD Run\nVAR_INPUT\nEND_VAR",
            "",
        ))
        self.function = app.add(Object(
            "Calc",
            "FUNCTION Calc : INT\nVAR_INPUT\n    Input : INT;\nEND_VAR",
            "Calc := Input + 1;",
        ))
        self.consumer = app.add(Object(
            "Consumer",
            "FUNCTION_BLOCK Consumer\nVAR\n"
            "    Payload : TPayload;\n"
            "    Worker : WorkerFB;\n"
            "END_VAR",
            "GlobalVars.GlobalCounter := Calc(Payload.Value);\n"
            "Worker();\nWorker.Run();",
        ))

    def index(self, **extra):
        args = {"operation": "index"}
        args.update(extra)
        return analysis.run(self.project, args)["result"]

    def test_indexes_types_calls_methods_and_globals(self):
        result = self.index()
        kinds = {row["kind"] for row in result["references"]}
        self.assertIn("type_reference", kinds)
        self.assertIn("function_call", kinds)
        self.assertIn("fb_instance_call", kinds)
        self.assertIn("method_call", kinds)
        self.assertIn("gvl_reference", kinds)
        self.assertTrue(result["coverage"]["complete"], result["coverage"]["issues"])
        self.assertFalse(self.project.dirty)

    def test_missing_dut_subtype_is_explicitly_read_only_classification(self):
        ambiguous_enum = self.project.active_application.add(Object(
            "TUnverifiedEnum",
            "TYPE TUnverifiedEnum : (Idle := 0, Running := 1); END_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))

        # The strict data-operation classifier remains fail-closed.  The
        # reference index may use declaration shape only for dependency scans.
        self.assertEqual(
            analysis.reference_index.data_common.infer_type(ambiguous_enum),
            "ENUMERATION",
        )
        self.assertEqual(
            analysis.reference_index.data_common.classify_type(
                ambiguous_enum
            )["rejectionCode"],
            "DUT_SUBTYPE_UNKNOWN",
        )
        result = self.index()
        rows = [
            row for row in result["objects"]
            if row["guid"] == ambiguous_enum.guid
        ]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["objectType"], "ENUMERATION")
        self.assertFalse(rows[0]["subtypeVerified"])
        self.assertFalse(rows[0]["writeAuthorized"])
        self.assertEqual(rows[0]["rejectionCode"], "DUT_SUBTYPE_UNKNOWN")
        self.assertEqual(
            rows[0]["classificationSource"],
            "declaration_shape_read_only",
        )

        payload = [
            row for row in result["objects"]
            if row["guid"] == self.payload.guid
        ][0]
        self.assertEqual(payload["objectType"], "STRUCTURE")
        self.assertFalse(payload["subtypeVerified"])
        self.assertTrue(payload["writeAuthorized"])
        self.assertEqual(
            payload["classificationSource"],
            "codesys_type_guid_and_declaration_shape",
        )

        verified_text_list = self.project.active_application.add(Object(
            "TVerifiedTextList",
            "TYPE TVerifiedTextList : (Idle := 0, Running := 1); END_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        verified_text_list.dut_type = "EnumerationWithTextList"
        verified_text_list.is_textlist = True
        verified_result = self.index()
        verified_row = [
            row for row in verified_result["objects"]
            if row["guid"] == verified_text_list.guid
        ][0]
        self.assertEqual(
            verified_row["objectType"], "ENUMERATION_WITH_TEXT_LIST"
        )
        self.assertTrue(verified_row["subtypeVerified"])
        self.assertEqual(
            verified_row["classificationSource"],
            "codesys_text_list_marker",
        )
        self.assertFalse(verified_row["writeAuthorized"])

    def test_impact_uses_hash_and_reports_affected_object(self):
        index = self.index()
        target = [row for row in index["objects"] if row["name"] == "TPayload"][0]
        result = analysis.run(self.project, {
            "operation": "impact",
            "guid": target["guid"],
            "path": target["path"],
            "expectedHash": target["contentHash"],
            "changeKind": "type_layout",
        })["result"]
        self.assertEqual(result["target"]["name"], "TPayload")
        self.assertFalse(result["target"]["subtypeVerified"])
        self.assertTrue(result["target"]["writeAuthorized"])
        self.assertEqual(
            result["target"]["classificationSource"],
            "codesys_type_guid_and_declaration_shape",
        )
        self.assertIn("Application.Consumer", {
            row["path"] for row in result["affectedObjects"]
        })
        self.assertEqual(result["riskLevel"], "high")
        self.assertFalse(result["deleteAssessment"]["deleteAuthorized"])
        with self.assertRaisesRegex(ValueError, "content_conflict"):
            analysis.run(self.project, {
                "operation": "impact",
                "guid": target["guid"],
                "expectedHash": "stale",
            })

    def test_ambiguous_and_unresolved_calls_are_preserved(self):
        self.project.active_application.add(Object(
            "Calc", "FUNCTION Calc : INT", "Calc := 2;"
        ))
        self.consumer.textual_implementation.text += "\nExternalLibraryCall();"
        result = self.index()
        resolutions = {row["resolution"] for row in result["references"]}
        self.assertIn("ambiguous", resolutions)
        self.assertIn("unresolved", resolutions)
        self.assertFalse(result["coverage"]["complete"])
        codes = {row["code"] for row in result["coverage"]["issues"]}
        self.assertIn("ambiguous_reference", codes)
        self.assertIn("unresolved_reference", codes)

    def test_request_may_only_lower_hard_limits(self):
        hard = analysis.reference_index.HARD_LIMITS["maxObjects"]
        with self.assertRaisesRegex(ValueError, "only lower"):
            self.index(maxObjects=hard + 1)
        default = self.index()["coverage"]["limits"]
        self.assertEqual(default["maxDurationMs"], 7500)
        self.assertLess(
            default["maxDurationMs"],
            analysis.reference_index.HARD_LIMITS["maxDurationMs"],
        )

    def test_lint_reports_state_action_alarm_and_boolean_reviews(self):
        declaration = "FUNCTION_BLOCK UnsafeSequence\nVAR\n" + "\n".join(
            "    Flag%s : BOOL;" % value for value in range(5)
        ) + "\n    CmdMove : BOOL;\n    AlarmDrive : BOOL;\nEND_VAR"
        implementation = (
            "CASE State OF\n    0: CmdMove := TRUE;\nEND_CASE;\n"
            "AlarmDrive := TRUE;"
        )
        self.project.active_application.add(Object(
            "UnsafeSequence", declaration, implementation
        ))
        result = analysis.run(self.project, {
            "operation": "lint", "booleanThreshold": 5,
        })["result"]
        rules = {row["ruleId"] for row in result["findings"]}
        self.assertIn("maintainability.boolean_state_scatter", rules)
        self.assertIn("state_machine.missing_error_or_reset", rules)
        self.assertIn("action.timeout_not_visible", rules)
        self.assertIn("action.interlock_not_visible", rules)
        self.assertIn("alarm.reset_or_latch_not_visible", rules)
        self.assertTrue(all(not row["autoFixAvailable"] for row in result["findings"]))

    def test_tree_read_failure_makes_coverage_incomplete(self):
        project = Project()

        def fail_children(_recursive):
            raise RuntimeError("tree unavailable")

        project.active_application.get_children = fail_children
        result = analysis.reference_index.build_index(project, {})
        self.assertFalse(result["coverage"]["complete"])
        self.assertIn(
            "tree_read_failed",
            {row["code"] for row in result["coverage"]["issues"]},
        )

    def test_indexes_data_fields_alias_returns_inheritance_and_qualified_types(self):
        app = self.project.active_application
        inner = app.add(Object(
            "TInner",
            "TYPE TInner :\nSTRUCT\n    Value : INT;\nEND_STRUCT\nEND_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        app.add(Object(
            "TOuter",
            "TYPE TOuter :\nSTRUCT\n    Child : TInner;\nEND_STRUCT\nEND_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        app.add(Object(
            "TUnion",
            "TYPE TUnion :\nUNION\n    Child : TInner;\nEND_UNION\nEND_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        app.add(Object(
            "TAlias",
            "TYPE TAlias : TInner;\nEND_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        app.add(Object(
            "MakeInner",
            "FUNCTION MakeInner : TInner\nVAR\nEND_VAR",
            "",
        ))
        app.add(Object("BaseFB", "FUNCTION_BLOCK BaseFB\nVAR\nEND_VAR", ""))
        app.add(Object("IRun", "INTERFACE IRun\nEND_INTERFACE"))
        app.add(Object(
            "DerivedFB",
            "FUNCTION_BLOCK DerivedFB EXTENDS BaseFB IMPLEMENTS IRun\nVAR\nEND_VAR",
            "",
        ))
        namespace = app.add(Object("Namespace"))
        qualified = namespace.add(Object(
            "TQualified",
            "TYPE TQualified :\nSTRUCT\n    Value : INT;\nEND_STRUCT\nEND_TYPE",
            type_guid=analysis.reference_index.data_common.DUT_TYPE_GUID,
        ))
        app.add(Object(
            "QualifiedConsumer",
            "FUNCTION_BLOCK QualifiedConsumer\nVAR\n"
            "    Value : Namespace.TQualified;\nEND_VAR",
            "",
        ))

        result = self.index()
        references = result["references"]

        def has_reference(source_suffix, symbol, role, target):
            return any(
                row["sourcePath"].endswith(source_suffix)
                and row["kind"] == "type_reference"
                and row["symbol"] == symbol
                and row.get("typeRole") == role
                and target in {item["name"] for item in row["targetCandidates"]}
                for row in references
            )

        self.assertTrue(has_reference("TOuter", "TInner", "variable_or_field", inner.name))
        self.assertTrue(has_reference("TUnion", "TInner", "variable_or_field", inner.name))
        self.assertTrue(has_reference("TAlias", "TInner", "alias_target", inner.name))
        self.assertTrue(has_reference("MakeInner", "TInner", "return_type", inner.name))
        self.assertTrue(has_reference("DerivedFB", "BaseFB", "extends", "BaseFB"))
        self.assertTrue(has_reference("DerivedFB", "IRun", "implements", "IRun"))
        self.assertTrue(has_reference(
            "QualifiedConsumer", "Namespace.TQualified", "variable_or_field", qualified.name
        ))

    def test_unknown_qualified_type_is_unresolved_and_incomplete(self):
        self.consumer.textual_declaration.text += (
            "\nVAR\n    External : Library.UnknownType;\nEND_VAR"
        )
        result = self.index()
        matches = [
            row for row in result["references"]
            if row["kind"] == "type_reference"
            and row["symbol"] == "Library.UnknownType"
        ]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["resolution"], "unresolved")
        self.assertFalse(result["coverage"]["complete"])

    def test_record_member_is_not_misclassified_as_unqualified_gvl(self):
        self.gvl.textual_declaration.text = "VAR_GLOBAL\n    Value : INT;\nEND_VAR"
        self.consumer.textual_implementation.text = "Payload.Value := 1;"
        result = self.index()
        consumer_refs = [
            row for row in result["references"]
            if row["sourcePath"].endswith("Consumer")
        ]
        self.assertFalse(any(
            row["kind"] in ("gvl_reference", "global_variable_reference")
            and row["symbol"].endswith("Value")
            for row in consumer_refs
        ))

    def test_incomplete_coverage_never_reports_low_impact_risk(self):
        unused = self.project.active_application.add(Object(
            "UnusedFunction", "FUNCTION UnusedFunction : INT", "UnusedFunction := 0;"
        ))
        self.consumer.textual_implementation.text += "\nExternalLibraryCall();"
        index = self.index()
        target = [row for row in index["objects"] if row["guid"] == unused.guid][0]
        result = analysis.run(self.project, {
            "operation": "impact",
            "guid": target["guid"],
            "expectedHash": target["contentHash"],
            "changeKind": "implementation",
        })["result"]
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(result["directReferences"], [])
        self.assertEqual(result["riskLevel"], "high")
        self.assertTrue(result["coverageUncertainties"])

    def test_lint_reuses_bounded_index_tokens(self):
        seen_limits = []
        original = analysis.st_lexer.lex

        def recording_lex(source, max_tokens=None, deadline=None, clock=None):
            seen_limits.append(max_tokens)
            return original(source, max_tokens, deadline, clock)

        with mock.patch.object(analysis.st_lexer, "lex", side_effect=recording_lex):
            result = analysis.run(self.project, {
                "operation": "lint", "maxTokens": 1,
            })["result"]
        self.assertFalse(result["coverage"]["complete"])
        self.assertTrue(seen_limits)
        self.assertTrue(all(value is not None for value in seen_limits))

    def test_reference_and_candidate_collections_are_bounded(self):
        app = self.project.active_application
        for value in range(analysis.reference_index.MAX_CANDIDATES_PER_REFERENCE + 5):
            app.add(Object("Duplicate", "FUNCTION Duplicate : INT", "Duplicate := 1;"))
        self.consumer.textual_implementation.text = "Duplicate(); Duplicate(); Duplicate();"
        result = self.index(maxReferences=1)
        self.assertLessEqual(len(result["references"]), 1)
        codes = {row["code"] for row in result["coverage"]["issues"]}
        self.assertIn("reference_limit_exceeded", codes)

        result = self.index()
        duplicate_refs = [
            row for row in result["references"] if row["symbol"] == "Duplicate"
        ]
        self.assertTrue(duplicate_refs)
        self.assertTrue(any(row["candidatesTruncated"] for row in duplicate_refs))
        self.assertTrue(all(
            len(row["targetCandidates"])
            <= analysis.reference_index.MAX_CANDIDATES_PER_REFERENCE
            for row in duplicate_refs
        ))
        self.assertIn(
            "candidate_limit_exceeded",
            {row["code"] for row in result["coverage"]["issues"]},
        )

    def test_duration_overrun_after_tree_api_returns_is_fail_closed(self):
        original = self.project.active_application.get_children

        def delayed_children(recursive):
            time.sleep(0.01)
            return original(recursive)

        self.project.active_application.get_children = delayed_children
        result = self.index(maxDurationMs=1)
        self.assertFalse(result["coverage"]["complete"])
        self.assertIn(
            "duration_limit_exceeded",
            {row["code"] for row in result["coverage"]["issues"]},
        )


if __name__ == "__main__":
    unittest.main()
