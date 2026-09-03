import ast
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock


BRIDGE = Path(__file__).resolve().parents[1] / "scripts" / "bridge"


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, BRIDGE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dispatcher = load_module("bridge_dispatcher")
bridge_cli = load_module("bridge_cli")


class Project:
    def __init__(self, path):
        self.path = str(path)
        self.dirty = False
        self.calls = []
        self.mutations = 0


class BridgeProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.local_appdata = self.root / "local-appdata"
        self.local_appdata_patch = mock.patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self.local_appdata)},
        )
        self.local_appdata_patch.start()
        self.project_dir = self.root / "project"
        self.bridge_dir = self.project_dir / ".codesys-bridge"
        self.inbox = self.bridge_dir / "inbox"
        self.outbox = self.bridge_dir / "outbox"
        self.handlers = self.bridge_dir / "handlers"
        for directory in (self.inbox, self.outbox, self.handlers):
            directory.mkdir(parents=True, exist_ok=True)
        self.project_path = self.project_dir / "Demo.project"
        self.project = Project(self.project_path)
        self.ready = {
            "schemaVersion": 1,
            "status": "running",
            "mode": "test",
            "sessionId": "session-a",
            "projectPath": str(self.project_path),
            "codesysPid": os.getpid(),
        }
        self.write_json(self.bridge_dir / "ready.json", self.ready)
        self.write_handler(
            "read_device_tree.py",
            """
def run(project, args):
    project.calls.append(args.get('value'))
    if args.get('fail'):
        raise ValueError('intentional handler failure')
    return {'value': args.get('value')}
""",
        )
        self.write_handler(
            "st_objects.py",
            """
def run(project, args):
    if args.get('operation') in ('create', 'update', 'delete'):
        project.mutations += 1
    return {'mutationCount': project.mutations, 'args': args}
""",
        )

    def tearDown(self):
        self.local_appdata_patch.stop()
        self.temporary.cleanup()

    @staticmethod
    def write_json(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def write_handler(self, name, source):
        (self.handlers / name).write_text(source, encoding="utf-8")

    def request(
        self,
        request_id,
        command="read_device_tree",
        args=None,
        created_at=1.0,
        expires_at=None,
        session_id="session-a",
        project_path=None,
        pid=None,
        idempotency_key=None,
        maintenance_token=None,
        maintenance_operation_id=None,
    ):
        value = {
            "schemaVersion": 1,
            "id": request_id,
            "command": command,
            "args": args or {},
            "target": {
                "sessionId": session_id,
                "projectPath": str(project_path or self.project_path),
                "codesysPid": self.ready["codesysPid"] if pid is None else pid,
            },
            "createdAtUnix": created_at,
            "expiresAtUnix": expires_at or (time.time() + 60),
        }
        if idempotency_key is not None:
            value["idempotencyKey"] = idempotency_key
        if maintenance_token is not None:
            value["maintenanceToken"] = maintenance_token
            value["maintenanceOperationId"] = (
                maintenance_operation_id or "maintenance-test"
            )
        return value

    def enqueue(self, request):
        path = self.inbox / (request["id"] + ".request.json")
        self.write_json(path, request)
        return path

    def read_outbox(self, request_id, suffix):
        return json.loads(
            (self.outbox / (request_id + suffix)).read_text(encoding="utf-8")
        )

    def audit_files(self):
        directory = Path(
            dispatcher.mutation_audit_directory(str(self.project_path))
        )
        if not directory.exists():
            return []
        return sorted(directory.glob("*.json"))

    def write_maintenance_lease(self, token="guard-secret", expires_at=None, **extra):
        now = time.time()
        expiry = expires_at if expires_at is not None else (now + 60)
        updated = now if expiry > now else (expiry - 60)
        value = {
            "schemaVersion": 1,
            "projectPath": str(self.project_path),
            "operationId": "maintenance-test",
            "sessionId": self.ready["sessionId"],
            "codesysPid": self.ready["codesysPid"],
            "tokenSha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "createdAtUnix": updated,
            "updatedAtUnix": updated,
            "expiresAtUnix": expiry,
            "hardExpiresAtUnix": updated + 600,
        }
        value.update(extra)
        self.write_json(self.bridge_dir / "maintenance.json", value)
        return value

    def test_active_maintenance_lease_allows_reads_and_rejects_unguarded_mutation(self):
        self.write_maintenance_lease()
        self.enqueue(self.request("read-under-lease", created_at=1))
        self.enqueue(
            self.request(
                "mutation-without-token",
                command="st_objects",
                args={"operation": "create"},
                created_at=2,
            )
        )

        read_response = dispatcher.process_one(self.project, str(self.bridge_dir))
        rejected = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertTrue(read_response["ok"])
        self.assertFalse(rejected["ok"])
        self.assertEqual(rejected["status"], "failed")
        self.assertIn("maintenance_lease_active", rejected["error"])
        self.assertEqual(self.project.mutations, 0)

    def test_data_handlers_are_fixed_allowlisted_and_correctly_classified(self):
        self.assertEqual(
            dispatcher.ALLOWED_HANDLERS["data_objects"],
            "data_objects.py",
        )
        self.assertEqual(
            dispatcher.ALLOWED_HANDLERS["apply_data_change"],
            "apply_data_change.py",
        )
        for operation in ("list", "read"):
            self.assertFalse(
                dispatcher.is_mutating_request(
                    {
                        "command": "data_objects",
                        "args": {"operation": operation},
                    }
                )
            )
        for operation in ("create", "update"):
            self.assertTrue(
                dispatcher.is_mutating_request(
                    {
                        "command": "data_objects",
                        "args": {"operation": operation},
                    }
                )
            )
        self.assertTrue(
            dispatcher.is_mutating_request(
                {"command": "apply_data_change", "args": {}}
            )
        )
        self.assertIn("apply_data_change", dispatcher.MUTATING_COMMANDS)

    def test_data_cli_maps_commands_and_reads_declaration_file(self):
        declaration = self.root / "data-declaration.st"
        declaration.write_text(
            "TYPE CodexTest_Alias : DINT; END_TYPE",
            encoding="utf-8",
        )
        cases = (
            (
                ("list-data-objects",),
                "data_objects",
                {"operation": "list"},
                10.0,
            ),
            (
                ("read-data-object", "--path", "Application.CodexTest_Data"),
                "data_objects",
                {
                    "path": "Application.CodexTest_Data",
                    "operation": "read",
                },
                10.0,
            ),
            (
                (
                    "create-data-object",
                    "--parent-path",
                    "Application",
                    "--name",
                    "CodexTest_Alias",
                    "--object-type",
                    "ALIAS",
                    "--base-type",
                    "DINT",
                    "--declaration-file",
                    str(declaration),
                ),
                "data_objects",
                {
                    "parentPath": "Application",
                    "name": "CodexTest_Alias",
                    "objectType": "ALIAS",
                    "baseType": "DINT",
                    "declaration": "TYPE CodexTest_Alias : DINT; END_TYPE",
                    "operation": "create",
                },
                10.0,
            ),
            (
                (
                    "update-data-object",
                    "--guid",
                    "data-guid",
                    "--expected-hash",
                    "hash-before",
                    "--declaration-file",
                    str(declaration),
                ),
                "data_objects",
                {
                    "guid": "data-guid",
                    "expectedHash": "hash-before",
                    "declaration": "TYPE CodexTest_Alias : DINT; END_TYPE",
                    "operation": "update",
                },
                10.0,
            ),
            (
                (
                    "apply-data-change",
                    "--change-operation",
                    "create",
                    "--parent-guid",
                    "application-guid",
                    "--name",
                    "CodexTest_Structure",
                    "--object-type",
                    "STRUCTURE",
                    "--declaration-file",
                    str(declaration),
                ),
                "apply_data_change",
                {
                    "changeOperation": "create",
                    "change": {
                        "parentGuid": "application-guid",
                        "name": "CodexTest_Structure",
                        "objectType": "STRUCTURE",
                        "declaration": (
                            "TYPE CodexTest_Alias : DINT; END_TYPE"
                        ),
                    },
                },
                120.0,
            ),
        )
        for argv, expected_command, expected_args, expected_timeout in cases:
            with self.subTest(command=argv[0]):
                output = io.StringIO()
                with mock.patch.object(
                    bridge_cli.sys,
                    "argv",
                    ["bridge_cli.py"] + list(argv),
                ), mock.patch.object(
                    bridge_cli.sys,
                    "stdout",
                    output,
                ), mock.patch.object(
                    bridge_cli,
                    "submit",
                    return_value={"ok": True},
                ) as submit:
                    self.assertEqual(bridge_cli.main(), 0)
                submitted = submit.call_args.args
                self.assertEqual(submitted[1], expected_command)
                self.assertEqual(submitted[2], expected_args)
                self.assertEqual(submitted[3], expected_timeout)

    def test_data_cli_requires_expected_hash_for_updates(self):
        cases = (
            ("update-data-object", "--guid", "data-guid"),
            (
                "apply-data-change",
                "--change-operation",
                "update",
                "--guid",
                "data-guid",
            ),
        )
        for argv in cases:
            with self.subTest(command=argv[0]):
                output = io.StringIO()
                with mock.patch.object(
                    bridge_cli.sys,
                    "argv",
                    ["bridge_cli.py"] + list(argv),
                ), mock.patch.object(
                    bridge_cli.sys,
                    "stdout",
                    output,
                ), mock.patch.object(bridge_cli, "submit") as submit:
                    self.assertEqual(bridge_cli.main(), 1)
                submit.assert_not_called()
                self.assertIn("--expected-hash is required", output.getvalue())

    def test_st_cli_requires_expected_hash_for_updates_and_method_delete(self):
        cases = (
            ("update-st-object", "--guid", "st-guid"),
            ("delete-st-method", "--guid", "method-guid"),
            (
                "apply-st-change",
                "--change-operation",
                "update",
                "--guid",
                "st-guid",
            ),
        )
        for argv in cases:
            with self.subTest(command=argv[0]):
                output = io.StringIO()
                with mock.patch.object(
                    bridge_cli.sys,
                    "argv",
                    ["bridge_cli.py"] + list(argv),
                ), mock.patch.object(
                    bridge_cli.sys,
                    "stdout",
                    output,
                ), mock.patch.object(bridge_cli, "submit") as submit:
                    self.assertEqual(bridge_cli.main(), 1)
                submit.assert_not_called()
                self.assertIn("--expected-hash is required", output.getvalue())

    def test_data_cli_accepts_all_v12_object_types(self):
        for object_type in (
            "STRUCTURE",
            "ENUMERATION",
            "ALIAS",
            "UNION",
            "GVL",
        ):
            with self.subTest(object_type=object_type):
                output = io.StringIO()
                with mock.patch.object(
                    bridge_cli.sys,
                    "argv",
                    [
                        "bridge_cli.py",
                        "create-data-object",
                        "--name",
                        "CodexTest_Data",
                        "--object-type",
                        object_type,
                    ],
                ), mock.patch.object(
                    bridge_cli.sys,
                    "stdout",
                    output,
                ), mock.patch.object(
                    bridge_cli,
                    "submit",
                    return_value={"ok": True},
                ) as submit:
                    self.assertEqual(bridge_cli.main(), 0)
                self.assertEqual(
                    submit.call_args.args[2]["objectType"],
                    object_type,
                )

    def test_reference_analysis_cli_and_dispatcher_are_fixed_read_only(self):
        self.assertEqual(
            dispatcher.ALLOWED_HANDLERS["reference_analysis"],
            "reference_analysis.py",
        )
        self.assertIn("reference_analysis", dispatcher.READ_ONLY_COMMANDS)
        self.assertFalse(dispatcher.is_mutating_request({
            "command": "reference_analysis", "args": {"operation": "index"},
        }))
        cases = (
            (
                ("index-references", "--max-objects", "25"),
                {"maxObjects": 25, "operation": "index"},
            ),
            (
                (
                    "analyze-impact", "--guid", "target-guid",
                    "--expected-hash", "target-hash", "--change-kind",
                    "type_layout", "--max-references", "100",
                ),
                {
                    "maxReferences": 100,
                    "guid": "target-guid",
                    "operation": "impact",
                    "expectedHash": "target-hash",
                    "changeKind": "type_layout",
                },
            ),
            (
                ("lint-control-logic", "--boolean-threshold", "12"),
                {"booleanThreshold": 12, "operation": "lint"},
            ),
        )
        for argv, expected_args in cases:
            with self.subTest(command=argv[0]):
                output = io.StringIO()
                with mock.patch.object(
                    bridge_cli.sys, "argv", ["bridge_cli.py"] + list(argv)
                ), mock.patch.object(
                    bridge_cli.sys, "stdout", output
                ), mock.patch.object(
                    bridge_cli, "submit", return_value={"ok": True}
                ) as submit:
                    self.assertEqual(bridge_cli.main(), 0)
                submitted = submit.call_args.args
                self.assertEqual(submitted[1], "reference_analysis")
                self.assertEqual(submitted[2], expected_args)
                self.assertEqual(submitted[3], 30.0)

    def test_matching_maintenance_token_allows_guard_mutation(self):
        token = "guard-secret"
        self.write_maintenance_lease(token=token)
        self.enqueue(
            self.request(
                "guarded-mutation",
                command="st_objects",
                args={"operation": "create"},
                maintenance_token=token,
            )
        )

        response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertTrue(response["ok"])
        self.assertNotIn("maintenanceToken", response)
        self.assertEqual(self.project.mutations, 1)

    def test_read_only_claim_and_partial_claim_are_rejected(self):
        token = "guard-secret"
        self.write_maintenance_lease(token=token)
        read_with_claim = self.request(
            "read-with-claim",
            maintenance_token=token,
        )
        self.enqueue(read_with_claim)
        rejected_read = dispatcher.process_one(
            self.project,
            str(self.bridge_dir),
        )
        self.assertFalse(rejected_read["ok"])
        self.assertIn("maintenance_lease_claim_invalid", rejected_read["error"])

        partial = self.request(
            "partial-claim",
            command="st_objects",
            args={"operation": "create"},
        )
        partial["maintenanceOperationId"] = "maintenance-test"
        self.enqueue(partial)
        rejected_partial = dispatcher.process_one(
            self.project,
            str(self.bridge_dir),
        )
        self.assertFalse(rejected_partial["ok"])
        self.assertIn("maintenance_lease_claim_invalid", rejected_partial["error"])
        self.assertEqual(self.project.mutations, 0)

    def test_maintenance_claim_requires_exact_operation_session_and_pid(self):
        token = "guard-secret"
        cases = (
            (
                "wrong-operation",
                {"operationId": "maintenance-test"},
                {"maintenance_operation_id": "another-operation"},
            ),
            (
                "missing-session",
                {"sessionId": None},
                {},
            ),
            (
                "wrong-session",
                {"sessionId": "another-session"},
                {},
            ),
            (
                "missing-pid",
                {"codesysPid": None},
                {},
            ),
            (
                "wrong-pid",
                {"codesysPid": self.ready["codesysPid"] + 1},
                {},
            ),
        )
        for request_id, lease_overrides, request_overrides in cases:
            with self.subTest(request_id=request_id):
                self.write_maintenance_lease(token=token, **lease_overrides)
                request = self.request(
                    request_id,
                    command="st_objects",
                    args={"operation": "create"},
                    maintenance_token=token,
                    **request_overrides
                )
                self.enqueue(request)
                rejected = dispatcher.process_one(
                    self.project,
                    str(self.bridge_dir),
                )
                self.assertFalse(rejected["ok"])
                self.assertIn("maintenance_lease_owner_mismatch", rejected["error"])
        self.assertEqual(self.project.mutations, 0)

    def test_maintenance_lease_rejects_future_reordered_and_invalid_identity(self):
        now = time.time()
        valid = self.write_maintenance_lease()
        cases = (
            (
                "created-after-update",
                {
                    "createdAtUnix": now + 1,
                    "updatedAtUnix": now,
                    "expiresAtUnix": now + 30,
                    "hardExpiresAtUnix": now + 600,
                },
            ),
            (
                "created-far-future",
                {
                    "createdAtUnix": now + 3600,
                    "updatedAtUnix": now + 3600,
                    "expiresAtUnix": now + 3630,
                    "hardExpiresAtUnix": now + 4200,
                },
            ),
            (
                "updated-far-future",
                {
                    "updatedAtUnix": now + 3600,
                    "expiresAtUnix": now + 3630,
                },
            ),
            ("invalid-operation", {"operationId": "../../escape"}),
            ("uppercase-operation", {"operationId": "Maintenance-Test"}),
            ("trailing-dot-operation", {"operationId": "maintenance-test."}),
            ("nonfinite-created", {"createdAtUnix": float("nan")}),
        )
        for index, (name, overrides) in enumerate(cases):
            with self.subTest(name=name):
                lease = dict(valid)
                lease.update(overrides)
                self.write_json(self.bridge_dir / "maintenance.json", lease)
                self.enqueue(
                    self.request(
                        "invalid-lease-%d" % index,
                        command="st_objects",
                        args={"operation": "create"},
                    )
                )
                rejected = dispatcher.process_one(
                    self.project,
                    str(self.bridge_dir),
                )
                self.assertFalse(rejected["ok"])
                self.assertIn("maintenance_lease_invalid", rejected["error"])
        self.assertEqual(self.project.mutations, 0)

    def test_idempotency_key_cannot_replay_across_new_maintenance_lease(self):
        first_token = "first-secret"
        self.write_maintenance_lease(
            token=first_token,
            operationId="maintenance-first",
        )
        self.enqueue(
            self.request(
                "lease-first-request",
                command="st_objects",
                args={"operation": "create", "name": "same"},
                idempotency_key="lease-scoped-key",
                maintenance_token=first_token,
                maintenance_operation_id="maintenance-first",
            )
        )
        first = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertTrue(first["ok"])

        second_token = "second-secret"
        self.write_maintenance_lease(
            token=second_token,
            operationId="maintenance-second",
        )
        self.enqueue(
            self.request(
                "lease-second-request",
                command="st_objects",
                args={"operation": "create", "name": "same"},
                idempotency_key="lease-scoped-key",
                maintenance_token=second_token,
                maintenance_operation_id="maintenance-second",
            )
        )
        second = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertFalse(second["ok"])
        self.assertIn("idempotency_conflict", second["error"])
        self.assertEqual(self.project.mutations, 1)

    def test_expired_lease_is_ignored_but_malformed_lease_fails_closed(self):
        self.write_maintenance_lease(expires_at=time.time() - 1)
        self.enqueue(
            self.request(
                "after-expiry",
                command="st_objects",
                args={"operation": "create"},
            )
        )
        self.assertTrue(dispatcher.process_one(self.project, str(self.bridge_dir))["ok"])

        self.write_json(self.bridge_dir / "maintenance.json", {"schemaVersion": 999})
        self.enqueue(
            self.request(
                "malformed-lease",
                command="st_objects",
                args={"operation": "update"},
            )
        )
        rejected = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertFalse(rejected["ok"])
        self.assertIn("maintenance_lease_invalid", rejected["error"])
        self.assertEqual(self.project.mutations, 1)

    def test_guard_claim_never_executes_after_lease_is_missing_or_expired(self):
        self.enqueue(
            self.request(
                "claim-without-lease",
                command="st_objects",
                args={"operation": "create"},
                maintenance_token="lost-token",
            )
        )
        missing = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertFalse(missing["ok"])
        self.assertIn("maintenance_lease_lost", missing["error"])

        self.write_maintenance_lease(
            token="lost-token",
            expires_at=time.time() - 1,
        )
        self.enqueue(
            self.request(
                "claim-after-expiry",
                command="st_objects",
                args={"operation": "update"},
                maintenance_token="lost-token",
            )
        )
        expired = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertFalse(expired["ok"])
        self.assertIn("maintenance_lease_lost", expired["error"])
        self.assertEqual(self.project.mutations, 0)

    def test_validation_rejects_schema_session_project_pid_expiry_and_allowlist(self):
        cases = []

        bad_schema = self.request("bad-schema")
        bad_schema["schemaVersion"] = 999
        cases.append((bad_schema, "schemaVersion"))

        cases.append((self.request("bad-session", session_id="old"), "session_mismatch"))
        cases.append(
            (
                self.request("bad-project", project_path=self.root / "Other.project"),
                "project_mismatch",
            )
        )
        cases.append((self.request("bad-pid", pid=9999), "pid_mismatch"))
        cases.append(
            (
                self.request("expired", expires_at=time.time() - 1),
                "request_expired",
            )
        )
        cases.append((self.request("bad-command", command="run_script"), "Unsupported command"))

        for request, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(Exception, message):
                    dispatcher.process_request(
                        self.project,
                        str(self.handlers),
                        request,
                        self.ready,
                    )
        self.assertEqual(self.project.calls, [])

    def test_queue_uses_created_timestamp_then_id_and_ignores_tmp(self):
        # Filesystem mtimes deliberately disagree with protocol order.
        late = self.request("b", args={"value": "late"}, created_at=20)
        early_b = self.request("z", args={"value": "early-z"}, created_at=10)
        early_a = self.request("a", args={"value": "early-a"}, created_at=10)
        late_path = self.enqueue(late)
        self.enqueue(early_b)
        self.enqueue(early_a)
        self.write_json(
            self.inbox / "ignored.request.json.tmp",
            self.request("ignored", args={"value": "tmp"}, created_at=0),
        )
        # An old mtime must not make the late protocol request run first.
        old = time.time() - 1000
        late_path.touch()
        os.utime(late_path, (old, old))

        dispatcher.process_one(self.project, str(self.bridge_dir))
        dispatcher.process_one(self.project, str(self.bridge_dir))
        dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertEqual(self.project.calls, ["early-a", "early-z", "late"])
        self.assertIsNone(dispatcher.process_one(self.project, str(self.bridge_dir)))
        self.assertTrue((self.inbox / "ignored.request.json.tmp").exists())

    def test_failed_or_malformed_request_does_not_stop_following_request(self):
        self.enqueue(
            self.request(
                "first",
                args={"value": "first", "fail": True},
                created_at=1,
            )
        )
        (self.inbox / "malformed.request.json").write_text("{", encoding="utf-8")
        self.enqueue(self.request("third", args={"value": "third"}, created_at=3))

        malformed = dispatcher.process_one(self.project, str(self.bridge_dir))
        first = dispatcher.process_one(self.project, str(self.bridge_dir))
        third = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(malformed["ok"])
        self.assertEqual(malformed["status"], "failed")
        self.assertFalse(first["ok"])
        self.assertIn("intentional handler failure", first["error"])
        self.assertTrue(third["ok"])
        self.assertEqual(self.project.calls, ["first", "third"])
        self.assertTrue((self.outbox / "first.response.json").exists())
        self.assertEqual(
            self.read_outbox("first", ".status.json")["status"], "failed"
        )
        final = bridge_cli.query_request(self.bridge_dir, "third")
        self.assertEqual(final["status"], "completed")
        self.assertEqual(final["result"]["value"], "third")
        self.assertTrue((self.outbox / "third.response.json").exists())

    def test_dispatcher_expires_before_handler_execution(self):
        self.enqueue(
            self.request(
                "expired",
                args={"value": "must-not-run"},
                expires_at=time.time() - 1,
            )
        )
        response = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertFalse(response["ok"])
        self.assertEqual(response["status"], "expired")
        self.assertEqual(self.project.calls, [])
        self.assertEqual(
            self.read_outbox("expired", ".status.json")["status"], "expired"
        )

    def test_idempotency_replays_same_mutation_and_rejects_conflict(self):
        first = self.request(
            "mutation-1",
            command="st_objects",
            args={"operation": "update", "value": 1},
            idempotency_key="update-key",
        )
        replay = self.request(
            "mutation-2",
            command="st_objects",
            args={"operation": "update", "value": 1},
            created_at=2,
            session_id="session-b",
            idempotency_key="update-key",
        )
        conflict = self.request(
            "mutation-3",
            command="st_objects",
            args={"operation": "update", "value": 2},
            created_at=3,
            session_id="session-b",
            idempotency_key="update-key",
        )
        self.enqueue(first)
        first_response = dispatcher.process_one(self.project, str(self.bridge_dir))
        first_audit_path = Path(first_response["audit"]["path"])
        first_audit_raw = first_audit_path.read_bytes()
        first_audit_mtime = first_audit_path.stat().st_mtime_ns
        self.ready["sessionId"] = "session-b"
        self.write_json(self.bridge_dir / "ready.json", self.ready)
        self.enqueue(replay)
        replay_response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertEqual(replay_response["audit"]["status"], "replayed")
        self.assertEqual(replay_response["audit"]["requestId"], "mutation-1")
        self.assertEqual(Path(replay_response["audit"]["path"]), first_audit_path)
        self.assertEqual(first_audit_path.read_bytes(), first_audit_raw)
        self.assertEqual(first_audit_path.stat().st_mtime_ns, first_audit_mtime)
        self.assertEqual(self.audit_files(), [first_audit_path])
        self.assertFalse(
            Path(
                dispatcher.mutation_audit_context(
                    str(self.project_path), replay, request_id="mutation-2"
                )["path"]
            ).exists()
        )

        self.enqueue(conflict)
        conflict_response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertTrue(first_response["ok"])
        self.assertTrue(replay_response["ok"])
        self.assertTrue(replay_response["idempotencyReplayed"])
        self.assertEqual(replay_response["replayedFromRequestId"], "mutation-1")
        self.assertEqual(replay_response["sessionId"], "session-b")
        self.assertEqual(replay_response["codesysPid"], os.getpid())
        self.assertFalse(conflict_response["ok"])
        self.assertIn("idempotency_conflict", conflict_response["error"])
        self.assertEqual(conflict_response["audit"]["status"], "recorded")
        self.assertIsNone(conflict_response["auditError"])
        self.assertEqual(len(self.audit_files()), 2)
        self.assertEqual(self.project.mutations, 1)

    def test_mutation_audit_redacts_sources_and_diagnostics_on_success(self):
        before_declaration = "VAR BEFORE_SOURCE_SECRET_88 : DINT; END_VAR"
        declaration = "VAR NEW_SOURCE_SECRET_91 : DINT; END_VAR"
        implementation = "NEW_SOURCE_SECRET_91 := 7;"
        diagnostic_text = "DIAGNOSTIC_SECRET_17 should be reviewed"
        position_text = "POSITION_SECRET_4 line 4"
        self.write_handler(
            "apply_st_change.py",
            """
def run(project, args):
    diagnostic = {
        'severity': 'warning',
        'objectPath': 'Application.CodexTest_Audit',
        'line': '4',
        'column': '2',
        'text': %r,
        'positionText': %r,
    }
    before = {
        'guid': 'audit-guid',
        'path': 'Application.CodexTest_Audit',
        'declaration': %r,
        'implementation': 'BEFORE_SOURCE_SECRET_88 := 1;',
        'contentHash': 'before-content-hash',
    }
    after = {
        'guid': 'audit-guid',
        'path': 'Application.CodexTest_Audit',
        'declaration': args.get('declaration'),
        'implementation': args.get('implementation'),
        'contentHash': 'after-content-hash',
    }
    project.mutations += 1
    project.dirty = True
    return {
        'change': {'operation': 'updated', 'before': before, 'object': after},
        'save': {'saved': True, 'projectDirtyAfter': False},
        'build': {'buildSucceeded': True, 'diagnostics': [diagnostic]},
        'diagnostics': [diagnostic],
        'verifiedObject': after,
    }
"""
            % (
                diagnostic_text,
                position_text,
                before_declaration,
            ),
        )
        request = self.request(
            "audit-success",
            command="apply_st_change",
            args={
                "changeOperation": "update",
                "guid": "audit-guid",
                "expectedHash": "before-content-hash",
                "declaration": declaration,
                "implementation": implementation,
            },
        )
        self.enqueue(request)

        response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertTrue(response["ok"])
        self.assertIsNone(response["auditError"])
        self.assertEqual(response["audit"]["status"], "recorded")
        audit_path = Path(response["audit"]["path"])
        self.assertEqual(
            audit_path.parent,
            self.local_appdata
            / "Codex"
            / "codesysskill"
            / "audit"
            / "bridge"
            / dispatcher.project_audit_fingerprint(str(self.project_path)),
        )
        raw = audit_path.read_bytes()
        audit = json.loads(raw.decode("utf-8"))
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(), response["audit"]["sha256"]
        )
        self.assertEqual(audit["requestId"], "audit-success")
        self.assertEqual(audit["command"], "apply_st_change")
        self.assertEqual(audit["target"]["sessionId"], "session-a")
        self.assertFalse(audit["projectDirtyBefore"])
        self.assertTrue(audit["projectDirtyAfter"])
        self.assertEqual(
            audit["requestArgs"]["declaration"],
            {
                "sha256": hashlib.sha256(declaration.encode("utf-8")).hexdigest(),
                "utf8Length": len(declaration.encode("utf-8")),
            },
        )
        self.assertEqual(
            audit["requestArgs"]["implementation"],
            {
                "sha256": hashlib.sha256(
                    implementation.encode("utf-8")
                ).hexdigest(),
                "utf8Length": len(implementation.encode("utf-8")),
            },
        )
        diagnostic = audit["diagnostics"][0]
        self.assertEqual(diagnostic["severity"], "warning")
        self.assertEqual(
            diagnostic["objectPath"], "Application.CodexTest_Audit"
        )
        self.assertEqual(diagnostic["line"], "4")
        self.assertEqual(diagnostic["column"], "2")
        self.assertEqual(
            diagnostic["text"],
            {
                "sha256": hashlib.sha256(
                    diagnostic_text.encode("utf-8")
                ).hexdigest(),
                "utf8Length": len(diagnostic_text.encode("utf-8")),
            },
        )
        self.assertTrue(audit["saveResult"]["saved"])
        self.assertTrue(audit["buildResult"]["buildSucceeded"])
        hashes = dict(
            (item["path"], item["value"]) for item in audit["contentHashes"]
        )
        self.assertIn("before-content-hash", hashes.values())
        self.assertIn("after-content-hash", hashes.values())
        raw_text = raw.decode("utf-8")
        for secret in (
            "BEFORE_SOURCE_SECRET_88",
            "NEW_SOURCE_SECRET_91",
            "DIAGNOSTIC_SECRET_17",
            "POSITION_SECRET_4",
        ):
            self.assertNotIn(secret, raw_text)

    def test_mutation_audit_hashes_unknown_string_fields_by_default(self):
        secrets = {
            "beforeSource": "UNKNOWN_BEFORE_SOURCE_SECRET_31",
            "sourcePayload": "UNKNOWN_SOURCE_PAYLOAD_SECRET_32",
            "body": "UNKNOWN_BODY_SECRET_33",
            "customSecret": "UNKNOWN_CUSTOM_SECRET_34",
            "customPath": "UNKNOWN_CUSTOM_PATH_SECRET_36",
            "customHash": "UNKNOWN_CUSTOM_HASH_SECRET_37",
            "customGuid": "UNKNOWN_CUSTOM_GUID_SECRET_38",
            "customVersion": "UNKNOWN_CUSTOM_VERSION_SECRET_39",
            "customCount": "UNKNOWN_CUSTOM_COUNT_SECRET_40",
            "customAtUnix": "UNKNOWN_CUSTOM_TIME_SECRET_42",
        }
        args = {
            "operation": "update",
            "guid": "audit-default-redaction-guid",
            "path": "Application.CodexTest_DefaultRedaction",
            "expectedHash": "audit-default-redaction-before-hash",
        }
        args.update(secrets)
        args["customList"] = ["UNKNOWN_LIST_SECRET_35"]
        request = self.request(
            "audit-default-redaction",
            command="st_objects",
            args=args,
        )
        self.enqueue(request)

        response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertTrue(response["ok"])
        audit_path = Path(response["audit"]["path"])
        raw = audit_path.read_bytes()
        audit = json.loads(raw.decode("utf-8"))
        self.assertEqual(audit["requestArgs"]["operation"], "update")
        self.assertEqual(
            audit["requestArgs"]["guid"], "audit-default-redaction-guid"
        )
        self.assertEqual(
            audit["requestArgs"]["path"],
            "Application.CodexTest_DefaultRedaction",
        )
        self.assertEqual(
            audit["requestArgs"]["expectedHash"],
            "audit-default-redaction-before-hash",
        )
        for key, secret in secrets.items():
            expected = {
                "sha256": hashlib.sha256(secret.encode("utf-8")).hexdigest(),
                "utf8Length": len(secret.encode("utf-8")),
            }
            self.assertEqual(audit["requestArgs"][key], expected)
            self.assertEqual(audit["result"]["args"][key], expected)
        list_secret = "UNKNOWN_LIST_SECRET_35"
        list_summary = {
            "sha256": hashlib.sha256(list_secret.encode("utf-8")).hexdigest(),
            "utf8Length": len(list_secret.encode("utf-8")),
        }
        self.assertEqual(
            audit["requestArgs"]["customList"], [list_summary]
        )
        self.assertEqual(audit["result"]["args"]["customList"], [list_summary])
        raw_text = raw.decode("utf-8")
        for secret in list(secrets.values()) + [list_secret]:
            self.assertNotIn(secret, raw_text)

    def test_handler_mutation_audit_error_class_is_recorded_as_operation_failure(self):
        class Handler:
            @staticmethod
            def run(project, args):
                project.mutations += 1
                raise dispatcher.MutationAuditError(
                    "synthetic_handler_failure",
                    "HANDLER_AUDIT_CLASS_SECRET_41",
                )

        request = self.request(
            "audit-handler-class",
            command="st_objects",
            args={"operation": "update"},
        )
        self.enqueue(request)

        with mock.patch.object(dispatcher, "load_handler", return_value=Handler):
            response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(response["ok"])
        self.assertEqual(response["status"], "failed")
        self.assertIsNone(response["auditError"])
        self.assertEqual(response["audit"]["status"], "recorded")
        self.assertEqual(self.project.mutations, 1)
        raw = Path(response["audit"]["path"]).read_text(encoding="utf-8")
        self.assertNotIn("HANDLER_AUDIT_CLASS_SECRET_41", raw)

    def test_audit_unavailable_fails_closed_before_handler(self):
        request = self.request(
            "audit-unavailable",
            command="st_objects",
            args={"operation": "update"},
        )
        self.enqueue(request)

        with mock.patch.dict(os.environ, {"LOCALAPPDATA": ""}):
            response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(response["ok"])
        self.assertEqual(response["status"], "failed")
        self.assertEqual(response["auditError"]["code"], "audit_unavailable")
        self.assertFalse(response["auditError"]["operationMayHaveExecuted"])
        self.assertEqual(self.project.mutations, 0)

    def test_audit_publish_failure_marks_executed_operation_failed(self):
        request = self.request(
            "audit-publish-failure",
            command="st_objects",
            args={"operation": "update"},
        )
        self.enqueue(request)
        failure = dispatcher.MutationAuditError(
            "audit_write_failed",
            "synthetic immutable audit publish failure",
        )

        with mock.patch.object(
            dispatcher,
            "write_mutation_audit_exclusive",
            side_effect=failure,
        ):
            response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(response["ok"])
        self.assertEqual(response["status"], "failed")
        self.assertEqual(response["auditError"]["code"], "audit_write_failed")
        self.assertTrue(response["auditError"]["operationMayHaveExecuted"])
        self.assertEqual(self.project.mutations, 1)

    def test_failed_mutation_audit_records_build_and_rollback_without_source(self):
        before_source = "VAR ROLLBACK_SOURCE_SECRET_61 : BOOL; END_VAR"
        after_source = "ROLLBACK_SOURCE_SECRET_73 := TRUE;"
        diagnostic_text = "BUILD_DIAGNOSTIC_SECRET_55"
        rollback_diagnostic = "ROLLBACK_DIAGNOSTIC_SECRET_56"
        self.write_handler(
            "apply_st_change.py",
            """
def run(project, args):
    project.mutations += 1
    project.dirty = False
    error = ValueError('synthetic build failure')
    error.change = {
        'operation': 'updated',
        'before': {
            'guid': 'rollback-guid',
            'declaration': %r,
            'implementation': '',
            'contentHash': 'rollback-before-hash',
        },
        'object': {
            'guid': 'rollback-guid',
            'declaration': '',
            'implementation': %r,
            'contentHash': 'rollback-after-hash',
        },
    }
    error.rolledBack = True
    error.rollbackError = None
    error.buildResult = {
        'buildSucceeded': False,
        'diagnostics': [{
            'severity': 'error',
            'objectPath': 'Application.CodexTest_Rollback',
            'text': %r,
        }],
    }
    error.rollbackBuild = {
        'buildSucceeded': True,
        'diagnostics': [{
            'severity': 'warning',
            'objectPath': 'Application.CodexTest_Rollback',
            'text': %r,
        }],
    }
    error.diagnostics = error.buildResult['diagnostics']
    raise error
"""
            % (
                before_source,
                after_source,
                diagnostic_text,
                rollback_diagnostic,
            ),
        )
        request = self.request(
            "audit-rollback",
            command="apply_st_change",
            args={
                "changeOperation": "update",
                "guid": "rollback-guid",
                "expectedHash": "rollback-before-hash",
                "implementation": after_source,
            },
        )
        self.enqueue(request)

        response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(response["ok"])
        self.assertTrue(response["rolledBack"])
        self.assertIsNone(response["auditError"])
        audit_path = Path(response["audit"]["path"])
        raw = audit_path.read_bytes()
        audit = json.loads(raw.decode("utf-8"))
        self.assertEqual(audit["status"], "failed")
        self.assertFalse(audit["outcome"]["ok"])
        self.assertTrue(audit["rollback"]["rolledBack"])
        self.assertFalse(audit["buildResult"]["buildSucceeded"])
        self.assertTrue(audit["rollback"]["buildResult"]["buildSucceeded"])
        self.assertEqual(
            audit["change"]["before"]["contentHash"],
            "rollback-before-hash",
        )
        self.assertEqual(
            audit["change"]["object"]["contentHash"],
            "rollback-after-hash",
        )
        self.assertEqual(
            audit["diagnostics"][0]["text"]["sha256"],
            hashlib.sha256(diagnostic_text.encode("utf-8")).hexdigest(),
        )
        raw_text = raw.decode("utf-8")
        for secret in (
            "ROLLBACK_SOURCE_SECRET_61",
            "ROLLBACK_SOURCE_SECRET_73",
            "BUILD_DIAGNOSTIC_SECRET_55",
            "ROLLBACK_DIAGNOSTIC_SECRET_56",
        ):
            self.assertNotIn(secret, raw_text)

    def test_duplicate_mutation_request_cannot_overwrite_immutable_audit(self):
        request = self.request(
            "audit-duplicate",
            command="st_objects",
            args={
                "operation": "update",
                "expectedHash": "before-hash",
                "implementation": "DUPLICATE_SOURCE_SECRET_9 := 1;",
            },
        )
        self.enqueue(request)
        first = dispatcher.process_one(self.project, str(self.bridge_dir))
        audit_path = Path(first["audit"]["path"])
        original_audit = audit_path.read_bytes()
        original_mtime = audit_path.stat().st_mtime_ns
        (self.outbox / "audit-duplicate.response.json").unlink()
        self.enqueue(request)

        duplicate = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(duplicate["ok"])
        self.assertEqual(
            duplicate["auditError"]["code"], "audit_already_exists"
        )
        self.assertFalse(
            duplicate["auditError"]["operationMayHaveExecuted"]
        )
        self.assertEqual(self.project.mutations, 1)
        self.assertEqual(audit_path.read_bytes(), original_audit)
        self.assertEqual(audit_path.stat().st_mtime_ns, original_mtime)
        self.assertEqual(self.audit_files(), [audit_path])

    def test_audit_content_conflict_fails_closed_before_handler(self):
        request = self.request(
            "audit-conflict",
            command="st_objects",
            args={"operation": "create", "name": "CodexTest_AuditConflict"},
        )
        context = dispatcher.mutation_audit_context(
            str(self.project_path), request
        )
        forged = {
            "schemaVersion": 1,
            "auditSchemaVersion": dispatcher.AUDIT_SCHEMA_VERSION,
            "requestId": request["id"],
            "command": request["command"],
            "projectFingerprint": context["projectFingerprint"],
            "requestFingerprint": "0" * 64,
        }
        dispatcher.write_mutation_audit_exclusive(context, forged)
        audit_path = Path(context["path"])
        original_audit = audit_path.read_bytes()
        self.enqueue(request)

        response = dispatcher.process_one(self.project, str(self.bridge_dir))

        self.assertFalse(response["ok"])
        self.assertEqual(response["auditError"]["code"], "audit_conflict")
        self.assertFalse(response["auditError"]["operationMayHaveExecuted"])
        self.assertEqual(self.project.mutations, 0)
        self.assertEqual(audit_path.read_bytes(), original_audit)
        self.assertEqual(self.audit_files(), [audit_path])

    def test_cli_timeout_safely_withdraws_only_queued_request_and_retains_result(self):
        with mock.patch.object(bridge_cli, "process_is_alive", return_value=True):
            response = bridge_cli.submit(
                self.bridge_dir,
                "st_objects",
                {"operation": "update", "value": 1},
                0.01,
                idempotency_key="cli-key",
            )
        request_id = response["requestId"]
        paths = bridge_cli.request_paths(self.bridge_dir, request_id)
        self.assertEqual(response["status"], "expired")
        self.assertFalse(paths["request"].exists())
        self.assertTrue(paths["expired"].exists())
        self.assertTrue(paths["response"].exists())
        expired_request = json.loads(paths["expired"].read_text(encoding="utf-8"))
        self.assertEqual(expired_request["idempotencyKey"], "cli-key")

        first_read = bridge_cli.query_request(self.bridge_dir, request_id)
        second_read = bridge_cli.query_request(self.bridge_dir, request_id)
        self.assertEqual(first_read["status"], "expired")
        self.assertEqual(second_read["status"], "expired")
        self.assertTrue(paths["response"].exists())

        acknowledged = bridge_cli.query_request(
            self.bridge_dir, request_id, acknowledge=True
        )
        self.assertTrue(acknowledged["acknowledged"])
        self.assertTrue(paths["ack"].exists())
        self.assertTrue(paths["response"].exists())
        self.assertTrue(paths["status"].exists())
        marker = json.loads(paths["ack"].read_text(encoding="utf-8"))
        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["cleanupEligibleAtUnix"],
        )
        self.assertTrue(report["ok"])
        self.assertFalse(paths["response"].exists())
        self.assertFalse(paths["status"].exists())
        self.assertFalse(paths["expired"].exists())
        self.assertTrue(paths["ack"].exists())

    def test_cli_admission_revalidates_and_publishes_under_project_mutex(self):
        events = []
        state = {"held": False, "readyReads": 0}
        captured = {}

        def require_running(_bridge_directory, _codesys_pid=None):
            state["readyReads"] += 1
            events.append(
                "ready_locked" if state["held"] else "ready_unlocked"
            )
            return dict(self.ready)

        def acquire(project_path):
            self.assertEqual(project_path, self.ready["projectPath"])
            self.assertFalse(state["held"])
            state["held"] = True
            events.append("acquire")
            return "admission-mutex"

        def release(handle):
            self.assertEqual(handle, "admission-mutex")
            self.assertTrue(state["held"])
            events.append("release")
            state["held"] = False

        def write_status(_paths, request, status, **_extra):
            self.assertTrue(state["held"])
            self.assertEqual(status, "queued")
            captured["request"] = request
            events.append("status")
            return {"status": status}

        def write_request(_path, request):
            self.assertTrue(state["held"])
            self.assertIs(request, captured["request"])
            events.append("request")

        def completed(_paths, ready):
            self.assertFalse(state["held"])
            self.assertEqual(bridge_cli.ready_identity(ready), bridge_cli.ready_identity(self.ready))
            events.append("wait")
            return {"ok": True, "status": "completed"}

        with mock.patch.object(
            bridge_cli, "require_running", side_effect=require_running
        ), mock.patch.object(
            bridge_cli, "acquire_ready_mutex", side_effect=acquire
        ), mock.patch.object(
            bridge_cli, "release_ready_mutex", side_effect=release
        ), mock.patch.object(
            bridge_cli, "write_request_status", side_effect=write_status
        ), mock.patch.object(
            bridge_cli, "write_json_atomic", side_effect=write_request
        ), mock.patch.object(
            bridge_cli, "load_persisted_response", side_effect=completed
        ):
            response = bridge_cli.submit(
                self.bridge_dir,
                "project_state",
                {},
                1.0,
                codesys_pid=self.ready["codesysPid"],
            )

        self.assertTrue(response["ok"])
        self.assertEqual(state["readyReads"], 2)
        self.assertEqual(
            events,
            [
                "ready_unlocked",
                "acquire",
                "ready_locked",
                "status",
                "request",
                "release",
                "wait",
            ],
        )
        self.assertEqual(
            captured["request"]["target"],
            {
                "sessionId": self.ready["sessionId"],
                "projectPath": self.ready["projectPath"],
                "codesysPid": self.ready["codesysPid"],
            },
        )

    def test_cli_admission_rejects_session_change_before_queue_publication(self):
        changed = dict(self.ready)
        changed["sessionId"] = "session-b"
        readies = iter((dict(self.ready), changed))
        writes = []

        with mock.patch.object(
            bridge_cli, "require_running", side_effect=lambda *_args: next(readies)
        ), mock.patch.object(
            bridge_cli, "acquire_ready_mutex", return_value="admission-mutex"
        ), mock.patch.object(
            bridge_cli, "release_ready_mutex"
        ) as release, mock.patch.object(
            bridge_cli,
            "write_request_status",
            side_effect=lambda *_args, **_kwargs: writes.append("status"),
        ), mock.patch.object(
            bridge_cli,
            "write_json_atomic",
            side_effect=lambda *_args, **_kwargs: writes.append("request"),
        ):
            with self.assertRaisesRegex(RuntimeError, "session changed"):
                bridge_cli.submit(
                    self.bridge_dir,
                    "project_state",
                    {},
                    1.0,
                    codesys_pid=self.ready["codesysPid"],
                )

        release.assert_called_once_with("admission-mutex")
        self.assertEqual(writes, [])

    def test_cli_ready_liveness_probe_error_fails_closed(self):
        with mock.patch.object(
            bridge_cli,
            "process_is_alive",
            side_effect=OSError(5, "access denied"),
        ):
            with self.assertRaisesRegex(RuntimeError, "Cannot verify"):
                bridge_cli.require_running(self.bridge_dir)

    def test_cli_rejects_malformed_ready_pid_before_liveness_probe(self):
        with mock.patch.object(
            bridge_cli,
            "process_is_alive",
            side_effect=AssertionError(
                "malformed PID must not reach liveness probe"
            ),
        ):
            for invalid_pid in (False, 0, -1, "12345", 12345.0):
                with self.subTest(codesysPid=invalid_pid):
                    ready = dict(self.ready)
                    ready["codesysPid"] = invalid_pid
                    self.write_json(self.bridge_dir / "ready.json", ready)
                    with self.assertRaisesRegex(
                        RuntimeError, "invalid codesysPid"
                    ):
                        bridge_cli.require_running(self.bridge_dir)

    def test_cli_timeout_does_not_delete_processing_request(self):
        request = self.request("processing", args={"value": "slow"})
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        bridge_cli.write_request_status(paths, request, "processing")
        self.write_json(paths["processing"], request)

        result = bridge_cli.timeout_result(paths, request, self.ready)
        self.assertEqual(result["status"], "unknown_after_timeout")
        self.assertTrue(paths["processing"].exists())
        self.assertFalse(paths["response"].exists())
        state = json.loads(paths["status"].read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "processing")
        self.assertEqual(state["expiresAtUnix"], request["expiresAtUnix"])
        observation = json.loads(
            paths["observation"].read_text(encoding="utf-8")
        )
        self.assertEqual(observation["status"], "unknown_after_timeout")
        with self.assertRaisesRegex(ValueError, "durable terminal"):
            bridge_cli.query_request(
                self.bridge_dir, request["id"], acknowledge=True
            )

    def test_superseded_dispatcher_does_not_claim_another_ide_request(self):
        request = self.request("new-ide", args={"value": "must-not-run"})
        request_path = self.enqueue(request)
        owner = {
            "sessionId": self.ready["sessionId"],
            "projectPath": self.ready["projectPath"],
            "codesysPid": self.ready["codesysPid"],
        }
        superseding = dict(self.ready)
        superseding["sessionId"] = "other-session"
        superseding["codesysPid"] = os.getpid() + 1000
        self.write_json(self.bridge_dir / "ready.json", superseding)

        result = dispatcher.process_one(
            self.project, str(self.bridge_dir), owner
        )
        self.assertTrue(result["_bridgeSuperseded"])
        self.assertFalse(result["requestClaimed"])
        self.assertTrue(request_path.exists())
        self.assertEqual(self.project.calls, [])

    def test_new_owner_rejects_old_session_queued_request(self):
        stale = self.request(
            "old-session-request",
            args={"value": "must-not-run"},
            session_id="session-a",
        )
        stale_path = self.enqueue(stale)
        self.ready["sessionId"] = "session-b"
        self.write_json(self.bridge_dir / "ready.json", self.ready)
        owner = {
            "sessionId": "session-b",
            "projectPath": self.ready["projectPath"],
            "codesysPid": self.ready["codesysPid"],
        }

        result = dispatcher.process_one(
            self.project, str(self.bridge_dir), owner
        )
        self.assertIsNone(result)
        self.assertFalse(stale_path.exists())
        response = self.read_outbox(
            "old-session-request", ".response.json"
        )
        self.assertFalse(response["ok"])
        self.assertEqual(response["status"], "failed")
        self.assertIn("session_mismatch", response["error"])
        self.assertIsNone(response["result"])
        self.assertEqual(response["sessionId"], stale["target"]["sessionId"])
        acknowledged = bridge_cli.query_request(
            self.bridge_dir, stale["id"], acknowledge=True
        )
        self.assertTrue(acknowledged["acknowledged"])
        self.assertEqual(
            acknowledged["acknowledgement"]["sessionId"],
            stale["target"]["sessionId"],
        )
        self.assertEqual(self.project.calls, [])

    def test_dispatcher_atomic_writer_uses_replace_without_delete_gap(self):
        path = self.outbox / "atomic.json"
        real_replace = os.replace
        with mock.patch.object(
            dispatcher.os, "replace", wraps=real_replace
        ) as replaced:
            dispatcher.write_json_atomic(str(path), {"value": 1})
            dispatcher.write_json_atomic(str(path), {"value": 2})
        self.assertGreaterEqual(replaced.call_count, 2)
        temporary_names = [call.args[0] for call in replaced.call_args_list]
        self.assertEqual(len(temporary_names), len(set(temporary_names)))
        self.assertEqual(
            json.loads(path.read_text(encoding="utf-8")), {"value": 2}
        )
        self.assertFalse((self.outbox / "atomic.json.tmp").exists())

    def test_stop_file_is_json_bound_to_exact_owner(self):
        stopped = dict(self.ready)
        stopped["status"] = "stopped"
        with mock.patch.object(
            bridge_cli, "load_ready", side_effect=[self.ready, stopped]
        ), mock.patch.object(
            bridge_cli, "process_is_alive", return_value=True
        ):
            result = bridge_cli.stop_bridge(self.bridge_dir, 0.1)
        self.assertTrue(result["ok"])
        stop = json.loads(
            (self.bridge_dir / "stop").read_text(encoding="utf-8")
        )
        self.assertEqual(stop["sessionId"], self.ready["sessionId"])
        self.assertEqual(stop["codesysPid"], self.ready["codesysPid"])
        self.assertEqual(stop["projectPath"], self.ready["projectPath"])

    def test_entry_owner_and_stop_gates_require_exact_identity(self):
        source = (BRIDGE / "bridge_entry.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        wanted = {
            "to_text",
            "normalize_path",
            "terminal_identity_is_valid",
            "owner_matches",
            "stop_matches_owner",
            "ack_marker_is_valid",
        }
        body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in wanted
        ]
        namespace = {
            "os": os,
            "re": __import__("re"),
            "time": time,
            "SCHEMA_VERSION": 1,
            "ACKED_RESPONSE_RETENTION_SECONDS": 7.0 * 24 * 60 * 60,
            "ACK_TOMBSTONE_RETENTION_SECONDS": 30.0 * 24 * 60 * 60,
            "RETENTION_CLOCK_SKEW_SECONDS": 60.0,
            "STRING_TYPES": (str,),
            "INTEGER_TYPES": (int,),
        }
        exec(
            compile(
                ast.Module(body=body, type_ignores=[]),
                str(BRIDGE / "bridge_entry.py"),
                "exec",
            ),
            namespace,
        )
        owner = {
            "sessionId": "session-a",
            "codesysPid": 123,
            "projectPath": str(self.project_path),
        }
        ready = {
            "schemaVersion": 1,
            "status": "running",
            **owner,
        }
        self.assertTrue(namespace["owner_matches"](ready, owner))
        self.assertTrue(namespace["stop_matches_owner"](ready, owner))
        for field, value in (
            ("sessionId", "session-b"),
            ("codesysPid", 456),
            ("projectPath", str(self.root / "Other.project")),
        ):
            changed = dict(ready)
            changed[field] = value
            self.assertFalse(namespace["owner_matches"](changed, owner))
            self.assertFalse(namespace["stop_matches_owner"](changed, owner))

        acknowledged_at = time.time() - 1
        marker = {
            "schemaVersion": 1,
            "id": "retained-request",
            "requestId": "retained-request",
            "status": "completed",
            "ok": True,
            "operation": "read_device_tree",
            "sessionId": "session-a",
            "projectPath": str(self.project_path),
            "codesysPid": 123,
            "responseSha256": "a" * 64,
            "acknowledgedAtUnix": acknowledged_at,
            "cleanupEligibleAtUnix": acknowledged_at + 7.0 * 24 * 60 * 60,
            "tombstoneExpiresAtUnix": acknowledged_at + 30.0 * 24 * 60 * 60,
        }
        self.assertTrue(
            namespace["ack_marker_is_valid"](
                marker, "retained-request", now=time.time()
            )
        )
        marker["responseSha256"] = "broken"
        self.assertFalse(
            namespace["ack_marker_is_valid"](
                marker, "retained-request", now=time.time()
            )
        )

    def test_entry_idle_sweep_is_hourly_and_persistently_reserved(self):
        source_path = BRIDGE / "bridge_entry.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        helpers = {
            "to_text",
            "normalize_path",
            "next_retention_sweep_from_schedule",
            "build_retention_sweep_reservation",
            "recover_retention_schedule",
            "recover_retention_schedule_file",
            "initialize_retention_schedule",
            "read_json_if_exists",
        }
        helper_body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in helpers
        ]

        class Clock:
            @staticmethod
            def time():
                return 1000.0

        namespace = {
            "os": os,
            "json": json,
            "time": Clock,
            "SCHEMA_VERSION": 1,
            "RETENTION_CLOCK_SKEW_SECONDS": 60.0,
            "RETENTION_SWEEP_INTERVAL_SECONDS": 3600.0,
            "RETENTION_MAX_REQUESTS_PER_SWEEP": 100,
            "write_json_atomic": lambda path, value: self.write_json(
                Path(path), value
            ),
        }
        exec(
            compile(
                ast.Module(body=helper_body, type_ignores=[]),
                str(source_path),
                "exec",
            ),
            namespace,
        )
        reservation = namespace["build_retention_sweep_reservation"](
            str(self.project_path), 1000.0
        )
        self.assertEqual(reservation["nextSweepEligibleAtUnix"], 4600.0)
        self.assertEqual(reservation["maxRequestsReserved"], 100)
        self.assertEqual(
            namespace["next_retention_sweep_from_schedule"](
                reservation, str(self.project_path), now=1001.0
            ),
            4600.0,
        )
        with self.assertRaisesRegex(ValueError, "project does not match"):
            namespace["next_retention_sweep_from_schedule"](
                reservation, str(self.root / "Other.project"), now=1001.0
            )
        corrupt = dict(reservation)
        corrupt["nextSweepEligibleAtUnix"] += 1
        recovered_at, recovery_error = namespace[
            "recover_retention_schedule"
        ](corrupt, str(self.project_path), now=1001.0)
        self.assertEqual(recovered_at, 4601.0)
        self.assertIn("interval", recovery_error)
        malformed_schedule = self.bridge_dir / "malformed-retention-schedule.json"
        malformed_schedule.write_text("{", encoding="utf-8")
        recovered_at, recovery_error = namespace[
            "recover_retention_schedule_file"
        ](str(malformed_schedule), str(self.project_path), now=1001.0)
        self.assertEqual(recovered_at, 4601.0)
        self.assertIn("cannot read schedule", recovery_error)
        initialized_at, initialization_error = namespace[
            "initialize_retention_schedule"
        ](str(malformed_schedule), str(self.project_path), now=1001.0)
        self.assertEqual(initialized_at, 4601.0)
        self.assertIn("cannot read schedule", initialization_error)
        repaired_at_startup = json.loads(
            malformed_schedule.read_text(encoding="utf-8")
        )
        self.assertEqual(
            repaired_at_startup["nextSweepEligibleAtUnix"], 4601.0
        )
        restarted_at, restart_error = namespace[
            "initialize_retention_schedule"
        ](str(malformed_schedule), str(self.project_path), now=1100.0)
        self.assertEqual(restarted_at, 4601.0)
        self.assertIsNone(restart_error)
        self.assertEqual(
            json.loads(malformed_schedule.read_text(encoding="utf-8")),
            repaired_at_startup,
        )
        malformed_schedule.write_text("{", encoding="utf-8")
        actual_read_json_if_exists = namespace["read_json_if_exists"]

        on_tick_body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "on_tick"
        ]
        sweeps = []
        writes = []
        state = {
            "busy": False,
            "nextRetentionSweepAtUnix": 0.0,
            "sessionId": "session-a",
        }
        namespace.update(
            {
                "state": state,
                "acquire_ready_lock": lambda: None,
                "release_ready_lock": lambda: None,
                "owns_ready_file": lambda: True,
                "stop_path": str(self.bridge_dir / "absent-stop"),
                "inbox_directory": str(self.inbox),
                "retention_schedule_path": str(
                    self.bridge_dir / "retention_schedule.json"
                ),
                "retention_error_path": str(
                    self.bridge_dir / "retention_error.json"
                ),
                "read_json_if_exists": lambda _path: None,
                "write_json_atomic": lambda path, value: writes.append(
                    (path, value)
                ),
                "run_retention_sweep": lambda now: sweeps.append(now),
                "to_text": str,
                "traceback": __import__("traceback"),
                "current_pid": os.getpid(),
                "project_path": str(self.project_path),
            }
        )
        exec(
            compile(
                ast.Module(body=on_tick_body, type_ignores=[]),
                str(source_path),
                "exec",
            ),
            namespace,
        )
        namespace["on_tick"](object(), None)
        namespace["on_tick"](object(), None)
        self.assertEqual(sweeps, [1000.0])
        self.assertEqual(len(writes), 1)
        self.assertEqual(state["nextRetentionSweepAtUnix"], 4600.0)

        # A new session may start with stale in-memory state, but its mutex-
        # protected schedule reread sees the first session's reservation and
        # cannot obtain a second batch in the same hour.
        second_state = {
            "busy": False,
            "nextRetentionSweepAtUnix": 0.0,
            "sessionId": "session-b",
        }
        namespace["state"] = second_state
        namespace["read_json_if_exists"] = lambda _path: reservation
        namespace["on_tick"](object(), None)
        self.assertEqual(sweeps, [1000.0])
        self.assertEqual(len(writes), 1)
        self.assertEqual(second_state["nextRetentionSweepAtUnix"], 4600.0)

        third_state = {
            "busy": False,
            "nextRetentionSweepAtUnix": 0.0,
            "sessionId": "session-c",
        }
        namespace["state"] = third_state
        namespace["retention_schedule_path"] = str(malformed_schedule)
        namespace["read_json_if_exists"] = actual_read_json_if_exists
        namespace["write_json_atomic"] = lambda path, value: self.write_json(
            Path(path), value
        )
        namespace["on_tick"](object(), None)
        self.assertEqual(sweeps, [1000.0])
        repaired = json.loads(malformed_schedule.read_text(encoding="utf-8"))
        self.assertEqual(repaired["nextSweepEligibleAtUnix"], 4600.0)
        self.assertIn(
            "cannot read schedule",
            third_state["retentionScheduleRecoveryError"],
        )

    def test_entry_orphan_cleanup_never_erases_response_missing_processing(self):
        source_path = BRIDGE / "bridge_entry.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        wanted = {
            "to_text",
            "normalize_path",
            "read_json_if_exists",
            "terminal_identity_is_valid",
            "terminal_identity_matches_request",
            "ack_marker_is_valid",
            "terminal_response_is_valid",
            "mark_orphaned_processing",
        }
        body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in wanted
        ]
        namespace = {
            "os": os,
            "re": __import__("re"),
            "time": time,
            "json": json,
            "SCHEMA_VERSION": 1,
            "ACK_SUFFIX": ".ack.json",
            "ACKED_RESPONSE_RETENTION_SECONDS": 7.0 * 24 * 60 * 60,
            "ACK_TOMBSTONE_RETENTION_SECONDS": 30.0 * 24 * 60 * 60,
            "RETENTION_CLOCK_SKEW_SECONDS": 60.0,
            "STRING_TYPES": (str,),
            "INTEGER_TYPES": (int,),
            "write_json_atomic": lambda path, value: self.write_json(
                Path(path), value
            ),
        }
        exec(
            compile(
                ast.Module(body=body, type_ignores=[]),
                str(source_path),
                "exec",
            ),
            namespace,
        )
        request = self.request("entry-orphan", args={"value": "unknown"})
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        self.write_json(paths["processing"], request)
        self.write_json(
            paths["response"],
            {
                "schemaVersion": 1,
                "id": request["id"],
                "requestId": request["id"],
                "ok": True,
                "status": "completed",
                "operation": request["command"],
                "sessionId": "session-a",
                "projectPath": str(self.project_path),
                "codesysPid": os.getpid(),
                "result": {},
                "diagnostics": None,
                "error": None,
            },
        )
        bridge_cli.write_request_status(
            paths, request, "completed", ok=True
        )
        marker = bridge_cli.acknowledge_response(paths, request["id"])
        paths["response"].unlink()

        namespace["mark_orphaned_processing"](
            str(self.inbox),
            str(self.outbox),
            "new-session",
            os.getpid(),
        )
        self.assertTrue(paths["processing"].exists())
        self.assertEqual(
            json.loads(paths["status"].read_text(encoding="utf-8"))["status"],
            "unknown_after_timeout",
        )

        old_ack = time.time() - 7.0 * 24 * 60 * 60 - 1
        marker["acknowledgedAtUnix"] = old_ack
        marker["cleanupEligibleAtUnix"] = old_ack + 7.0 * 24 * 60 * 60
        marker["tombstoneExpiresAtUnix"] = old_ack + 30.0 * 24 * 60 * 60
        self.write_json(paths["ack"], marker)
        namespace["mark_orphaned_processing"](
            str(self.inbox),
            str(self.outbox),
            "newer-session",
            os.getpid(),
        )
        self.assertTrue(paths["processing"].exists())
        mature_state = json.loads(paths["status"].read_text(encoding="utf-8"))
        self.assertEqual(mature_state["status"], "unknown_after_timeout")
        self.assertTrue(mature_state["acknowledgementMarkerPresent"])
        self.assertTrue(mature_state["acknowledgementMarkerValid"])

        malformed = self.request("entry-malformed-terminal")
        malformed_paths = bridge_cli.request_paths(
            self.bridge_dir, malformed["id"]
        )
        self.write_json(malformed_paths["processing"], malformed)
        self.write_json(
            malformed_paths["response"], {"status": "completed"}
        )
        namespace["mark_orphaned_processing"](
            str(self.inbox),
            str(self.outbox),
            "newest-session",
            os.getpid(),
        )
        self.assertTrue(malformed_paths["processing"].exists())

        exact = self.request("entry-exact-terminal")
        exact_paths = bridge_cli.request_paths(self.bridge_dir, exact["id"])
        self.write_json(exact_paths["processing"], exact)
        exact_response = {
            "schemaVersion": 1,
            "id": exact["id"],
            "requestId": exact["id"],
            "ok": True,
            "status": "completed",
            "operation": exact["command"],
            "sessionId": exact["target"]["sessionId"],
            "projectPath": exact["target"]["projectPath"],
            "codesysPid": exact["target"]["codesysPid"],
        }
        self.write_json(exact_paths["response"], exact_response)
        namespace["mark_orphaned_processing"](
            str(self.inbox), str(self.outbox), "newest-session", os.getpid()
        )
        self.assertFalse(exact_paths["processing"].exists())

        crossed = self.request("entry-cross-session")
        crossed_paths = bridge_cli.request_paths(self.bridge_dir, crossed["id"])
        self.write_json(crossed_paths["processing"], crossed)
        crossed_response = dict(exact_response)
        crossed_response.update(
            {
                "id": crossed["id"],
                "requestId": crossed["id"],
                "operation": crossed["command"],
                "sessionId": "other-session",
            }
        )
        self.write_json(crossed_paths["response"], crossed_response)
        namespace["mark_orphaned_processing"](
            str(self.inbox), str(self.outbox), "newest-session", os.getpid()
        )
        self.assertTrue(crossed_paths["processing"].exists())

    def test_entry_atomic_writer_moves_then_replaces(self):
        source_path = BRIDGE / "bridge_entry.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "write_json_atomic"
        ]
        calls = []

        class GuidValue:
            def __init__(self, value):
                self.value = value

            def ToString(self, _format):
                return self.value

        class GuidFactory:
            counter = 0

            @classmethod
            def NewGuid(cls):
                cls.counter += 1
                return GuidValue("guid-%d" % cls.counter)

        class Writer:
            def __init__(self, path, _append, _encoding):
                self.path = path
                self.stream = open(path, "w", encoding="utf-8")

            def Write(self, text):
                self.stream.write(text)

            def Close(self):
                self.stream.close()

        class AtomicFile:
            @staticmethod
            def Exists(path):
                return os.path.exists(path)

            @staticmethod
            def Move(source, destination):
                calls.append(("move", source))
                os.replace(source, destination)

            @staticmethod
            def Replace(source, destination, _backup):
                calls.append(("replace", source))
                os.replace(source, destination)

            @staticmethod
            def Delete(path):
                os.remove(path)

        namespace = {
            "json": json,
            "StreamWriter": Writer,
            "UTF8Encoding": lambda _bom: None,
            "File": AtomicFile,
            "Guid": GuidFactory,
        }
        exec(
            compile(
                ast.Module(body=body, type_ignores=[]),
                str(source_path),
                "exec",
            ),
            namespace,
        )
        path = str(self.outbox / "entry-atomic.json")
        namespace["write_json_atomic"](path, {"value": 1})
        namespace["write_json_atomic"](path, {"value": 2})
        self.assertEqual([item[0] for item in calls], ["move", "replace"])
        self.assertNotEqual(calls[0][1], calls[1][1])
        self.assertEqual(
            json.loads(Path(path).read_text(encoding="utf-8")), {"value": 2}
        )

    def test_cli_atomic_writer_uses_unique_temporary_files(self):
        path = self.outbox / "cli-atomic.json"
        real_replace = os.replace
        with mock.patch.object(
            bridge_cli.os, "replace", wraps=real_replace
        ) as replaced:
            bridge_cli.write_json_atomic(path, {"value": 1})
            bridge_cli.write_json_atomic(path, {"value": 2})
        temporary_names = [str(call.args[0]) for call in replaced.call_args_list]
        self.assertEqual(len(temporary_names), 2)
        self.assertEqual(len(set(temporary_names)), 2)
        self.assertFalse(any(Path(name).exists() for name in temporary_names))

    def test_timeout_never_regresses_terminal_state(self):
        request = self.request("monotonic", args={"value": "done"})
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        bridge_cli.write_request_status(
            paths, request, "completed", ok=True
        )
        self.write_json(paths["processing"], request)

        result = bridge_cli.timeout_result(paths, request, self.ready)
        self.assertEqual(result["status"], "completed")
        state = json.loads(paths["status"].read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "completed")
        self.assertFalse(paths["observation"].exists())

    def test_query_recovers_expired_and_interrupted_publication(self):
        expired = self.request("recover-expired", expires_at=time.time() - 1)
        expired_paths = bridge_cli.request_paths(
            self.bridge_dir, expired["id"]
        )
        bridge_cli.write_request_status(
            expired_paths, expired, "queued"
        )
        self.write_json(expired_paths["expired"], expired)
        recovered = bridge_cli.query_request(
            self.bridge_dir, expired["id"]
        )
        self.assertEqual(recovered["status"], "expired")
        self.assertTrue(expired_paths["response"].exists())
        self.assertIsNone(recovered["result"])
        self.assertIsNone(recovered["diagnostics"])

        interrupted = self.request(
            "recover-missing", expires_at=time.time() + 60
        )
        missing_paths = bridge_cli.request_paths(
            self.bridge_dir, interrupted["id"]
        )
        state = bridge_cli.write_request_status(
            missing_paths, interrupted, "queued"
        )
        state["updatedAtUnix"] = time.time() - 2
        self.write_json(missing_paths["status"], state)
        recovered = bridge_cli.query_request(
            self.bridge_dir, interrupted["id"]
        )
        self.assertEqual(recovered["status"], "failed")
        self.assertTrue(missing_paths["response"].exists())
        # A late queue publication cannot resurrect a durable recovered failure.
        self.enqueue(interrupted)
        self.assertIsNone(
            dispatcher.process_one(self.project, str(self.bridge_dir))
        )
        self.assertFalse(missing_paths["request"].exists())
        self.assertEqual(self.project.calls, [])

    def test_ack_terminal_response_is_retained_then_swept_with_response_last(self):
        request = self.request("ack-orphan", args={"value": "done"})
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        for name in ("request", "processing", "expired"):
            self.write_json(paths[name], request)
        bridge_cli.write_request_status(paths, request, "completed", ok=True)
        self.write_json(
            paths["response"],
            {
                "schemaVersion": 1,
                "id": request["id"],
                "requestId": request["id"],
                "ok": True,
                "status": "completed",
                "operation": request["command"],
                "sessionId": request["target"]["sessionId"],
                "projectPath": request["target"]["projectPath"],
                "codesysPid": request["target"]["codesysPid"],
                "result": {"value": "done"},
                "diagnostics": None,
                "error": None,
            },
        )
        self.write_json(
            paths["observation"],
            {"status": "unknown_after_timeout"},
        )

        result = bridge_cli.query_request(
            self.bridge_dir, request["id"], acknowledge=True
        )
        self.assertTrue(result["acknowledged"])
        self.assertTrue(paths["ack"].exists())
        for name in (
            "request",
            "processing",
            "expired",
            "observation",
            "status",
            "response",
        ):
            self.assertTrue(paths[name].exists(), str(paths[name]))

        marker = json.loads(paths["ack"].read_text(encoding="utf-8"))
        retained = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["cleanupEligibleAtUnix"] - 0.001,
        )
        self.assertTrue(retained["ok"])
        self.assertEqual(retained["retainedCount"], 1)
        for name in (
            "request",
            "processing",
            "expired",
            "observation",
            "status",
            "response",
        ):
            self.assertTrue(paths[name].exists(), str(paths[name]))

        removed = []
        real_remove = os.remove

        def record_remove(path):
            removed.append(Path(path).name)
            return real_remove(path)

        with mock.patch.object(dispatcher.os, "remove", side_effect=record_remove):
            report = dispatcher.cleanup_acknowledged_requests(
                str(self.bridge_dir),
                now=marker["cleanupEligibleAtUnix"],
            )
        self.assertTrue(report["ok"])
        self.assertEqual(removed[-1], paths["response"].name)
        for name in (
            "request",
            "processing",
            "expired",
            "observation",
            "status",
            "response",
        ):
            self.assertFalse(paths[name].exists(), str(paths[name]))
        self.assertTrue(paths["ack"].exists())

        summary = bridge_cli.query_request(self.bridge_dir, request["id"])
        self.assertTrue(summary["acknowledged"])
        self.assertFalse(summary["responseRetained"])
        self.assertIsNone(summary["result"])

        repeated = bridge_cli.query_request(
            self.bridge_dir, request["id"], acknowledge=True
        )
        self.assertTrue(repeated["acknowledged"])
        self.assertEqual(
            repeated["acknowledgement"]["acknowledgedAtUnix"],
            marker["acknowledgedAtUnix"],
        )

        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["tombstoneExpiresAtUnix"],
        )
        self.assertTrue(report["ok"])
        self.assertFalse(paths["ack"].exists())

    def test_durable_indeterminate_duplicate_can_be_acknowledged(self):
        request = self.request("duplicate-unknown")
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        self.write_json(paths["processing"], request)
        bridge_cli.write_request_status(
            paths, request, "unknown_after_timeout", ok=False
        )
        self.write_json(
            paths["response"],
            {
                "schemaVersion": 1,
                "id": request["id"],
                "requestId": request["id"],
                "ok": False,
                "status": "unknown_after_timeout",
                "operation": request["command"],
                "sessionId": request["target"]["sessionId"],
                "projectPath": request["target"]["projectPath"],
                "codesysPid": request["target"]["codesysPid"],
                "relatedRequestId": "original-request",
                "result": None,
                "diagnostics": None,
                "error": "idempotency_in_progress",
            },
        )
        result = bridge_cli.query_request(
            self.bridge_dir, request["id"], acknowledge=True
        )
        self.assertEqual(result["relatedRequestId"], "original-request")
        self.assertTrue(result["acknowledged"])
        self.assertTrue(paths["processing"].exists())
        self.assertTrue(paths["response"].exists())
        marker = json.loads(paths["ack"].read_text(encoding="utf-8"))
        dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["cleanupEligibleAtUnix"],
        )
        self.assertFalse(paths["processing"].exists())
        self.assertFalse(paths["response"].exists())
        self.assertTrue(paths["ack"].exists())

    def test_retention_never_deletes_unacknowledged_or_idempotency_evidence(self):
        request = self.request(
            "never-auto-delete",
            command="st_objects",
            args={"operation": "update", "value": 7},
            idempotency_key="never-auto-delete-key",
        )
        self.enqueue(request)
        response = dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertTrue(response["ok"])
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        # Simulate durable orphan evidence left after a crash.  Without an ack
        # marker, neither age nor contradictory terminal metadata is cleanup
        # authority.
        self.write_json(paths["processing"], request)
        idempotency_path = Path(
            dispatcher.idempotency_record_path(
                str(self.outbox),
                self.project_path,
                "never-auto-delete-key",
            )
        )
        self.assertTrue(idempotency_path.exists())

        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=time.time() + 3650 * 24 * 60 * 60,
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["candidateCount"], 0)
        self.assertTrue(paths["response"].exists())
        self.assertTrue(paths["status"].exists())
        self.assertTrue(paths["processing"].exists())
        self.assertTrue(idempotency_path.exists())

    def test_retention_fails_closed_for_invalid_marker_and_changed_response(self):
        request = self.request("retention-fail-closed", args={"value": "safe"})
        self.enqueue(request)
        dispatcher.process_one(self.project, str(self.bridge_dir))
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        acknowledged_at = 1000.0
        marker = bridge_cli.acknowledge_response(
            paths,
            request["id"],
            now=acknowledged_at,
        )
        original_response = paths["response"].read_bytes()
        paths["response"].write_bytes(original_response + b" ")

        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["cleanupEligibleAtUnix"],
        )
        self.assertFalse(report["ok"])
        self.assertIn("hash changed", report["errors"][0]["error"])
        self.assertTrue(paths["response"].exists())
        self.assertTrue(paths["status"].exists())
        self.assertTrue(paths["ack"].exists())

        paths["response"].write_bytes(original_response)
        invalid = dict(marker)
        invalid["cleanupEligibleAtUnix"] += 1
        self.write_json(paths["ack"], invalid)
        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["cleanupEligibleAtUnix"] + 1,
        )
        self.assertFalse(report["ok"])
        self.assertIn("lifetime", report["errors"][0]["error"])
        self.assertTrue(paths["response"].exists())
        self.assertTrue(paths["status"].exists())

    def test_retention_partial_delete_failure_keeps_response_and_retries(self):
        request = self.request("retention-retry", args={"value": "done"})
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        for name in ("request", "processing", "expired"):
            self.write_json(paths[name], request)
        bridge_cli.write_request_status(paths, request, "completed", ok=True)
        self.write_json(
            paths["response"],
            {
                "schemaVersion": 1,
                "id": request["id"],
                "requestId": request["id"],
                "ok": True,
                "status": "completed",
                "operation": request["command"],
                "sessionId": request["target"]["sessionId"],
                "projectPath": request["target"]["projectPath"],
                "codesysPid": request["target"]["codesysPid"],
                "result": {"value": "done"},
                "diagnostics": None,
                "error": None,
            },
        )
        self.write_json(paths["observation"], {"status": "old"})
        marker = bridge_cli.acknowledge_response(
            paths, request["id"], now=2000.0
        )
        real_remove = os.remove

        def fail_observation(path):
            if Path(path) == paths["observation"]:
                raise PermissionError("injected retention failure")
            return real_remove(path)

        with mock.patch.object(
            dispatcher.os, "remove", side_effect=fail_observation
        ):
            failed = dispatcher.cleanup_acknowledged_requests(
                str(self.bridge_dir),
                now=marker["cleanupEligibleAtUnix"],
            )
        self.assertFalse(failed["ok"])
        self.assertTrue(paths["response"].exists())
        self.assertTrue(paths["ack"].exists())

        retried = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=marker["cleanupEligibleAtUnix"],
        )
        self.assertTrue(retried["ok"])
        self.assertFalse(paths["response"].exists())
        self.assertFalse(paths["observation"].exists())
        self.assertTrue(paths["ack"].exists())

    def test_retention_policy_is_fixed_bounded_and_matches_cli(self):
        policy = dispatcher.retention_policy()
        self.assertEqual(policy, bridge_cli.retention_policy())
        self.assertFalse(policy["unacknowledgedResponsesExpire"])
        self.assertFalse(policy["idempotencyRecordsExpire"])
        self.assertEqual(
            policy["acknowledgedResponseRetentionSeconds"],
            7 * 24 * 60 * 60,
        )
        self.assertEqual(
            policy["ackTombstoneRetentionSeconds"],
            30 * 24 * 60 * 60,
        )
        self.assertEqual(policy["sweepIntervalSeconds"], 60 * 60)
        self.assertEqual(policy["maxRequestsPerSweep"], 100)
        with self.assertRaisesRegex(ValueError, "retention_limit_invalid"):
            dispatcher.cleanup_acknowledged_requests(
                str(self.bridge_dir), limit=101
            )

    def test_retention_future_marker_and_missing_response_fail_closed(self):
        request = self.request("retention-missing-response", args={"value": 1})
        self.enqueue(request)
        dispatcher.process_one(self.project, str(self.bridge_dir))
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        future = time.time() + dispatcher.RETENTION_CLOCK_SKEW_SECONDS + 10
        marker = bridge_cli.acknowledge_response(
            paths, request["id"], now=future
        )

        future_report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir), now=time.time()
        )
        self.assertFalse(future_report["ok"])
        self.assertIn("future", future_report["errors"][0]["error"])
        self.assertTrue(paths["response"].exists())

        # Move the complete fixed-lifetime marker into the past, then simulate
        # an impossible response-first loss with processing evidence left.
        acknowledged_at = 3000.0
        marker["acknowledgedAtUnix"] = acknowledged_at
        marker["cleanupEligibleAtUnix"] = (
            acknowledged_at + dispatcher.ACKED_RESPONSE_RETENTION_SECONDS
        )
        marker["tombstoneExpiresAtUnix"] = (
            acknowledged_at + dispatcher.ACK_TOMBSTONE_RETENTION_SECONDS
        )
        self.write_json(paths["ack"], marker)
        paths["response"].unlink()
        self.write_json(paths["processing"], request)
        self.write_json(paths["observation"], {"status": "unknown_after_timeout"})
        bridge_cli.write_request_status(
            paths, request, "unknown_after_timeout", ok=False
        )
        inconsistent = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir), now=marker["cleanupEligibleAtUnix"]
        )
        self.assertFalse(inconsistent["ok"])
        self.assertIn("response is missing", inconsistent["errors"][0]["error"])
        self.assertTrue(paths["processing"].exists())
        self.assertTrue(paths["observation"].exists())
        self.assertTrue(paths["status"].exists())
        self.assertTrue(paths["ack"].exists())

    def test_ack_rejects_malformed_schema_and_non_boolean_ok(self):
        request = self.request("malformed-ack")
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        base = {
            "schemaVersion": 1,
            "id": request["id"],
            "requestId": request["id"],
            "ok": True,
            "status": "completed",
            "operation": request["command"],
            "sessionId": "session-a",
            "projectPath": str(self.project_path),
            "codesysPid": os.getpid(),
            "result": {},
            "diagnostics": None,
            "error": None,
        }
        bridge_cli.write_request_status(
            paths, request, "completed", ok=True
        )
        for field, value, expected in (
            ("schemaVersion", 2, "schema"),
            ("ok", 1, "boolean"),
        ):
            malformed = dict(base)
            malformed[field] = value
            self.write_json(paths["response"], malformed)
            with self.assertRaisesRegex(ValueError, expected):
                bridge_cli.acknowledge_response(paths, request["id"])
            self.assertFalse(paths["ack"].exists())

        self.write_json(paths["response"], base)
        marker = bridge_cli.acknowledge_response(
            paths, request["id"], now=4000.0
        )
        marker["operation"] = "tampered_operation"
        self.write_json(paths["ack"], marker)
        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir), now=marker["cleanupEligibleAtUnix"]
        )
        self.assertFalse(report["ok"])
        self.assertIn("operation differs", report["errors"][0]["error"])
        self.assertTrue(paths["response"].exists())

        queued = self.request("malformed-terminal-commit", args={"value": "no-run"})
        queued_path = self.enqueue(queued)
        self.write_json(
            self.outbox / "malformed-terminal-commit.response.json",
            {"status": "completed"},
        )
        with self.assertRaisesRegex(ValueError, "terminal_response_invalid"):
            dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertTrue(queued_path.exists())
        self.assertNotIn("no-run", self.project.calls)
        self.write_json(
            self.outbox / "malformed-terminal-commit.response.json",
            {
                "schemaVersion": 1,
                "id": "other-request",
                "requestId": "other-request",
                "ok": True,
                "status": "completed",
                "operation": queued["command"],
                "sessionId": queued["target"]["sessionId"],
                "projectPath": queued["target"]["projectPath"],
                "codesysPid": queued["target"]["codesysPid"],
            },
        )
        with self.assertRaisesRegex(ValueError, "requestId does not match"):
            dispatcher.process_one(self.project, str(self.bridge_dir))
        self.assertTrue(queued_path.exists())

        terminal = {
            "schemaVersion": 1,
            "id": queued["id"],
            "requestId": queued["id"],
            "ok": True,
            "status": "completed",
            "operation": queued["command"],
            "sessionId": queued["target"]["sessionId"],
            "projectPath": queued["target"]["projectPath"],
            "codesysPid": queued["target"]["codesysPid"],
        }
        for field, value in (
            ("sessionId", "cross-session"),
            ("projectPath", str(self.root / "Other.project")),
            ("codesysPid", os.getpid() + 1),
        ):
            crossed = dict(terminal)
            crossed[field] = value
            self.write_json(
                self.outbox / "malformed-terminal-commit.response.json",
                crossed,
            )
            with self.assertRaisesRegex(ValueError, "does not match queued"):
                dispatcher.process_one(self.project, str(self.bridge_dir))
            self.assertTrue(queued_path.exists())
        self.write_json(
            self.outbox / "malformed-terminal-commit.response.json", terminal
        )
        self.assertIsNone(
            dispatcher.process_one(self.project, str(self.bridge_dir))
        )
        self.assertFalse(queued_path.exists())

    def test_ack_requires_identity_bound_to_status_and_queue_evidence(self):
        request = self.request("ack-identity-binding")
        paths = bridge_cli.request_paths(self.bridge_dir, request["id"])
        response = {
            "schemaVersion": 1,
            "id": request["id"],
            "requestId": request["id"],
            "ok": True,
            "status": "completed",
            "operation": request["command"],
            "sessionId": request["target"]["sessionId"],
            "projectPath": request["target"]["projectPath"],
            "codesysPid": request["target"]["codesysPid"],
            "result": {},
            "diagnostics": None,
            "error": None,
        }
        status = bridge_cli.write_request_status(
            paths, request, "completed", ok=True
        )
        for field, value, expected in (
            ("operation", None, "operation"),
            ("sessionId", None, "sessionId"),
            ("projectPath", "relative.project", "projectPath"),
            ("codesysPid", str(os.getpid()), "codesysPid"),
        ):
            malformed = dict(response)
            malformed[field] = value
            self.write_json(paths["response"], malformed)
            with self.assertRaisesRegex(ValueError, expected):
                bridge_cli.acknowledge_response(paths, request["id"])
            self.assertFalse(paths["ack"].exists())

        self.write_json(paths["response"], response)
        for field, value, expected in (
            ("operation", "st_objects", "operation"),
            ("sessionId", "cross-session", "sessionId"),
            ("projectPath", str(self.root / "Other.project"), "projectPath"),
            ("codesysPid", os.getpid() + 1, "codesysPid"),
        ):
            crossed_status = dict(status)
            crossed_status[field] = value
            self.write_json(paths["status"], crossed_status)
            with self.assertRaisesRegex(ValueError, expected):
                bridge_cli.acknowledge_response(paths, request["id"])
            self.assertFalse(paths["ack"].exists())

        self.write_json(paths["status"], status)
        crossed_request = json.loads(json.dumps(request))
        crossed_request["target"]["sessionId"] = "cross-session"
        self.write_json(paths["processing"], crossed_request)
        with self.assertRaisesRegex(ValueError, "request sessionId"):
            bridge_cli.acknowledge_response(paths, request["id"])
        self.assertFalse(paths["ack"].exists())

        self.write_json(paths["processing"], request)
        marker = bridge_cli.acknowledge_response(paths, request["id"])
        self.assertEqual(marker["sessionId"], request["target"]["sessionId"])
        self.assertTrue(paths["ack"].exists())

    def test_retention_sweep_processes_only_oldest_hundred_candidates(self):
        acknowledged_at = 5000.0
        paths_by_id = []
        for index in range(101):
            request_id = "retention-batch-%03d" % index
            paths = bridge_cli.request_paths(self.bridge_dir, request_id)
            response = {
                "schemaVersion": 1,
                "id": request_id,
                "requestId": request_id,
                "ok": True,
                "status": "completed",
                "operation": "read_device_tree",
                "sessionId": "session-a",
                "projectPath": str(self.project_path),
                "codesysPid": os.getpid(),
                "result": {"index": index},
                "diagnostics": None,
                "error": None,
            }
            self.write_json(paths["response"], response)
            request = self.request(request_id)
            bridge_cli.write_request_status(
                paths, request, "completed", ok=True
            )
            bridge_cli.acknowledge_response(
                paths,
                request_id,
                now=acknowledged_at + index,
            )
            # mtime is deliberately reversed; ordering must use marker time.
            os.utime(
                paths["ack"],
                (acknowledged_at + 1000 - index,) * 2,
            )
            paths_by_id.append(paths)

        report = dispatcher.cleanup_acknowledged_requests(
            str(self.bridge_dir),
            now=(
                acknowledged_at
                + 100
                + dispatcher.ACKED_RESPONSE_RETENTION_SECONDS
            ),
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["processedCount"], 100)
        self.assertEqual(report["deferredCount"], 1)
        for paths in paths_by_id[:100]:
            self.assertFalse(paths["response"].exists())
        self.assertTrue(paths_by_id[100]["response"].exists())

    def test_pending_idempotency_returns_related_request_and_keeps_record(self):
        request = self.request(
            "duplicate-pending",
            command="st_objects",
            args={"operation": "update", "value": 1},
            idempotency_key="pending-key",
        )
        record_path = Path(
            dispatcher.idempotency_record_path(
                str(self.outbox),
                self.project_path,
                "pending-key",
            )
        )
        self.write_json(
            record_path,
            {
                "schemaVersion": 1,
                "projectPath": str(self.project_path),
                "idempotencyKey": "pending-key",
                "fingerprint": dispatcher.canonical_fingerprint(request),
                "requestId": "original-pending",
                "status": "processing",
            },
        )
        self.enqueue(request)
        response = dispatcher.process_one(
            self.project, str(self.bridge_dir)
        )
        self.assertEqual(response["status"], "unknown_after_timeout")
        self.assertEqual(response["relatedRequestId"], "original-pending")
        self.assertEqual(response["result"], None)
        self.assertEqual(self.project.mutations, 0)
        acknowledged = bridge_cli.query_request(
            self.bridge_dir, request["id"], acknowledge=True
        )
        self.assertTrue(acknowledged["acknowledged"])
        self.assertTrue(record_path.exists())

    def test_request_id_query_rejects_path_traversal(self):
        with self.assertRaisesRegex(ValueError, "Invalid"):
            bridge_cli.query_request(self.bridge_dir, "../ready")


if __name__ == "__main__":
    unittest.main()
