#!/usr/bin/env python3
"""External backup, verification, authorization, and restore primitives.

This module deliberately has no CODESYS or IronPython dependency.  All project
file I/O runs in CPython outside the IDE.  Callers must separately ensure that
the matching IDE session is quiescent before using the restore primitives.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat as stat_module
import time
import uuid


SCHEMA_VERSION = 1
CHUNK_SIZE = 1024 * 1024
BACKUP_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
CHALLENGE_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SECRET_FIELD_PATTERN = re.compile(
    r"(?:password|passwd|secret|credential|authorization|token|"
    r"api[_-]?key|private[_-]?key|signing[_-]?key|hmac[_-]?key|"
    r"encryption[_-]?key|certificate|connection[_-]?string)",
    re.IGNORECASE,
)
INLINE_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|passphrase|pwd|pin|secret|token|api[_-]?key)"
    r"\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^,;\r\n]+)"
)
BEARER_PATTERN = re.compile(r"(?i)\b(authorization\s*:\s*bearer)\s+[^\s,;]+")
URI_USERINFO_PATTERN = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/@\s]+@")
PEM_PATTERN = re.compile(
    r"-----BEGIN [^-\r\n]+-----.*?-----END [^-\r\n]+-----",
    re.DOTALL,
)
SOURCE_FIELDS = {
    "declaration",
    "implementation",
    "appenddeclaration",
    "appendimplementation",
    "source",
    "sourcetext",
    "sourcecode",
}
DIAGNOSTIC_MARKERS = {"severity", "prefix", "number", "position", "object"}
ALLOW_SAFE_STRING_FIELDS = {
    "status",
    "operation",
    "operationid",
    "requestid",
    "sessionid",
    "projectfingerprint",
    "projectname",
    "projectclass",
    "backupid",
    "backuppath",
    "backupmanifest",
    "emergencymanifest",
    "auditpath",
    "manifestpath",
    "sha256",
    "sourcesha256",
    "backupsha256",
    "restoredsha256",
    "severity",
    "prefix",
    "number",
    "objectname",
    "objectguid",
    "objecttype",
    "buildmode",
    "classification",
    "dirtypolicy",
}
ALLOW_SAFE_STRING_LIST_FIELDS = {"requestids", "truncationreasons"}


class ProjectStoreError(RuntimeError):
    """Base error for the external project store."""


class BackupConsistencyError(ProjectStoreError):
    """The source changed while a snapshot was being created."""


class BackupVerificationError(ProjectStoreError):
    """A backup, manifest, or detached checksum failed verification."""


class RestoreAuthorizationError(PermissionError):
    """The restore policy or confirmation challenge rejected the operation."""


class RestoreError(ProjectStoreError):
    """Atomic restore failed, possibly after an emergency rollback."""

    def __init__(
        self,
        message,
        emergency_manifest=None,
        rollback_succeeded=None,
        cause=None,
    ):
        super().__init__(message)
        self.emergencyManifest = emergency_manifest
        self.rollbackSucceeded = rollback_succeeded
        self.emergency_manifest = emergency_manifest
        self.rollback_succeeded = rollback_succeeded
        self.cause = cause


def canonical_path(value, must_exist=True):
    """Return a resolved absolute path, including existing junction targets."""
    path = Path(value).expanduser()
    return path.resolve(strict=must_exist)


def canonical_project_path(value, must_exist=True):
    path = canonical_path(value, must_exist=must_exist)
    if path.suffix.lower() != ".project":
        raise ValueError("Expected a .project file: %s" % path)
    if must_exist and not path.is_file():
        raise ValueError("Project file does not exist: %s" % path)
    return path


def normalized_path_identity(value, must_exist=True):
    path = canonical_path(value, must_exist=must_exist)
    return os.path.normcase(os.path.normpath(str(path)))


def project_fingerprint(project_path, must_exist=True):
    identity = normalized_path_identity(project_path, must_exist=must_exist)
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def constant_text_equal(left, right):
    return hmac.compare_digest(
        str(left).encode("utf-8"),
        str(right).encode("utf-8"),
    )


def sha256_file(path, chunk_size=CHUNK_SIZE):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while True:
            block = stream.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def stat_fields(path):
    value = os.stat(path)
    return {
        "size": int(value.st_size),
        "mtimeNs": int(
            getattr(value, "st_mtime_ns", int(value.st_mtime * 1000000000))
        ),
        "atimeNs": int(
            getattr(value, "st_atime_ns", int(value.st_atime * 1000000000))
        ),
        "device": int(getattr(value, "st_dev", 0)),
        "inode": int(getattr(value, "st_ino", 0)),
    }


def same_source_state(left, right):
    return all(
        left.get(name) == right.get(name)
        for name in ("size", "mtimeNs", "device", "inode")
    )


def path_is_same_or_child(candidate, parent):
    candidate_identity = normalized_path_identity(candidate, must_exist=False)
    parent_identity = normalized_path_identity(parent, must_exist=True)
    try:
        return os.path.commonpath([candidate_identity, parent_identity]) == parent_identity
    except ValueError:
        return False


def validate_backup_root(project_path, backup_root):
    project = canonical_project_path(project_path)
    root = canonical_path(backup_root, must_exist=False)
    if root.exists() and not root.is_dir():
        raise ValueError("Backup root is not a directory: %s" % root)
    if path_is_same_or_child(root, project.parent):
        raise ValueError(
            "Backup root must be outside the project directory: %s" % root
        )
    return root


def _fsync_directory(path):
    try:
        descriptor = os.open(str(path), os.O_RDONLY)
    except (OSError, TypeError):
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _write_bytes_fsynced(path, content, exclusive=False):
    mode = "xb" if exclusive else "wb"
    with open(path, mode) as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def _write_json_fsynced(path, value):
    content = (
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")
    _write_bytes_fsynced(path, content, exclusive=True)
    return content


def _copy_stream_fsynced(source, destination, source_state):
    digest = hashlib.sha256()
    copied = 0
    with open(source, "rb") as input_stream, open(destination, "xb") as output_stream:
        while True:
            block = input_stream.read(CHUNK_SIZE)
            if not block:
                break
            output_stream.write(block)
            digest.update(block)
            copied += len(block)
        output_stream.flush()
        os.fsync(output_stream.fileno())
    os.utime(
        destination,
        ns=(source_state["atimeNs"], source_state["mtimeNs"]),
    )
    with open(destination, "r+b") as output_stream:
        os.fsync(output_stream.fileno())
    return {"sha256": digest.hexdigest(), "size": copied}


def _path_is_link_or_reparse(path):
    path = Path(path)
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        if callable(is_junction) and is_junction():
            return True
        value = os.lstat(path)
        return bool(getattr(value, "st_file_attributes", 0) & 0x00000400)
    except FileNotFoundError:
        return False


def _real_directory_identity(path, label):
    path = Path(path)
    if not os.path.lexists(path):
        raise BackupVerificationError("%s does not exist: %s" % (label, path))
    if _path_is_link_or_reparse(path):
        raise BackupVerificationError(
            "%s must not be a symlink or reparse point: %s" % (label, path)
        )
    try:
        value = os.lstat(path)
    except OSError as ex:
        raise BackupVerificationError("Could not inspect %s: %s" % (label, ex))
    if not stat_module.S_ISDIR(value.st_mode):
        raise BackupVerificationError("%s is not a directory: %s" % (label, path))
    return {
        "path": normalized_path_identity(path),
        "device": int(value.st_dev),
        "inode": int(value.st_ino),
    }


def _inspect_backup_bucket(root, bucket, fingerprint, allow_missing=False):
    """Validate storage directories and return their stable identities."""
    root = Path(root)
    bucket = Path(bucket)
    if bucket.parent != root or bucket.name != fingerprint:
        raise BackupVerificationError(
            "Backup fingerprint bucket path does not match its root and fingerprint"
        )
    root_identity = None
    if os.path.lexists(root):
        root_identity = _real_directory_identity(root, "Backup root")
    if not os.path.lexists(bucket):
        if allow_missing:
            return {"root": root_identity, "bucket": None}
        raise BackupVerificationError(
            "Backup fingerprint bucket does not exist: %s" % bucket
        )
    if root_identity is None:
        raise BackupVerificationError(
            "Backup fingerprint bucket exists without its backup root"
        )
    bucket_identity = _real_directory_identity(
        bucket,
        "Backup fingerprint bucket",
    )
    resolved_root = canonical_path(root)
    resolved_bucket = canonical_path(bucket)
    if (
        normalized_path_identity(resolved_bucket.parent)
        != normalized_path_identity(resolved_root)
        or resolved_bucket.name != fingerprint
    ):
        raise BackupVerificationError(
            "Backup fingerprint bucket resolved outside its expected root"
        )
    try:
        same_parent = os.path.samefile(bucket.parent, root)
    except OSError as ex:
        raise BackupVerificationError(
            "Could not compare backup bucket parent with its root: %s" % ex
        )
    if not same_parent:
        raise BackupVerificationError(
            "Backup fingerprint bucket parent is not its expected root"
        )
    return {"root": root_identity, "bucket": bucket_identity}


def _require_backup_storage_identity(root, bucket, fingerprint, expected):
    current = _inspect_backup_bucket(root, bucket, fingerprint)
    if current != expected:
        raise BackupConsistencyError(
            "Backup root or fingerprint bucket identity changed during publication"
        )
    return current


def _prepare_backup_bucket(root, fingerprint, initial):
    """Create, then revalidate, the exact real directory used for publication."""
    root = Path(root)
    bucket = root / fingerprint
    if initial["root"] is None:
        root.mkdir(parents=True)
    else:
        current_root = _real_directory_identity(root, "Backup root")
        if current_root != initial["root"]:
            raise BackupConsistencyError(
                "Backup root identity changed before bucket creation"
            )
    if initial["bucket"] is None:
        if os.path.lexists(bucket):
            raise BackupConsistencyError(
                "Backup fingerprint bucket appeared concurrently"
            )
        try:
            bucket.mkdir()
        except FileExistsError:
            raise BackupConsistencyError(
                "Backup fingerprint bucket appeared concurrently"
            )
    current = _inspect_backup_bucket(root, bucket, fingerprint)
    if initial["root"] is not None and current["root"] != initial["root"]:
        raise BackupConsistencyError(
            "Backup root identity changed before publication"
        )
    if initial["bucket"] is not None and current["bucket"] != initial["bucket"]:
        raise BackupConsistencyError(
            "Backup fingerprint bucket identity changed before publication"
        )
    return current


def _inspect_backup_child(
    bucket,
    child,
    label,
    expected=None,
    allow_recorded_rename=False,
):
    bucket = Path(bucket)
    child = Path(child)
    if child.parent != bucket:
        raise BackupConsistencyError("%s is not inside the fingerprint bucket" % label)
    identity = _real_directory_identity(child, label)
    resolved_child = canonical_path(child)
    resolved_bucket = canonical_path(bucket)
    try:
        same_parent = os.path.samefile(child.parent, bucket)
    except OSError as ex:
        raise BackupConsistencyError(
            "Could not compare %s parent with the bucket: %s" % (label, ex)
        )
    if (
        not same_parent
        or normalized_path_identity(resolved_child.parent)
        != normalized_path_identity(resolved_bucket)
    ):
        raise BackupConsistencyError("%s resolved outside the fingerprint bucket" % label)
    if expected is not None:
        same_object = (
            identity["device"] == expected["device"]
            and identity["inode"] == expected["inode"]
        )
        same_path = identity["path"] == expected["path"]
        if not same_object or (not allow_recorded_rename and not same_path):
            raise BackupConsistencyError("%s identity changed" % label)
    return identity


def _safe_cleanup_backup_child(
    root,
    bucket,
    fingerprint,
    storage_identity,
    child,
    child_identity,
    allow_recorded_rename=False,
):
    """Delete only a recorded child still inside the recorded real bucket."""
    if storage_identity is None or child is None or child_identity is None:
        return False
    try:
        _require_backup_storage_identity(
            root,
            bucket,
            fingerprint,
            storage_identity,
        )
        _inspect_backup_child(
            bucket,
            child,
            "Backup cleanup directory",
            child_identity,
            allow_recorded_rename=allow_recorded_rename,
        )
        shutil.rmtree(child)
        return True
    except (OSError, ProjectStoreError):
        return False


def _safe_prune_created_storage(
    root,
    bucket,
    fingerprint,
    storage_identity,
    root_existed,
    bucket_existed,
):
    if storage_identity is None or bucket_existed:
        return False
    try:
        _require_backup_storage_identity(
            root,
            bucket,
            fingerprint,
            storage_identity,
        )
        bucket.rmdir()
        if not root_existed:
            current_root = _real_directory_identity(root, "Backup root")
            if current_root != storage_identity["root"]:
                return False
            root.rmdir()
        return True
    except (OSError, ProjectStoreError):
        return False


def _utc_iso(unix_time):
    return datetime.fromtimestamp(unix_time, timezone.utc).isoformat()


def _validate_backup_id(value):
    if not BACKUP_ID_PATTERN.match(value or ""):
        raise ValueError("Invalid backupId")
    return value


def create_backup(
    project_path,
    backup_root,
    *,
    backup_id=None,
    operation="backup",
    request_id=None,
    operation_id=None,
    codesys_version=None,
    scripting_version=None,
    compiler_version=None,
    codesys_pid=None,
    session_id=None,
    dirty_before=False,
    dirty_policy="abort",
    dirty_after_save=False,
    dirty_after_copy=False,
    project_class="non_test",
    auto_restore_eligible=False,
    tool_version=None,
    max_attempts=3,
    now=None,
    copy_hook=None,
    pre_publish_hook=None,
):
    """Create one verified, atomically published project-file backup."""
    project = canonical_project_path(project_path)
    root = validate_backup_root(project, backup_root)
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least one")
    created_at_unix = time.time() if now is None else float(now)
    if not math.isfinite(created_at_unix):
        raise ValueError("now must be finite")
    if backup_id is None:
        stamp = datetime.fromtimestamp(created_at_unix, timezone.utc).strftime(
            "%Y%m%dT%H%M%S"
        )
        backup_id = "%s-%s" % (stamp, uuid.uuid4().hex)
    backup_id = _validate_backup_id(backup_id)
    fingerprint = project_fingerprint(project)
    bucket = root / fingerprint
    initial_storage = _inspect_backup_bucket(
        root,
        bucket,
        fingerprint,
        allow_missing=True,
    )
    bucket_existed = initial_storage["bucket"] is not None
    root_existed = initial_storage["root"] is not None
    final_directory = bucket / backup_id
    if os.path.lexists(final_directory):
        raise FileExistsError("Backup already exists: %s" % final_directory)

    storage_identity = None
    temporary_directory = None
    temporary_identity = None
    last_error = None
    try:
        storage_identity = _prepare_backup_bucket(
            root,
            fingerprint,
            initial_storage,
        )
        for attempt in range(1, max_attempts + 1):
            _require_backup_storage_identity(
                root,
                bucket,
                fingerprint,
                storage_identity,
            )
            temporary_directory = bucket / (
                ".%s.tmp-%s" % (backup_id, uuid.uuid4().hex)
            )
            if os.path.lexists(temporary_directory):
                raise BackupConsistencyError(
                    "Temporary backup directory appeared concurrently"
                )
            temporary_directory.mkdir()
            temporary_identity = _inspect_backup_child(
                bucket,
                temporary_directory,
                "Temporary backup directory",
            )
            temporary_project = temporary_directory / project.name
            try:
                source_before = stat_fields(project)
                source_hash_before = sha256_file(project)
                source_before_after_hash = stat_fields(project)
                if not same_source_state(source_before, source_before_after_hash):
                    raise BackupConsistencyError(
                        "Source changed while its pre-copy hash was calculated"
                    )

                copied = _copy_stream_fsynced(
                    project,
                    temporary_project,
                    source_before,
                )
                if copy_hook is not None:
                    copy_hook(
                        "after_copy",
                        project,
                        temporary_project,
                        attempt,
                    )
                _require_backup_storage_identity(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                )
                _inspect_backup_child(
                    bucket,
                    temporary_directory,
                    "Temporary backup directory",
                    temporary_identity,
                )
                source_after = stat_fields(project)
                source_hash_after = sha256_file(project)
                source_after_after_hash = stat_fields(project)
                destination_state = stat_fields(temporary_project)
                destination_hash = sha256_file(temporary_project)
                destination_state_after_hash = stat_fields(temporary_project)

                consistent = (
                    same_source_state(source_before, source_after)
                    and same_source_state(source_after, source_after_after_hash)
                    and source_hash_before == source_hash_after
                    and copied["sha256"] == source_hash_before
                    and destination_hash == source_hash_before
                    and copied["size"] == source_before["size"]
                    and destination_state["size"] == source_before["size"]
                    and destination_state["mtimeNs"] == source_before["mtimeNs"]
                    and same_source_state(
                        destination_state,
                        destination_state_after_hash,
                    )
                )
                if not consistent:
                    raise BackupConsistencyError(
                        "Project changed during backup or the copied file did not verify"
                    )

                final_project = final_directory / project.name
                manifest = {
                    "schemaVersion": SCHEMA_VERSION,
                    "backupId": backup_id,
                    "status": "complete",
                    "projectPath": str(project),
                    "projectName": project.name,
                    "projectFingerprint": fingerprint,
                    "backupPath": str(final_project),
                    "sha256": destination_hash,
                    "sourceSha256": source_hash_before,
                    "backupSha256": destination_hash,
                    "sourceSize": source_before["size"],
                    "backupSize": destination_state_after_hash["size"],
                    "sourceMtimeNs": source_before["mtimeNs"],
                    "backupMtimeNs": destination_state_after_hash["mtimeNs"],
                    "createdAt": _utc_iso(created_at_unix),
                    "createdAtUnix": created_at_unix,
                    "operation": operation,
                    "operationId": operation_id,
                    "requestId": request_id,
                    "codesysVersion": codesys_version,
                    "scriptingVersion": scripting_version,
                    "compilerVersion": compiler_version,
                    "codesysPid": codesys_pid,
                    "sessionId": session_id,
                    "dirtyBefore": bool(dirty_before),
                    "dirtyPolicy": dirty_policy,
                    "dirtyAfterSave": bool(dirty_after_save),
                    "dirtyAfterCopy": bool(dirty_after_copy),
                    "stableReadAttempts": attempt,
                    "projectClass": project_class,
                    "autoRestoreEligible": bool(auto_restore_eligible),
                    "toolVersion": tool_version,
                    "sourceStateBefore": source_before,
                    "sourceStateAfter": source_after_after_hash,
                }
                manifest_content = _write_json_fsynced(
                    temporary_directory / "manifest.json",
                    manifest,
                )
                manifest_hash = sha256_bytes(manifest_content)
                checksum_content = (
                    "%s  manifest.json\n" % manifest_hash
                ).encode("ascii")
                _write_bytes_fsynced(
                    temporary_directory / "manifest.sha256",
                    checksum_content,
                    exclusive=True,
                )
                if pre_publish_hook is not None:
                    pre_publish_hook(
                        project,
                        temporary_project,
                        manifest,
                        attempt,
                    )
                _require_backup_storage_identity(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                )
                _inspect_backup_child(
                    bucket,
                    temporary_directory,
                    "Temporary backup directory",
                    temporary_identity,
                )
                if os.path.lexists(final_directory):
                    raise FileExistsError(
                        "Backup appeared before publication: %s"
                        % final_directory
                    )
                _fsync_directory(temporary_directory)
                _require_backup_storage_identity(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                )
                _inspect_backup_child(
                    bucket,
                    temporary_directory,
                    "Temporary backup directory",
                    temporary_identity,
                )
                if os.path.lexists(final_directory):
                    raise FileExistsError(
                        "Backup appeared before publication: %s"
                        % final_directory
                    )
                os.replace(temporary_directory, final_directory)
                temporary_directory = None
                try:
                    _require_backup_storage_identity(
                        root,
                        bucket,
                        fingerprint,
                        storage_identity,
                    )
                    _inspect_backup_child(
                        bucket,
                        final_directory,
                        "Published backup directory",
                        temporary_identity,
                        allow_recorded_rename=True,
                    )
                    _fsync_directory(bucket)
                    return verify_backup(final_directory / "manifest.json")
                except Exception:
                    if _safe_cleanup_backup_child(
                        root,
                        bucket,
                        fingerprint,
                        storage_identity,
                        final_directory,
                        temporary_identity,
                        allow_recorded_rename=True,
                    ):
                        _fsync_directory(bucket)
                    raise
            except BackupConsistencyError as ex:
                if temporary_directory is None:
                    raise
                last_error = ex
                _safe_cleanup_backup_child(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                    temporary_directory,
                    temporary_identity,
                )
                temporary_directory = None
                temporary_identity = None
                if attempt >= max_attempts:
                    raise
            except Exception:
                _safe_cleanup_backup_child(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                    temporary_directory,
                    temporary_identity,
                )
                temporary_directory = None
                temporary_identity = None
                raise
        raise last_error or BackupConsistencyError("Backup did not stabilize")
    except Exception:
        _safe_cleanup_backup_child(
            root,
            bucket,
            fingerprint,
            storage_identity,
            temporary_directory,
            temporary_identity,
        )
        _safe_prune_created_storage(
            root,
            bucket,
            fingerprint,
            storage_identity,
            root_existed,
            bucket_existed,
        )
        raise


def import_detached_backup(
    source_path,
    project_path,
    backup_root,
    *,
    expected_sha256,
    backup_id=None,
    operation_id=None,
    project_class="test",
    tool_version=None,
    max_attempts=3,
    now=None,
    copy_hook=None,
    pre_publish_hook=None,
):
    """Import a pinned detached snapshot without reading or writing its target.

    This deliberately does not extend ``create_backup``: a detached file has no
    trustworthy IDE dirty/save evidence.  The manifest therefore binds the
    copied bytes to the explicit target path, records detached provenance, and
    remains ineligible for automatic restore.
    """
    source = canonical_project_path(source_path)
    project = canonical_project_path(project_path)
    if source.name != project.name:
        raise ValueError(
            "Detached snapshot filename must match the target project filename"
        )
    try:
        if os.path.samefile(source, project):
            raise ValueError("Detached snapshot must not be the target project")
    except FileNotFoundError:
        raise
    if path_is_same_or_child(source, project.parent):
        raise ValueError(
            "Detached snapshot must be outside the target project directory"
        )
    expected_sha256 = str(expected_sha256 or "").lower()
    if not re.match(r"^[0-9a-f]{64}$", expected_sha256):
        raise ValueError("expected_sha256 must be a 64-character SHA-256 hex value")
    root = validate_backup_root(project, backup_root)
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least one")
    created_at_unix = time.time() if now is None else float(now)
    if not math.isfinite(created_at_unix):
        raise ValueError("now must be finite")

    # Pin and stabilize before creating any destination directory.
    initial_before = stat_fields(source)
    initial_hash = sha256_file(source)
    initial_after = stat_fields(source)
    if not same_source_state(initial_before, initial_after):
        raise BackupConsistencyError(
            "Detached snapshot changed while its pinned hash was calculated"
        )
    if not hmac.compare_digest(initial_hash, expected_sha256):
        raise BackupVerificationError(
            "Detached snapshot does not match expected_sha256"
        )

    if backup_id is None:
        stamp = datetime.fromtimestamp(created_at_unix, timezone.utc).strftime(
            "%Y%m%dT%H%M%S"
        )
        backup_id = "import-%s-%s" % (stamp, uuid.uuid4().hex)
    backup_id = _validate_backup_id(backup_id)
    fingerprint = project_fingerprint(project)
    bucket = root / fingerprint
    initial_storage = _inspect_backup_bucket(
        root,
        bucket,
        fingerprint,
        allow_missing=True,
    )
    bucket_existed = initial_storage["bucket"] is not None
    root_existed = initial_storage["root"] is not None
    final_directory = bucket / backup_id
    if os.path.lexists(final_directory):
        if _path_is_link_or_reparse(final_directory) or not final_directory.is_dir():
            raise FileExistsError(
                "Backup ID is occupied by a non-directory or link: %s"
                % final_directory
            )
        existing = verify_backup(final_directory / "manifest.json")
        manifest = existing["manifest"]
        try:
            recorded_source = canonical_project_path(
                manifest.get("detachedSourcePath")
            )
            same_source = os.path.samefile(recorded_source, source)
        except Exception:
            same_source = False
        same_import = (
            manifest.get("operation") == "import_detached_backup"
            and normalized_path_identity(
                manifest.get("projectPath"),
                must_exist=False,
            )
            == normalized_path_identity(project)
            and same_source
            and constant_text_equal(
                manifest.get("detachedSourceSha256"),
                expected_sha256,
            )
            and constant_text_equal(existing["backupSha256"], expected_sha256)
        )
        if same_import:
            existing["importStatus"] = "unchanged"
            existing["targetProjectModified"] = False
            return existing
        raise FileExistsError(
            "Backup ID conflicts with a different detached import: %s"
            % final_directory
        )

    storage_identity = None
    temporary_directory = None
    temporary_identity = None
    last_error = None
    try:
        storage_identity = _prepare_backup_bucket(
            root,
            fingerprint,
            initial_storage,
        )
        for attempt in range(1, max_attempts + 1):
            _require_backup_storage_identity(
                root,
                bucket,
                fingerprint,
                storage_identity,
            )
            temporary_directory = bucket / (
                ".%s.tmp-%s" % (backup_id, uuid.uuid4().hex)
            )
            if os.path.lexists(temporary_directory):
                raise BackupConsistencyError(
                    "Temporary backup directory appeared concurrently"
                )
            temporary_directory.mkdir()
            temporary_identity = _inspect_backup_child(
                bucket,
                temporary_directory,
                "Temporary backup directory",
            )
            temporary_project = temporary_directory / project.name
            try:
                source_before = stat_fields(source)
                source_hash_before = sha256_file(source)
                source_before_after_hash = stat_fields(source)
                if not same_source_state(source_before, source_before_after_hash):
                    raise BackupConsistencyError(
                        "Detached snapshot changed during its pre-copy hash"
                    )
                if not hmac.compare_digest(source_hash_before, expected_sha256):
                    raise BackupVerificationError(
                        "Detached snapshot no longer matches expected_sha256"
                    )

                copied = _copy_stream_fsynced(
                    source,
                    temporary_project,
                    source_before,
                )
                if copy_hook is not None:
                    copy_hook(
                        "after_copy",
                        source,
                        temporary_project,
                        attempt,
                    )
                _require_backup_storage_identity(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                )
                _inspect_backup_child(
                    bucket,
                    temporary_directory,
                    "Temporary backup directory",
                    temporary_identity,
                )
                source_after = stat_fields(source)
                source_hash_after = sha256_file(source)
                source_after_after_hash = stat_fields(source)
                destination_state = stat_fields(temporary_project)
                destination_hash = sha256_file(temporary_project)
                destination_state_after_hash = stat_fields(temporary_project)
                consistent = (
                    same_source_state(source_before, source_after)
                    and same_source_state(source_after, source_after_after_hash)
                    and hmac.compare_digest(source_hash_before, source_hash_after)
                    and hmac.compare_digest(source_hash_after, expected_sha256)
                    and hmac.compare_digest(copied["sha256"], expected_sha256)
                    and hmac.compare_digest(destination_hash, expected_sha256)
                    and copied["size"] == source_before["size"]
                    and destination_state["size"] == source_before["size"]
                    and destination_state["mtimeNs"] == source_before["mtimeNs"]
                    and same_source_state(
                        destination_state,
                        destination_state_after_hash,
                    )
                )
                if not consistent:
                    raise BackupConsistencyError(
                        "Detached snapshot changed or its copy did not verify"
                    )

                final_project = final_directory / project.name
                manifest = {
                    "schemaVersion": SCHEMA_VERSION,
                    "backupId": backup_id,
                    "status": "complete",
                    "projectPath": str(project),
                    "projectName": project.name,
                    "projectFingerprint": fingerprint,
                    "backupPath": str(final_project),
                    "sha256": destination_hash,
                    "sourceSha256": source_hash_before,
                    "backupSha256": destination_hash,
                    "sourceSize": source_before["size"],
                    "backupSize": destination_state_after_hash["size"],
                    "sourceMtimeNs": source_before["mtimeNs"],
                    "backupMtimeNs": destination_state_after_hash["mtimeNs"],
                    "createdAt": _utc_iso(created_at_unix),
                    "createdAtUnix": created_at_unix,
                    "operation": "import_detached_backup",
                    "operationId": operation_id,
                    "requestId": None,
                    "codesysVersion": None,
                    "scriptingVersion": None,
                    "compilerVersion": None,
                    "codesysPid": None,
                    "sessionId": None,
                    "dirtyBefore": None,
                    "dirtyPolicy": "detached_snapshot_unknown",
                    "dirtyAfterSave": None,
                    "dirtyAfterCopy": None,
                    "stableReadAttempts": attempt,
                    "projectClass": project_class,
                    "autoRestoreEligible": False,
                    "toolVersion": tool_version,
                    "sourceKind": "detached_project_file",
                    "detachedSourcePath": str(source),
                    "detachedSourceSha256": expected_sha256,
                    "targetProjectModified": False,
                    "sourceStateBefore": source_before,
                    "sourceStateAfter": source_after_after_hash,
                }
                manifest_content = _write_json_fsynced(
                    temporary_directory / "manifest.json",
                    manifest,
                )
                manifest_hash = sha256_bytes(manifest_content)
                _write_bytes_fsynced(
                    temporary_directory / "manifest.sha256",
                    ("%s  manifest.json\n" % manifest_hash).encode("ascii"),
                    exclusive=True,
                )
                if pre_publish_hook is not None:
                    pre_publish_hook(
                        source,
                        temporary_project,
                        manifest,
                        attempt,
                    )
                _require_backup_storage_identity(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                )
                _inspect_backup_child(
                    bucket,
                    temporary_directory,
                    "Temporary backup directory",
                    temporary_identity,
                )
                if os.path.lexists(final_directory):
                    raise FileExistsError(
                        "Backup appeared before publication: %s"
                        % final_directory
                    )
                _fsync_directory(temporary_directory)
                _require_backup_storage_identity(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                )
                _inspect_backup_child(
                    bucket,
                    temporary_directory,
                    "Temporary backup directory",
                    temporary_identity,
                )
                if os.path.lexists(final_directory):
                    raise FileExistsError(
                        "Backup appeared before publication: %s"
                        % final_directory
                    )
                os.replace(temporary_directory, final_directory)
                temporary_directory = None
                try:
                    _require_backup_storage_identity(
                        root,
                        bucket,
                        fingerprint,
                        storage_identity,
                    )
                    _inspect_backup_child(
                        bucket,
                        final_directory,
                        "Published backup directory",
                        temporary_identity,
                        allow_recorded_rename=True,
                    )
                    _fsync_directory(bucket)
                    verified = verify_backup(final_directory / "manifest.json")
                    verified["importStatus"] = "created"
                    verified["targetProjectModified"] = False
                    return verified
                except Exception:
                    if _safe_cleanup_backup_child(
                        root,
                        bucket,
                        fingerprint,
                        storage_identity,
                        final_directory,
                        temporary_identity,
                        allow_recorded_rename=True,
                    ):
                        _fsync_directory(bucket)
                    raise
            except BackupConsistencyError as ex:
                if temporary_directory is None:
                    raise
                last_error = ex
                _safe_cleanup_backup_child(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                    temporary_directory,
                    temporary_identity,
                )
                temporary_directory = None
                temporary_identity = None
                if attempt >= max_attempts:
                    raise
            except Exception:
                _safe_cleanup_backup_child(
                    root,
                    bucket,
                    fingerprint,
                    storage_identity,
                    temporary_directory,
                    temporary_identity,
                )
                temporary_directory = None
                temporary_identity = None
                raise
        raise last_error or BackupConsistencyError(
            "Detached snapshot did not stabilize"
        )
    except Exception:
        _safe_cleanup_backup_child(
            root,
            bucket,
            fingerprint,
            storage_identity,
            temporary_directory,
            temporary_identity,
        )
        _safe_prune_created_storage(
            root,
            bucket,
            fingerprint,
            storage_identity,
            root_existed,
            bucket_existed,
        )
        raise


def _read_manifest_checksum(path):
    try:
        text = path.read_text(encoding="ascii").strip()
    except Exception as ex:
        raise BackupVerificationError(
            "Could not read manifest.sha256: %s" % ex
        )
    parts = text.split()
    if len(parts) != 2 or parts[1] != "manifest.json":
        raise BackupVerificationError("Invalid manifest.sha256 format")
    if not re.match(r"^[0-9a-fA-F]{64}$", parts[0]):
        raise BackupVerificationError("Invalid manifest checksum")
    return parts[0].lower()


def verify_backup(manifest_path):
    raw_manifest_path = Path(
        os.path.abspath(os.path.expanduser(os.fspath(manifest_path)))
    )
    if not os.path.lexists(raw_manifest_path):
        raise BackupVerificationError(
            "Manifest does not exist: %s" % raw_manifest_path
        )
    if _path_is_link_or_reparse(raw_manifest_path):
        raise BackupVerificationError(
            "Manifest must not be a symlink or reparse point"
        )
    try:
        if not stat_module.S_ISREG(os.lstat(raw_manifest_path).st_mode):
            raise BackupVerificationError("Manifest is not a regular file")
    except OSError as ex:
        raise BackupVerificationError("Could not inspect manifest: %s" % ex)
    raw_backup_directory = raw_manifest_path.parent
    raw_bucket = raw_backup_directory.parent
    raw_root = raw_bucket.parent
    _real_directory_identity(raw_root, "Backup root")
    _real_directory_identity(raw_bucket, "Backup fingerprint bucket")
    _inspect_backup_child(
        raw_bucket,
        raw_backup_directory,
        "Backup directory",
    )
    manifest_path = canonical_path(raw_manifest_path)
    manifest_content = manifest_path.read_bytes()
    manifest_hash = sha256_bytes(manifest_content)
    expected_manifest_hash = _read_manifest_checksum(
        manifest_path.with_name("manifest.sha256")
    )
    if not hmac.compare_digest(manifest_hash, expected_manifest_hash):
        raise BackupVerificationError("manifest.json checksum mismatch")
    try:
        manifest = json.loads(manifest_content.decode("utf-8"))
    except Exception as ex:
        raise BackupVerificationError("Invalid manifest JSON: %s" % ex)
    required = {
        "schemaVersion",
        "backupId",
        "status",
        "projectPath",
        "projectName",
        "projectFingerprint",
        "backupPath",
        "sha256",
        "sourceSha256",
        "backupSha256",
        "sourceSize",
        "backupSize",
        "sourceMtimeNs",
        "backupMtimeNs",
        "createdAt",
        "operation",
        "requestId",
        "codesysVersion",
        "codesysPid",
        "sessionId",
    }
    missing = sorted(required.difference(manifest))
    if missing:
        raise BackupVerificationError(
            "Manifest is missing required fields: %s" % ", ".join(missing)
        )
    if manifest.get("schemaVersion") != SCHEMA_VERSION:
        raise BackupVerificationError("Unsupported manifest schemaVersion")
    if manifest.get("status") != "complete":
        raise BackupVerificationError("Backup manifest is not complete")
    _inspect_backup_bucket(
        raw_root,
        raw_bucket,
        manifest.get("projectFingerprint"),
    )
    recorded_project = canonical_project_path(
        manifest["projectPath"],
        must_exist=False,
    )
    if recorded_project.name != manifest["projectName"]:
        raise BackupVerificationError("Manifest projectName does not match projectPath")
    if not constant_text_equal(
        manifest["projectFingerprint"],
        project_fingerprint(recorded_project, must_exist=False),
    ):
        raise BackupVerificationError("Manifest project fingerprint mismatch")
    if manifest_path.parent.parent.name != manifest["projectFingerprint"]:
        raise BackupVerificationError(
            "Manifest project fingerprint does not match its backup bucket"
        )
    if manifest_path.parent.name != manifest["backupId"]:
        raise BackupVerificationError("Manifest backupId does not match its directory")
    backup_entry = manifest_path.parent / manifest["projectName"]
    if not os.path.lexists(backup_entry):
        raise BackupVerificationError("Backup project file does not exist")
    if _path_is_link_or_reparse(backup_entry):
        raise BackupVerificationError(
            "Backup project sibling must not be a symlink or reparse point"
        )
    try:
        if not stat_module.S_ISREG(os.lstat(backup_entry).st_mode):
            raise BackupVerificationError(
                "Backup project sibling is not a regular file"
            )
    except OSError as ex:
        raise BackupVerificationError(
            "Could not inspect backup project sibling: %s" % ex
        )
    expected_backup = canonical_path(backup_entry)
    recorded_backup = canonical_path(manifest["backupPath"])
    if normalized_path_identity(expected_backup) != normalized_path_identity(
        recorded_backup
    ):
        raise BackupVerificationError(
            "Manifest backupPath does not name its sibling project file"
        )
    if recorded_project.exists():
        try:
            if os.path.samefile(expected_backup, recorded_project):
                raise BackupVerificationError(
                    "Backup project must not be the live target project file"
                )
        except OSError as ex:
            raise BackupVerificationError(
                "Could not compare backup and target project identity: %s" % ex
            )
    backup_hash = sha256_file(expected_backup)
    backup_state = stat_fields(expected_backup)
    expected_hash = str(manifest.get("backupSha256") or "").lower()
    if not (
        hmac.compare_digest(backup_hash, expected_hash)
        and hmac.compare_digest(backup_hash, str(manifest.get("sha256") or "").lower())
        and hmac.compare_digest(
            backup_hash, str(manifest.get("sourceSha256") or "").lower()
        )
    ):
        raise BackupVerificationError("Backup project SHA-256 mismatch")
    if backup_state["size"] != int(manifest.get("backupSize")):
        raise BackupVerificationError("Backup project size mismatch")
    if backup_state["mtimeNs"] != int(manifest.get("backupMtimeNs")):
        raise BackupVerificationError("Backup project mtime mismatch")
    return {
        "ok": True,
        "manifestPath": str(manifest_path),
        "manifestSha256": manifest_hash,
        "backupPath": str(expected_backup),
        "backupSha256": backup_hash,
        "manifest": manifest,
    }


class ProjectPolicy:
    """Exact canonical-path allow/deny policy.  Deny always wins."""

    def __init__(self, test_projects=(), denied_projects=()):
        self.test_projects = {
            normalized_path_identity(path, must_exist=True)
            for path in test_projects
        }
        self.denied_projects = {
            normalized_path_identity(path, must_exist=True)
            for path in denied_projects
        }

    def classify(self, project_path):
        identity = normalized_path_identity(project_path, must_exist=True)
        if identity in self.denied_projects:
            return "denied"
        if identity in self.test_projects:
            return "test"
        return "non_test"


def _b64url_encode(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64url_decode(value):
    padding = "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode((value + padding).encode("ascii"))
    except Exception as ex:
        raise RestoreAuthorizationError("Invalid restore challenge encoding") from ex


def _require_signing_key(signing_key):
    if isinstance(signing_key, str):
        signing_key = signing_key.encode("utf-8")
    if not isinstance(signing_key, bytes) or len(signing_key) < 16:
        raise ValueError("signing_key must contain at least 16 bytes")
    return signing_key


def create_restore_challenge(
    project_path,
    manifest_path,
    dirty_policy,
    signing_key,
    *,
    ttl_seconds=600,
    now=None,
    nonce=None,
):
    """Create a signed, read-only confirmation bound to current file hashes."""
    ttl_seconds = float(ttl_seconds)
    if (
        not math.isfinite(ttl_seconds)
        or ttl_seconds <= 0
        or ttl_seconds > 3600
    ):
        raise ValueError("ttl_seconds must be between 1 and 3600")
    key = _require_signing_key(signing_key)
    project = canonical_project_path(project_path)
    verified = verify_backup(manifest_path)
    manifest_project = canonical_project_path(
        verified["manifest"]["projectPath"], must_exist=True
    )
    if normalized_path_identity(project) != normalized_path_identity(manifest_project):
        raise RestoreAuthorizationError(
            "Manifest belongs to a different project path"
        )
    issued_at = time.time() if now is None else float(now)
    if not math.isfinite(issued_at):
        raise ValueError("now must be finite")
    nonce = nonce or uuid.uuid4().hex
    if not CHALLENGE_NONCE_PATTERN.match(str(nonce)):
        raise ValueError("nonce must contain only letters, numbers, _ or -")
    payload = {
        "schemaVersion": SCHEMA_VERSION,
        "purpose": "codesys_project_restore",
        "projectPath": str(project),
        "projectFingerprint": project_fingerprint(project),
        "currentSha256": sha256_file(project),
        "backupSha256": verified["backupSha256"],
        "manifestPath": verified["manifestPath"],
        "manifestSha256": verified["manifestSha256"],
        "dirtyPolicy": str(dirty_policy),
        "issuedAtUnix": issued_at,
        "expiresAtUnix": issued_at + ttl_seconds,
        "nonce": str(nonce),
    }
    payload_bytes = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    signature = hmac.new(key, payload_bytes, hashlib.sha256).digest()
    return {
        "token": "%s.%s" % (
            _b64url_encode(payload_bytes),
            _b64url_encode(signature),
        ),
        "payload": payload,
    }


def verify_restore_challenge(
    token,
    project_path,
    manifest_path,
    dirty_policy,
    signing_key,
    *,
    now=None,
):
    key = _require_signing_key(signing_key)
    try:
        encoded_payload, encoded_signature = str(token).split(".", 1)
    except ValueError as ex:
        raise RestoreAuthorizationError("Invalid restore challenge") from ex
    payload_bytes = _b64url_decode(encoded_payload)
    signature = _b64url_decode(encoded_signature)
    expected_signature = hmac.new(key, payload_bytes, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected_signature):
        raise RestoreAuthorizationError("Restore challenge signature mismatch")
    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception as ex:
        raise RestoreAuthorizationError("Invalid restore challenge payload") from ex
    required = {
        "schemaVersion",
        "purpose",
        "projectPath",
        "projectFingerprint",
        "currentSha256",
        "backupSha256",
        "manifestPath",
        "manifestSha256",
        "dirtyPolicy",
        "issuedAtUnix",
        "expiresAtUnix",
        "nonce",
    }
    missing = sorted(required.difference(payload))
    if missing:
        raise RestoreAuthorizationError(
            "Restore challenge is missing: %s" % ", ".join(missing)
        )
    if payload.get("schemaVersion") != SCHEMA_VERSION:
        raise RestoreAuthorizationError(
            "Restore challenge schemaVersion mismatch"
        )
    if not CHALLENGE_NONCE_PATTERN.match(str(payload.get("nonce"))):
        raise RestoreAuthorizationError("Restore challenge nonce is invalid")
    current_time = time.time() if now is None else float(now)
    if not math.isfinite(current_time):
        raise RestoreAuthorizationError("Current time is not finite")
    try:
        issued_at = float(payload["issuedAtUnix"])
        expires_at = float(payload["expiresAtUnix"])
    except (TypeError, ValueError, OverflowError) as ex:
        raise RestoreAuthorizationError(
            "Restore challenge time fields are invalid"
        ) from ex
    if not math.isfinite(issued_at) or not math.isfinite(expires_at):
        raise RestoreAuthorizationError(
            "Restore challenge time fields must be finite"
        )
    lifetime = expires_at - issued_at
    if lifetime <= 0 or lifetime > 3600:
        raise RestoreAuthorizationError(
            "Restore challenge lifetime is invalid"
        )
    if payload.get("purpose") != "codesys_project_restore":
        raise RestoreAuthorizationError("Restore challenge purpose mismatch")
    if current_time >= expires_at:
        raise RestoreAuthorizationError("Restore challenge has expired")
    if issued_at > current_time + 60:
        raise RestoreAuthorizationError("Restore challenge was issued in the future")

    project = canonical_project_path(project_path)
    verified = verify_backup(manifest_path)
    expected = {
        "projectPath": str(project),
        "projectFingerprint": project_fingerprint(project),
        "currentSha256": sha256_file(project),
        "backupSha256": verified["backupSha256"],
        "manifestPath": verified["manifestPath"],
        "manifestSha256": verified["manifestSha256"],
        "dirtyPolicy": str(dirty_policy),
    }
    for name, expected_value in expected.items():
        actual_value = payload.get(name)
        if not constant_text_equal(actual_value, expected_value):
            raise RestoreAuthorizationError(
                "Restore challenge no longer matches %s" % name
            )
    return payload


def authorize_restore(
    policy,
    project_path,
    manifest_path,
    dirty_policy,
    *,
    challenge_token=None,
    signing_key=None,
    now=None,
):
    project = canonical_project_path(project_path)
    classification = policy.classify(project)
    if classification == "denied":
        raise RestoreAuthorizationError("Restore is denied for this project")
    verified = verify_backup(manifest_path)
    manifest_project = canonical_project_path(
        verified["manifest"]["projectPath"], must_exist=True
    )
    if normalized_path_identity(project) != normalized_path_identity(manifest_project):
        raise RestoreAuthorizationError(
            "Manifest belongs to a different project path"
        )
    if classification == "test":
        return {
            "classification": classification,
            "autoRestore": True,
            "challenge": None,
            "currentSha256": sha256_file(project),
        }
    if not challenge_token or signing_key is None:
        raise RestoreAuthorizationError(
            "Non-test restore requires a valid confirmation challenge"
        )
    challenge = verify_restore_challenge(
        challenge_token,
        project,
        manifest_path,
        dirty_policy,
        signing_key,
        now=now,
    )
    return {
        "classification": classification,
        "autoRestore": False,
        "challenge": challenge,
        "currentSha256": challenge["currentSha256"],
    }


def _copy_verified_restore_source(source, destination, expected_hash, expected_size):
    source_state = stat_fields(source)
    copied = _copy_stream_fsynced(source, destination, source_state)
    destination_hash = sha256_file(destination)
    destination_state = stat_fields(destination)
    if not (
        hmac.compare_digest(copied["sha256"], expected_hash)
        and hmac.compare_digest(destination_hash, expected_hash)
        and copied["size"] == int(expected_size)
        and destination_state["size"] == int(expected_size)
    ):
        raise BackupVerificationError("Restore temporary file did not verify")


def _rollback_from_emergency(
    project,
    emergency_verified,
    expected_current_sha256,
    quiescence_check,
    checked_replace,
):
    emergency_path = Path(emergency_verified["backupPath"])
    expected_hash = emergency_verified["backupSha256"]
    current_hash = sha256_file(project) if project.exists() else None
    if current_hash is not None and hmac.compare_digest(current_hash, expected_hash):
        return True
    if current_hash is None or not hmac.compare_digest(
        current_hash,
        expected_current_sha256,
    ):
        raise BackupConsistencyError(
            "Refusing rollback because the project no longer has a known restore hash"
        )
    quiescence_check(project, expected_current_sha256, "before_rollback")
    rollback_temp = project.parent / (
        ".%s.rollback-%s.tmp" % (project.name, uuid.uuid4().hex)
    )
    try:
        _copy_verified_restore_source(
            emergency_path,
            rollback_temp,
            expected_hash,
            emergency_verified["manifest"]["backupSize"],
        )
        if not hmac.compare_digest(
            sha256_file(project),
            expected_current_sha256,
        ):
            raise BackupConsistencyError(
                "Project changed while the emergency rollback was prepared"
            )
        quiescence_check(
            project,
            expected_current_sha256,
            "before_rollback_replace",
        )
        if not hmac.compare_digest(
            sha256_file(project),
            expected_current_sha256,
        ):
            raise BackupConsistencyError(
                "Project changed immediately before emergency rollback"
            )
        checked_replace(
            rollback_temp,
            project,
            expected_hash,
            expected_current_sha256,
            "emergency_rollback",
        )
        _fsync_directory(project.parent)
        return project.exists() and hmac.compare_digest(
            sha256_file(project), expected_hash
        )
    finally:
        try:
            rollback_temp.unlink()
        except FileNotFoundError:
            pass


def atomic_restore(
    project_path,
    manifest_path,
    emergency_root,
    *,
    operation_id=None,
    now=None,
    checked_replace=None,
    expected_current_sha256=None,
    quiescence_check=None,
):
    """Restore after a caller proves quiescence before snapshot and replace.

    The storage layer cannot determine whether a CODESYS IDE, bridge request, or
    project lock still owns the file.  Callers must therefore supply both a
    ``quiescence_check(project, expected_sha256, phase)`` callback and a
    ``checked_replace(source, destination, source_sha256, destination_sha256,
    phase)`` callback.  The public workflow in ``project_guard.py`` performs
    the required IDE/session gates and OS-held destination checks.
    """
    if not callable(quiescence_check):
        raise RestoreAuthorizationError(
            "atomic_restore requires a quiescence_check; use project_guard.py"
        )
    if not callable(checked_replace):
        raise RestoreAuthorizationError(
            "atomic_restore requires checked_replace; use project_guard.py"
        )
    project = canonical_project_path(project_path)
    verified = verify_backup(manifest_path)
    manifest_project = canonical_project_path(
        verified["manifest"]["projectPath"], must_exist=True
    )
    if normalized_path_identity(project) != normalized_path_identity(manifest_project):
        raise RestoreAuthorizationError(
            "Manifest belongs to a different project path"
        )
    current_hash = sha256_file(project)
    if expected_current_sha256 is None:
        expected_current_sha256 = current_hash
    elif not constant_text_equal(current_hash, expected_current_sha256):
        raise RestoreAuthorizationError(
            "Current project SHA-256 changed before restore"
        )
    validate_backup_root(project, emergency_root)
    quiescence_check(project, expected_current_sha256, "before_emergency")
    emergency = create_backup(
        project,
        emergency_root,
        operation="pre_restore_emergency",
        operation_id=operation_id,
        dirty_policy="external_restore",
        project_class="recovery_evidence",
        auto_restore_eligible=False,
        now=now,
    )
    emergency_manifest = emergency["manifestPath"]
    if not constant_text_equal(
        emergency["manifest"]["sourceSha256"],
        expected_current_sha256,
    ):
        raise RestoreError(
            "Current project changed while the emergency snapshot was created",
            emergency_manifest=emergency_manifest,
            rollback_succeeded=None,
        )
    restore_temp = project.parent / (
        ".%s.restore-%s.tmp" % (project.name, uuid.uuid4().hex)
    )
    try:
        _copy_verified_restore_source(
            Path(verified["backupPath"]),
            restore_temp,
            verified["backupSha256"],
            verified["manifest"]["backupSize"],
        )
        if not constant_text_equal(
            sha256_file(project),
            expected_current_sha256,
        ):
            raise BackupConsistencyError(
                "Current project changed after its emergency snapshot"
        )
        quiescence_check(project, expected_current_sha256, "before_replace")
        checked_replace(
            restore_temp,
            project,
            verified["backupSha256"],
            expected_current_sha256,
            "restore",
        )
        _fsync_directory(project.parent)
        final_hash = sha256_file(project)
        if not hmac.compare_digest(final_hash, verified["backupSha256"]):
            raise BackupVerificationError("Restored project SHA-256 mismatch")
        return {
            "ok": True,
            "projectPath": str(project),
            "restoredSha256": final_hash,
            "backupManifest": verified["manifestPath"],
            "backupSha256": verified["backupSha256"],
            "emergencyManifest": emergency_manifest,
            "emergencySha256": emergency["backupSha256"],
            "rollbackSucceeded": None,
        }
    except Exception as ex:
        rollback_succeeded = None
        target_hash = None
        try:
            if project.exists():
                target_hash = sha256_file(project)
        except Exception:
            target_hash = None
        if target_hash is not None and hmac.compare_digest(
            target_hash,
            emergency["backupSha256"],
        ):
            rollback_succeeded = True
        elif target_hash is not None and hmac.compare_digest(
            target_hash,
            verified["backupSha256"],
        ):
            try:
                rollback_succeeded = _rollback_from_emergency(
                    project,
                    emergency,
                    verified["backupSha256"],
                    quiescence_check,
                    checked_replace,
                )
            except Exception:
                rollback_succeeded = False
        elif target_hash is not None:
            # Unknown content may be a concurrent user save.  Never overwrite it.
            rollback_succeeded = False
        raise RestoreError(
            "Atomic project restore failed: %s" % ex,
            emergency_manifest=emergency_manifest,
            rollback_succeeded=rollback_succeeded,
            cause=ex,
        ) from ex
    finally:
        try:
            restore_temp.unlink()
        except FileNotFoundError:
            pass


def restore_with_policy(
    policy,
    project_path,
    manifest_path,
    emergency_root,
    dirty_policy,
    *,
    challenge_token=None,
    signing_key=None,
    operation_id=None,
    now=None,
    checked_replace=None,
    quiescence_check=None,
):
    authorization = authorize_restore(
        policy,
        project_path,
        manifest_path,
        dirty_policy,
        challenge_token=challenge_token,
        signing_key=signing_key,
        now=now,
    )
    restored = atomic_restore(
        project_path,
        manifest_path,
        emergency_root,
        operation_id=operation_id,
        now=now,
        checked_replace=checked_replace,
        expected_current_sha256=authorization["currentSha256"],
        quiescence_check=quiescence_check,
    )
    restored["authorization"] = authorization
    return restored


def _audit_text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        return value
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError):
        return str(type(value).__name__)


def redact_sensitive_text(value):
    text = _audit_text(value)
    redacted = PEM_PATTERN.sub("[REDACTED PEM]", text)
    redacted = BEARER_PATTERN.sub(
        lambda match: "%s [REDACTED]" % match.group(1),
        redacted,
    )
    redacted = URI_USERINFO_PATTERN.sub(
        lambda match: "%s[REDACTED]@" % match.group(1),
        redacted,
    )
    redacted = INLINE_SECRET_PATTERN.sub(
        lambda match: "%s=[REDACTED]" % match.group(1),
        redacted,
    )
    return text, redacted


def source_summary(value):
    text = _audit_text(value)
    return {
        "sha256": sha256_bytes(text.encode("utf-8")),
        "characterCount": len(text),
        "lineCount": 0 if not text else text.count("\n") + 1,
    }


def text_summary(value):
    text, redacted = redact_sensitive_text(value)
    return {
        # Hash the redacted representation so low-entropy credentials are not
        # exposed to an offline dictionary attack through the audit record.
        "sha256": sha256_bytes(redacted.encode("utf-8")),
        "characterCount": len(text),
        "redacted": redacted != text,
    }


def diagnostic_summary(value, limit=256, include_preview=True):
    text, redacted = redact_sensitive_text(value)
    result = {
        "sha256": sha256_bytes(redacted.encode("utf-8")),
        "characterCount": len(text),
        "redacted": redacted != text,
        "truncated": len(text) > limit,
    }
    if include_preview:
        result["preview"] = redacted[:limit]
    return result


def sanitize_audit(value, diagnostic_text_limit=256, _diagnostic=False):
    """Return an allow-safe audit value without source bodies or secret fields."""
    if isinstance(value, dict):
        diagnostic = _diagnostic or bool(
            DIAGNOSTIC_MARKERS.intersection(str(key).lower() for key in value)
        )
        result = {}
        for key, item in value.items():
            key_text = str(key)
            key_lower = key_text.lower()
            key_compact = re.sub(r"[_-]", "", key_lower)
            if SECRET_FIELD_PATTERN.search(key_text):
                continue
            if key_compact in SOURCE_FIELDS:
                result[key_text + "Summary"] = source_summary(item)
                continue
            if diagnostic and key_compact in (
                "text",
                "message",
                "rawtext",
                "diagnostictext",
                "originaltext",
            ):
                result[key_text + "Summary"] = diagnostic_summary(
                    item,
                    limit=diagnostic_text_limit,
                )
                continue
            if isinstance(item, (str, bytes, Path)):
                text = str(item) if isinstance(item, Path) else _audit_text(item)
                original, redacted = redact_sensitive_text(text)
                if key_compact in ALLOW_SAFE_STRING_FIELDS:
                    result[key_text] = redacted
                else:
                    result[key_text + "Summary"] = text_summary(original)
                continue
            if (
                key_compact in ALLOW_SAFE_STRING_LIST_FIELDS
                and isinstance(item, (list, tuple))
            ):
                result[key_text] = [
                    redact_sensitive_text(entry)[1]
                    for entry in item
                    if isinstance(entry, (str, bytes))
                ]
                continue
            result[key_text] = sanitize_audit(
                item,
                diagnostic_text_limit=diagnostic_text_limit,
                _diagnostic=(diagnostic or key_compact == "diagnostics"),
            )
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value:
            if isinstance(item, (str, bytes)):
                summary = (
                    diagnostic_summary(
                        item,
                        limit=diagnostic_text_limit,
                        include_preview=False,
                    )
                    if _diagnostic
                    else text_summary(item)
                )
                result.append(summary)
            else:
                result.append(
                    sanitize_audit(
                        item,
                        diagnostic_text_limit=diagnostic_text_limit,
                        _diagnostic=_diagnostic,
                    )
                )
        return result
    if isinstance(value, Path):
        return text_summary(str(value))
    if isinstance(value, (str, bytes)):
        return text_summary(value)
    return value


def write_audit_record(path, value, diagnostic_text_limit=256):
    """Write one sanitized, immutable audit record."""
    destination = canonical_path(path, must_exist=False)
    destination.parent.mkdir(parents=True, exist_ok=True)
    sanitized = sanitize_audit(
        value,
        diagnostic_text_limit=diagnostic_text_limit,
    )
    temporary = destination.parent / (
        ".%s.tmp-%s" % (destination.name, uuid.uuid4().hex)
    )
    try:
        content = (
            json.dumps(
                sanitized,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
        _write_bytes_fsynced(temporary, content, exclusive=True)
        try:
            # Hard-link publication is atomic and refuses an existing target.
            os.link(temporary, destination)
        except FileExistsError:
            raise FileExistsError(
                "Audit record already exists: %s" % destination
            )
        except OSError:
            # Filesystems without hard-link support still get O_EXCL semantics.
            descriptor = os.open(
                str(destination),
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
            except Exception:
                try:
                    destination.unlink()
                except FileNotFoundError:
                    pass
                raise
        _fsync_directory(destination.parent)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    return sanitized
