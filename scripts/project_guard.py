#!/usr/bin/env python3
"""External orchestration for guarded CODESYS backup and file recovery.

The module runs only under CPython.  It coordinates the bridge request-state
protocol with :mod:`project_store`; it never executes inside the IDE.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid

try:
    import msvcrt
except ImportError:  # pragma: no cover - exercised only on non-Windows hosts.
    msvcrt = None
    import fcntl


HERE = Path(__file__).resolve().parent


def _load_local(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


project_store = _load_local("codesys_project_store_guard", HERE / "project_store.py")
bridge_cli = _load_local(
    "codesys_bridge_cli_guard",
    HERE / "bridge" / "bridge_cli.py",
)
codesys_project = _load_local(
    "codesys_project_lifecycle_guard",
    HERE / "codesys_project.py",
)


TERMINAL_STATES = {"completed", "failed", "expired"}
MUTATING_COMMANDS = {
    "apply_st_change",
    "apply_data_change",
    "add_method",
    "build_project",
    "close_project",
    "exit_ide",
    "save_project",
}
READ_ONLY_COMMANDS = {
    "probe_capabilities",
    "project_state",
    "read_device_tree",
    "reference_analysis",
}
POLICY_SCHEMA_VERSION = 1
MAINTENANCE_LEASE_SCHEMA_VERSION = 1
MAINTENANCE_LEASE_TTL_SECONDS = 1800.0
MAINTENANCE_LEASE_MAX_TTL_SECONDS = 3600.0
MAINTENANCE_LEASE_HARD_LIFETIME_SECONDS = 7200.0
HELD_FILE_LOCKS = set()
HELD_FILE_LOCKS_GUARD = threading.Lock()
OPERATION_ID_PATTERN = re.compile(
    r"\A[a-z0-9](?:[a-z0-9._-]{0,126}[a-z0-9_-])?\Z"
)


class ProjectGuardError(RuntimeError):
    pass


class PendingMutationError(ProjectGuardError):
    pass


class BridgeResultUnknownError(ProjectGuardError):
    pass


class RestoreGateError(ProjectGuardError):
    pass


def default_state_root():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Codex" / "codesysskill"
    return Path.home() / ".codex" / "codesysskill"


def _json_bytes(value):
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _write_json_atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / (".%s.tmp-%s" % (path.name, uuid.uuid4().hex))
    try:
        with open(temporary, "xb") as stream:
            stream.write(_json_bytes(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _write_json_exclusive(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(_json_bytes(value))
        stream.flush()
        os.fsync(stream.fileno())


def _read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _external_root(project, root):
    return project_store.validate_backup_root(project, root)


def _validate_operation_id(value):
    if not isinstance(value, str):
        raise ValueError("operation_id must be a string")
    if not OPERATION_ID_PATTERN.match(value):
        raise ValueError(
            "operation_id must be 1-128 lowercase opaque ASCII characters, "
            "start with a letter/number, use only '.', '_', '-', and not end in '.'"
        )
    return value


def _operation_layout(project, state_root, operation_id):
    project = project_store.canonical_project_path(project)
    state_root = _external_root(project, state_root)
    operation_id = _validate_operation_id(operation_id)
    fingerprint = project_store.project_fingerprint(project)
    return {
        "root": state_root,
        "fingerprint": fingerprint,
        "lock": state_root / "locks" / (fingerprint + ".lock"),
        "journal": (
            state_root
            / "operations"
            / fingerprint
            / operation_id
            / "journal.json"
        ),
        "audit": state_root / "audit" / fingerprint / (operation_id + ".json"),
        "policy": state_root / "policy.json",
        "challengeKey": state_root / "challenge.key",
        "challenges": state_root / "challenges",
    }


class FileLock:
    def __init__(self, path, project, operation_id):
        self.path = Path(path)
        self.project = str(project)
        self.operation_id = operation_id
        self.token = uuid.uuid4().hex
        self._stream = None
        self._lock_identity = os.path.normcase(str(self.path.resolve()))
        self.acquired = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with HELD_FILE_LOCKS_GUARD:
            if self._lock_identity in HELD_FILE_LOCKS:
                raise ProjectGuardError(
                    "Another external operation holds the project lock: %s"
                    % self.path
                )
            HELD_FILE_LOCKS.add(self._lock_identity)
        try:
            stream = open(self.path, "a+b")
        except Exception:
            with HELD_FILE_LOCKS_GUARD:
                HELD_FILE_LOCKS.discard(self._lock_identity)
            raise
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            if msvcrt is not None:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover - Windows is the supported runtime.
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as ex:
            stream.close()
            with HELD_FILE_LOCKS_GUARD:
                HELD_FILE_LOCKS.discard(self._lock_identity)
            raise ProjectGuardError(
                "Another external operation holds the project lock: %s" % self.path
            ) from ex
        value = {
            "schemaVersion": 1,
            "token": self.token,
            "pid": os.getpid(),
            "projectPath": self.project,
            "operationId": self.operation_id,
            "createdAtUnix": time.time(),
            "status": "held",
        }
        try:
            stream.seek(0)
            stream.truncate()
            stream.write(_json_bytes(value))
            stream.flush()
            os.fsync(stream.fileno())
        except Exception:
            stream.seek(0)
            if msvcrt is not None:
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            stream.close()
            with HELD_FILE_LOCKS_GUARD:
                HELD_FILE_LOCKS.discard(self._lock_identity)
            raise
        self._stream = stream
        self.acquired = True
        return self

    def __exit__(self, _type, _value, _traceback):
        if not self.acquired:
            return
        stream = self._stream
        try:
            if stream is not None:
                released = {
                    "schemaVersion": 1,
                    "token": self.token,
                    "pid": os.getpid(),
                    "projectPath": self.project,
                    "operationId": self.operation_id,
                    "releasedAtUnix": time.time(),
                    "status": "released",
                }
                stream.seek(0)
                stream.truncate()
                stream.write(_json_bytes(released))
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            try:
                if stream is not None:
                    stream.seek(0)
                    if msvcrt is not None:
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:  # pragma: no cover
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            finally:
                if stream is not None:
                    stream.close()
                self._stream = None
                self.acquired = False
                with HELD_FILE_LOCKS_GUARD:
                    HELD_FILE_LOCKS.discard(self._lock_identity)


class BridgeMaintenanceLease:
    """Project-local capability lease enforced by the IDE Dispatcher.

    An OS byte-range/flock lock serializes guard processes independently of
    their chosen external state roots.  The JSON capability remains readable
    by the IDE while the OS lock is held and expires after a crash.
    """

    def __init__(
        self,
        bridge_directory,
        project,
        operation_id,
        ready=None,
        ttl_seconds=MAINTENANCE_LEASE_TTL_SECONDS,
    ):
        self.bridge_directory = Path(bridge_directory).resolve()
        self.project = project_store.canonical_project_path(project)
        expected_bridge_directory = (self.project.parent / ".codesys-bridge").resolve()
        if self.bridge_directory != expected_bridge_directory:
            raise ProjectGuardError(
                "Bridge maintenance lease must use the target project's .codesys-bridge"
            )
        self.operation_id = _validate_operation_id(operation_id)
        self.ready = dict(ready or {})
        self.ttl_seconds = float(ttl_seconds)
        if (
            not math.isfinite(self.ttl_seconds)
            or self.ttl_seconds <= 0
            or self.ttl_seconds > MAINTENANCE_LEASE_MAX_TTL_SECONDS
        ):
            raise ValueError(
                "maintenance lease ttl must be greater than 0 and at most 3600"
            )
        self.path = self.bridge_directory / "maintenance.json"
        self.lock_path = self.bridge_directory / "maintenance.lock"
        self.token = uuid.uuid4().hex
        self.token_hash = hashlib.sha256(self.token.encode("utf-8")).hexdigest()
        self.created_at = time.time()
        self.hard_expires_at = (
            self.created_at + MAINTENANCE_LEASE_HARD_LIFETIME_SECONDS
        )
        self._lock_stream = None
        self._state_guard = threading.RLock()
        self._heartbeat_stop = threading.Event()
        self._heartbeat_thread = None
        self._heartbeat_error = None
        self.acquired = False

    def _acquire_os_lock(self):
        self.bridge_directory.mkdir(parents=True, exist_ok=True)
        stream = open(self.lock_path, "a+b")
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
            os.fsync(stream.fileno())
        stream.seek(0)
        try:
            if msvcrt is not None:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover - Windows is the supported runtime.
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as ex:
            stream.close()
            raise ProjectGuardError(
                "Another project_guard process owns the bridge maintenance lease"
            ) from ex
        self._lock_stream = stream

    def _release_os_lock(self):
        stream = self._lock_stream
        self._lock_stream = None
        if stream is None:
            return
        try:
            stream.seek(0)
            if msvcrt is not None:
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover - Windows is the supported runtime.
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()

    def _value(self, now=None):
        now = time.time() if now is None else float(now)
        if now >= self.hard_expires_at:
            raise ProjectGuardError("Bridge maintenance lease reached its hard expiry")
        ready_project = self.ready.get("projectPath")
        if ready_project is not None:
            ready_project = project_store.canonical_project_path(ready_project)
            if project_store.normalized_path_identity(ready_project) != project_store.normalized_path_identity(self.project):
                raise ProjectGuardError("Maintenance lease ready project mismatch")
        return {
            "schemaVersion": MAINTENANCE_LEASE_SCHEMA_VERSION,
            "projectPath": str(self.project),
            "projectFingerprint": project_store.project_fingerprint(self.project),
            "operationId": self.operation_id,
            "ownerProcessPid": os.getpid(),
            "sessionId": self.ready.get("sessionId"),
            "codesysPid": self.ready.get("codesysPid"),
            "tokenSha256": self.token_hash,
            "createdAtUnix": self.created_at,
            "updatedAtUnix": now,
            "expiresAtUnix": min(now + self.ttl_seconds, self.hard_expires_at),
            "hardExpiresAtUnix": self.hard_expires_at,
        }

    def acquire(self):
        self._acquire_os_lock()
        try:
            if self.path.exists():
                existing = _read_json(self.path, {}) or {}
                if existing.get("schemaVersion") != MAINTENANCE_LEASE_SCHEMA_VERSION:
                    raise ProjectGuardError(
                        "Existing bridge maintenance lease has an invalid schema"
                    )
                try:
                    _validate_operation_id(existing.get("operationId"))
                except ValueError as ex:
                    raise ProjectGuardError(
                        "Existing bridge maintenance lease operationId is invalid"
                    ) from ex
                existing_project = project_store.canonical_project_path(
                    existing.get("projectPath"), must_exist=True
                )
                if project_store.normalized_path_identity(existing_project) != project_store.normalized_path_identity(self.project):
                    raise ProjectGuardError(
                        "Existing bridge maintenance lease belongs to another project"
                    )
                try:
                    created_at = float(existing.get("createdAtUnix"))
                    updated_at = float(existing.get("updatedAtUnix"))
                    expires_at = float(existing.get("expiresAtUnix"))
                    hard_expires_at = float(existing.get("hardExpiresAtUnix"))
                except (TypeError, ValueError, OverflowError) as ex:
                    raise ProjectGuardError(
                        "Existing bridge maintenance lease time fields are invalid"
                    ) from ex
                if not all(
                    math.isfinite(value)
                    for value in (
                        created_at,
                        updated_at,
                        expires_at,
                        hard_expires_at,
                    )
                ):
                    raise ProjectGuardError(
                        "Existing bridge maintenance lease time is not finite"
                    )
                current_time = time.time()
                if (
                    created_at > updated_at
                    or created_at > current_time + 60.0
                    or updated_at > current_time + 60.0
                    or expires_at <= updated_at
                    or expires_at - updated_at
                    > MAINTENANCE_LEASE_MAX_TTL_SECONDS
                    or hard_expires_at <= created_at
                    or hard_expires_at - created_at
                    > MAINTENANCE_LEASE_HARD_LIFETIME_SECONDS
                    or expires_at > hard_expires_at
                ):
                    raise ProjectGuardError(
                        "Existing bridge maintenance lease lifetime is invalid"
                    )
                if current_time < expires_at:
                    raise ProjectGuardError(
                        "An unexpired bridge maintenance lease already exists"
                    )
                self.path.unlink()
            descriptor = os.open(
                str(self.path),
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(_json_bytes(self._value()))
                stream.flush()
                os.fsync(stream.fileno())
            self.acquired = True
            self.assert_owned()
            self._validate_ready_state()
            self.start_heartbeat(
                interval_seconds=min(10.0, self.ttl_seconds / 3.0)
            )
            return self
        except Exception as acquire_error:
            self._heartbeat_stop.set()
            thread = self._heartbeat_thread
            if thread is not None:
                thread.join(timeout=5.0)
                if thread.is_alive():
                    # Retain the OS lock so a late old heartbeat can never
                    # overwrite a new owner's lease (ABA).
                    raise ProjectGuardError(
                        "Maintenance lease acquire failed and heartbeat did not stop"
                    ) from acquire_error
            self._heartbeat_thread = None
            cleanup_error = None
            try:
                self._remove_owned_lease()
            except Exception as ex:
                cleanup_error = ex
            finally:
                self.acquired = False
                self._release_os_lock()
            if cleanup_error is not None:
                raise ProjectGuardError(
                    "Maintenance lease acquire failed and cleanup could not remove "
                    "its lease: %s" % cleanup_error
                ) from acquire_error
            raise

    def assert_owned(self):
        with self._state_guard:
            current = _read_json(self.path, {}) or {}
            if current.get("tokenSha256") != self.token_hash:
                raise ProjectGuardError("Bridge maintenance lease ownership changed")
            if current.get("operationId") != self.operation_id:
                raise ProjectGuardError("Bridge maintenance lease operation changed")
            try:
                current_project = project_store.canonical_project_path(
                    current.get("projectPath"),
                    must_exist=True,
                )
            except Exception as ex:
                raise ProjectGuardError(
                    "Bridge maintenance lease project is invalid"
                ) from ex
            if project_store.normalized_path_identity(
                current_project
            ) != project_store.normalized_path_identity(self.project):
                raise ProjectGuardError("Bridge maintenance lease project changed")
            try:
                created_at = float(current.get("createdAtUnix"))
                updated_at = float(current.get("updatedAtUnix"))
                expires_at = float(current.get("expiresAtUnix"))
                hard_expires_at = float(current.get("hardExpiresAtUnix"))
            except (TypeError, ValueError, OverflowError) as ex:
                raise ProjectGuardError(
                    "Bridge maintenance lease time fields are invalid"
                ) from ex
            if not all(
                math.isfinite(value)
                for value in (
                    created_at,
                    updated_at,
                    expires_at,
                    hard_expires_at,
                )
            ):
                raise ProjectGuardError(
                    "Bridge maintenance lease time is not finite"
                )
            current_time = time.time()
            if (
                created_at > updated_at
                or created_at > current_time + 60.0
                or updated_at > current_time + 60.0
                or expires_at <= updated_at
                or expires_at - updated_at
                > MAINTENANCE_LEASE_MAX_TTL_SECONDS
                or hard_expires_at <= created_at
                or hard_expires_at - created_at
                > MAINTENANCE_LEASE_HARD_LIFETIME_SECONDS
                or expires_at > hard_expires_at
            ):
                raise ProjectGuardError(
                    "Bridge maintenance lease lifetime is invalid"
                )
            if current_time >= expires_at:
                raise ProjectGuardError("Bridge maintenance lease expired")
            if current_time >= hard_expires_at:
                raise ProjectGuardError("Bridge maintenance lease hard expiry reached")
            return current

    def _ready_identity_matches(self, ready):
        ready = dict(ready or {})
        for name in ("sessionId", "codesysPid"):
            if ready.get(name) != self.ready.get(name):
                return False
        left = ready.get("projectPath")
        right = self.ready.get("projectPath")
        if left is None or right is None:
            return left is None and right is None
        try:
            return (
                project_store.normalized_path_identity(left)
                == project_store.normalized_path_identity(right)
            )
        except Exception:
            return False

    def _validate_ready_state(self):
        ready_path = self.bridge_directory / "ready.json"
        current = _read_json(ready_path, {}) or {}
        if self.ready.get("sessionId"):
            if current.get("status") != "running":
                raise ProjectGuardError(
                    "Bridge stopped while an online maintenance lease was active"
                )
            if not self._ready_identity_matches(current):
                raise ProjectGuardError(
                    "Bridge owner changed while maintenance lease was active"
                )
            return current
        if current.get("status") == "running":
            try:
                live = bridge_cli.process_is_alive(int(current.get("codesysPid")))
            except Exception:
                live = True
            if live:
                raise ProjectGuardError(
                    "A bridge started while an offline restore lease was active"
                )
        return current

    def refresh(self, ready=None):
        with self._state_guard:
            if not self.acquired:
                raise ProjectGuardError("Bridge maintenance lease is not acquired")
            self.assert_owned()
            if ready is not None and not self._ready_identity_matches(ready):
                raise ProjectGuardError(
                    "Bridge maintenance lease identity cannot be rebound"
                )
            self._validate_ready_state()
            _write_json_atomic(self.path, self._value())
            return self.assert_owned()

    def transition_offline(self, expected_ready):
        with self._state_guard:
            if not self.acquired or not self._ready_identity_matches(expected_ready):
                raise ProjectGuardError(
                    "Only the current online lease owner can transition offline"
                )
            if self._heartbeat_thread is not None:
                raise ProjectGuardError(
                    "Maintenance heartbeat must stop before transitioning offline"
                )
            self.assert_owned()
            current = _read_json(self.bridge_directory / "ready.json", {}) or {}
            if current.get("status") == "running":
                raise ProjectGuardError(
                    "Bridge is still running; lease cannot transition offline"
                )
            for name in ("sessionId", "codesysPid"):
                if current.get(name) != self.ready.get(name):
                    raise ProjectGuardError(
                        "Stopped bridge identity changed before offline transition"
                    )
            self.assert_owned()
            previous_ready = self.ready
            self.ready = {}
            try:
                _write_json_atomic(self.path, self._value())
                return self.assert_owned()
            except Exception:
                self.ready = previous_ready
                raise

    def _heartbeat_loop(self, interval_seconds):
        while not self._heartbeat_stop.wait(interval_seconds):
            try:
                self.refresh()
            except Exception as ex:
                self._heartbeat_error = ex
                return

    def start_heartbeat(self, interval_seconds=None):
        if interval_seconds is None:
            interval_seconds = min(10.0, self.ttl_seconds / 3.0)
        interval_seconds = float(interval_seconds)
        if (
            not math.isfinite(interval_seconds)
            or interval_seconds <= 0
            or interval_seconds >= self.ttl_seconds
        ):
            raise ValueError("maintenance heartbeat interval is invalid")
        if self._heartbeat_thread is not None:
            return
        if self._heartbeat_error is not None:
            raise ProjectGuardError(
                "A failed maintenance heartbeat cannot be restarted"
            )
        self._heartbeat_stop.clear()
        thread = threading.Thread(
            target=self._heartbeat_loop,
            args=(interval_seconds,),
            name="codesys-maintenance-%s" % self.operation_id,
            daemon=True,
        )
        self._heartbeat_thread = thread
        try:
            thread.start()
        except Exception:
            self._heartbeat_thread = None
            raise

    def ensure_held(self):
        if self._heartbeat_error is not None:
            raise ProjectGuardError(
                "Bridge maintenance lease heartbeat failed: %s"
                % self._heartbeat_error
            ) from self._heartbeat_error
        return self.assert_owned()

    def stop_heartbeat(self):
        thread = self._heartbeat_thread
        self._heartbeat_stop.set()
        if thread is threading.current_thread():
            raise ProjectGuardError(
                "Heartbeat thread cannot release its own maintenance lease"
            )
        if thread is not None:
            thread.join(timeout=5.0)
            if thread.is_alive():
                raise ProjectGuardError(
                    "Bridge maintenance lease heartbeat did not stop"
                )
        self._heartbeat_thread = None

    def _remove_owned_lease(self):
        current = _read_json(self.path, {}) or {}
        if (
            current.get("tokenSha256") == self.token_hash
            and current.get("operationId") == self.operation_id
        ):
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass

    def release(self):
        # Never release the OS lock while an old heartbeat might still write;
        # that would permit an ABA overwrite of a new owner's lease.
        self.stop_heartbeat()
        remove_error = None
        try:
            with self._state_guard:
                if self.acquired:
                    try:
                        self._remove_owned_lease()
                    except Exception as ex:
                        remove_error = ex
                self.acquired = False
        finally:
            self._release_os_lock()
        if remove_error is not None:
            raise ProjectGuardError(
                "Maintenance lease stopped but its JSON could not be removed: %s"
                % remove_error
            ) from remove_error

    def __enter__(self):
        return self.acquire()

    def __exit__(self, _type, _value, _traceback):
        self.release()


def _new_operation_id(prefix):
    return "%s-%s" % (prefix, uuid.uuid4().hex)


def _journal(path, **fields):
    value = _read_json(path, {}) or {}
    value.setdefault("schemaVersion", 1)
    value.update(fields)
    value["updatedAtUnix"] = time.time()
    _write_json_atomic(path, value)
    return value


def _command_is_mutating(command, args=None):
    if command in ("st_objects", "data_objects"):
        return (args or {}).get("operation") not in {"list", "read"}
    return command not in READ_ONLY_COMMANDS


def find_pending_mutations(bridge_directory):
    bridge_directory = Path(bridge_directory)
    pending = {}
    inbox = bridge_directory / "inbox"
    outbox = bridge_directory / "outbox"
    for pattern in ("*.request.json", "*.request.json.processing"):
        for path in inbox.glob(pattern):
            request = {}
            try:
                request = _read_json(path, {}) or {}
                command = request.get("command")
                mutating = _command_is_mutating(command, request.get("args"))
            except Exception:
                command = None
                mutating = True
            if mutating:
                request_id = request.get("id")
                request_id = request_id or path.name.split(".", 1)[0]
                pending[request_id] = {
                    "requestId": request_id,
                    "status": "processing" if path.name.endswith(".processing") else "queued",
                    "operation": command,
                    "path": str(path),
                }
    for path in outbox.glob("*.status.json"):
        try:
            state = _read_json(path, {}) or {}
        except Exception:
            state = {}
        status = state.get("status")
        command = state.get("operation")
        if status in TERMINAL_STATES:
            continue
        if status == "unknown_after_timeout" or _command_is_mutating(command):
            request_id = state.get("requestId") or path.name.split(".", 1)[0]
            pending[request_id] = {
                "requestId": request_id,
                "status": status or "unknown",
                "operation": command,
                "path": str(path),
            }
    return sorted(pending.values(), key=lambda row: row["requestId"])


def require_no_pending_mutations(bridge_directory):
    pending = find_pending_mutations(bridge_directory)
    if pending:
        raise PendingMutationError(
            "Unfinished mutating bridge requests exist: %s"
            % ", ".join(
                "%s:%s" % (row["requestId"], row["status"])
                for row in pending
            )
        )


def require_running_exact(project, bridge_directory, codesys_pid, bridge=bridge_cli):
    project = project_store.canonical_project_path(project)
    ready = bridge.require_running(Path(bridge_directory), codesys_pid)
    ready_project = project_store.canonical_project_path(ready.get("projectPath"))
    if project_store.normalized_path_identity(project) != project_store.normalized_path_identity(ready_project):
        raise ProjectGuardError("Bridge belongs to a different project file")
    if int(ready.get("codesysPid") or -1) != int(codesys_pid):
        raise ProjectGuardError("Bridge belongs to a different CODESYS PID")
    if not ready.get("sessionId"):
        raise ProjectGuardError("Bridge sessionId is missing")
    return ready


def _response_identity(response, ready, project):
    project = project_store.canonical_project_path(project)
    response_project = project_store.canonical_project_path(response.get("projectPath"))
    if project_store.normalized_path_identity(response_project) != project_store.normalized_path_identity(project):
        raise ProjectGuardError("Bridge response belongs to a different project")
    if int(response.get("codesysPid") or -1) != int(ready.get("codesysPid")):
        raise ProjectGuardError("Bridge response PID mismatch")
    if response.get("sessionId") != ready.get("sessionId"):
        raise ProjectGuardError("Bridge response session mismatch")


def _require_terminal_success(response, ready, project, operation):
    _response_identity(response, ready, project)
    status = response.get("status")
    if status == "unknown_after_timeout":
        raise BridgeResultUnknownError(
            "%s result is unknown; query requestId %s"
            % (operation, response.get("requestId") or response.get("id"))
        )
    if status != "completed" or not response.get("ok"):
        raise ProjectGuardError(
            "%s did not complete successfully: %s"
            % (operation, response.get("error") or status)
        )
    return response


def _submit_state(project, bridge_directory, codesys_pid, ready, bridge):
    response = bridge.submit(
        Path(bridge_directory),
        "project_state",
        {},
        10.0,
        codesys_pid,
    )
    _require_terminal_success(response, ready, project, "project_state")
    result = response.get("result") or {}
    result_project = project_store.canonical_project_path(result.get("projectPath"))
    if project_store.normalized_path_identity(result_project) != project_store.normalized_path_identity(project):
        raise ProjectGuardError("project_state returned a different project")
    if "dirty" not in result:
        raise ProjectGuardError("project_state did not return dirty state")
    return response


def _request_id(response):
    return response.get("requestId") or response.get("id")


def _ack_terminal(bridge, bridge_directory, responses):
    errors = []
    for response in responses:
        if response.get("status") not in TERMINAL_STATES:
            continue
        request_id = _request_id(response)
        if not request_id:
            continue
        try:
            bridge.query_request(Path(bridge_directory), request_id, acknowledge=True)
        except Exception as ex:
            errors.append({"requestId": request_id, "error": str(ex)})
    return errors


def backup_project(
    project,
    backup_root,
    state_root,
    bridge_directory,
    codesys_pid,
    *,
    dirty_policy="abort",
    operation_id=None,
    bridge=bridge_cli,
):
    if dirty_policy not in {"abort", "save"}:
        raise ValueError("dirty_policy must be abort or save")
    project = project_store.canonical_project_path(project)
    backup_root = _external_root(project, backup_root)
    operation_id = operation_id or _new_operation_id("backup")
    layout = _operation_layout(project, state_root, operation_id)
    responses = []
    audit_written = False
    lease = None
    with FileLock(layout["lock"], project, operation_id):
        _journal(
            layout["journal"],
            status="started",
            operation="backup",
            operationId=operation_id,
            projectPath=str(project),
            maintenanceLeaseRequired=True,
        )
        try:
            ready = require_running_exact(
                project,
                bridge_directory,
                codesys_pid,
                bridge,
            )
            lease = BridgeMaintenanceLease(
                bridge_directory,
                project,
                operation_id,
                ready=ready,
            ).acquire()
            _journal(
                layout["journal"],
                maintenanceLeaseEnforced=True,
                maintenanceLeasePath=str(lease.path),
            )
            require_no_pending_mutations(bridge_directory)
            before = _submit_state(
                project,
                bridge_directory,
                codesys_pid,
                ready,
                bridge,
            )
            responses.append(before)
            dirty_before = bool((before.get("result") or {}).get("dirty"))
            save_response = None
            if dirty_before:
                if dirty_policy == "abort":
                    raise ProjectGuardError(
                        "Project is dirty; select dirty-policy save or stop"
                    )
                save_response = bridge.submit(
                    Path(bridge_directory),
                    "save_project",
                    {},
                    30.0,
                    codesys_pid,
                    idempotency_key="backup:%s:save" % operation_id,
                    maintenance_token=lease.token,
                    maintenance_operation_id=operation_id,
                )
                responses.append(save_response)
                _require_terminal_success(
                    save_response,
                    ready,
                    project,
                    "save_project",
                )
            after = _submit_state(
                project,
                bridge_directory,
                codesys_pid,
                ready,
                bridge,
            )
            responses.append(after)
            after_result = after.get("result") or {}
            if bool(after_result.get("dirty")):
                raise ProjectGuardError("Project remains dirty after backup preflight")
            primary_request = save_response or after
            compiler_version = after_result.get("compilerVersion")
            lease.refresh(ready)
            post_copy_holder = {}

            def verify_before_publish(_source, _temporary, manifest, _attempt):
                lease.ensure_held()
                post_copy = _submit_state(
                    project,
                    bridge_directory,
                    codesys_pid,
                    ready,
                    bridge,
                )
                responses.append(post_copy)
                post_copy_result = post_copy.get("result") or {}
                if bool(post_copy_result.get("dirty")):
                    raise ProjectGuardError(
                        "Project became dirty while the backup was being copied"
                    )
                if not project_store.constant_text_equal(
                    project_store.sha256_file(project),
                    manifest["sourceSha256"],
                ):
                    raise ProjectGuardError(
                        "Project file changed before backup publication"
                    )
                lease.ensure_held()
                post_copy_holder["result"] = post_copy_result

            backup = project_store.create_backup(
                project,
                backup_root,
                operation="backup",
                operation_id=operation_id,
                request_id=_request_id(primary_request),
                codesys_version=(ready.get("codesysVersion") or compiler_version),
                scripting_version=ready.get("scriptingVersion"),
                compiler_version=compiler_version,
                codesys_pid=ready.get("codesysPid"),
                session_id=ready.get("sessionId"),
                dirty_before=dirty_before,
                dirty_policy=dirty_policy,
                dirty_after_save=bool(after_result.get("dirty")),
                dirty_after_copy=False,
                project_class="external_guard",
                pre_publish_hook=verify_before_publish,
            )
            lease.ensure_held()
            post_copy_result = post_copy_holder.get("result")
            if post_copy_result is None:
                raise ProjectGuardError("Backup pre-publication check did not run")
            request_ids = [_request_id(item) for item in responses]
            audit = {
                "operation": "backup",
                "operationId": operation_id,
                "projectFingerprint": layout["fingerprint"],
                "projectName": project.name,
                "backupId": backup["manifest"].get("backupId"),
                "backupPath": backup["backupPath"],
                "backupSha256": backup["backupSha256"],
                "dirtyBefore": dirty_before,
                "dirtyAfter": bool(post_copy_result.get("dirty")),
                "requestIds": request_ids,
                "codesysPid": ready.get("codesysPid"),
                "sessionId": ready.get("sessionId"),
                "maintenanceLeaseEnforced": True,
                "status": "completed",
            }
            project_store.write_audit_record(layout["audit"], audit)
            audit_written = True
            _journal(
                layout["journal"],
                status="completed",
                backupManifest=backup["manifestPath"],
                backupSha256=backup["backupSha256"],
                requestIds=request_ids,
                auditPath=str(layout["audit"]),
            )
            ack_errors = _ack_terminal(bridge, bridge_directory, responses)
            backup["operationId"] = operation_id
            backup["requestIds"] = request_ids
            backup["auditPath"] = str(layout["audit"])
            backup["journalPath"] = str(layout["journal"])
            backup["ackErrors"] = ack_errors
            backup["maintenanceLeaseEnforced"] = True
            return backup
        except Exception as ex:
            _journal(
                layout["journal"],
                status="failed",
                error=str(ex),
                requestIds=[_request_id(item) for item in responses],
            )
            if not audit_written:
                try:
                    project_store.write_audit_record(
                        layout["audit"],
                        {
                            "operation": "backup",
                            "operationId": operation_id,
                            "projectFingerprint": layout["fingerprint"],
                            "projectName": project.name,
                            "status": "failed",
                            "error": str(ex),
                            "requestIds": [_request_id(item) for item in responses],
                        },
                    )
                    _ack_terminal(bridge, bridge_directory, responses)
                except Exception:
                    pass
            raise
        finally:
            if lease is not None:
                lease.release()


def _lexical_path_identity(value):
    """Normalize a path string without resolving or touching the filesystem."""
    return os.path.normcase(
        os.path.normpath(
            os.path.abspath(os.path.expanduser(os.fspath(value)))
        )
    )


def _trusted_policy_layout(project, policy_root=None):
    project = project_store.canonical_project_path(project)
    root = _external_root(
        project,
        default_state_root() if policy_root is None else policy_root,
    )
    return {
        "root": root,
        "policy": root / "policy.json",
        "lock": root / "locks" / "policy.lock",
    }


class PersistedPolicy:
    def __init__(
        self,
        test_projects=(),
        denied_projects=(),
        detached_sources=(),
    ):
        self.test_paths = tuple(str(path) for path in test_projects)
        self.denied_paths = tuple(str(path) for path in denied_projects)
        self.test_projects = {
            project_store.normalized_path_identity(path, must_exist=False)
            for path in self.test_paths
        }
        self.denied_projects = {
            project_store.normalized_path_identity(path, must_exist=False)
            for path in self.denied_paths
        }
        self.detached_sources = tuple(
            dict(record)
            for record in detached_sources
            if isinstance(record, dict)
        )

    def classify(self, project):
        identity = project_store.normalized_path_identity(project, must_exist=True)
        if identity in self.denied_projects:
            return "denied"
        if identity in self.test_projects:
            return "test"
        return "non_test"

    def detached_source_authorization(self, snapshot, project, expected_sha256):
        """Authorize lexically before resolving or reading a detached source."""
        project_identity = project_store.normalized_path_identity(project)
        snapshot_lexical = _lexical_path_identity(snapshot)
        expected_sha256 = str(expected_sha256 or "").lower()
        for record in self.detached_sources:
            try:
                record_source = _lexical_path_identity(record["sourcePath"])
                record_project = project_store.normalized_path_identity(
                    record["projectPath"],
                    must_exist=False,
                )
            except Exception:
                continue
            if (
                record_source == snapshot_lexical
                and record_project == project_identity
                and project_store.constant_text_equal(
                    record.get("sha256"),
                    expected_sha256,
                )
            ):
                return record
        raise project_store.RestoreAuthorizationError(
            "Detached snapshot is not registered for this exact test project and hash"
        )

    def require_detached_manifest_authorized(self, manifest):
        if manifest.get("operation") != "import_detached_backup":
            return None
        if manifest.get("sourceKind") != "detached_project_file":
            raise project_store.RestoreAuthorizationError(
                "Detached manifest sourceKind is not authorized"
            )
        detached_hash = str(
            manifest.get("detachedSourceSha256") or ""
        ).lower()
        hash_matches = [
            project_store.constant_text_equal(
                detached_hash,
                str(manifest.get(field) or "").lower(),
            )
            for field in ("sourceSha256", "backupSha256", "sha256")
        ]
        if not all(hash_matches):
            raise project_store.RestoreAuthorizationError(
                "Detached manifest source hash does not match its backup content hashes"
            )
        return self.detached_source_authorization(
            manifest.get("detachedSourcePath"),
            manifest.get("projectPath"),
            detached_hash,
        )


def _load_policy(policy_path):
    value = _read_json(
        policy_path,
        {
            "schemaVersion": POLICY_SCHEMA_VERSION,
            "testProjects": [],
            "deniedProjects": [],
            "detachedSources": [],
        },
    )
    if value.get("schemaVersion") != POLICY_SCHEMA_VERSION:
        raise ProjectGuardError("Unsupported policy schemaVersion")
    value.setdefault("testProjects", [])
    value.setdefault("deniedProjects", [])
    value.setdefault("detachedSources", [])
    for name in ("testProjects", "deniedProjects", "detachedSources"):
        if not isinstance(value.get(name), list):
            raise ProjectGuardError("Policy %s must be a list" % name)
    return value


def _policy_object(project, policy_root=None):
    policy_layout = _trusted_policy_layout(project, policy_root)
    value = _load_policy(policy_layout["policy"])
    return PersistedPolicy(
        value.get("testProjects") or (),
        value.get("deniedProjects") or (),
        value.get("detachedSources") or (),
    )


def update_project_policy(project, classification, *, _policy_root=None):
    if classification not in {"test", "denied"}:
        raise ValueError("classification must be test or denied")
    project = project_store.canonical_project_path(project)
    operation_id = _new_operation_id("policy")
    policy_layout = _trusted_policy_layout(project, _policy_root)
    with FileLock(policy_layout["lock"], project, operation_id):
        value = _load_policy(policy_layout["policy"])
        key = "testProjects" if classification == "test" else "deniedProjects"
        canonical = str(project)
        if canonical not in value[key]:
            value[key].append(canonical)
            value[key].sort(key=os.path.normcase)
        value["updatedAtUnix"] = time.time()
        _write_json_atomic(policy_layout["policy"], value)
    effective = _policy_object(project, _policy_root).classify(project)
    return {
        "ok": True,
        "projectPath": str(project),
        "registeredAs": classification,
        "effectiveClassification": effective,
        "policyPath": str(policy_layout["policy"]),
    }


def register_detached_source(
    snapshot,
    project,
    expected_sha256,
    *,
    _policy_root=None,
):
    """Explicitly authorize one pinned snapshot for one exact test project."""
    project = project_store.canonical_project_path(project)
    expected_sha256 = str(expected_sha256 or "").lower()
    if not re.match(r"\A[0-9a-f]{64}\Z", expected_sha256):
        raise ValueError("expected_sha256 must be a 64-character SHA-256 hex value")
    if Path(os.fspath(snapshot)).name != project.name:
        raise ValueError(
            "Detached snapshot filename must match the target project filename"
        )
    policy_layout = _trusted_policy_layout(project, _policy_root)
    operation_id = _new_operation_id("register-source")
    with FileLock(policy_layout["lock"], project, operation_id):
        value = _load_policy(policy_layout["policy"])
        policy = PersistedPolicy(
            value.get("testProjects") or (),
            value.get("deniedProjects") or (),
            value.get("detachedSources") or (),
        )
        if policy.classify(project) != "test":
            raise project_store.RestoreAuthorizationError(
                "Detached source registration requires an exact registered test project"
            )
        snapshot_lexical = _lexical_path_identity(snapshot)
        if snapshot_lexical in {
            _lexical_path_identity(path) for path in policy.denied_paths
        }:
            raise project_store.RestoreAuthorizationError(
                "Detached source is a denied project path"
            )
        source = project_store.canonical_project_path(snapshot)
        source_identity = project_store.normalized_path_identity(source)
        denied_alias = source_identity in policy.denied_projects
        for denied_path in policy.denied_paths:
            if not os.path.lexists(denied_path):
                continue
            try:
                if os.path.samefile(source, denied_path):
                    denied_alias = True
            except OSError as ex:
                raise project_store.RestoreAuthorizationError(
                    "Could not prove detached source is distinct from a denied "
                    "project path: %s" % ex
                )
        if denied_alias:
            raise project_store.RestoreAuthorizationError(
                "Detached source resolves to a denied project path"
            )
        if source.name != project.name:
            raise ValueError(
                "Resolved detached snapshot filename must match the target "
                "project filename"
            )
        if os.path.samefile(source, project):
            raise project_store.RestoreAuthorizationError(
                "Detached source must not be the live target project"
            )
        before = project_store.stat_fields(source)
        actual_hash = project_store.sha256_file(source)
        after = project_store.stat_fields(source)
        if not project_store.same_source_state(before, after):
            raise project_store.BackupConsistencyError(
                "Detached source changed while it was being registered"
            )
        if not project_store.constant_text_equal(actual_hash, expected_sha256):
            raise project_store.BackupVerificationError(
                "Detached source does not match expected_sha256"
            )
        record = {
            "sourcePath": str(source),
            "projectPath": str(project),
            "sha256": expected_sha256,
        }
        existing = None
        for item in value["detachedSources"]:
            if (
                _lexical_path_identity(item.get("sourcePath", ""))
                == _lexical_path_identity(source)
                and project_store.normalized_path_identity(
                    item.get("projectPath"),
                    must_exist=False,
                )
                == project_store.normalized_path_identity(project)
            ):
                existing = item
                break
        if existing is not None:
            if not project_store.constant_text_equal(
                existing.get("sha256"),
                expected_sha256,
            ):
                raise project_store.RestoreAuthorizationError(
                    "Detached source is already registered with a different hash"
                )
            status = "unchanged"
        else:
            value["detachedSources"].append(record)
            value["detachedSources"].sort(
                key=lambda item: (
                    os.path.normcase(item.get("projectPath", "")),
                    os.path.normcase(item.get("sourcePath", "")),
                )
            )
            value["updatedAtUnix"] = time.time()
            _write_json_atomic(policy_layout["policy"], value)
            status = "created"
    return {
        "ok": True,
        "status": status,
        "projectPath": str(project),
        "sourcePath": str(source),
        "sha256": expected_sha256,
        "policyPath": str(policy_layout["policy"]),
    }


def import_backup(
    snapshot,
    project,
    backup_root,
    state_root,
    *,
    expected_sha256,
    backup_id=None,
    operation_id=None,
    _policy_root=None,
):
    """Import a pinned detached snapshot for an explicitly registered test project."""
    project = project_store.canonical_project_path(project)
    operation_id = operation_id or _new_operation_id("import-backup")
    layout = _operation_layout(project, state_root, operation_id)
    imported = None
    with FileLock(layout["lock"], project, operation_id):
        _journal(
            layout["journal"],
            status="started",
            operation="import-backup",
            operationId=operation_id,
            projectPath=str(project),
            targetProjectModified=False,
            bridgeRequired=False,
        )
        try:
            policy = _policy_object(project, _policy_root)
            classification = policy.classify(project)
            if classification != "test":
                raise project_store.RestoreAuthorizationError(
                    "Detached backup import is allowed only for an exact registered test project"
                )
            source_authorization = policy.detached_source_authorization(
                snapshot,
                project,
                expected_sha256,
            )
            authorized_source = project_store.canonical_project_path(snapshot)
            if project_store.normalized_path_identity(
                authorized_source
            ) != project_store.normalized_path_identity(
                source_authorization.get("sourcePath"),
                must_exist=False,
            ):
                raise project_store.RestoreAuthorizationError(
                    "Detached snapshot now resolves to a different source"
                )
            imported = project_store.import_detached_backup(
                authorized_source,
                project,
                backup_root,
                expected_sha256=expected_sha256,
                backup_id=backup_id,
                operation_id=operation_id,
                project_class="test",
            )
            _journal(
                layout["journal"],
                status="backup_published_audit_pending",
                manifestPath=imported["manifestPath"],
                backupSha256=imported["backupSha256"],
                importStatus=imported.get("importStatus"),
                targetProjectModified=False,
            )
            audit = {
                "operation": "import-backup",
                "operationId": operation_id,
                "projectFingerprint": layout["fingerprint"],
                "projectName": project.name,
                "classification": classification,
                "backupId": imported["manifest"].get("backupId"),
                "backupManifest": imported["manifestPath"],
                "backupSha256": imported["backupSha256"],
                "sourceSha256": imported["manifest"].get(
                    "detachedSourceSha256"
                ),
                "importStatus": imported.get("importStatus"),
                "targetProjectModified": False,
                "bridgeRequired": False,
                "maintenanceLeaseEnforced": False,
                "status": "completed",
            }
            project_store.write_audit_record(layout["audit"], audit)
            _journal(
                layout["journal"],
                status="completed",
                manifestPath=imported["manifestPath"],
                backupSha256=imported["backupSha256"],
                importStatus=imported.get("importStatus"),
                auditPath=str(layout["audit"]),
                targetProjectModified=False,
            )
            imported.update(
                {
                    "operationId": operation_id,
                    "classification": classification,
                    "auditPath": str(layout["audit"]),
                    "journalPath": str(layout["journal"]),
                    "targetProjectModified": False,
                    "bridgeRequired": False,
                    "maintenanceLeaseEnforced": False,
                }
            )
            return imported
        except Exception as ex:
            if imported is not None:
                _journal(
                    layout["journal"],
                    status="backup_published_audit_failed",
                    error=str(ex),
                    manifestPath=imported.get("manifestPath"),
                    backupSha256=imported.get("backupSha256"),
                    importStatus=imported.get("importStatus"),
                    targetProjectModified=False,
                    recovery="Retry the same import; verified content is idempotent",
                )
            else:
                _journal(
                    layout["journal"],
                    status="failed",
                    error=str(ex),
                    targetProjectModified=False,
                )
            try:
                project_store.write_audit_record(
                    layout["audit"],
                    {
                        "operation": "import-backup",
                        "operationId": operation_id,
                        "projectFingerprint": layout["fingerprint"],
                        "projectName": project.name,
                        "status": "failed",
                        "error": str(ex),
                        "targetProjectModified": False,
                        "bridgeRequired": False,
                        "maintenanceLeaseEnforced": False,
                    },
                )
            except Exception:
                pass
            raise


def verify_backup(manifest_path):
    return project_store.verify_backup(manifest_path)


def _load_or_create_signing_key(path):
    path = Path(path)
    if path.is_file():
        value = path.read_bytes()
        if len(value) < 32:
            raise ProjectGuardError("Stored challenge key is invalid")
        return value
    path.parent.mkdir(parents=True, exist_ok=True)
    value = os.urandom(32)
    try:
        descriptor = os.open(
            str(path),
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
    except FileExistsError:
        return _load_or_create_signing_key(path)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(value)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return value


def restore_plan(
    project,
    manifest_path,
    state_root,
    dirty_policy,
    *,
    ttl_seconds=600,
    now=None,
    _policy_root=None,
):
    if dirty_policy not in {"save", "discard"}:
        raise ValueError("dirty_policy must be save or discard")
    ttl_seconds = float(ttl_seconds)
    if not math.isfinite(ttl_seconds) or ttl_seconds <= 0 or ttl_seconds > 3600:
        raise ValueError("ttl_seconds must be finite and between 1 and 3600")
    project = project_store.canonical_project_path(project)
    operation_id = _new_operation_id("restore-plan")
    layout = _operation_layout(project, state_root, operation_id)
    policy = _policy_object(project, _policy_root)
    classification = policy.classify(project)
    if classification == "denied":
        raise project_store.RestoreAuthorizationError(
            "Restore is denied for this project"
        )
    verified = project_store.verify_backup(manifest_path)
    policy.require_detached_manifest_authorized(verified["manifest"])
    manifest_project = project_store.canonical_project_path(
        verified["manifest"]["projectPath"]
    )
    if project_store.normalized_path_identity(project) != project_store.normalized_path_identity(manifest_project):
        raise project_store.RestoreAuthorizationError(
            "Manifest belongs to a different project"
        )
    if classification == "test":
        return {
            "ok": True,
            "classification": "test",
            "autoRestore": True,
            "challenge": None,
            "projectPath": str(project),
            "manifestPath": verified["manifestPath"],
            "currentSha256": project_store.sha256_file(project),
            "backupSha256": verified["backupSha256"],
        }
    key = _load_or_create_signing_key(layout["challengeKey"])
    challenge = project_store.create_restore_challenge(
        project,
        manifest_path,
        dirty_policy,
        key,
        ttl_seconds=ttl_seconds,
        now=now,
    )
    payload = challenge["payload"]
    record = {
        "schemaVersion": 1,
        "status": "issued",
        "nonce": payload["nonce"],
        "projectPath": payload["projectPath"],
        "manifestSha256": payload["manifestSha256"],
        "currentSha256": payload["currentSha256"],
        "backupSha256": payload["backupSha256"],
        "dirtyPolicy": payload["dirtyPolicy"],
        "expiresAtUnix": payload["expiresAtUnix"],
        "tokenSha256": project_store.sha256_bytes(
            challenge["token"].encode("utf-8")
        ),
        "createdAtUnix": time.time() if now is None else float(now),
    }
    challenge_path = layout["challenges"] / (payload["nonce"] + ".json")
    try:
        _write_json_exclusive(challenge_path, record)
    except FileExistsError as ex:
        raise ProjectGuardError("Challenge nonce already exists") from ex
    return {
        "ok": True,
        "classification": "non_test",
        "autoRestore": False,
        "challenge": challenge["token"],
        "challengeId": payload["nonce"],
        "expiresAtUnix": payload["expiresAtUnix"],
        "projectPath": str(project),
        "manifestPath": verified["manifestPath"],
        "currentSha256": payload["currentSha256"],
        "backupSha256": payload["backupSha256"],
    }


def _verify_and_locate_challenge(
    layout,
    token,
    project,
    manifest_path,
    dirty_policy,
    now,
):
    key = _load_or_create_signing_key(layout["challengeKey"])
    payload = project_store.verify_restore_challenge(
        token,
        project,
        manifest_path,
        dirty_policy,
        key,
        now=now,
    )
    challenge_path = layout["challenges"] / (payload["nonce"] + ".json")
    record = _read_json(challenge_path)
    if not record or record.get("status") != "issued":
        raise project_store.RestoreAuthorizationError(
            "Restore challenge is missing, consumed, or revoked"
        )
    token_hash = project_store.sha256_bytes(str(token).encode("utf-8"))
    if not project_store.constant_text_equal(record.get("tokenSha256"), token_hash):
        raise project_store.RestoreAuthorizationError(
            "Restore challenge journal mismatch"
        )
    return payload, challenge_path, record


def _consume_challenge(path, record, operation_id):
    current = _read_json(path)
    if not current or current.get("status") != "issued":
        raise project_store.RestoreAuthorizationError(
            "Restore challenge was already consumed"
        )
    consumed_marker = Path(str(path) + ".consumed")
    try:
        _write_json_exclusive(
            consumed_marker,
            {
                "schemaVersion": 1,
                "nonce": current.get("nonce"),
                "consumedByOperationId": operation_id,
                "consumedAtUnix": time.time(),
            },
        )
    except FileExistsError as ex:
        raise project_store.RestoreAuthorizationError(
            "Restore challenge was already consumed"
        ) from ex
    current["status"] = "consumed"
    current["consumedByOperationId"] = operation_id
    current["consumedAtUnix"] = time.time()
    _write_json_atomic(path, current)


def _lock_candidates(project):
    project = Path(project)
    return {
        project.with_suffix(".~u"),
        Path(str(project) + ".~u"),
    }


class HeldExclusiveFileAccess:
    """Hold a file against ordinary writers while hashing/replacing it.

    Windows must permit delete sharing so ``ReplaceFileW`` can replace the
    destination while its verified handle remains open.  This blocks ordinary
    write opens but is intentionally not a hostile-process boundary: a
    DELETE-only peer or a parent-directory reparse swap remains outside the
    cooperative guarantees of this tool.
    """

    def __init__(self, path):
        self.path = Path(path)
        self.stream = None
        self._windows = os.name == "nt"
        self._kernel32 = None
        self._replace_file = None

    @staticmethod
    def _configure_windows_api():
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_file = kernel32.CreateFileW
        create_file.argtypes = (
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        )
        create_file.restype = wintypes.HANDLE
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL
        replace_file = kernel32.ReplaceFileW
        replace_file.argtypes = (
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.LPVOID,
        )
        replace_file.restype = wintypes.BOOL
        return kernel32, create_file, close_handle, replace_file

    def __enter__(self):
        if self.stream is not None:
            raise RuntimeError("Exclusive file access is already active")
        if self._windows:
            kernel32, create_file, close_handle, replace_file = (
                self._configure_windows_api()
            )
            # GENERIC_READ + FILE_SHARE_READ | FILE_SHARE_DELETE.  Write
            # sharing is deliberately withheld; read/delete sharing is needed
            # by ReplaceFileW while this verified destination handle is held.
            handle = create_file(
                str(self.path),
                0x80000000,
                0x00000001 | 0x00000004,
                None,
                3,
                0x00000080 | 0x08000000,
                None,
            )
            invalid = ctypes.c_void_p(-1).value
            if handle in (None, invalid):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                fd = msvcrt.open_osfhandle(
                    int(handle),
                    os.O_RDONLY | os.O_BINARY,
                )
            except Exception:
                close_error = None
                if not close_handle(handle):
                    close_error = ctypes.WinError(ctypes.get_last_error())
                if close_error is not None:
                    raise close_error
                raise
            try:
                self.stream = os.fdopen(fd, "rb")
            except Exception:
                os.close(fd)
                raise
            self._kernel32 = kernel32
            self._replace_file = replace_file
        else:
            self.stream = open(self.path, "rb")
            try:
                fcntl.flock(
                    self.stream.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
            except Exception:
                self.stream.close()
                self.stream = None
                raise
        try:
            self.assert_path_identity()
        except Exception:
            self.close()
            raise
        return self

    def assert_path_identity(self):
        if self.stream is None:
            raise RestoreGateError("Exclusive file access is not active")
        try:
            held = os.fstat(self.stream.fileno())
            current = os.stat(self.path, follow_symlinks=False)
        except OSError as ex:
            raise RestoreGateError(
                "The held file path disappeared or became inaccessible"
            ) from ex
        if not os.path.samestat(held, current):
            raise RestoreGateError(
                "The held file path no longer identifies the verified file"
            )

    def sha256(self):
        self.assert_path_identity()
        digest = hashlib.sha256()
        self.stream.seek(0)
        while True:
            chunk = self.stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        self.stream.seek(0)
        self.assert_path_identity()
        return digest.hexdigest()

    def close(self):
        stream = self.stream
        self.stream = None
        if stream is None:
            return
        try:
            if not self._windows:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()

    def close_for_windows_replace(self):
        if self._windows:
            self.close()

    def replace_from(self, source):
        self.assert_path_identity()
        source = Path(source)
        if self._windows:
            ctypes.set_last_error(0)
            if not self._replace_file(
                str(self.path),
                str(source),
                None,
                0,
                None,
                None,
            ):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.replace(source, self.path)

    def __exit__(self, _exc_type, _exc, _traceback):
        self.close()
        return False


def default_exclusive_probe(project):
    try:
        with HeldExclusiveFileAccess(project):
            return True
    except (OSError, RestoreGateError):
        return False


def _bridge_is_running(bridge_directory, bridge):
    ready = _read_json(Path(bridge_directory) / "ready.json")
    if not ready or ready.get("status") != "running":
        return False
    pid = ready.get("codesysPid")
    if pid and hasattr(bridge, "process_is_alive"):
        try:
            return bool(bridge.process_is_alive(int(pid)))
        except Exception:
            return True
    return True


def enforce_restore_gate(
    project,
    bridge_directory,
    expected_hash,
    *,
    bridge=bridge_cli,
    window_finder=None,
    exclusive_probe=None,
    current_hash_provider=None,
):
    project = project_store.canonical_project_path(project)
    window_finder = window_finder or codesys_project.find_project_windows
    exclusive_probe = exclusive_probe or default_exclusive_probe
    if _bridge_is_running(bridge_directory, bridge):
        raise RestoreGateError("Bridge is still running for the restore target")
    locks = [str(path) for path in _lock_candidates(project) if path.exists()]
    if locks:
        raise RestoreGateError("CODESYS project lock file still exists: %s" % locks[0])
    windows = window_finder(project)
    if windows:
        raise RestoreGateError("The exact CODESYS project window is still open")
    if not exclusive_probe(project):
        raise RestoreGateError("The project file cannot be opened exclusively")
    current_hash = (
        current_hash_provider()
        if callable(current_hash_provider)
        else project_store.sha256_file(project)
    )
    if not project_store.constant_text_equal(current_hash, expected_hash):
        raise RestoreGateError("Current project hash changed before restore")
    return {"projectSha256": current_hash, "windowCount": 0, "exclusive": True}


def _wait_bridge_stopped(bridge_directory, bridge, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _bridge_is_running(bridge_directory, bridge):
            return True
        time.sleep(0.05)
    return not _bridge_is_running(bridge_directory, bridge)


def restore_project(
    project,
    manifest_path,
    emergency_root,
    state_root,
    bridge_directory,
    *,
    dirty_policy,
    codesys_pid=None,
    challenge_token=None,
    operation_id=None,
    bridge=bridge_cli,
    window_finder=None,
    exclusive_probe=None,
    now=None,
    _policy_root=None,
):
    if dirty_policy not in {"save", "discard"}:
        raise ValueError("dirty_policy must be save or discard")
    project = project_store.canonical_project_path(project)
    emergency_root = _external_root(project, emergency_root)
    operation_id = operation_id or _new_operation_id("restore")
    layout = _operation_layout(project, state_root, operation_id)
    responses = []
    lease = None
    with FileLock(layout["lock"], project, operation_id):
        _journal(
            layout["journal"],
            status="started",
            operation="restore",
            operationId=operation_id,
            projectPath=str(project),
            maintenanceLeaseRequired=True,
        )
        try:
            policy = _policy_object(project, _policy_root)
            classification = policy.classify(project)
            if classification == "denied":
                raise project_store.RestoreAuthorizationError(
                    "Restore is denied for this project"
                )
            verified = project_store.verify_backup(manifest_path)
            policy.require_detached_manifest_authorized(verified["manifest"])
            manifest_project = project_store.canonical_project_path(
                verified["manifest"]["projectPath"]
            )
            if project_store.normalized_path_identity(project) != project_store.normalized_path_identity(manifest_project):
                raise project_store.RestoreAuthorizationError(
                    "Manifest belongs to a different project"
                )
            expected_current_hash = project_store.sha256_file(project)
            challenge_context = None
            if classification != "test":
                if not challenge_token:
                    raise project_store.RestoreAuthorizationError(
                        "Non-test restore requires a confirmation challenge"
                    )
                payload, challenge_path, challenge_record = _verify_and_locate_challenge(
                    layout,
                    challenge_token,
                    project,
                    manifest_path,
                    dirty_policy,
                    now,
                )
                expected_current_hash = payload["currentSha256"]
                challenge_context = (
                    challenge_path,
                    challenge_record,
                )

            bridge_was_running = _bridge_is_running(bridge_directory, bridge)
            ready = None
            if bridge_was_running:
                if codesys_pid is None:
                    raise RestoreGateError(
                        "--codesys-pid is required to close a running project"
                    )
                ready = require_running_exact(
                    project,
                    bridge_directory,
                    codesys_pid,
                    bridge,
                )
            lease = BridgeMaintenanceLease(
                bridge_directory,
                project,
                operation_id,
                ready=ready,
            ).acquire()
            _journal(
                layout["journal"],
                maintenanceLeaseEnforced=True,
                maintenanceLeasePath=str(lease.path),
            )
            require_no_pending_mutations(bridge_directory)
            if bridge_was_running:
                lease.refresh(ready)
                lease.stop_heartbeat()
                close_response = bridge.submit(
                    Path(bridge_directory),
                    "close_project",
                    {"save": dirty_policy == "save"},
                    30.0,
                    codesys_pid,
                    idempotency_key="restore:%s:close" % operation_id,
                    maintenance_token=lease.token,
                    maintenance_operation_id=operation_id,
                )
                responses.append(close_response)
                _require_terminal_success(
                    close_response,
                    ready,
                    project,
                    "close_project",
                )
                if not _wait_bridge_stopped(bridge_directory, bridge):
                    raise RestoreGateError(
                        "Bridge did not reach a stopped state after close"
                    )
                lease.transition_offline(ready)
                lease.start_heartbeat()

            lease.refresh()
            # Mandatory before any emergency snapshot is written.
            pre_gate = enforce_restore_gate(
                project,
                bridge_directory,
                expected_current_hash,
                bridge=bridge,
                window_finder=window_finder,
                exclusive_probe=exclusive_probe,
            )
            if challenge_context is not None:
                _consume_challenge(
                    challenge_context[0],
                    challenge_context[1],
                    operation_id,
                )

            def guarded_checked_replace(
                source,
                destination,
                expected_source_hash,
                expected_destination_hash,
                phase,
            ):
                """CAS-like replacement under the maintenance lease.

                The destination remains held from its final hash through the
                OS replacement.  POSIX also keeps the source fd locked.  On
                Windows ``ReplaceFileW`` cannot consume an open source handle,
                so the verified source is closed immediately before a final
                path hash and replacement; the random private temp name plus
                the maintenance lease forms the cooperative boundary there.
                """
                lease.ensure_held()
                with HeldExclusiveFileAccess(destination) as destination_access:
                    gate = enforce_restore_gate(
                        project,
                        bridge_directory,
                        expected_destination_hash,
                        bridge=bridge,
                        window_finder=window_finder,
                        exclusive_probe=lambda _project: True,
                        current_hash_provider=destination_access.sha256,
                    )
                    with HeldExclusiveFileAccess(source) as source_access:
                        source_hash = source_access.sha256()
                        if not project_store.constant_text_equal(
                            source_hash,
                            expected_source_hash,
                        ):
                            raise project_store.BackupConsistencyError(
                                "Replacement source hash changed during %s" % phase
                            )
                        if not project_store.constant_text_equal(
                            destination_access.sha256(),
                            expected_destination_hash,
                        ):
                            raise RestoreGateError(
                                "Destination hash changed during %s" % phase
                            )
                        lease.ensure_held()
                        source_access.close_for_windows_replace()
                        if os.name == "nt" and not project_store.constant_text_equal(
                            project_store.sha256_file(source),
                            expected_source_hash,
                        ):
                            raise project_store.BackupConsistencyError(
                                "Replacement source changed immediately before %s"
                                % phase
                            )
                        destination_access.replace_from(source)
                    return gate

            def require_quiescence(_project, expected_hash, _phase):
                lease.ensure_held()
                gate = enforce_restore_gate(
                    project,
                    bridge_directory,
                    expected_hash,
                    bridge=bridge,
                    window_finder=window_finder,
                    exclusive_probe=exclusive_probe,
                )
                lease.ensure_held()
                return gate

            restored = project_store.atomic_restore(
                project,
                manifest_path,
                emergency_root,
                operation_id=operation_id,
                now=now,
                checked_replace=guarded_checked_replace,
                expected_current_sha256=expected_current_hash,
                quiescence_check=require_quiescence,
            )
            lease.ensure_held()
            post_gate = enforce_restore_gate(
                project,
                bridge_directory,
                verified["backupSha256"],
                bridge=bridge,
                window_finder=window_finder,
                exclusive_probe=exclusive_probe,
            )
            audit = {
                "operation": "restore",
                "operationId": operation_id,
                "projectFingerprint": layout["fingerprint"],
                "projectName": project.name,
                "classification": classification,
                "dirtyPolicy": dirty_policy,
                "backupManifest": verified["manifestPath"],
                "backupSha256": verified["backupSha256"],
                "emergencyManifest": restored["emergencyManifest"],
                "restoredSha256": restored["restoredSha256"],
                "bridgeWasRunning": bridge_was_running,
                "requestIds": [_request_id(item) for item in responses],
                "preGate": pre_gate,
                "postGate": post_gate,
                "status": "file_restored_needs_ide_verification",
            }
            project_store.write_audit_record(layout["audit"], audit)
            _journal(
                layout["journal"],
                status="file_restored_needs_ide_verification",
                manifestPath=verified["manifestPath"],
                backupSha256=verified["backupSha256"],
                emergencyManifest=restored["emergencyManifest"],
                restoredSha256=restored["restoredSha256"],
                requestIds=[_request_id(item) for item in responses],
                auditPath=str(layout["audit"]),
                needsManualBridgeStart=True,
                needsBuildVerification=True,
            )
            ack_errors = _ack_terminal(bridge, bridge_directory, responses)
            restored.update({
                "operationId": operation_id,
                "classification": classification,
                "status": "file_restored_needs_ide_verification",
                "needsManualBridgeStart": True,
                "needsBuildVerification": True,
                "auditPath": str(layout["audit"]),
                "journalPath": str(layout["journal"]),
                "ackErrors": ack_errors,
                "maintenanceLeaseEnforced": True,
                "durabilityVerified": False,
                "durabilityLimitation": (
                    "File and directory fsync are best-effort on this platform; "
                    "junction swaps cannot be excluded without an OS-held directory handle."
                ),
            })
            return restored
        except Exception as ex:
            _journal(
                layout["journal"],
                status="failed",
                error=str(ex),
                requestIds=[_request_id(item) for item in responses],
            )
            try:
                project_store.write_audit_record(
                    layout["audit"],
                    {
                        "operation": "restore",
                        "operationId": operation_id,
                        "projectFingerprint": layout["fingerprint"],
                        "projectName": project.name,
                        "status": "failed",
                        "error": str(ex),
                        "requestIds": [_request_id(item) for item in responses],
                    },
                )
                _ack_terminal(bridge, bridge_directory, responses)
            except Exception:
                pass
            raise
        finally:
            if lease is not None:
                lease.release()


def verify_restored_project(
    project,
    manifest_path,
    state_root,
    bridge_directory,
    *,
    codesys_pid=None,
    operation_id=None,
    bridge=bridge_cli,
):
    project = project_store.canonical_project_path(project)
    verified = project_store.verify_backup(manifest_path)
    if not project_store.constant_text_equal(
        project_store.sha256_file(project),
        verified["backupSha256"],
    ):
        raise ProjectGuardError("Restored file hash no longer matches the backup")
    operation_id = operation_id or _new_operation_id("verify-restore")
    layout = _operation_layout(project, state_root, operation_id)
    responses = []
    with FileLock(layout["lock"], project, operation_id):
        if not _bridge_is_running(bridge_directory, bridge):
            result = {
                "ok": True,
                "status": "needs_manual_bridge_start",
                "projectPath": str(project),
                "backupSha256": verified["backupSha256"],
                "needsManualBridgeStart": True,
                "needsBuildVerification": True,
            }
            _journal(
                layout["journal"],
                operation="verify_restore",
                operationId=operation_id,
                **result,
            )
            return result
        if codesys_pid is None:
            raise ProjectGuardError("--codesys-pid is required for Build verification")
        ready = require_running_exact(
            project,
            bridge_directory,
            codesys_pid,
            bridge,
        )
        lease = BridgeMaintenanceLease(
            bridge_directory,
            project,
            operation_id,
            ready=ready,
        ).acquire()
        try:
            require_no_pending_mutations(bridge_directory)
            state = _submit_state(
                project,
                bridge_directory,
                codesys_pid,
                ready,
                bridge,
            )
            responses.append(state)
            if bool((state.get("result") or {}).get("dirty")):
                raise ProjectGuardError("Restored project is dirty before verification Build")
            lease.refresh(ready)
            build = bridge.submit(
                Path(bridge_directory),
                "build_project",
                {"save": False},
                120.0,
                codesys_pid,
                idempotency_key="verify:%s:build" % operation_id,
                maintenance_token=lease.token,
                maintenance_operation_id=operation_id,
            )
            responses.append(build)
            _require_terminal_success(build, ready, project, "build_project")
            lease.ensure_held()
            build_result = build.get("result") or {}
            if not build_result.get("buildSucceeded"):
                raise ProjectGuardError("Restore verification Build did not succeed")
            post_build = _submit_state(
                project,
                bridge_directory,
                codesys_pid,
                ready,
                bridge,
            )
            responses.append(post_build)
            if bool((post_build.get("result") or {}).get("dirty")):
                raise ProjectGuardError(
                    "Restored project became dirty during Build verification"
                )
            if not project_store.constant_text_equal(
                project_store.sha256_file(project),
                verified["backupSha256"],
            ):
                raise ProjectGuardError(
                    "Restored project file changed during Build verification"
                )
            lease.ensure_held()
            audit = {
                "operation": "verify_restore",
                "operationId": operation_id,
                "projectFingerprint": layout["fingerprint"],
                "projectName": project.name,
                "backupSha256": verified["backupSha256"],
                "requestIds": [_request_id(item) for item in responses],
                "build": build_result,
                "maintenanceLeaseEnforced": True,
                "status": "verified",
            }
            project_store.write_audit_record(layout["audit"], audit)
            _journal(
                layout["journal"],
                operation="verify_restore",
                operationId=operation_id,
                status="verified",
                maintenanceLeaseEnforced=True,
                requestIds=[_request_id(item) for item in responses],
                auditPath=str(layout["audit"]),
            )
            ack_errors = _ack_terminal(bridge, bridge_directory, responses)
            return {
                "ok": True,
                "status": "verified",
                "projectPath": str(project),
                "backupSha256": verified["backupSha256"],
                "build": build_result,
                "requestIds": [_request_id(item) for item in responses],
                "ackErrors": ack_errors,
                "auditPath": str(layout["audit"]),
                "maintenanceLeaseEnforced": True,
            }
        finally:
            lease.release()


def _bridge_dir(project, value):
    return Path(value).resolve() if value else Path(project).resolve().parent / ".codesys-bridge"


def build_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=(
            "backup",
            "import-backup",
            "verify-backup",
            "register-test-project",
            "register-detached-source",
            "deny-project",
            "restore-plan",
            "restore",
            "verify-restore",
        ),
    )
    parser.add_argument("target")
    parser.add_argument("--project")
    parser.add_argument("--backup-root", type=Path)
    parser.add_argument("--emergency-root", type=Path)
    parser.add_argument("--state-root", type=Path, default=default_state_root())
    parser.add_argument("--bridge-dir", type=Path)
    parser.add_argument("--codesys-pid", type=int)
    parser.add_argument("--dirty-policy", choices=("abort", "save", "discard"))
    parser.add_argument("--challenge")
    parser.add_argument("--operation-id")
    parser.add_argument("--backup-id")
    parser.add_argument("--expected-sha256", "--expected-hash")
    parser.add_argument("--ttl-seconds", type=float, default=600.0)
    return parser


def main():
    parser = build_parser()
    options = parser.parse_args()
    try:
        if options.command == "verify-backup":
            result = verify_backup(options.target)
        elif options.command in ("register-test-project", "deny-project"):
            result = update_project_policy(
                options.target,
                "test" if options.command == "register-test-project" else "denied",
            )
        elif options.command == "register-detached-source":
            if not options.project:
                parser.error("register-detached-source requires --project")
            if not options.expected_sha256:
                parser.error(
                    "register-detached-source requires --expected-sha256"
                )
            result = register_detached_source(
                options.target,
                options.project,
                options.expected_sha256,
            )
        elif options.command == "backup":
            if options.backup_root is None:
                parser.error("backup requires --backup-root")
            if options.codesys_pid is None:
                parser.error("backup requires --codesys-pid")
            project = project_store.canonical_project_path(options.target)
            result = backup_project(
                project,
                options.backup_root,
                options.state_root,
                _bridge_dir(project, options.bridge_dir),
                options.codesys_pid,
                dirty_policy=options.dirty_policy or "abort",
                operation_id=options.operation_id,
            )
        elif options.command == "import-backup":
            if not options.project:
                parser.error("import-backup requires --project")
            if options.backup_root is None:
                parser.error("import-backup requires --backup-root")
            if not options.expected_sha256:
                parser.error("import-backup requires --expected-sha256")
            result = import_backup(
                options.target,
                options.project,
                options.backup_root,
                options.state_root,
                expected_sha256=options.expected_sha256,
                backup_id=options.backup_id,
                operation_id=options.operation_id,
            )
        elif options.command == "restore-plan":
            if not options.project:
                parser.error("restore-plan requires --project")
            result = restore_plan(
                options.project,
                options.target,
                options.state_root,
                options.dirty_policy or "discard",
                ttl_seconds=options.ttl_seconds,
            )
        elif options.command == "restore":
            if not options.project:
                parser.error("restore requires --project")
            if options.emergency_root is None:
                parser.error("restore requires --emergency-root")
            project = project_store.canonical_project_path(options.project)
            result = restore_project(
                project,
                options.target,
                options.emergency_root,
                options.state_root,
                _bridge_dir(project, options.bridge_dir),
                dirty_policy=options.dirty_policy or "discard",
                codesys_pid=options.codesys_pid,
                challenge_token=options.challenge,
                operation_id=options.operation_id,
            )
        else:
            if not options.project:
                parser.error("verify-restore requires --project")
            project = project_store.canonical_project_path(options.project)
            result = verify_restored_project(
                project,
                options.target,
                options.state_root,
                _bridge_dir(project, options.bridge_dir),
                codesys_pid=options.codesys_pid,
                operation_id=options.operation_id,
            )
    except Exception as ex:
        result = {
            "ok": False,
            "error": str(ex),
            "errorType": type(ex).__name__,
        }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
