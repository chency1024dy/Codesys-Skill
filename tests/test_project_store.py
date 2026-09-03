import importlib.util
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "project_store.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location("test_project_store_module", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


store = load_module()


def snapshot_files(root):
    root = Path(root)
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def create_directory_alias(link, target):
    link = Path(link)
    target = Path(target)
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        completed = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="oem",
            errors="replace",
            creationflags=flags,
        )
        if completed.returncode != 0:
            raise OSError(completed.stdout.strip() or "mklink /J failed")
    else:
        link.symlink_to(target, target_is_directory=True)


def remove_directory_alias(link):
    link = Path(link)
    if not os.path.lexists(link):
        return
    if not store._path_is_link_or_reparse(link):
        raise AssertionError("refusing to remove a non-alias directory as an alias")
    os.rmdir(link)


class StoreFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project_dir = self.root / "workspace" / "testPRG"
        self.project_dir.mkdir(parents=True)
        self.project = self.project_dir / "CodesysTestPRG.project"
        self.original = b"CODESYS PROJECT BASELINE\n"
        self.changed = b"CODESYS PROJECT CHANGED\n"
        self.project.write_bytes(self.original)
        self.backup_root = self.root / "external-backups"
        self.emergency_root = self.root / "external-emergency"

    def tearDown(self):
        self.temporary.cleanup()

    def backup(self, **overrides):
        options = {
            "backup_id": "backup-001",
            "operation": "apply-st-change",
            "request_id": "request-001",
            "operation_id": "operation-001",
            "codesys_version": "3.5.22.20",
            "scripting_version": "4.2.0.0",
            "compiler_version": "3.5.22.20",
            "codesys_pid": 1234,
            "session_id": "session-001",
            "dirty_before": False,
            "dirty_policy": "abort",
            "dirty_after_save": False,
            "dirty_after_copy": False,
            "project_class": "test",
            "auto_restore_eligible": True,
            "tool_version": "test",
            "now": 1_700_000_000,
        }
        options.update(overrides)
        return store.create_backup(
            self.project,
            self.backup_root,
            **options,
        )


class BackupTests(StoreFixture):
    def test_fingerprint_bucket_alias_and_file_are_rejected_without_writes(self):
        fingerprint = store.project_fingerprint(self.project)
        detached = self.root / "detached-for-bucket-test" / self.project.name
        detached.parent.mkdir()
        detached.write_bytes(self.original)
        detached_hash = store.sha256_file(detached)

        for mode in ("create", "import"):
            with self.subTest(mode=mode, occupant="junction"):
                backup_root = self.root / ("bucket-alias-" + mode)
                backup_root.mkdir()
                redirect = (
                    self.project_dir
                    / ("bucket-redirect-" + mode)
                    / fingerprint
                )
                redirect.mkdir(parents=True)
                sentinel = redirect / "sentinel.txt"
                sentinel.write_bytes(b"KEEP")
                bucket = backup_root / fingerprint
                try:
                    create_directory_alias(bucket, redirect)
                except OSError as ex:
                    self.skipTest("directory alias creation is unavailable: %s" % ex)
                try:
                    before = snapshot_files(redirect)
                    with self.assertRaisesRegex(
                        store.BackupVerificationError,
                        "fingerprint bucket.*reparse",
                    ):
                        if mode == "create":
                            store.create_backup(
                                self.project,
                                backup_root,
                                backup_id="blocked-alias",
                            )
                        else:
                            store.import_detached_backup(
                                detached,
                                self.project,
                                backup_root,
                                expected_sha256=detached_hash,
                                backup_id="blocked-alias",
                            )
                    self.assertEqual(snapshot_files(redirect), before)
                    self.assertEqual(sentinel.read_bytes(), b"KEEP")
                finally:
                    remove_directory_alias(bucket)

            with self.subTest(mode=mode, occupant="file"):
                backup_root = self.root / ("bucket-file-" + mode)
                backup_root.mkdir()
                bucket = backup_root / fingerprint
                bucket.write_bytes(b"OCCUPIED")
                with self.assertRaisesRegex(
                    store.BackupVerificationError,
                    "fingerprint bucket is not a directory",
                ):
                    if mode == "create":
                        store.create_backup(
                            self.project,
                            backup_root,
                            backup_id="blocked-file",
                        )
                    else:
                        store.import_detached_backup(
                            detached,
                            self.project,
                            backup_root,
                            expected_sha256=detached_hash,
                            backup_id="blocked-file",
                        )
                self.assertEqual(bucket.read_bytes(), b"OCCUPIED")

    def test_create_refuses_bucket_replacement_and_does_not_delete_alias_target(self):
        fingerprint = store.project_fingerprint(self.project)
        backup_root = self.root / "create-swap-backups"
        redirect = self.project_dir / "create-swap-target" / fingerprint
        redirect.mkdir(parents=True)
        moved_bucket = backup_root / (fingerprint + ".moved")
        state = {}

        def replace_bucket(_source, temporary_project, _manifest, _attempt):
            temporary = Path(temporary_project).parent
            bucket = temporary.parent
            state["temporaryName"] = temporary.name
            bucket.rename(moved_bucket)
            try:
                create_directory_alias(bucket, redirect)
            except OSError as ex:
                moved_bucket.rename(bucket)
                raise unittest.SkipTest(
                    "directory alias creation is unavailable: %s" % ex
                )
            state["alias"] = bucket
            attacker_temporary = redirect / temporary.name
            attacker_temporary.mkdir()
            state["sentinel"] = attacker_temporary / "sentinel.txt"
            state["sentinel"].write_bytes(b"DO NOT DELETE")

        try:
            with self.assertRaises(store.ProjectStoreError):
                store.create_backup(
                    self.project,
                    backup_root,
                    backup_id="swap-create",
                    pre_publish_hook=replace_bucket,
                )
            self.assertEqual(state["sentinel"].read_bytes(), b"DO NOT DELETE")
            self.assertTrue(
                (moved_bucket / state["temporaryName"] / "manifest.json").is_file()
            )
            self.assertFalse((redirect / "swap-create").exists())
        finally:
            alias = state.get("alias")
            if alias is not None:
                remove_directory_alias(alias)

    def test_post_publish_verification_failure_preserves_error_and_cleans_backup(self):
        original_verify = store.verify_backup

        def fail_verify(_manifest_path):
            raise store.BackupVerificationError("injected post-publish failure")

        store.verify_backup = fail_verify
        try:
            with self.assertRaisesRegex(
                store.BackupVerificationError,
                "injected post-publish",
            ):
                store.create_backup(
                    self.project,
                    self.backup_root,
                    backup_id="post-publish-failure",
                )
        finally:
            store.verify_backup = original_verify
        self.assertFalse(self.backup_root.exists())

    def test_pre_publish_gate_failure_leaves_no_complete_backup(self):
        gated_root = self.root / "gated-backups"

        def reject_publish(_source, _temporary, _manifest, _attempt):
            raise RuntimeError("injected pre-publish gate failure")

        with self.assertRaisesRegex(RuntimeError, "pre-publish"):
            store.create_backup(
                self.project,
                gated_root,
                backup_id="gated",
                pre_publish_hook=reject_publish,
            )

        self.assertFalse(gated_root.exists())

    def test_backup_is_external_complete_verified_and_atomically_published(self):
        result = self.backup()
        manifest = result["manifest"]
        manifest_path = Path(result["manifestPath"])
        backup_path = Path(result["backupPath"])

        self.assertTrue(manifest_path.is_file())
        self.assertTrue(manifest_path.with_name("manifest.sha256").is_file())
        self.assertTrue(backup_path.is_file())
        self.assertFalse(store.path_is_same_or_child(backup_path, self.project_dir))
        self.assertEqual(backup_path.read_bytes(), self.original)
        self.assertEqual(result["backupSha256"], store.sha256_file(self.project))
        self.assertEqual(manifest["sha256"], result["backupSha256"])
        self.assertEqual(manifest["projectPath"], str(self.project.resolve()))
        self.assertEqual(manifest["projectFingerprint"], store.project_fingerprint(self.project))
        self.assertEqual(manifest["codesysVersion"], "3.5.22.20")
        self.assertEqual(manifest["codesysPid"], 1234)
        self.assertEqual(manifest["sessionId"], "session-001")
        self.assertEqual(manifest["operation"], "apply-st-change")
        self.assertEqual(manifest["requestId"], "request-001")
        self.assertEqual(manifest["stableReadAttempts"], 1)
        self.assertFalse(any(".tmp-" in path.name for path in self.backup_root.rglob("*")))

        verified = store.verify_backup(manifest_path)
        self.assertEqual(verified["backupSha256"], result["backupSha256"])

    def test_rejects_same_internal_and_resolved_symlink_backup_roots(self):
        for internal in (
            self.project_dir,
            self.project_dir / "backups",
        ):
            with self.subTest(internal=internal):
                with self.assertRaisesRegex(ValueError, "outside"):
                    store.create_backup(
                        self.project,
                        internal,
                        backup_id="blocked",
                    )
                if internal != self.project_dir:
                    self.assertFalse(internal.exists())

        inside_target = self.project_dir / "junction-target"
        inside_target.mkdir()
        linked_root = self.root / "linked-backups"
        try:
            linked_root.symlink_to(inside_target, target_is_directory=True)
        except OSError:
            return
        with self.assertRaisesRegex(ValueError, "outside"):
            store.create_backup(
                self.project,
                linked_root,
                backup_id="linked-blocked",
            )

    def test_source_change_during_copy_leaves_no_published_or_temporary_backup(self):
        def mutate_source(_stage, source, _destination, _attempt):
            Path(source).write_bytes(self.changed)

        with self.assertRaises(store.BackupConsistencyError):
            self.backup(
                backup_id="unstable",
                max_attempts=1,
                copy_hook=mutate_source,
            )

        self.assertFalse(self.backup_root.exists())

    def test_destination_hash_mismatch_leaves_no_published_backup(self):
        def corrupt_destination(_stage, _source, destination, _attempt):
            Path(destination).write_bytes(b"CORRUPTED COPY")

        with self.assertRaises(store.BackupConsistencyError):
            self.backup(
                backup_id="corrupt-copy",
                max_attempts=1,
                copy_hook=corrupt_destination,
            )

        self.assertFalse(self.backup_root.exists())
        self.assertEqual(self.project.read_bytes(), self.original)

    def test_verify_detects_backup_and_manifest_hash_mismatch_without_writing(self):
        result = self.backup()
        backup_path = Path(result["backupPath"])
        manifest_path = Path(result["manifestPath"])
        backup_path.write_bytes(b"tampered backup")
        before = snapshot_files(self.backup_root)
        with self.assertRaisesRegex(store.BackupVerificationError, "SHA-256"):
            store.verify_backup(manifest_path)
        self.assertEqual(snapshot_files(self.backup_root), before)

        backup_path.write_bytes(self.original)
        manifest_path.write_text("{}\n", encoding="utf-8")
        before = snapshot_files(self.backup_root)
        with self.assertRaisesRegex(store.BackupVerificationError, "checksum"):
            store.verify_backup(manifest_path)
        self.assertEqual(snapshot_files(self.backup_root), before)

    def test_verify_rejects_raw_fingerprint_bucket_alias_before_following_it(self):
        result = self.backup(backup_id="verify-bucket-alias")
        manifest_path = Path(result["manifestPath"])
        bucket = manifest_path.parent.parent
        moved_bucket = bucket.with_name(bucket.name + ".moved")
        bucket.rename(moved_bucket)
        sentinel = moved_bucket / "sentinel.txt"
        sentinel.write_bytes(b"KEEP")
        try:
            create_directory_alias(bucket, moved_bucket)
        except OSError as ex:
            moved_bucket.rename(bucket)
            self.skipTest("directory alias creation is unavailable: %s" % ex)
        try:
            with self.assertRaisesRegex(
                store.BackupVerificationError,
                "fingerprint bucket.*reparse",
            ):
                store.verify_backup(manifest_path)
            self.assertEqual(sentinel.read_bytes(), b"KEEP")
            self.assertTrue(
                (moved_bucket / "verify-bucket-alias" / self.project.name).is_file()
            )
        finally:
            remove_directory_alias(bucket)


class DetachedImportTests(StoreFixture):
    def make_detached(self, content=None, directory_name="detached"):
        directory = self.root / directory_name
        directory.mkdir(parents=True, exist_ok=True)
        snapshot = directory / self.project.name
        snapshot.write_bytes(self.original if content is None else content)
        return snapshot

    def test_import_binds_pinned_snapshot_without_reading_or_modifying_target(self):
        snapshot = self.make_detached()
        expected = store.sha256_file(snapshot)
        self.project.write_bytes(self.changed)
        before_target = self.project.read_bytes()
        original_sha256_file = store.sha256_file

        def deny_target_hash(path, *args, **kwargs):
            if Path(path).resolve() == self.project.resolve():
                self.fail("detached import must not hash the target project")
            return original_sha256_file(path, *args, **kwargs)

        store.sha256_file = deny_target_hash
        try:
            result = store.import_detached_backup(
                snapshot,
                self.project,
                self.backup_root,
                expected_sha256=expected.upper(),
                backup_id="detached-baseline",
                operation_id="import-001",
                now=1_700_000_000,
            )
            repeated = store.import_detached_backup(
                snapshot,
                self.project,
                self.backup_root,
                expected_sha256=expected,
                backup_id="detached-baseline",
                operation_id="import-001",
                now=1_700_000_001,
            )
        finally:
            store.sha256_file = original_sha256_file

        self.assertEqual(result["importStatus"], "created")
        self.assertEqual(repeated["importStatus"], "unchanged")
        self.assertEqual(self.project.read_bytes(), before_target)
        self.assertEqual(Path(result["backupPath"]).read_bytes(), self.original)
        manifest = result["manifest"]
        self.assertEqual(manifest["projectPath"], str(self.project.resolve()))
        self.assertEqual(manifest["detachedSourcePath"], str(snapshot.resolve()))
        self.assertEqual(manifest["detachedSourceSha256"], expected)
        self.assertEqual(manifest["dirtyPolicy"], "detached_snapshot_unknown")
        self.assertIsNone(manifest["dirtyBefore"])
        self.assertFalse(manifest["autoRestoreEligible"])
        self.assertFalse(manifest["targetProjectModified"])

    def test_import_refuses_bucket_replacement_and_does_not_delete_alias_target(self):
        snapshot = self.make_detached()
        expected = store.sha256_file(snapshot)
        fingerprint = store.project_fingerprint(self.project)
        backup_root = self.root / "import-swap-backups"
        redirect = self.project_dir / "import-swap-target" / fingerprint
        redirect.mkdir(parents=True)
        moved_bucket = backup_root / (fingerprint + ".moved")
        state = {}

        def replace_bucket(_source, temporary_project, _manifest, _attempt):
            temporary = Path(temporary_project).parent
            bucket = temporary.parent
            state["temporaryName"] = temporary.name
            bucket.rename(moved_bucket)
            try:
                create_directory_alias(bucket, redirect)
            except OSError as ex:
                moved_bucket.rename(bucket)
                raise unittest.SkipTest(
                    "directory alias creation is unavailable: %s" % ex
                )
            state["alias"] = bucket
            attacker_temporary = redirect / temporary.name
            attacker_temporary.mkdir()
            state["sentinel"] = attacker_temporary / "sentinel.txt"
            state["sentinel"].write_bytes(b"DO NOT DELETE")

        try:
            with self.assertRaises(store.ProjectStoreError):
                store.import_detached_backup(
                    snapshot,
                    self.project,
                    backup_root,
                    expected_sha256=expected,
                    backup_id="swap-import",
                    pre_publish_hook=replace_bucket,
                )
            self.assertEqual(state["sentinel"].read_bytes(), b"DO NOT DELETE")
            self.assertTrue(
                (moved_bucket / state["temporaryName"] / "manifest.json").is_file()
            )
            self.assertFalse((redirect / "swap-import").exists())
        finally:
            alias = state.get("alias")
            if alias is not None:
                remove_directory_alias(alias)

    def test_wrong_pin_and_unstable_source_publish_nothing(self):
        snapshot = self.make_detached()
        wrong_root = self.root / "wrong-pin-backups"
        with self.assertRaisesRegex(
            store.BackupVerificationError,
            "expected_sha256",
        ):
            store.import_detached_backup(
                snapshot,
                self.project,
                wrong_root,
                expected_sha256="0" * 64,
                backup_id="wrong-pin",
            )
        self.assertFalse(wrong_root.exists())

        expected = store.sha256_file(snapshot)

        def mutate_source(_stage, source, _destination, _attempt):
            Path(source).write_bytes(self.changed)

        unstable_root = self.root / "unstable-imports"
        with self.assertRaises(store.BackupConsistencyError):
            store.import_detached_backup(
                snapshot,
                self.project,
                unstable_root,
                expected_sha256=expected,
                backup_id="unstable-import",
                max_attempts=1,
                copy_hook=mutate_source,
            )
        self.assertFalse(unstable_root.exists())

    def test_import_rejects_ambiguous_source_and_conflicting_backup_id(self):
        snapshot = self.make_detached()
        expected = store.sha256_file(snapshot)
        store.import_detached_backup(
            snapshot,
            self.project,
            self.backup_root,
            expected_sha256=expected,
            backup_id="conflict-id",
        )
        another = self.make_detached(directory_name="another-detached")
        with self.assertRaisesRegex(FileExistsError, "conflicts"):
            store.import_detached_backup(
                another,
                self.project,
                self.backup_root,
                expected_sha256=expected,
                backup_id="conflict-id",
            )

        wrong_name = snapshot.with_name("Other.project")
        wrong_name.write_bytes(self.original)
        with self.assertRaisesRegex(ValueError, "filename"):
            store.import_detached_backup(
                wrong_name,
                self.project,
                self.root / "wrong-name-backups",
                expected_sha256=expected,
            )
        with self.assertRaisesRegex(ValueError, "target project"):
            store.import_detached_backup(
                self.project,
                self.project,
                self.root / "same-target-backups",
                expected_sha256=store.sha256_file(self.project),
            )

        nested = self.project_dir / "detached" / self.project.name
        nested.parent.mkdir()
        nested.write_bytes(self.original)
        with self.assertRaisesRegex(ValueError, "outside"):
            store.import_detached_backup(
                nested,
                self.project,
                self.root / "nested-source-backups",
                expected_sha256=store.sha256_file(nested),
            )
        with self.assertRaisesRegex(ValueError, "64-character"):
            store.import_detached_backup(
                snapshot,
                self.project,
                self.root / "malformed-pin-backups",
                expected_sha256="not-a-sha256",
            )

    def test_broken_link_cannot_occupy_or_be_overwritten_as_backup_id(self):
        snapshot = self.make_detached()
        expected = store.sha256_file(snapshot)
        fingerprint = store.project_fingerprint(self.project)
        bucket = self.backup_root / fingerprint
        bucket.mkdir(parents=True)
        occupied = bucket / "broken-link"
        try:
            occupied.symlink_to(bucket / "missing-directory", target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation is not available")
        self.assertTrue(os.path.lexists(occupied))
        with self.assertRaisesRegex(FileExistsError, "occupied"):
            store.import_detached_backup(
                snapshot,
                self.project,
                self.backup_root,
                expected_sha256=expected,
                backup_id="broken-link",
            )
        self.assertTrue(os.path.lexists(occupied))

    def test_import_post_publish_failure_is_clean_and_not_masked(self):
        snapshot = self.make_detached()
        expected = store.sha256_file(snapshot)
        original_verify = store.verify_backup

        def fail_verify(_manifest_path):
            raise store.BackupVerificationError("import post-publish failure")

        store.verify_backup = fail_verify
        try:
            with self.assertRaisesRegex(
                store.BackupVerificationError,
                "import post-publish",
            ):
                store.import_detached_backup(
                    snapshot,
                    self.project,
                    self.backup_root,
                    expected_sha256=expected,
                    backup_id="failed-import-publish",
                )
        finally:
            store.verify_backup = original_verify
        self.assertFalse(self.backup_root.exists())

    def test_verify_rejects_symlink_backup_sibling(self):
        result = self.backup(backup_id="link-sibling")
        backup_path = Path(result["backupPath"])
        backup_path.unlink()
        try:
            backup_path.symlink_to(self.project)
        except OSError:
            self.skipTest("symlink creation is not available")
        with self.assertRaisesRegex(
            store.BackupVerificationError,
            "symlink or reparse",
        ):
            store.verify_backup(result["manifestPath"])

    def test_verify_rejects_hardlink_to_live_target(self):
        result = self.backup(backup_id="hardlink-sibling")
        backup_path = Path(result["backupPath"])
        backup_path.unlink()
        try:
            os.link(self.project, backup_path)
        except OSError:
            self.skipTest("hardlink creation is not available")
        with self.assertRaisesRegex(
            store.BackupVerificationError,
            "live target",
        ):
            store.verify_backup(result["manifestPath"])


class RestoreTests(StoreFixture):
    @staticmethod
    def controlled_quiescence(_project, _expected_hash, _phase):
        return True

    @staticmethod
    def controlled_checked_replace(
        source,
        destination,
        expected_source_hash,
        expected_destination_hash,
        _phase,
    ):
        if store.sha256_file(source) != expected_source_hash:
            raise AssertionError("checked source hash mismatch")
        if store.sha256_file(destination) != expected_destination_hash:
            raise AssertionError("checked destination hash mismatch")
        os.replace(source, destination)

    def test_restore_requires_quiescence_check_before_any_write(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)

        with self.assertRaisesRegex(
            store.RestoreAuthorizationError,
            "requires a quiescence_check",
        ):
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
            )

        self.assertEqual(self.project.read_bytes(), self.changed)
        self.assertFalse(self.emergency_root.exists())

        with self.assertRaisesRegex(
            store.RestoreAuthorizationError,
            "requires checked_replace",
        ):
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                quiescence_check=self.controlled_quiescence,
            )
        self.assertFalse(self.emergency_root.exists())

    def test_restore_creates_emergency_snapshot_then_atomically_restores(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)

        result = store.atomic_restore(
            self.project,
            baseline["manifestPath"],
            self.emergency_root,
            operation_id="restore-001",
            now=1_700_000_100,
            quiescence_check=self.controlled_quiescence,
            checked_replace=self.controlled_checked_replace,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(self.project.read_bytes(), self.original)
        emergency = store.verify_backup(result["emergencyManifest"])
        self.assertEqual(Path(emergency["backupPath"]).read_bytes(), self.changed)
        self.assertFalse(any(".restore-" in path.name for path in self.project_dir.iterdir()))

    def test_corrupt_backup_blocks_restore_before_emergency_or_target_write(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)
        Path(baseline["backupPath"]).write_bytes(b"broken backup")
        before = self.project.read_bytes()

        with self.assertRaises(store.BackupVerificationError):
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                quiescence_check=self.controlled_quiescence,
                checked_replace=self.controlled_checked_replace,
            )

        self.assertEqual(self.project.read_bytes(), before)
        self.assertFalse(self.emergency_root.exists())

    def test_unknown_partial_replacement_is_never_overwritten_by_rollback(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)

        def destructive_failure(source, destination, *_checked_fields):
            Path(destination).write_bytes(b"PARTIAL REPLACEMENT")
            raise OSError("injected replace failure")

        with self.assertRaises(store.RestoreError) as raised:
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                checked_replace=destructive_failure,
                quiescence_check=self.controlled_quiescence,
            )

        self.assertFalse(raised.exception.rollbackSucceeded)
        self.assertIsNotNone(raised.exception.emergencyManifest)
        self.assertEqual(self.project.read_bytes(), b"PARTIAL REPLACEMENT")
        emergency = store.verify_backup(raised.exception.emergencyManifest)
        self.assertEqual(Path(emergency["backupPath"]).read_bytes(), self.changed)

    def test_known_restored_hash_is_safely_rolled_back_after_post_replace_error(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)

        def replace_then_raise(source, destination, *_hashes_and_phase):
            os.replace(source, destination)
            if _hashes_and_phase[-1] == "restore":
                raise OSError("injected post-replace failure")

        with self.assertRaises(store.RestoreError) as raised:
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                checked_replace=replace_then_raise,
                quiescence_check=self.controlled_quiescence,
            )

        self.assertTrue(raised.exception.rollbackSucceeded)
        self.assertEqual(self.project.read_bytes(), self.changed)

    def test_checked_replace_is_used_for_restore_and_emergency_rollback(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)
        original_changed_hash = store.sha256_file(self.project)
        phases = []

        def checked_replace(
            source,
            destination,
            expected_source_hash,
            expected_destination_hash,
            phase,
        ):
            phases.append(
                (
                    phase,
                    expected_source_hash,
                    expected_destination_hash,
                )
            )
            self.assertEqual(store.sha256_file(source), expected_source_hash)
            self.assertEqual(
                store.sha256_file(destination),
                expected_destination_hash,
            )
            os.replace(source, destination)
            if phase == "restore":
                raise OSError("injected post-restore failure")

        with self.assertRaises(store.RestoreError) as raised:
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                checked_replace=checked_replace,
                quiescence_check=self.controlled_quiescence,
            )

        self.assertTrue(raised.exception.rollbackSucceeded)
        self.assertEqual(
            [item[0] for item in phases],
            ["restore", "emergency_rollback"],
        )
        self.assertEqual(phases[0][1], baseline["backupSha256"])
        self.assertEqual(phases[0][2], original_changed_hash)
        self.assertEqual(phases[1][1], original_changed_hash)
        self.assertEqual(phases[1][2], baseline["backupSha256"])
        self.assertEqual(self.project.read_bytes(), self.changed)

    def test_final_hash_mismatch_rolls_back_from_emergency(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)

        def wrong_replacement(source, destination, *_checked_fields):
            Path(destination).write_bytes(b"WRONG FINAL CONTENT")
            Path(source).unlink()

        with self.assertRaises(store.RestoreError) as raised:
            store.atomic_restore(
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                checked_replace=wrong_replacement,
                quiescence_check=self.controlled_quiescence,
            )

        self.assertFalse(raised.exception.rollbackSucceeded)
        self.assertEqual(self.project.read_bytes(), b"WRONG FINAL CONTENT")


class PolicyAndChallengeTests(StoreFixture):
    def make_same_name_copy(self):
        directory = self.root / "another-workspace" / "testPRG"
        directory.mkdir(parents=True)
        copied = directory / self.project.name
        copied.write_bytes(self.original)
        return copied

    def test_policy_uses_exact_canonical_path_and_deny_wins(self):
        copied = self.make_same_name_copy()
        policy = store.ProjectPolicy(test_projects=[self.project])
        self.assertEqual(policy.classify(self.project), "test")
        self.assertEqual(policy.classify(copied), "non_test")

        denied = store.ProjectPolicy(
            test_projects=[self.project],
            denied_projects=[self.project],
        )
        self.assertEqual(denied.classify(self.project), "denied")

    def test_denied_restore_has_zero_target_or_emergency_writes(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)
        policy = store.ProjectPolicy(
            test_projects=[self.project],
            denied_projects=[self.project],
        )

        with self.assertRaisesRegex(store.RestoreAuthorizationError, "denied"):
            store.restore_with_policy(
                policy,
                self.project,
                baseline["manifestPath"],
                self.emergency_root,
                "discard",
            )

        self.assertEqual(self.project.read_bytes(), self.changed)
        self.assertFalse(self.emergency_root.exists())

    def test_test_allowlist_restores_without_challenge(self):
        baseline = self.backup()
        self.project.write_bytes(self.changed)
        policy = store.ProjectPolicy(test_projects=[self.project])

        result = store.restore_with_policy(
            policy,
            self.project,
            baseline["manifestPath"],
            self.emergency_root,
            "discard",
            quiescence_check=RestoreTests.controlled_quiescence,
            checked_replace=RestoreTests.controlled_checked_replace,
        )

        self.assertEqual(result["authorization"]["classification"], "test")
        self.assertTrue(result["authorization"]["autoRestore"])
        self.assertEqual(self.project.read_bytes(), self.original)

    def test_non_test_requires_bound_unexpired_challenge(self):
        copied = self.make_same_name_copy()
        copied_backup_root = self.root / "copy-backups"
        baseline = store.create_backup(
            copied,
            copied_backup_root,
            backup_id="copy-baseline",
        )
        copied.write_bytes(self.changed)
        policy = store.ProjectPolicy()
        key = b"0123456789abcdef0123456789abcdef"

        with self.assertRaisesRegex(store.RestoreAuthorizationError, "challenge"):
            store.authorize_restore(
                policy,
                copied,
                baseline["manifestPath"],
                "discard",
            )

        challenge = store.create_restore_challenge(
            copied,
            baseline["manifestPath"],
            "discard",
            key,
            ttl_seconds=10,
            now=100,
            nonce="fixed-nonce",
        )
        payload = store.verify_restore_challenge(
            challenge["token"],
            copied,
            baseline["manifestPath"],
            "discard",
            key,
            now=105,
        )
        self.assertEqual(payload["currentSha256"], store.sha256_file(copied))

        with self.assertRaisesRegex(store.RestoreAuthorizationError, "dirtyPolicy"):
            store.verify_restore_challenge(
                challenge["token"],
                copied,
                baseline["manifestPath"],
                "save",
                key,
                now=105,
            )
        with self.assertRaisesRegex(store.RestoreAuthorizationError, "expired"):
            store.verify_restore_challenge(
                challenge["token"],
                copied,
                baseline["manifestPath"],
                "discard",
                key,
                now=111,
            )

        copied.write_bytes(b"changed after confirmation")
        with self.assertRaisesRegex(store.RestoreAuthorizationError, "currentSha256"):
            store.verify_restore_challenge(
                challenge["token"],
                copied,
                baseline["manifestPath"],
                "discard",
                key,
                now=105,
            )

    def test_non_test_valid_challenge_authorizes_one_restore(self):
        copied = self.make_same_name_copy()
        baseline = store.create_backup(
            copied,
            self.root / "confirmed-backups",
            backup_id="confirmed-baseline",
        )
        copied.write_bytes(self.changed)
        key = b"0123456789abcdef0123456789abcdef"
        challenge = store.create_restore_challenge(
            copied,
            baseline["manifestPath"],
            "discard",
            key,
            ttl_seconds=10,
            now=100,
        )

        result = store.restore_with_policy(
            store.ProjectPolicy(),
            copied,
            baseline["manifestPath"],
            self.root / "confirmed-emergency",
            "discard",
            challenge_token=challenge["token"],
            signing_key=key,
            now=105,
            quiescence_check=RestoreTests.controlled_quiescence,
            checked_replace=RestoreTests.controlled_checked_replace,
        )

        self.assertEqual(
            result["authorization"]["classification"],
            "non_test",
        )
        self.assertFalse(result["authorization"]["autoRestore"])
        self.assertEqual(copied.read_bytes(), self.original)

    def test_challenge_rejects_nonfinite_time_exact_expiry_and_bad_schema(self):
        baseline = self.backup()
        key = b"0123456789abcdef0123456789abcdef"
        with self.assertRaisesRegex(ValueError, "ttl_seconds"):
            store.create_restore_challenge(
                self.project,
                baseline["manifestPath"],
                "discard",
                key,
                ttl_seconds=float("nan"),
                now=100,
            )
        with self.assertRaisesRegex(ValueError, "finite"):
            store.create_restore_challenge(
                self.project,
                baseline["manifestPath"],
                "discard",
                key,
                ttl_seconds=10,
                now=float("inf"),
            )

        challenge = store.create_restore_challenge(
            self.project,
            baseline["manifestPath"],
            "discard",
            key,
            ttl_seconds=10,
            now=100,
            nonce="time-test",
        )
        with self.assertRaisesRegex(store.RestoreAuthorizationError, "expired"):
            store.verify_restore_challenge(
                challenge["token"],
                self.project,
                baseline["manifestPath"],
                "discard",
                key,
                now=110,
            )

        payload = dict(challenge["payload"])
        payload["schemaVersion"] = 999
        payload_bytes = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        signature = hmac.new(key, payload_bytes, hashlib.sha256).digest()
        forged = "%s.%s" % (
            store._b64url_encode(payload_bytes),
            store._b64url_encode(signature),
        )
        with self.assertRaisesRegex(store.RestoreAuthorizationError, "schemaVersion"):
            store.verify_restore_challenge(
                forged,
                self.project,
                baseline["manifestPath"],
                "discard",
                key,
                now=105,
            )


class AuditRedactionTests(StoreFixture):
    def test_audit_removes_secrets_summarizes_source_and_hashes_diagnostics(self):
        value = {
            "sessionId": "session-001",
            "password": "do-not-log",
            "apiToken": "do-not-log-either",
            "api_key": "also-do-not-log",
            "private_key": "never-log-this",
            "signing_key": "never-log-signing-key",
            "body": "unknown body must not be stored verbatim",
            "change": {
                "declaration": "VAR\n    x : BOOL;\nEND_VAR",
                "implementation": "x := TRUE;",
                "append_declaration": "xExtra : BOOL;",
            },
            "diagnostics": [{
                "severity": "Error",
                "number": "C0001",
                "text": (
                    "Authorization: Bearer abc.def "
                    "opc.tcp://user:pass@example "
                    "password=two word secret; "
                    "-----BEGIN PRIVATE KEY-----hidden-----END PRIVATE KEY----- "
                    + ("x" * 100)
                ),
            }, "raw diagnostic string"],
        }
        sanitized = store.sanitize_audit(value, diagnostic_text_limit=32)

        self.assertNotIn("password", sanitized)
        self.assertNotIn("apiToken", sanitized)
        self.assertNotIn("api_key", sanitized)
        self.assertNotIn("private_key", sanitized)
        self.assertNotIn("signing_key", sanitized)
        self.assertNotIn("body", sanitized)
        self.assertIn("bodySummary", sanitized)
        self.assertIn("sessionId", sanitized)
        self.assertNotIn("declaration", sanitized["change"])
        self.assertIn("declarationSummary", sanitized["change"])
        self.assertIn("append_declarationSummary", sanitized["change"])
        self.assertEqual(
            sanitized["change"]["implementationSummary"]["lineCount"],
            1,
        )
        diagnostic = sanitized["diagnostics"][0]["textSummary"]
        self.assertTrue(diagnostic["truncated"])
        self.assertEqual(len(diagnostic["sha256"]), 64)
        self.assertNotIn("abc.def", diagnostic["preview"])
        self.assertNotIn("user:pass", diagnostic["preview"])
        self.assertNotIn("two word secret", diagnostic["preview"])
        self.assertNotIn("hidden", diagnostic["preview"])
        self.assertNotIn("preview", sanitized["diagnostics"][1])

        audit_path = self.root / "audit" / "event.json"
        stored = store.write_audit_record(
            audit_path,
            value,
            diagnostic_text_limit=32,
        )
        self.assertEqual(json.loads(audit_path.read_text(encoding="utf-8")), stored)
        with self.assertRaises(FileExistsError):
            store.write_audit_record(audit_path, value)


if __name__ == "__main__":
    unittest.main()
