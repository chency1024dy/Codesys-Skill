#!/usr/bin/env python3
"""Install the durable CODESYS bridge into one project and ScriptDir."""

import argparse
import ctypes
from ctypes import wintypes
import errno
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


SCRIPT_ROOT = Path(__file__).resolve().parent
BRIDGE_SOURCE = SCRIPT_ROOT / "bridge"
BRIDGE_FILES = (
    Path("bridge_entry.py"),
    Path("bridge_dispatcher.py"),
    Path("bridge_cli.py"),
    Path("handlers/read_device_tree.py"),
    Path("handlers/probe_capabilities.py"),
    Path("handlers/add_method.py"),
    Path("handlers/st_common.py"),
    Path("handlers/st_objects.py"),
    Path("handlers/save_project.py"),
    Path("handlers/build_project.py"),
    Path("handlers/project_state.py"),
    Path("handlers/apply_st_change.py"),
    Path("handlers/data_common.py"),
    Path("handlers/data_objects.py"),
    Path("handlers/apply_data_change.py"),
    Path("handlers/st_lexer.py"),
    Path("handlers/reference_index.py"),
    Path("handlers/reference_analysis.py"),
    Path("handlers/close_project.py"),
    Path("handlers/exit_ide.py"),
)
BUNDLE_MANIFEST_NAME = "bundle-manifest.json"
BUNDLE_MANIFEST_SCHEMA_VERSION = 2
EXPECTED_BUNDLE_FILE_NAMES = tuple(path.as_posix() for path in BRIDGE_FILES)
RUNTIME_IGNORE_LINES = (
    "inbox/",
    "outbox/",
    "ready.json",
    "last_dispatch.json",
    "bridge_error.json",
    "maintenance.json",
    "maintenance.lock",
    "stop",
    "__pycache__/",
    "handlers/__pycache__/",
)
WRAPPER_NAME = "StartCodesysBridge.py"
WRAPPER_TEMPLATE = r'''# -*- coding: utf-8 -*-
"""Start the bridge belonging to the project loaded in this IDE."""

import hashlib
import json
import os

import clr

clr.AddReference("System")

from System.Threading import AbandonedMutexException, Mutex


BUNDLE_MANIFEST_NAME = "bundle-manifest.json"
BUNDLE_MANIFEST_SCHEMA_VERSION = 2
BUNDLE_IMPLEMENTATION_ID = "__BUNDLE_IMPLEMENTATION_ID__"
EXPECTED_BUNDLE_FILES = __EXPECTED_BUNDLE_FILES__


try:
    STRING_TYPES = (basestring,)
except NameError:
    STRING_TYPES = (str,)


def to_text(value):
    try:
        return unicode(value)
    except Exception:
        return str(value)


def normalize_path(value):
    return os.path.normcase(os.path.abspath(to_text(value or "")))


def ready_mutex_name(value):
    encoded = normalize_path(value).encode("utf-8")
    return "Local\\CodesysSkill.Ready." + hashlib.sha256(encoded).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def validate_bundle(bridge_directory, project_path):
    manifest_path = os.path.join(
        bridge_directory, BUNDLE_MANIFEST_NAME
    )
    if not os.path.isfile(manifest_path):
        raise RuntimeError(
            "bridge_bundle_manifest_missing: %s" % manifest_path
        )
    try:
        with open(manifest_path, "rb") as stream:
            manifest = json.loads(stream.read().decode("utf-8"))
    except Exception as ex:
        raise RuntimeError(
            "bridge_bundle_manifest_invalid: %s" % to_text(ex)
        )
    if not isinstance(manifest, dict):
        raise RuntimeError("bridge_bundle_manifest_invalid: expected object")
    if manifest.get("schemaVersion") != BUNDLE_MANIFEST_SCHEMA_VERSION:
        raise RuntimeError("bridge_bundle_manifest_invalid: schemaVersion")
    if manifest.get("status") != "complete":
        raise RuntimeError("bridge_bundle_manifest_incomplete")
    if manifest.get("implementationId") != BUNDLE_IMPLEMENTATION_ID:
        raise RuntimeError("bridge_bundle_implementation_mismatch")
    normalized_project = normalize_path(project_path)
    if normalize_path(manifest.get("projectPath")) != normalized_project:
        raise RuntimeError("bridge_bundle_manifest_project_mismatch")
    expected_fingerprint = hashlib.sha256(
        normalized_project.encode("utf-8")
    ).hexdigest()
    if to_text(manifest.get("projectFingerprint") or "").lower() != expected_fingerprint:
        raise RuntimeError("bridge_bundle_manifest_project_fingerprint_mismatch")

    rows = manifest.get("files")
    if not isinstance(rows, list):
        raise RuntimeError("bridge_bundle_manifest_invalid: files")
    by_path = {}
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("bridge_bundle_manifest_invalid: file row")
        relative_path = row.get("path")
        if (
            not isinstance(relative_path, STRING_TYPES)
            or relative_path in by_path
        ):
            raise RuntimeError("bridge_bundle_manifest_invalid: file path")
        by_path[relative_path] = row
    if set(by_path.keys()) != set(EXPECTED_BUNDLE_FILES):
        raise RuntimeError("bridge_bundle_manifest_file_set_mismatch")

    for relative_path in EXPECTED_BUNDLE_FILES:
        row = by_path[relative_path]
        absolute_path = os.path.join(
            bridge_directory, *relative_path.split("/")
        )
        if not os.path.isfile(absolute_path):
            raise RuntimeError(
                "bridge_bundle_file_missing: %s" % relative_path
            )
        try:
            expected_size = int(row.get("size"))
        except Exception:
            raise RuntimeError(
                "bridge_bundle_manifest_invalid: size for %s"
                % relative_path
            )
        if expected_size < 0 or os.path.getsize(absolute_path) != expected_size:
            raise RuntimeError(
                "bridge_bundle_file_size_mismatch: %s" % relative_path
            )
        expected_hash = to_text(row.get("sha256") or "").lower()
        if (
            len(expected_hash) != 64
            or any(character not in "0123456789abcdef" for character in expected_hash)
        ):
            raise RuntimeError(
                "bridge_bundle_manifest_invalid: sha256 for %s"
                % relative_path
            )
        if sha256_file(absolute_path).lower() != expected_hash:
            raise RuntimeError(
                "bridge_bundle_file_hash_mismatch: %s" % relative_path
            )


project = projects.primary
if project is None:
    raise RuntimeError("The current CODESYS IDE has no primary project")

try:
    project_path = unicode(project.path)
except Exception:
    project_path = str(project.path)

bridge_directory = os.path.join(
    os.path.dirname(project_path), ".codesys-bridge"
)
entry_path = os.path.join(bridge_directory, "bridge_entry.py")

# Hold the same named mutex as the installer from bundle validation through
# entry execution.  bridge_entry.py writes ready.json before returning, so the
# lock covers the complete startup publication boundary.  Windows mutexes are
# recursive for the owning thread, allowing the entry's own ready-file guards.
startup_mutex = Mutex(False, ready_mutex_name(project_path))
startup_lock_acquired = False
try:
    try:
        startup_lock_acquired = startup_mutex.WaitOne(5000)
    except AbandonedMutexException:
        startup_lock_acquired = True
    if not startup_lock_acquired:
        raise RuntimeError("bridge_startup_lock_timeout")
    validate_bundle(bridge_directory, project_path)
    if not os.path.isfile(entry_path):
        raise IOError("Bridge entry does not exist: %s" % entry_path)
    execfile(entry_path, globals(), globals())
finally:
    if startup_lock_acquired:
        startup_mutex.ReleaseMutex()
    startup_mutex.Dispose()
'''
_WRAPPER_IMPLEMENTATION_TEMPLATE = WRAPPER_TEMPLATE.replace(
    "__EXPECTED_BUNDLE_FILES__", repr(EXPECTED_BUNDLE_FILE_NAMES)
)
_IMPLEMENTATION_MATERIAL = json.dumps(
    {
        "manifestSchemaVersion": BUNDLE_MANIFEST_SCHEMA_VERSION,
        "wrapperTemplate": _WRAPPER_IMPLEMENTATION_TEMPLATE,
        "expectedBundleFiles": EXPECTED_BUNDLE_FILE_NAMES,
    },
    ensure_ascii=False,
    separators=(",", ":"),
    sort_keys=True,
).encode("utf-8")
BUNDLE_IMPLEMENTATION_ID = hashlib.sha256(_IMPLEMENTATION_MATERIAL).hexdigest()
WRAPPER_TEXT = _WRAPPER_IMPLEMENTATION_TEMPLATE.replace(
    "__BUNDLE_IMPLEMENTATION_ID__", BUNDLE_IMPLEMENTATION_ID
)


def resolve_project_file(value: str) -> Path:
    candidate = Path(value).expanduser().resolve()
    if candidate.is_file():
        if candidate.suffix.lower() != ".project":
            raise ValueError("Expected a .project file: %s" % candidate)
        return candidate

    if candidate.is_dir():
        projects = sorted(candidate.glob("*.project"))
        if len(projects) == 1:
            return projects[0]
        if not projects:
            raise ValueError("No .project file exists in %s" % candidate)
        raise ValueError(
            "More than one .project file exists in %s; pass one file path"
            % candidate
        )

    raise ValueError("Project path does not exist: %s" % candidate)


def default_script_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise ValueError("LOCALAPPDATA is not defined; pass --script-dir")
    return Path(local_app_data) / "CODESYS" / "ScriptDir"


def same_bytes(path: Path, content: bytes) -> bool:
    return path.is_file() and path.read_bytes() == content


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def build_bundle_manifest(project_file: Path, copies) -> dict:
    """Describe the exact runtime bundle committed by the installer."""
    normalized_project = normalize_project_path(project_file)
    return {
        "schemaVersion": BUNDLE_MANIFEST_SCHEMA_VERSION,
        "status": "complete",
        "implementationId": BUNDLE_IMPLEMENTATION_ID,
        "projectPath": normalized_project,
        "projectFingerprint": hashlib.sha256(
            normalized_project.encode("utf-8")
        ).hexdigest(),
        "files": [
            {
                "path": relative_path.as_posix(),
                "size": len(content),
                "sha256": sha256_bytes(content),
            }
            for relative_path, _source, _destination, content in copies
        ],
    }


def encode_bundle_manifest(manifest: dict) -> bytes:
    return (
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def invalidate_bundle_manifest(path: Path) -> None:
    """Remove the previous commit marker before publishing runtime files."""
    if path.exists():
        path.unlink()


def write_bytes_atomic(path: Path, content: bytes) -> None:
    """Publish one installer-owned file without exposing partial bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=path.name + ".installing-",
        dir=str(path.parent),
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary_path), str(path))
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def process_is_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
        except OSError as ex:
            if ex.errno == errno.ESRCH:
                return False
            raise
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    )
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        error_code = ctypes.get_last_error()
        if error_code == 87:  # ERROR_INVALID_PARAMETER: PID does not exist.
            return False
        raise OSError(
            error_code,
            "OpenProcess could not determine whether PID %s is alive" % pid,
        )
    kernel32.CloseHandle(handle)
    return True


def normalize_project_path(value: Path) -> str:
    return os.path.normcase(os.path.abspath(str(value)))


def ready_mutex_name(project_file: Path) -> str:
    encoded = normalize_project_path(project_file).encode("utf-8")
    return "Local\\CodesysSkill.Ready." + hashlib.sha256(encoded).hexdigest()


def acquire_ready_mutex(project_file: Path, timeout_ms: int = 5000):
    """Acquire the same per-project ownership mutex used by Bridge startup."""
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    )
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.CreateMutexW(None, False, ready_mutex_name(project_file))
    if not handle:
        raise RuntimeError("bridge_upgrade_lock_create_failed")
    result = kernel32.WaitForSingleObject(handle, int(timeout_ms))
    if result not in (0x00000000, 0x00000080):
        kernel32.CloseHandle(handle)
        if result == 0x00000102:
            raise RuntimeError("bridge_upgrade_lock_timeout")
        raise RuntimeError("bridge_upgrade_lock_failed: %s" % result)
    return handle


def release_ready_mutex(handle) -> None:
    if handle is None or os.name != "nt":
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    try:
        kernel32.ReleaseMutex(handle)
    finally:
        kernel32.CloseHandle(handle)


def inspect_runtime_gate(bridge_dir: Path) -> dict:
    """Fail closed when an upgrade could race a live or queued request."""
    ready_path = bridge_dir / "ready.json"
    inbox = bridge_dir / "inbox"
    pending = []
    if inbox.is_dir():
        pending = sorted(
            str(path.name)
            for path in inbox.iterdir()
            if path.is_file()
            and (
                path.name.endswith(".request.json")
                or path.name.endswith(".request.json.processing")
            )
        )
    state = {
        "blocked": bool(pending),
        "reason": "pending_requests" if pending else None,
        "pendingRequests": pending,
        "readyStatus": None,
        "codesysPid": None,
        "processAlive": False,
    }
    if not ready_path.is_file():
        return state
    try:
        ready = json.loads(ready_path.read_text(encoding="utf-8"))
        if not isinstance(ready, dict):
            raise ValueError("ready.json must contain an object")
        state["readyStatus"] = ready.get("status")
        state["codesysPid"] = ready.get("codesysPid")
        status = ready.get("status")
        if status not in ("running", "stopped", "exiting"):
            state["blocked"] = True
            state["reason"] = "invalid_ready_status"
            return state
        if status == "running":
            ready_pid = ready.get("codesysPid")
            if (
                isinstance(ready_pid, bool)
                or not isinstance(ready_pid, int)
                or ready_pid <= 0
            ):
                state["blocked"] = True
                state["reason"] = "invalid_running_ready"
                return state
            try:
                state["processAlive"] = process_is_alive(ready_pid)
            except Exception:
                state["blocked"] = True
                state["reason"] = "invalid_running_ready"
                return state
            if state["processAlive"]:
                state["blocked"] = True
                state["reason"] = "bridge_running"
    except Exception as ex:
        state["blocked"] = True
        state["reason"] = "invalid_ready"
        state["error"] = str(ex)
    return state


def merge_runtime_gitignore(path: Path, dry_run: bool) -> str:
    existed = path.exists()
    existing = path.read_text(encoding="utf-8").splitlines() if existed else []
    merged = list(existing)
    for line in RUNTIME_IGNORE_LINES:
        if line not in merged:
            merged.append(line)
    text = "\n".join(merged).rstrip() + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return "unchanged"
    if not dry_run:
        write_bytes_atomic(path, text.encode("utf-8"))
    return "updated" if existed else "created"


def summarize_action(actions) -> str:
    """Return one deterministic summary for the planned or applied changes."""
    actions = tuple(actions)
    if actions and all(action == "unchanged" for action in actions):
        return "unchanged"
    if actions and all(action == "created" for action in actions):
        return "created"
    return "updated"


def _install_locked(project_file: Path, script_dir: Path, force: bool, dry_run: bool) -> dict:
    project_dir = project_file.parent
    bridge_dir = project_dir / ".codesys-bridge"
    wrapper_path = script_dir / WRAPPER_NAME
    manifest_path = bridge_dir / BUNDLE_MANIFEST_NAME
    wrapper_bytes = WRAPPER_TEXT.encode("utf-8")
    runtime_gate = inspect_runtime_gate(bridge_dir)
    if runtime_gate["blocked"] and not dry_run:
        raise RuntimeError(
            "bridge_upgrade_blocked: stop the exact Bridge and resolve queued/processing "
            "requests before installing (%s)" % runtime_gate.get("reason")
        )

    copies = []
    conflicts = []
    for relative_path in BRIDGE_FILES:
        source = BRIDGE_SOURCE / relative_path
        destination = bridge_dir / relative_path
        if not source.is_file():
            raise ValueError("Missing bundled bridge file: %s" % source)
        content = source.read_bytes()
        if destination.exists() and not same_bytes(destination, content):
            conflicts.append(destination)
        copies.append((relative_path, source, destination, content))

    if wrapper_path.exists() and not same_bytes(wrapper_path, wrapper_bytes):
        conflicts.append(wrapper_path)

    if conflicts and not force:
        raise ValueError(
            "Existing files differ; inspect them or rerun with --force: %s"
            % ", ".join(str(path) for path in conflicts)
        )

    results = []
    for _relative_path, source, destination, content in copies:
        if same_bytes(destination, content):
            action = "unchanged"
        else:
            action = "updated" if destination.exists() else "created"
        results.append({"path": str(destination), "action": action})

    if same_bytes(wrapper_path, wrapper_bytes):
        wrapper_action = "unchanged"
    else:
        wrapper_action = "updated" if wrapper_path.exists() else "created"

    manifest = build_bundle_manifest(project_file, copies)
    manifest_bytes = encode_bundle_manifest(manifest)
    if same_bytes(manifest_path, manifest_bytes):
        manifest_action = "unchanged"
    else:
        manifest_action = "updated" if manifest_path.exists() else "created"

    publish_bundle = (
        wrapper_action != "unchanged"
        or manifest_action != "unchanged"
        or any(row["action"] != "unchanged" for row in results)
    )

    # The caller holds Bridge's per-project ready mutex.  Recheck immediately
    # before the first publication so a request that appeared during source,
    # conflict, and manifest preparation cannot be crossed by an upgrade.
    if not dry_run:
        runtime_gate = inspect_runtime_gate(bridge_dir)
        if runtime_gate["blocked"]:
            raise RuntimeError(
                "bridge_upgrade_blocked: stop the exact Bridge and resolve queued/processing "
                "requests before installing (%s)" % runtime_gate.get("reason")
            )

    # Publish the validating wrapper first.  If upgrading a legacy wrapper and
    # any later step fails, the new wrapper will observe a missing commit marker
    # and refuse to execute a mixed bundle.  The project mutex prevents startup
    # from observing this transaction while it is in progress.
    if not dry_run and publish_bundle:
        if wrapper_action != "unchanged":
            write_bytes_atomic(wrapper_path, wrapper_bytes)
        invalidate_bundle_manifest(manifest_path)
        for (
            _relative_path,
            _source,
            destination,
            content,
        ), row in zip(copies, results):
            if row["action"] != "unchanged":
                write_bytes_atomic(destination, content)

    gitignore_action = merge_runtime_gitignore(
        bridge_dir / ".gitignore",
        dry_run,
    )
    if not dry_run:
        (bridge_dir / "inbox").mkdir(parents=True, exist_ok=True)
        (bridge_dir / "outbox").mkdir(parents=True, exist_ok=True)
        if publish_bundle:
            if not same_bytes(wrapper_path, wrapper_bytes):
                raise RuntimeError("bridge_wrapper_publish_verification_failed")
            for _relative_path, _source, destination, content in copies:
                if not same_bytes(destination, content):
                    raise RuntimeError(
                        "bridge_bundle_publish_verification_failed: %s"
                        % destination
                    )
            # This is the transaction's final atomic commit.  A missing marker
            # after any preceding exception makes startup fail closed.
            write_bytes_atomic(manifest_path, manifest_bytes)

    summary_action = summarize_action(
        [row["action"] for row in results]
        + [wrapper_action, gitignore_action, manifest_action]
    )

    return {
        "ok": True,
        "dryRun": dry_run,
        "action": summary_action,
        "projectFile": str(project_file),
        "bridgeDirectory": str(bridge_dir),
        "scriptDirectory": str(script_dir),
        "wrapper": {"path": str(wrapper_path), "action": wrapper_action},
        "bundleManifest": {
            "path": str(manifest_path),
            "action": manifest_action,
            "sha256": sha256_bytes(manifest_bytes),
            "fileCount": len(manifest["files"]),
        },
        "gitignoreAction": gitignore_action,
        "files": results,
        "runtimeGate": runtime_gate,
        "manualStart": (
            "Run StartCodesysBridge.py inside the loaded CODESYS IDE after "
            "each IDE/project reopen or bridge update"
        ),
    }


def install(project_file: Path, script_dir: Path, force: bool, dry_run: bool) -> dict:
    if dry_run:
        return _install_locked(project_file, script_dir, force, dry_run)
    mutex = acquire_ready_mutex(project_file)
    try:
        return _install_locked(project_file, script_dir, force, dry_run)
    finally:
        release_ready_mutex(mutex)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("project", help="Path to a .project file or its directory")
    parser.add_argument("--script-dir", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    options = parser.parse_args()

    try:
        project_file = resolve_project_file(options.project)
        script_dir = (
            options.script_dir.expanduser().resolve()
            if options.script_dir
            else default_script_dir().resolve()
        )
        result = install(
            project_file,
            script_dir,
            options.force,
            options.dry_run,
        )
    except Exception as ex:
        result = {"ok": False, "error": str(ex)}

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
