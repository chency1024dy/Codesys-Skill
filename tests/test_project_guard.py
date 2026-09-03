import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "project_guard.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location("test_project_guard_module", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_module()
store = guard.project_store


class MockBridge:
    def __init__(self, project, bridge_dir, pid=1234, session="session-001"):
        self.project = Path(project).resolve()
        self.bridge_dir = Path(bridge_dir)
        self.pid = pid
        self.session = session
        self.state_values = []
        self.save_response = None
        self.close_response = None
        self.build_response = None
        self.calls = []
        self.acks = []
        self.audit_path = None

    def ready(self):
        return {
            "schemaVersion": 1,
            "status": "running",
            "projectPath": str(self.project),
            "codesysPid": self.pid,
            "sessionId": self.session,
            "codesysVersion": "3.5.22.20",
        }

    def require_running(self, _bridge_dir, expected_pid=None):
        if expected_pid is not None and expected_pid != self.pid:
            raise RuntimeError("pid mismatch")
        return self.ready()

    def process_is_alive(self, _pid):
        return True

    def response(self, command, request_id, result=None, ok=True, status="completed", error=None):
        value = {
            "schemaVersion": 1,
            "id": request_id,
            "requestId": request_id,
            "ok": ok,
            "status": status,
            "operation": command,
            "projectPath": str(self.project),
            "codesysPid": self.pid,
            "sessionId": self.session,
            "result": result or {},
        }
        if error:
            value["error"] = error
        return value

    def submit(
        self,
        _bridge_dir,
        command,
        args,
        timeout,
        codesys_pid=None,
        idempotency_key=None,
        maintenance_token=None,
        maintenance_operation_id=None,
    ):
        request_id = "%s-%d" % (command, len(self.calls) + 1)
        self.calls.append({
            "command": command,
            "args": args,
            "timeout": timeout,
            "codesysPid": codesys_pid,
            "idempotencyKey": idempotency_key,
            "maintenanceToken": maintenance_token,
            "maintenanceOperationId": maintenance_operation_id,
            "requestId": request_id,
        })
        if command == "project_state":
            dirty = self.state_values.pop(0) if self.state_values else False
            return self.response(
                command,
                request_id,
                {
                    "projectPath": str(self.project),
                    "dirty": dirty,
                    "compilerVersion": "3.5.22.20",
                },
            )
        if command == "save_project":
            return self.save_response or self.response(command, request_id)
        if command == "close_project":
            response = self.close_response or self.response(command, request_id)
            if response.get("ok") and response.get("status") == "completed":
                ready = self.ready()
                ready["status"] = "stopped"
                (self.bridge_dir / "ready.json").write_text(
                    json.dumps(ready),
                    encoding="utf-8",
                )
            return response
        if command == "build_project":
            return self.build_response or self.response(
                command,
                request_id,
                {
                    "buildSucceeded": True,
                    "errorCount": 0,
                    "warningCount": 0,
                    "diagnostics": [],
                },
            )
        raise AssertionError("unexpected command %s" % command)

    def query_request(self, _bridge_dir, request_id, acknowledge=False):
        if acknowledge and self.audit_path is not None:
            if not Path(self.audit_path).is_file():
                raise AssertionError("request acknowledged before audit was durable")
        if acknowledge:
            self.acks.append(request_id)
        return {"ok": True, "status": "completed", "acknowledged": acknowledge}


class GuardFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project_dir = self.root / "workspace" / "testPRG"
        self.project_dir.mkdir(parents=True)
        self.project = self.project_dir / "CodesysTestPRG.project"
        self.baseline = b"BASELINE PROJECT\n"
        self.changed = b"CHANGED PROJECT\n"
        self.project.write_bytes(self.baseline)
        self.bridge_dir = self.project_dir / ".codesys-bridge"
        (self.bridge_dir / "inbox").mkdir(parents=True)
        (self.bridge_dir / "outbox").mkdir()
        self.state_root = self.root / "external-state"
        self.backup_root = self.root / "external-backup"
        self.emergency_root = self.root / "external-emergency"
        self.bridge = MockBridge(self.project, self.bridge_dir)
        self.write_ready("running")

    def tearDown(self):
        self.temporary.cleanup()

    def write_ready(self, status):
        ready = self.bridge.ready()
        ready["status"] = status
        (self.bridge_dir / "ready.json").write_text(
            json.dumps(ready),
            encoding="utf-8",
        )

    def audit_path(self, operation_id):
        fingerprint = store.project_fingerprint(self.project)
        return self.state_root / "audit" / fingerprint / (operation_id + ".json")

    def make_backup(self, backup_id="baseline"):
        return store.create_backup(
            self.project,
            self.backup_root,
            backup_id=backup_id,
        )

    def register_test(self):
        return guard.update_project_policy(
            self.project,
            "test",
            _policy_root=self.state_root,
        )

    def register_source(self, snapshot, expected_hash=None):
        return guard.register_detached_source(
            snapshot,
            self.project,
            expected_hash or store.sha256_file(snapshot),
            _policy_root=self.state_root,
        )


class MaintenanceLeaseTests(GuardFixture):
    def test_operation_id_is_opaque_and_cannot_escape_state_root(self):
        for invalid in (
            "../../escape",
            "..\\..\\escape",
            ".",
            "..",
            "/absolute",
            "C:drive",
            "with space",
            "UPPERCASE",
            "trailing.",
            "x" * 129,
        ):
            with self.subTest(operation_id=invalid):
                with self.assertRaisesRegex(ValueError, "operation_id"):
                    guard._operation_layout(
                        self.project,
                        self.state_root,
                        invalid,
                    )
                with self.assertRaisesRegex(ValueError, "operation_id"):
                    guard.BridgeMaintenanceLease(
                        self.bridge_dir,
                        self.project,
                        invalid,
                        ready=self.bridge.ready(),
                    )
        self.assertFalse((self.root / "escape").exists())

    def test_lease_is_project_local_hashed_and_serialized_by_os_lock(self):
        first = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "lease-first",
            ready=self.bridge.ready(),
        ).acquire()
        try:
            value = json.loads(
                (self.bridge_dir / "maintenance.json").read_text(encoding="utf-8")
            )
            self.assertEqual(value["projectPath"], str(self.project.resolve()))
            self.assertEqual(value["operationId"], "lease-first")
            self.assertNotIn(first.token, json.dumps(value))
            with self.assertRaisesRegex(
                guard.ProjectGuardError,
                "owns the bridge maintenance lease",
            ):
                guard.BridgeMaintenanceLease(
                    self.bridge_dir,
                    self.project,
                    "lease-second",
                    ready=self.bridge.ready(),
                ).acquire()
        finally:
            first.release()
        self.assertFalse((self.bridge_dir / "maintenance.json").exists())

    def test_expired_orphan_is_reclaimed_and_lost_ownership_is_detected(self):
        orphan = {
            "schemaVersion": 1,
            "projectPath": str(self.project.resolve()),
            "operationId": "expired-orphan",
            "tokenSha256": "old",
            "createdAtUnix": time.time() - 120,
            "updatedAtUnix": time.time() - 120,
            "expiresAtUnix": time.time() - 60,
            "hardExpiresAtUnix": time.time() + 480,
        }
        (self.bridge_dir / "maintenance.json").write_text(
            json.dumps(orphan),
            encoding="utf-8",
        )
        lease = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "reclaim",
            ready=self.bridge.ready(),
        ).acquire()
        try:
            lease.ensure_held()
            (self.bridge_dir / "maintenance.json").unlink()
            with self.assertRaisesRegex(
                guard.ProjectGuardError,
                "ownership changed",
            ):
                lease.ensure_held()
        finally:
            lease.release()

    def test_heartbeat_refreshes_and_identity_cannot_be_rebound(self):
        lease = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "heartbeat",
            ready=self.bridge.ready(),
            ttl_seconds=0.3,
        ).acquire()
        try:
            first = json.loads(
                (self.bridge_dir / "maintenance.json").read_text(encoding="utf-8")
            )["updatedAtUnix"]
            deadline = time.time() + 1.0
            latest = first
            while time.time() < deadline and latest <= first:
                time.sleep(0.03)
                latest = json.loads(
                    (self.bridge_dir / "maintenance.json").read_text(
                        encoding="utf-8"
                    )
                )["updatedAtUnix"]
            self.assertGreater(latest, first)
            changed = self.bridge.ready()
            changed["sessionId"] = "another-session"
            with self.assertRaisesRegex(
                guard.ProjectGuardError,
                "cannot be rebound",
            ):
                lease.refresh(changed)
        finally:
            lease.release()

    def test_offline_transition_fails_if_lease_ownership_was_replaced(self):
        lease = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "offline-owner",
            ready=self.bridge.ready(),
        ).acquire()
        lease.stop_heartbeat()
        self.write_ready("stopped")
        replacement = json.loads(
            (self.bridge_dir / "maintenance.json").read_text(encoding="utf-8")
        )
        replacement["tokenSha256"] = "another-owner"
        replacement["operationId"] = "another-operation"
        (self.bridge_dir / "maintenance.json").write_text(
            json.dumps(replacement),
            encoding="utf-8",
        )
        try:
            with self.assertRaisesRegex(
                guard.ProjectGuardError,
                "ownership changed",
            ):
                lease.transition_offline(self.bridge.ready())
            current = json.loads(
                (self.bridge_dir / "maintenance.json").read_text(encoding="utf-8")
            )
            self.assertEqual(current["tokenSha256"], "another-owner")
        finally:
            lease.release()
            (self.bridge_dir / "maintenance.json").unlink(missing_ok=True)

    def test_corrupt_lease_release_reports_error_but_releases_os_lock(self):
        lease = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "corrupt-release",
            ready=self.bridge.ready(),
        ).acquire()
        lease.stop_heartbeat()
        (self.bridge_dir / "maintenance.json").write_text(
            "{broken",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(
            guard.ProjectGuardError,
            "could not be removed",
        ):
            lease.release()
        self.assertIsNone(lease._lock_stream)
        self.assertFalse(lease.acquired)

        (self.bridge_dir / "maintenance.json").unlink()
        replacement = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "after-corrupt-release",
            ready=self.bridge.ready(),
        ).acquire()
        replacement.release()

    def test_offline_lease_detects_new_running_bridge(self):
        self.write_ready("stopped")
        lease = guard.BridgeMaintenanceLease(
            self.bridge_dir,
            self.project,
            "offline-start-detected",
            ready=None,
        ).acquire()
        try:
            running = self.bridge.ready()
            running["codesysPid"] = os.getpid()
            (self.bridge_dir / "ready.json").write_text(
                json.dumps(running),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                guard.ProjectGuardError,
                "bridge started",
            ):
                lease.refresh()
        finally:
            lease.release()


class ExclusiveFileAccessTests(GuardFixture):
    def test_hash_and_replace_keep_destination_access_held(self):
        source = self.project_dir / ".replacement.tmp"
        source.write_bytes(b"REPLACEMENT\n")
        expected_destination = store.sha256_file(self.project)
        expected_source = store.sha256_file(source)

        with guard.HeldExclusiveFileAccess(self.project) as destination:
            self.assertEqual(destination.sha256(), expected_destination)
            if os.name == "nt":
                with self.assertRaises(OSError):
                    with open(self.project, "r+b"):
                        pass
            with guard.HeldExclusiveFileAccess(source) as held_source:
                self.assertEqual(held_source.sha256(), expected_source)
                held_source.close_for_windows_replace()
                destination.replace_from(source)

        self.assertEqual(self.project.read_bytes(), b"REPLACEMENT\n")
        self.assertFalse(source.exists())

class BackupOrchestrationTests(GuardFixture):
    def test_clean_backup_has_exact_bridge_metadata_and_acks_only_after_audit(self):
        operation_id = "backup-clean"
        self.bridge.state_values = [False, False]
        self.bridge.audit_path = self.audit_path(operation_id)

        result = guard.backup_project(
            self.project,
            self.backup_root,
            self.state_root,
            self.bridge_dir,
            self.bridge.pid,
            operation_id=operation_id,
            bridge=self.bridge,
        )

        self.assertTrue(result["ok"])
        self.assertTrue(Path(result["manifestPath"]).is_file())
        manifest = result["manifest"]
        self.assertEqual(manifest["codesysPid"], self.bridge.pid)
        self.assertEqual(manifest["sessionId"], self.bridge.session)
        self.assertEqual(manifest["codesysVersion"], "3.5.22.20")
        self.assertEqual(manifest["operationId"], operation_id)
        self.assertEqual(len(result["requestIds"]), 3)
        self.assertEqual(set(self.bridge.acks), set(result["requestIds"]))
        self.assertTrue(self.bridge.audit_path.is_file())
        self.assertTrue(result["maintenanceLeaseEnforced"])
        self.assertFalse((self.bridge_dir / "maintenance.json").exists())

    def test_dirty_abort_writes_no_backup(self):
        self.bridge.state_values = [True]
        with self.assertRaisesRegex(guard.ProjectGuardError, "dirty"):
            guard.backup_project(
                self.project,
                self.backup_root,
                self.state_root,
                self.bridge_dir,
                self.bridge.pid,
                dirty_policy="abort",
                operation_id="dirty-abort",
                bridge=self.bridge,
            )
        self.assertFalse(self.backup_root.exists())
        self.assertFalse(any(call["command"] == "save_project" for call in self.bridge.calls))

    def test_dirty_save_uses_fixed_idempotency_key_and_rechecks_clean(self):
        self.bridge.state_values = [True, False]
        result = guard.backup_project(
            self.project,
            self.backup_root,
            self.state_root,
            self.bridge_dir,
            self.bridge.pid,
            dirty_policy="save",
            operation_id="dirty-save",
            bridge=self.bridge,
        )
        save = next(call for call in self.bridge.calls if call["command"] == "save_project")
        self.assertEqual(save["idempotencyKey"], "backup:dirty-save:save")
        self.assertTrue(save["maintenanceToken"])
        self.assertTrue(result["manifest"]["dirtyBefore"])
        self.assertFalse(result["manifest"]["dirtyAfterSave"])

    def test_post_copy_dirty_prevents_backup_publication(self):
        self.bridge.state_values = [False, False, True]
        with self.assertRaisesRegex(guard.ProjectGuardError, "became dirty"):
            guard.backup_project(
                self.project,
                self.backup_root,
                self.state_root,
                self.bridge_dir,
                self.bridge.pid,
                operation_id="dirty-during-copy",
                bridge=self.bridge,
            )
        self.assertFalse(self.backup_root.exists())

    def test_unknown_save_blocks_backup_and_is_not_acknowledged(self):
        self.bridge.state_values = [True]
        self.bridge.save_response = self.bridge.response(
            "save_project",
            "save-unknown",
            ok=False,
            status="unknown_after_timeout",
            error="unknown",
        )
        with self.assertRaises(guard.BridgeResultUnknownError):
            guard.backup_project(
                self.project,
                self.backup_root,
                self.state_root,
                self.bridge_dir,
                self.bridge.pid,
                dirty_policy="save",
                operation_id="save-unknown",
                bridge=self.bridge,
            )
        self.assertFalse(self.backup_root.exists())
        self.assertNotIn("save-unknown", self.bridge.acks)

    def test_unfinished_mutation_and_external_lock_block_before_bridge_state(self):
        request = {
            "id": "pending-1",
            "command": "apply_st_change",
            "args": {},
        }
        (self.bridge_dir / "inbox" / "pending-1.request.json").write_text(
            json.dumps(request),
            encoding="utf-8",
        )
        with self.assertRaises(guard.PendingMutationError):
            guard.backup_project(
                self.project,
                self.backup_root,
                self.state_root,
                self.bridge_dir,
                self.bridge.pid,
                operation_id="pending",
                bridge=self.bridge,
            )
        self.assertFalse(self.bridge.calls)

        (self.bridge_dir / "inbox" / "pending-1.request.json").unlink()
        layout = guard._operation_layout(self.project, self.state_root, "locked")
        with guard.FileLock(layout["lock"], self.project, "holder"):
            with self.assertRaisesRegex(guard.ProjectGuardError, "holds"):
                guard.backup_project(
                    self.project,
                    self.backup_root,
                    self.state_root,
                    self.bridge_dir,
                    self.bridge.pid,
                    operation_id="locked",
                    bridge=self.bridge,
                )

    def test_unknown_status_file_blocks_backup(self):
        status = {
            "requestId": "unknown-1",
            "status": "unknown_after_timeout",
            "operation": "save_project",
        }
        (self.bridge_dir / "outbox" / "unknown-1.status.json").write_text(
            json.dumps(status),
            encoding="utf-8",
        )
        with self.assertRaises(guard.PendingMutationError):
            guard.backup_project(
                self.project,
                self.backup_root,
                self.state_root,
                self.bridge_dir,
                self.bridge.pid,
                operation_id="unknown-status",
                bridge=self.bridge,
            )


class DetachedImportGuardTests(GuardFixture):
    def make_snapshot(self):
        directory = self.root / "detached-baseline"
        directory.mkdir()
        snapshot = directory / self.project.name
        snapshot.write_bytes(self.baseline)
        return snapshot

    def make_denied_project(self):
        directory = self.root / "denied-source"
        directory.mkdir()
        denied = directory / "DeniedProduction.project"
        denied.write_bytes(b"DENIED PROJECT\n")
        guard.update_project_policy(
            denied,
            "denied",
            _policy_root=self.state_root,
        )
        return denied

    def test_only_exact_registered_test_project_can_import_without_bridge(self):
        snapshot = self.make_snapshot()
        expected = store.sha256_file(snapshot)
        self.project.write_bytes(self.changed)
        before = self.project.read_bytes()

        with self.assertRaisesRegex(
            store.RestoreAuthorizationError,
            "registered test project",
        ):
            guard.import_backup(
                snapshot,
                self.project,
                self.backup_root,
                self.state_root,
                expected_sha256=expected,
                backup_id="guard-import",
                operation_id="import-unregistered",
                _policy_root=self.state_root,
            )
        self.assertFalse(self.backup_root.exists())

        self.register_test()
        self.register_source(snapshot, expected)
        result = guard.import_backup(
            snapshot,
            self.project,
            self.backup_root,
            self.state_root,
            expected_sha256=expected,
            backup_id="guard-import",
            operation_id="import-registered",
            _policy_root=self.state_root,
        )

        self.assertEqual(result["classification"], "test")
        self.assertEqual(result["importStatus"], "created")
        self.assertFalse(result["targetProjectModified"])
        self.assertFalse(result["bridgeRequired"])
        self.assertFalse(result["maintenanceLeaseEnforced"])
        self.assertEqual(self.project.read_bytes(), before)
        self.assertTrue(Path(result["auditPath"]).is_file())
        self.assertTrue(Path(result["journalPath"]).is_file())
        self.assertFalse((self.bridge_dir / "maintenance.json").exists())
        self.assertEqual(self.bridge.calls, [])

    def test_denied_project_and_bad_pin_fail_without_publishing(self):
        snapshot = self.make_snapshot()
        expected = store.sha256_file(snapshot)
        self.register_test()
        self.register_source(snapshot, expected)
        guard.update_project_policy(
            self.project,
            "denied",
            _policy_root=self.state_root,
        )
        with self.assertRaises(store.RestoreAuthorizationError):
            guard.import_backup(
                snapshot,
                self.project,
                self.backup_root,
                self.state_root,
                expected_sha256=expected,
                operation_id="import-denied",
                _policy_root=self.state_root,
            )
        self.assertFalse(self.backup_root.exists())

        # A different operation state root cannot replace the trusted policy.
        alternate_state = self.root / "alternate-operation-state"
        alternate_state.mkdir()
        (alternate_state / "policy.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "testProjects": [str(self.project.resolve())],
                    "deniedProjects": [],
                    "detachedSources": [
                        {
                            "sourcePath": str(snapshot.resolve()),
                            "projectPath": str(self.project.resolve()),
                            "sha256": expected,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(store.RestoreAuthorizationError):
            guard.import_backup(
                snapshot,
                self.project,
                self.backup_root,
                alternate_state,
                expected_sha256="0" * 64,
                operation_id="import-bad-pin",
                _policy_root=self.state_root,
            )
        self.assertFalse(self.backup_root.exists())

    def test_unregistered_snapshot_is_rejected_before_store_reads_it(self):
        self.register_test()
        missing = self.root / "not-authorized" / self.project.name
        original_import = store.import_detached_backup
        called = []

        def unexpected_import(*_args, **_kwargs):
            called.append(True)
            raise AssertionError("store must not inspect an unauthorized source")

        store.import_detached_backup = unexpected_import
        try:
            with self.assertRaisesRegex(
                store.RestoreAuthorizationError,
                "not registered",
            ):
                guard.import_backup(
                    missing,
                    self.project,
                    self.backup_root,
                    self.state_root,
                    expected_sha256="a" * 64,
                    operation_id="unauthorized-source",
                    _policy_root=self.state_root,
                )
        finally:
            store.import_detached_backup = original_import
        self.assertEqual(called, [])
        self.assertFalse(self.backup_root.exists())

    def test_denied_hardlink_alias_is_rejected_before_hashing(self):
        self.register_test()
        denied = self.make_denied_project()
        alias_directory = self.root / "hardlink-alias"
        alias_directory.mkdir()
        alias = alias_directory / self.project.name
        try:
            os.link(denied, alias)
        except OSError:
            self.skipTest("hardlink creation is not available")

        original_hash = store.sha256_file
        hash_calls = []

        def forbidden_hash(path, *args, **kwargs):
            hash_calls.append(str(path))
            raise AssertionError("denied alias must be rejected before hashing")

        store.sha256_file = forbidden_hash
        try:
            with self.assertRaisesRegex(
                store.RestoreAuthorizationError,
                "denied project path",
            ):
                guard.register_detached_source(
                    alias,
                    self.project,
                    "a" * 64,
                    _policy_root=self.state_root,
                )
        finally:
            store.sha256_file = original_hash
        self.assertEqual(hash_calls, [])

    def test_denied_symlink_alias_is_rejected_before_hashing(self):
        self.register_test()
        denied = self.make_denied_project()
        alias_directory = self.root / "symlink-alias"
        alias_directory.mkdir()
        alias = alias_directory / self.project.name
        try:
            alias.symlink_to(denied)
        except OSError:
            self.skipTest("symlink creation is not available")

        original_hash = store.sha256_file
        hash_calls = []

        def forbidden_hash(path, *args, **kwargs):
            hash_calls.append(str(path))
            raise AssertionError("denied alias must be rejected before hashing")

        store.sha256_file = forbidden_hash
        try:
            with self.assertRaisesRegex(
                store.RestoreAuthorizationError,
                "denied project path",
            ):
                guard.register_detached_source(
                    alias,
                    self.project,
                    "b" * 64,
                    _policy_root=self.state_root,
                )
        finally:
            store.sha256_file = original_hash
        self.assertEqual(hash_calls, [])

    def test_import_parser_requires_explicit_pin(self):
        parser = guard.build_parser()
        parsed = parser.parse_args(
            [
                "import-backup",
                "snapshot.project",
                "--project",
                "target.project",
                "--backup-root",
                "external",
                "--expected-sha256",
                "a" * 64,
            ]
        )
        self.assertEqual(parsed.command, "import-backup")
        self.assertEqual(parsed.expected_sha256, "a" * 64)

        registered = parser.parse_args(
            [
                "register-detached-source",
                "snapshot.project",
                "--project",
                "target.project",
                "--expected-sha256",
                "b" * 64,
            ]
        )
        self.assertEqual(registered.command, "register-detached-source")

    def test_imported_manifest_can_restore_only_through_guarded_test_path(self):
        snapshot = self.make_snapshot()
        expected = store.sha256_file(snapshot)
        self.register_test()
        self.register_source(snapshot, expected)
        imported = guard.import_backup(
            snapshot,
            self.project,
            self.backup_root,
            self.state_root,
            expected_sha256=expected,
            backup_id="restorable-import",
            operation_id="import-for-restore",
            _policy_root=self.state_root,
        )
        self.project.write_bytes(self.changed)
        self.write_ready("stopped")

        restored = guard.restore_project(
            self.project,
            imported["manifestPath"],
            self.emergency_root,
            self.state_root,
            self.bridge_dir,
            dirty_policy="discard",
            operation_id="restore-imported-baseline",
            bridge=self.bridge,
            window_finder=lambda _project: [],
            exclusive_probe=lambda _project: True,
            _policy_root=self.state_root,
        )

        self.assertEqual(self.project.read_bytes(), self.baseline)
        self.assertEqual(restored["backupSha256"], expected)
        self.assertEqual(
            restored["status"],
            "file_restored_needs_ide_verification",
        )

    def test_imported_manifest_requires_current_source_authorization(self):
        snapshot = self.make_snapshot()
        expected = store.sha256_file(snapshot)
        self.register_test()
        imported = store.import_detached_backup(
            snapshot,
            self.project,
            self.backup_root,
            expected_sha256=expected,
            backup_id="store-only-import",
        )
        with self.assertRaisesRegex(
            store.RestoreAuthorizationError,
            "not registered",
        ):
            guard.restore_plan(
                self.project,
                imported["manifestPath"],
                self.state_root,
                "discard",
                _policy_root=self.state_root,
            )

    def test_authorized_source_cannot_validate_different_resigned_backup(self):
        snapshot = self.make_snapshot()
        authorized_hash = store.sha256_file(snapshot)
        self.register_test()
        self.register_source(snapshot, authorized_hash)

        self.project.write_bytes(self.changed)
        different = store.create_backup(
            self.project,
            self.backup_root,
            backup_id="different-resigned-content",
        )
        manifest_path = Path(different["manifestPath"])
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.update(
            {
                "operation": "import_detached_backup",
                "sourceKind": "detached_project_file",
                "detachedSourcePath": str(snapshot.resolve()),
                "detachedSourceSha256": authorized_hash,
            }
        )
        manifest_content = (
            json.dumps(
                manifest,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
        manifest_path.write_bytes(manifest_content)
        manifest_path.with_name("manifest.sha256").write_text(
            "%s  manifest.json\n" % store.sha256_bytes(manifest_content),
            encoding="ascii",
        )

        # The forged manifest is internally checksummed and its backup bytes
        # verify, but those bytes are not the registered detached source.
        store.verify_backup(manifest_path)
        with self.assertRaisesRegex(
            store.RestoreAuthorizationError,
            "backup content hashes",
        ):
            guard.restore_plan(
                self.project,
                manifest_path,
                self.state_root,
                "discard",
                _policy_root=self.state_root,
            )

    def test_audit_failure_records_published_backup_and_retry_is_idempotent(self):
        snapshot = self.make_snapshot()
        expected = store.sha256_file(snapshot)
        self.register_test()
        self.register_source(snapshot, expected)
        original_audit = store.write_audit_record

        def fail_audit(_path, _record):
            raise OSError("injected audit failure")

        store.write_audit_record = fail_audit
        try:
            with self.assertRaisesRegex(OSError, "audit failure"):
                guard.import_backup(
                    snapshot,
                    self.project,
                    self.backup_root,
                    self.state_root,
                    expected_sha256=expected,
                    backup_id="audit-failure-import",
                    operation_id="audit-failure",
                    _policy_root=self.state_root,
                )
        finally:
            store.write_audit_record = original_audit

        layout = guard._operation_layout(
            self.project,
            self.state_root,
            "audit-failure",
        )
        journal = json.loads(layout["journal"].read_text(encoding="utf-8"))
        self.assertEqual(journal["status"], "backup_published_audit_failed")
        self.assertTrue(Path(journal["manifestPath"]).is_file())
        store.verify_backup(journal["manifestPath"])

        retried = guard.import_backup(
            snapshot,
            self.project,
            self.backup_root,
            self.state_root,
            expected_sha256=expected,
            backup_id="audit-failure-import",
            operation_id="audit-retry",
            _policy_root=self.state_root,
        )
        self.assertEqual(retried["importStatus"], "unchanged")


class RestoreOrchestrationTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.backup = self.make_backup()
        self.project.write_bytes(self.changed)

    def restore(self, operation_id, **overrides):
        options = {
            "dirty_policy": "discard",
            "operation_id": operation_id,
            "bridge": self.bridge,
            "window_finder": lambda _project: [],
            "exclusive_probe": lambda _project: True,
            "_policy_root": self.state_root,
        }
        options.update(overrides)
        return guard.restore_project(
            self.project,
            self.backup["manifestPath"],
            self.emergency_root,
            self.state_root,
            self.bridge_dir,
            **options,
        )

    def test_exact_test_policy_auto_restores_with_mandatory_gates(self):
        self.register_test()
        self.write_ready("stopped")
        result = self.restore("test-auto")
        self.assertEqual(self.project.read_bytes(), self.baseline)
        self.assertEqual(result["classification"], "test")
        self.assertEqual(result["status"], "file_restored_needs_ide_verification")
        self.assertTrue(Path(result["emergencyManifest"]).is_file())
        self.assertFalse(result["durabilityVerified"])

    def test_window_and_codesys_lock_block_before_emergency_snapshot(self):
        self.register_test()
        self.write_ready("stopped")
        with self.assertRaisesRegex(guard.RestoreGateError, "window"):
            self.restore(
                "window-open",
                window_finder=lambda _project: [{"pid": 1}],
            )
        self.assertFalse(self.emergency_root.exists())
        self.assertEqual(self.project.read_bytes(), self.changed)

        lock = self.project.with_suffix(".~u")
        lock.write_text("locked", encoding="utf-8")
        with self.assertRaisesRegex(guard.RestoreGateError, "lock file"):
            self.restore("codesys-lock")
        self.assertEqual(self.project.read_bytes(), self.changed)

    def test_exclusive_probe_and_hash_recheck_block_before_emergency(self):
        self.register_test()
        self.write_ready("stopped")
        with self.assertRaisesRegex(guard.RestoreGateError, "exclusively"):
            self.restore(
                "exclusive-fail",
                exclusive_probe=lambda _project: False,
            )
        self.assertFalse(self.emergency_root.exists())

        def mutate_then_allow(project):
            Path(project).write_bytes(b"RACED PROJECT\n")
            return True

        with self.assertRaisesRegex(guard.RestoreGateError, "hash changed"):
            self.restore(
                "hash-race",
                exclusive_probe=mutate_then_allow,
            )
        self.assertFalse(self.emergency_root.exists())

    def test_close_unknown_blocks_restore_before_emergency(self):
        self.register_test()
        self.write_ready("running")
        self.bridge.close_response = self.bridge.response(
            "close_project",
            "close-unknown",
            ok=False,
            status="unknown_after_timeout",
            error="unknown",
        )
        with self.assertRaises(guard.BridgeResultUnknownError):
            self.restore("close-unknown", codesys_pid=self.bridge.pid)
        self.assertFalse(self.emergency_root.exists())
        self.assertEqual(self.project.read_bytes(), self.changed)
        self.assertNotIn("close-unknown", self.bridge.acks)

    def test_running_bridge_is_closed_exactly_then_restore_succeeds(self):
        self.register_test()
        self.write_ready("running")
        result = self.restore("close-success", codesys_pid=self.bridge.pid)
        close = next(call for call in self.bridge.calls if call["command"] == "close_project")
        self.assertEqual(close["idempotencyKey"], "restore:close-success:close")
        self.assertTrue(close["maintenanceToken"])
        self.assertEqual(close["args"], {"save": False})
        self.assertEqual(self.project.read_bytes(), self.baseline)
        self.assertIn(close["requestId"], self.bridge.acks)
        self.assertTrue(result["needsBuildVerification"])

    def test_non_test_challenge_is_single_use_even_if_current_hash_returns(self):
        self.write_ready("stopped")
        plan = guard.restore_plan(
            self.project,
            self.backup["manifestPath"],
            self.state_root,
            "discard",
            ttl_seconds=60,
            now=100,
            _policy_root=self.state_root,
        )
        result = self.restore(
            "confirmed-restore",
            challenge_token=plan["challenge"],
            now=101,
        )
        self.assertEqual(result["classification"], "non_test")
        self.project.write_bytes(self.changed)
        with self.assertRaisesRegex(store.RestoreAuthorizationError, "consumed"):
            self.restore(
                "replayed-restore",
                challenge_token=plan["challenge"],
                now=102,
            )

    def test_deny_precedes_test_and_same_name_copy_is_not_test(self):
        guard.update_project_policy(
            self.project,
            "test",
            _policy_root=self.state_root,
        )
        guard.update_project_policy(
            self.project,
            "denied",
            _policy_root=self.state_root,
        )
        with self.assertRaisesRegex(store.RestoreAuthorizationError, "denied"):
            guard.restore_plan(
                self.project,
                self.backup["manifestPath"],
                self.state_root,
                "discard",
                _policy_root=self.state_root,
            )

        copied_dir = self.root / "copy" / "testPRG"
        copied_dir.mkdir(parents=True)
        copied = copied_dir / self.project.name
        copied.write_bytes(self.baseline)
        copied_backup = store.create_backup(
            copied,
            self.root / "copy-backup",
            backup_id="copy-baseline",
        )
        plan = guard.restore_plan(
            copied,
            copied_backup["manifestPath"],
            self.state_root,
            "discard",
            _policy_root=self.state_root,
        )
        self.assertEqual(plan["classification"], "non_test")
        self.assertTrue(plan["challenge"])


class VerifyRestoreTests(GuardFixture):
    def test_without_bridge_returns_manual_start_status(self):
        backup = self.make_backup()
        self.write_ready("stopped")
        result = guard.verify_restored_project(
            self.project,
            backup["manifestPath"],
            self.state_root,
            self.bridge_dir,
            bridge=self.bridge,
        )
        self.assertEqual(result["status"], "needs_manual_bridge_start")
        self.assertTrue(result["needsBuildVerification"])
        self.assertFalse(self.bridge.calls)

    def test_running_bridge_builds_and_records_verified(self):
        backup = self.make_backup()
        self.write_ready("running")
        self.bridge.state_values = [False]
        result = guard.verify_restored_project(
            self.project,
            backup["manifestPath"],
            self.state_root,
            self.bridge_dir,
            codesys_pid=self.bridge.pid,
            operation_id="verify-build",
            bridge=self.bridge,
        )
        self.assertEqual(result["status"], "verified")
        build = next(call for call in self.bridge.calls if call["command"] == "build_project")
        self.assertEqual(build["idempotencyKey"], "verify:verify-build:build")
        self.assertTrue(build["maintenanceToken"])
        self.assertTrue(result["build"]["buildSucceeded"])

    def test_post_build_dirty_state_prevents_restore_verification(self):
        backup = self.make_backup()
        self.write_ready("running")
        self.bridge.state_values = [False, True]

        with self.assertRaisesRegex(guard.ProjectGuardError, "became dirty"):
            guard.verify_restored_project(
                self.project,
                backup["manifestPath"],
                self.state_root,
                self.bridge_dir,
                codesys_pid=self.bridge.pid,
                operation_id="verify-dirty",
                bridge=self.bridge,
            )


if __name__ == "__main__":
    unittest.main()
