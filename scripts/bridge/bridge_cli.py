#!/usr/bin/env python3
"""Submit commands to a bridge already started in the loaded CODESYS IDE."""

import argparse
import ctypes
from ctypes import wintypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid


SCHEMA_VERSION = 1
TERMINAL_STATES = {"completed", "failed", "expired"}
ACKNOWLEDGEABLE_STATES = TERMINAL_STATES | {"unknown_after_timeout"}
PUBLISH_RECOVERY_GRACE_SECONDS = 1.0
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
ACKED_RESPONSE_RETENTION_SECONDS = 7.0 * 24.0 * 60.0 * 60.0
ACK_TOMBSTONE_RETENTION_SECONDS = 30.0 * 24.0 * 60.0 * 60.0
RETENTION_SWEEP_INTERVAL_SECONDS = 60.0 * 60.0
RETENTION_MAX_REQUESTS_PER_SWEEP = 100
RETENTION_CLOCK_SKEW_SECONDS = 60.0


def write_json_atomic(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(
        path.name + "." + uuid.uuid4().hex + ".tmp"
    )
    try:
        temporary_path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary_path, path)
    finally:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass


def normalize_project_path(value) -> str:
    return os.path.normcase(os.path.abspath(str(value)))


def ready_mutex_name(project_path) -> str:
    encoded = normalize_project_path(project_path).encode("utf-8")
    return "Local\\CodesysSkill.Ready." + hashlib.sha256(encoded).hexdigest()


def acquire_ready_mutex(project_path, timeout_ms: int = 5000):
    """Serialize queue publication with Bridge startup and installation."""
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
    handle = kernel32.CreateMutexW(None, False, ready_mutex_name(project_path))
    if not handle:
        raise RuntimeError("request_admission_lock_create_failed")
    result = kernel32.WaitForSingleObject(handle, int(timeout_ms))
    if result not in (0x00000000, 0x00000080):
        kernel32.CloseHandle(handle)
        if result == 0x00000102:
            raise RuntimeError("request_admission_lock_timeout")
        raise RuntimeError("request_admission_lock_failed: %s" % result)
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


def load_ready(bridge_directory: Path) -> dict:
    ready_path = bridge_directory / "ready.json"
    if not ready_path.is_file():
        raise RuntimeError(
            "Bridge is not running. Run StartCodesysBridge.py once "
            "inside the loaded CODESYS IDE."
        )
    return json.loads(ready_path.read_text(encoding="utf-8"))


def require_running(bridge_directory: Path, expected_pid=None) -> dict:
    ready = load_ready(bridge_directory)
    if not isinstance(ready, dict) or ready.get("schemaVersion") != SCHEMA_VERSION:
        raise RuntimeError("ready.json has an unsupported schema")
    if ready.get("status") != "running":
        raise RuntimeError(
            "Bridge status is %r. Run StartCodesysBridge.py once."
            % ready.get("status")
        )
    session_id = ready.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        raise RuntimeError("ready.json has an invalid sessionId")
    ready_pid = ready.get("codesysPid")
    if isinstance(ready_pid, bool) or not isinstance(ready_pid, int):
        raise RuntimeError("ready.json has an invalid codesysPid")
    if ready_pid <= 0:
        raise RuntimeError("ready.json has an invalid codesysPid")
    try:
        alive = process_is_alive(ready_pid)
    except OSError as ex:
        raise RuntimeError(
            "Cannot verify whether CODESYS PID %s is alive: %s"
            % (ready_pid, ex)
        ) from ex
    if not alive:
        raise RuntimeError("ready.json is stale; start the bridge again")
    if expected_pid is not None and ready_pid != expected_pid:
        raise RuntimeError(
            "Bridge belongs to CODESYS PID %s, not requested PID %s"
            % (ready_pid, expected_pid)
        )
    ready_project_value = ready.get("projectPath")
    if not isinstance(ready_project_value, str) or not os.path.isabs(
        ready_project_value
    ):
        raise RuntimeError("ready.json has an invalid projectPath")
    ready_project = Path(ready_project_value).resolve()
    if ready_project.parent != bridge_directory.parent.resolve():
        raise RuntimeError("ready.json belongs to a different project")
    return ready


def ready_identity(ready: dict) -> tuple:
    return (
        ready.get("sessionId"),
        normalize_project_path(ready.get("projectPath")),
        int(ready.get("codesysPid")),
    )


def request_paths(bridge_directory: Path, request_id: str) -> dict:
    if not REQUEST_ID_PATTERN.match(request_id or ""):
        raise ValueError("Invalid --request-id")
    inbox = bridge_directory / "inbox"
    outbox = bridge_directory / "outbox"
    request_path = inbox / (request_id + ".request.json")
    return {
        "request": request_path,
        "processing": request_path.with_name(request_path.name + ".processing"),
        "expired": request_path.with_name(request_path.name + ".expired"),
        "response": outbox / (request_id + ".response.json"),
        "status": outbox / (request_id + ".status.json"),
        "observation": outbox / (request_id + ".observation.json"),
        "ack": outbox / (request_id + ".ack.json"),
    }


def read_json_if_exists(path: Path) -> dict | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def retention_policy() -> dict:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "requiresExplicitAcknowledgement": True,
        "unacknowledgedResponsesExpire": False,
        "acknowledgedResponseRetentionSeconds": (
            ACKED_RESPONSE_RETENTION_SECONDS
        ),
        "ackTombstoneRetentionSeconds": ACK_TOMBSTONE_RETENTION_SECONDS,
        "sweepIntervalSeconds": RETENTION_SWEEP_INTERVAL_SECONDS,
        "maxRequestsPerSweep": RETENTION_MAX_REQUESTS_PER_SWEEP,
        "idempotencyRecordsExpire": False,
    }


def _finite_ack_time(value, field_name: str) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError) as ex:
        raise ValueError("Invalid acknowledgement %s" % field_name) from ex
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("Invalid acknowledgement %s" % field_name)
    return value


def _require_terminal_response_identity(response: dict, request_id: str) -> None:
    operation = response.get("operation")
    session_id = response.get("sessionId")
    project_path = response.get("projectPath")
    codesys_pid = response.get("codesysPid")
    if not isinstance(operation, str) or not operation:
        raise ValueError("Durable response operation is invalid")
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("Durable response sessionId is invalid")
    if not isinstance(project_path, str) or not project_path:
        raise ValueError("Durable response projectPath is invalid")
    if not Path(project_path).is_absolute():
        raise ValueError("Durable response projectPath must be absolute")
    if (
        isinstance(codesys_pid, bool)
        or not isinstance(codesys_pid, int)
        or codesys_pid <= 0
    ):
        raise ValueError("Durable response codesysPid is invalid")
    if response.get("id") != request_id or response.get("requestId") != request_id:
        raise ValueError("Durable response requestId mismatch")


def _require_response_matches_state(response: dict, state: dict) -> None:
    if not isinstance(state, dict) or not state:
        raise ValueError("Durable response status evidence is missing")
    if state.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("Status evidence schema is invalid")
    if state.get("id") != response.get("requestId") or state.get(
        "requestId"
    ) != response.get("requestId"):
        raise ValueError("Durable response does not match status requestId")
    if not isinstance(state.get("operation"), str) or not state.get("operation"):
        raise ValueError("Status evidence operation is invalid")
    if not isinstance(state.get("sessionId"), str) or not state.get("sessionId"):
        raise ValueError("Status evidence sessionId is invalid")
    if (
        not isinstance(state.get("projectPath"), str)
        or not state.get("projectPath")
        or not Path(state.get("projectPath")).is_absolute()
    ):
        raise ValueError("Status evidence projectPath is invalid")
    for field_name in ("operation", "sessionId"):
        if response.get(field_name) != state.get(field_name):
            raise ValueError(
                "Durable response %s does not match status evidence"
                % field_name
            )
    if os.path.normcase(os.path.abspath(response["projectPath"])) != os.path.normcase(
        os.path.abspath(state.get("projectPath"))
    ):
        raise ValueError(
            "Durable response projectPath does not match status evidence"
        )
    state_pid = state.get("codesysPid")
    if isinstance(state_pid, bool) or not isinstance(state_pid, int):
        raise ValueError("Status evidence codesysPid is invalid")
    if state_pid <= 0 or state_pid != response["codesysPid"]:
        raise ValueError("Durable response codesysPid does not match status evidence")
    if state.get("status") != response.get("status"):
        raise ValueError("Durable response status does not match status evidence")
    if not isinstance(state.get("ok"), bool) or state.get("ok") != response.get(
        "ok"
    ):
        raise ValueError("Durable response result does not match status evidence")


def _require_response_matches_request(response: dict, request: dict) -> None:
    if not isinstance(request, dict):
        raise ValueError("Durable response request evidence is invalid")
    if request.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("Request evidence schema is invalid")
    if request.get("id") != response.get("requestId"):
        raise ValueError("Durable response does not match request evidence id")
    if request.get("command") != response.get("operation"):
        raise ValueError("Durable response does not match request operation")
    target = request.get("target")
    if not isinstance(target, dict):
        raise ValueError("Request evidence target is invalid")
    if not isinstance(target.get("sessionId"), str) or not target.get("sessionId"):
        raise ValueError("Request evidence sessionId is invalid")
    if (
        not isinstance(target.get("projectPath"), str)
        or not target.get("projectPath")
        or not Path(target.get("projectPath")).is_absolute()
    ):
        raise ValueError("Request evidence projectPath is invalid")
    if target.get("sessionId") != response.get("sessionId"):
        raise ValueError("Durable response does not match request sessionId")
    if os.path.normcase(os.path.abspath(target.get("projectPath"))) != os.path.normcase(
        os.path.abspath(response["projectPath"])
    ):
        raise ValueError("Durable response does not match request projectPath")
    target_pid = target.get("codesysPid")
    if isinstance(target_pid, bool) or not isinstance(target_pid, int):
        raise ValueError("Request evidence codesysPid is invalid")
    if target_pid <= 0 or target_pid != response["codesysPid"]:
        raise ValueError("Durable response does not match request codesysPid")


def validate_ack_marker(
    marker: dict,
    request_id: str,
    now: float | None = None,
) -> dict:
    if not isinstance(marker, dict):
        raise ValueError("Acknowledgement marker must be a JSON object")
    if marker.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("Acknowledgement marker schema is unsupported")
    if marker.get("id") != request_id or marker.get("requestId") != request_id:
        raise ValueError("Acknowledgement marker requestId mismatch")
    if marker.get("status") not in ACKNOWLEDGEABLE_STATES:
        raise ValueError("Acknowledgement marker status is invalid")
    if not isinstance(marker.get("ok"), bool):
        raise ValueError("Acknowledgement marker ok field is invalid")
    for field_name in (
        "operation",
        "sessionId",
        "projectPath",
        "codesysPid",
    ):
        if field_name not in marker:
            raise ValueError(
                "Acknowledgement marker %s is missing" % field_name
            )
    _require_terminal_response_identity(marker, request_id)
    response_hash = str(marker.get("responseSha256") or "").lower()
    if not re.match(r"^[0-9a-f]{64}$", response_hash):
        raise ValueError("Acknowledgement marker response hash is invalid")
    acknowledged_at = _finite_ack_time(
        marker.get("acknowledgedAtUnix"), "acknowledgedAtUnix"
    )
    cleanup_at = _finite_ack_time(
        marker.get("cleanupEligibleAtUnix"), "cleanupEligibleAtUnix"
    )
    tombstone_at = _finite_ack_time(
        marker.get("tombstoneExpiresAtUnix"), "tombstoneExpiresAtUnix"
    )
    if abs(
        cleanup_at
        - (acknowledged_at + ACKED_RESPONSE_RETENTION_SECONDS)
    ) > 0.000001:
        raise ValueError("Acknowledgement cleanup lifetime is invalid")
    if abs(
        tombstone_at
        - (acknowledged_at + ACK_TOMBSTONE_RETENTION_SECONDS)
    ) > 0.000001:
        raise ValueError("Acknowledgement tombstone lifetime is invalid")
    current_time = time.time() if now is None else _finite_ack_time(
        now, "currentTime"
    )
    if acknowledged_at > current_time + RETENTION_CLOCK_SKEW_SECONDS:
        raise ValueError("Acknowledgement time is in the future")
    result = dict(marker)
    result["responseSha256"] = response_hash
    return result


def load_ack_marker(paths: dict, request_id: str) -> dict | None:
    marker = read_json_if_exists(paths["ack"])
    if marker is None:
        return None
    return validate_ack_marker(marker, request_id)


def _durable_response_bytes(paths: dict, request_id: str) -> tuple[bytes, dict]:
    if not paths["response"].is_file():
        raise ValueError(
            "Only a request with a durable terminal response can be acknowledged"
        )
    raw = paths["response"].read_bytes()
    try:
        response = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as ex:
        raise ValueError("Durable response is not valid JSON") from ex
    if not isinstance(response, dict):
        raise ValueError("Durable response must be a JSON object")
    if response.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("Durable response schema is unsupported")
    _require_terminal_response_identity(response, request_id)
    if response.get("status") not in ACKNOWLEDGEABLE_STATES:
        raise ValueError(
            "Only a request with a durable terminal response can be acknowledged"
        )
    if not isinstance(response.get("ok"), bool):
        raise ValueError("Durable response ok field must be boolean")
    state = read_json_if_exists(paths["status"])
    _require_response_matches_state(response, state)
    for evidence_name in ("request", "processing", "expired"):
        evidence_path = paths[evidence_name]
        if evidence_path.is_file():
            request = read_json_if_exists(evidence_path)
            _require_response_matches_request(response, request)
    return raw, response


def acknowledge_response(
    paths: dict,
    request_id: str,
    now: float | None = None,
) -> dict:
    raw, response = _durable_response_bytes(paths, request_id)
    response_hash = hashlib.sha256(raw).hexdigest()
    existing = load_ack_marker(paths, request_id)
    if existing is not None:
        if existing.get("responseSha256") != response_hash:
            raise ValueError(
                "Acknowledgement marker does not match the durable response"
            )
        if existing.get("status") != response.get("status") or bool(
            existing.get("ok")
        ) != bool(response.get("ok")):
            raise ValueError(
                "Acknowledgement marker does not match the terminal result"
            )
        for field_name in (
            "operation",
            "sessionId",
            "projectPath",
            "codesysPid",
        ):
            if existing.get(field_name) != response.get(field_name):
                raise ValueError(
                    "Acknowledgement marker does not match response %s"
                    % field_name
                )
        return existing
    acknowledged_at = time.time() if now is None else _finite_ack_time(
        now, "currentTime"
    )
    marker = {
        "schemaVersion": SCHEMA_VERSION,
        "id": request_id,
        "requestId": request_id,
        "status": response.get("status"),
        "ok": bool(response.get("ok")),
        "operation": response.get("operation"),
        "sessionId": response.get("sessionId"),
        "projectPath": response.get("projectPath"),
        "codesysPid": response.get("codesysPid"),
        "responseSha256": response_hash,
        "acknowledgedAtUnix": acknowledged_at,
        "cleanupEligibleAtUnix": (
            acknowledged_at + ACKED_RESPONSE_RETENTION_SECONDS
        ),
        "tombstoneExpiresAtUnix": (
            acknowledged_at + ACK_TOMBSTONE_RETENTION_SECONDS
        ),
    }
    # Publishing this marker is the acknowledgement commit.  The IDE-side
    # sweeper is the only component that later removes request artifacts.
    write_json_atomic(paths["ack"], marker)
    return marker


def acknowledged_summary(marker: dict) -> dict:
    return normalize_response_fields(
        {
            "schemaVersion": SCHEMA_VERSION,
            "id": marker.get("requestId"),
            "requestId": marker.get("requestId"),
            "ok": bool(marker.get("ok")),
            "status": marker.get("status"),
            "operation": marker.get("operation"),
            "sessionId": marker.get("sessionId"),
            "projectPath": marker.get("projectPath"),
            "codesysPid": marker.get("codesysPid"),
            "result": None,
            "diagnostics": None,
            "error": None,
            "retentionNotice": (
                "The explicitly acknowledged response payload was removed "
                "by the retention policy."
            ),
        }
    )


def write_request_status(
    paths: dict,
    request: dict,
    status: str,
    **extra,
) -> dict:
    previous = read_json_if_exists(paths["status"]) or {}
    target = request.get("target") or {}
    value = {
        "schemaVersion": SCHEMA_VERSION,
        "id": request.get("id"),
        "requestId": request.get("id"),
        "status": status,
        "operation": request.get("command") or previous.get("operation"),
        "sessionId": target.get("sessionId") or previous.get("sessionId"),
        "projectPath": target.get("projectPath") or previous.get("projectPath"),
        "codesysPid": target.get("codesysPid") or previous.get("codesysPid"),
        "createdAtUnix": request.get("createdAtUnix")
        or previous.get("createdAtUnix"),
        "expiresAtUnix": request.get("expiresAtUnix")
        or previous.get("expiresAtUnix"),
        "updatedAtUnix": time.time(),
    }
    value.update(extra)
    write_json_atomic(paths["status"], value)
    return value


def bridge_metadata(ready: dict) -> dict:
    return {
        "mode": ready.get("mode"),
        "codesysPid": ready.get("codesysPid"),
        "projectPath": ready.get("projectPath"),
        "sessionId": ready.get("sessionId"),
    }


def normalize_response_fields(response: dict) -> dict:
    response.setdefault("schemaVersion", SCHEMA_VERSION)
    response.setdefault("result", None)
    response.setdefault("diagnostics", None)
    response.setdefault("error", None)
    return response


def write_timeout_observation(paths: dict, request: dict, state: dict) -> dict:
    value = {
        "schemaVersion": SCHEMA_VERSION,
        "id": request.get("id"),
        "requestId": request.get("id"),
        "status": "unknown_after_timeout",
        "operation": request.get("command"),
        "sessionId": (request.get("target") or {}).get("sessionId"),
        "projectPath": (request.get("target") or {}).get("projectPath"),
        "codesysPid": (request.get("target") or {}).get("codesysPid"),
        "lastKnownStatus": state.get("status"),
        "observedAtUnix": time.time(),
    }
    write_json_atomic(paths["observation"], value)
    return value


def load_persisted_response(paths: dict, ready: dict | None = None) -> dict | None:
    response = read_json_if_exists(paths["response"])
    if response is None:
        return None
    normalize_response_fields(response)
    state = read_json_if_exists(paths["status"])
    if state is not None:
        response["requestState"] = state
    if ready is not None:
        response["bridge"] = bridge_metadata(ready)
    return response


def timeout_result(
    paths: dict,
    request: dict,
    ready: dict,
) -> dict:
    """Withdraw only a definitely queued request; never touch .processing."""
    response = load_persisted_response(paths, ready)
    if response is not None:
        return response

    state = read_json_if_exists(paths["status"]) or {}
    current_status = state.get("status")
    if current_status in TERMINAL_STATES:
        return normalize_response_fields(
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request["id"],
                "requestId": request["id"],
                "ok": current_status == "completed" and bool(state.get("ok")),
                "status": current_status,
                "operation": request["command"],
                "sessionId": ready.get("sessionId"),
                "projectPath": ready.get("projectPath"),
                "codesysPid": ready.get("codesysPid"),
                "error": "Terminal state exists but its response is unavailable",
                "requestState": state,
                "bridge": bridge_metadata(ready),
            }
        )
    if paths["processing"].exists() or current_status in (
        "processing",
        "unknown_after_timeout",
    ):
        unknown = write_timeout_observation(paths, request, state)
        return normalize_response_fields({
            "schemaVersion": SCHEMA_VERSION,
            "id": request["id"],
            "requestId": request["id"],
            "ok": False,
            "status": "unknown_after_timeout",
            "operation": request["command"],
            "sessionId": ready.get("sessionId"),
            "projectPath": ready.get("projectPath"),
            "codesysPid": ready.get("codesysPid"),
            "error": (
                "Timed out after the IDE claimed the request; query this "
                "requestId for its final result."
            ),
            "requestState": unknown,
            "bridge": bridge_metadata(ready),
        })

    if current_status == "queued" and paths["request"].exists():
        try:
            # This atomic rename wins only while the request is still queued.
            paths["request"].rename(paths["expired"])
        except FileNotFoundError:
            pass
        else:
            expired = write_request_status(
                paths,
                request,
                "expired",
                ok=False,
                expiredAtUnix=time.time(),
            )
            response = normalize_response_fields({
                "schemaVersion": SCHEMA_VERSION,
                "id": request["id"],
                "requestId": request["id"],
                "ok": False,
                "status": "expired",
                "operation": request["command"],
                "sessionId": ready.get("sessionId"),
                "projectPath": ready.get("projectPath"),
                "codesysPid": ready.get("codesysPid"),
                "error": (
                    "Timed out before the IDE claimed the request; the queued "
                    "request was safely withdrawn."
                ),
                "requestState": expired,
                "bridge": bridge_metadata(ready),
            })
            # Persist the client-side terminal result for later requestId lookup.
            write_json_atomic(paths["response"], response)
            return response

    # Resolve races with the dispatcher before declaring an ambiguous result.
    response = load_persisted_response(paths, ready)
    if response is not None:
        return response
    state = read_json_if_exists(paths["status"]) or state
    if state.get("status") in TERMINAL_STATES:
        return normalize_response_fields({
            "schemaVersion": SCHEMA_VERSION,
            "id": request["id"],
            "requestId": request["id"],
            "ok": state.get("status") == "completed" and bool(state.get("ok")),
            "status": state.get("status"),
            "operation": request["command"],
            "error": "Terminal request state exists but its response is unavailable",
            "requestState": state,
            "bridge": bridge_metadata(ready),
        })
    unknown = write_timeout_observation(paths, request, state)
    return normalize_response_fields({
        "schemaVersion": SCHEMA_VERSION,
        "id": request["id"],
        "requestId": request["id"],
        "ok": False,
        "status": "unknown_after_timeout",
        "operation": request["command"],
        "sessionId": ready.get("sessionId"),
        "projectPath": ready.get("projectPath"),
        "codesysPid": ready.get("codesysPid"),
        "error": (
            "Timed out while request ownership was changing; query this "
            "requestId for its final result."
        ),
        "requestState": unknown,
        "bridge": bridge_metadata(ready),
    })


def query_request(
    bridge_directory: Path,
    request_id: str,
    acknowledge: bool = False,
) -> dict:
    paths = request_paths(bridge_directory, request_id)
    ack_marker = load_ack_marker(paths, request_id)
    durable_response = paths["response"].is_file()
    response = load_persisted_response(paths) if durable_response else None
    state = read_json_if_exists(paths["status"]) or {}

    if response is not None and ack_marker is not None:
        # Re-read the durable bytes and require the acknowledgement to remain
        # bound to the exact response that was explicitly consumed.
        ack_marker = acknowledge_response(paths, request_id)
    if response is None and ack_marker is not None:
        response = acknowledged_summary(ack_marker)
    elif response is None and paths["expired"].is_file():
        try:
            request = read_json_if_exists(paths["expired"]) or {}
        except Exception:
            request = {}
        request.setdefault("id", request_id)
        recovered = write_request_status(
            paths,
            request,
            "expired",
            ok=False,
            recoveredFrom="expired_queue_evidence",
            expiredAtUnix=time.time(),
        )
        response = normalize_response_fields(
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request_id,
                "requestId": request_id,
                "ok": False,
                "status": "expired",
                "operation": request.get("command")
                or state.get("operation"),
                "sessionId": (request.get("target") or {}).get("sessionId")
                or state.get("sessionId"),
                "projectPath": (request.get("target") or {}).get("projectPath")
                or state.get("projectPath"),
                "codesysPid": (request.get("target") or {}).get("codesysPid")
                or state.get("codesysPid"),
                "error": "Queued request was withdrawn before IDE execution",
                "requestState": recovered,
            }
        )
        write_json_atomic(paths["response"], response)
        durable_response = True
    elif response is None and paths["processing"].is_file():
        try:
            request = read_json_if_exists(paths["processing"]) or {}
        except Exception:
            request = {}
        request.setdefault("id", request_id)
        request.setdefault("command", state.get("operation"))
        observation = write_timeout_observation(paths, request, state)
        response = normalize_response_fields(
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request_id,
                "requestId": request_id,
                "ok": False,
                "status": "unknown_after_timeout",
                "operation": request.get("command"),
                "sessionId": observation.get("sessionId"),
                "projectPath": observation.get("projectPath"),
                "codesysPid": observation.get("codesysPid"),
                "error": "IDE claimed the request; its final result is not known",
                "requestState": observation,
            }
        )
    elif response is None and paths["request"].is_file():
        try:
            request = read_json_if_exists(paths["request"]) or {}
        except Exception:
            request = {}
        response = normalize_response_fields(
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request_id,
                "requestId": request_id,
                "ok": False,
                "status": "queued",
                "operation": request.get("command")
                or state.get("operation"),
                "sessionId": (request.get("target") or {}).get("sessionId")
                or state.get("sessionId"),
                "projectPath": (request.get("target") or {}).get("projectPath")
                or state.get("projectPath"),
                "codesysPid": (request.get("target") or {}).get("codesysPid")
                or state.get("codesysPid"),
                "error": "Request is queued",
                "requestState": state,
            }
        )
    elif response is None and state:
        status = state.get("status")
        missing_publication = status == "queued"
        expires_at = state.get("expiresAtUnix")
        updated_at = float(state.get("updatedAtUnix") or 0)
        if missing_publication and expires_at is not None and time.time() >= float(
            expires_at
        ):
            status = "expired"
            error = "Request expired before its queue file was published"
        elif missing_publication and (
            time.time() - updated_at >= PUBLISH_RECOVERY_GRACE_SECONDS
        ):
            status = "failed"
            error = "Request queue publication was interrupted"
        elif status in ("processing", "unknown_after_timeout"):
            status = "unknown_after_timeout"
            error = "IDE processing ended without a durable final response"
        elif status == "completed":
            error = "Completed state exists but its response is unavailable"
        elif status in ("failed", "expired"):
            error = "Terminal state exists but its response is unavailable"
        else:
            error = "Request has not reached a final state"
        response = normalize_response_fields(
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request_id,
                "requestId": request_id,
                "ok": status == "completed" and bool(state.get("ok")),
                "status": status,
                "operation": state.get("operation"),
                "sessionId": state.get("sessionId"),
                "projectPath": state.get("projectPath"),
                "codesysPid": state.get("codesysPid"),
                "error": error,
                "requestState": state,
            }
        )
        if missing_publication and status in TERMINAL_STATES:
            recovered = dict(state)
            recovered["status"] = status
            recovered["ok"] = False
            recovered["recoveredFrom"] = "missing_queue_publication"
            recovered["updatedAtUnix"] = time.time()
            write_json_atomic(paths["status"], recovered)
            response["requestState"] = recovered
            write_json_atomic(paths["response"], response)
            durable_response = True
    elif response is None:
        observation = read_json_if_exists(paths["observation"])
        if observation is None:
            raise FileNotFoundError("No request state exists for %s" % request_id)
        response = normalize_response_fields(
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request_id,
                "requestId": request_id,
                "ok": False,
                "status": "unknown_after_timeout",
                "operation": observation.get("operation"),
                "sessionId": observation.get("sessionId"),
                "projectPath": observation.get("projectPath"),
                "codesysPid": observation.get("codesysPid"),
                "error": "Request result remains unknown",
                "requestState": observation,
            }
        )

    normalize_response_fields(response)
    status = response.get("status")
    if acknowledge:
        if ack_marker is not None and not durable_response:
            # A repeated acknowledgement remains idempotent while the compact
            # tombstone is retained.
            marker = ack_marker
        elif not durable_response or status not in ACKNOWLEDGEABLE_STATES:
            raise ValueError(
                "Only a request with a durable terminal response can be acknowledged"
            )
        else:
            marker = acknowledge_response(paths, request_id)
        response["acknowledged"] = True
        response["acknowledgement"] = marker
    else:
        response["acknowledged"] = ack_marker is not None
        if ack_marker is not None:
            response["acknowledgement"] = ack_marker
    response["responseRetained"] = bool(durable_response)
    return response


def submit(
    bridge_directory: Path,
    command: str,
    args: dict,
    timeout: float,
    codesys_pid=None,
    idempotency_key=None,
    maintenance_token=None,
    maintenance_operation_id=None,
):
    ready = require_running(bridge_directory, codesys_pid)
    if bool(maintenance_token) != bool(maintenance_operation_id):
        raise ValueError(
            "maintenance token and operation id must be supplied together"
        )
    admission_mutex = acquire_ready_mutex(ready.get("projectPath"))
    try:
        locked_ready = require_running(bridge_directory, codesys_pid)
        if ready_identity(locked_ready) != ready_identity(ready):
            raise RuntimeError(
                "Bridge session changed while request admission was waiting"
            )
        ready = locked_ready
        request_id = uuid.uuid4().hex
        paths = request_paths(bridge_directory, request_id)
        created_at = time.time()
        request = {
            "schemaVersion": SCHEMA_VERSION,
            "id": request_id,
            "command": command,
            "args": args,
            "target": {
                "sessionId": ready.get("sessionId"),
                "projectPath": ready.get("projectPath"),
                "codesysPid": ready.get("codesysPid"),
            },
            "createdAtUnix": created_at,
            "expiresAtUnix": created_at + timeout,
        }
        if idempotency_key:
            request["idempotencyKey"] = idempotency_key
        if maintenance_token:
            # This capability is used only by project_guard.py.  It is consumed
            # by the IDE-side dispatcher and is never copied into the response.
            request["maintenanceToken"] = str(maintenance_token)
            request["maintenanceOperationId"] = str(
                maintenance_operation_id
            )

        # Publish state then queue evidence while the same project mutex held by
        # the installer prevents its final gate/commit from crossing admission.
        write_request_status(
            paths, request, "queued", queuedAtUnix=time.time()
        )
        write_json_atomic(paths["request"], request)
    finally:
        release_ready_mutex(admission_mutex)

    deadline = time.time() + timeout
    while time.time() < deadline:
        response = load_persisted_response(paths, ready)
        if response is not None:
            return response
        time.sleep(0.05)

    return timeout_result(paths, request, ready)


def read_optional_text(path) -> str | None:
    if path is None:
        return None
    return path.read_text(encoding="utf-8")


def st_selector(options) -> dict:
    result = {}
    if options.path:
        result["path"] = options.path
    if options.guid:
        result["guid"] = options.guid
    return result


def st_change_args(options) -> dict:
    result = st_selector(options)
    for source, target in (
        ("parent_path", "parentPath"),
        ("parent_guid", "parentGuid"),
        ("name", "name"),
        ("object_type", "objectType"),
        ("return_type", "returnType"),
        ("expected_hash", "expectedHash"),
    ):
        value = getattr(options, source)
        if value is not None:
            result[target] = value
    declaration = read_optional_text(options.declaration_file)
    implementation = read_optional_text(options.implementation_file)
    append_declaration = read_optional_text(options.append_declaration_file)
    append_implementation = read_optional_text(options.append_implementation_file)
    if declaration is not None:
        result["declaration"] = declaration
    if implementation is not None:
        result["implementation"] = implementation
    if append_declaration is not None:
        result["appendDeclaration"] = append_declaration
    if append_implementation is not None:
        result["appendImplementation"] = append_implementation
    return result


def data_change_args(options) -> dict:
    result = st_selector(options)
    for source, target in (
        ("parent_path", "parentPath"),
        ("parent_guid", "parentGuid"),
        ("name", "name"),
        ("object_type", "objectType"),
        ("base_type", "baseType"),
        ("expected_hash", "expectedHash"),
    ):
        value = getattr(options, source)
        if value is not None:
            result[target] = value
    declaration = read_optional_text(options.declaration_file)
    if declaration is not None:
        result["declaration"] = declaration
    return result


def reference_analysis_args(options) -> dict:
    result = {}
    for source, target in (
        ("max_objects", "maxObjects"),
        ("max_source_bytes", "maxSourceBytes"),
        ("max_tokens", "maxTokens"),
        ("max_references", "maxReferences"),
        ("max_duration_ms", "maxDurationMs"),
        ("boolean_threshold", "booleanThreshold"),
    ):
        value = getattr(options, source)
        if value is not None:
            result[target] = value
    return result


def stop_bridge(bridge_directory: Path, timeout: float, codesys_pid=None) -> dict:
    ready = require_running(bridge_directory, codesys_pid)
    session_id = ready.get("sessionId")
    write_json_atomic(
        bridge_directory / "stop",
        {
            "schemaVersion": SCHEMA_VERSION,
            "sessionId": session_id,
            "codesysPid": ready.get("codesysPid"),
            "projectPath": ready.get("projectPath"),
            "requestedAtUnix": time.time(),
        },
    )
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = load_ready(bridge_directory)
        if (
            current.get("status") == "stopped"
            and current.get("sessionId") == session_id
        ):
            return {"ok": True, "result": current}
        time.sleep(0.05)
    raise TimeoutError("Timed out waiting for the bridge to stop")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=(
            "status",
            "request-status",
            "stop",
            "project-state",
            "read-device-tree",
            "probe-capabilities",
            "list-st-objects",
            "read-st-object",
            "create-st-object",
            "update-st-object",
            "delete-st-method",
            "list-data-objects",
            "read-data-object",
            "create-data-object",
            "update-data-object",
            "save-project",
            "build-project",
            "apply-st-change",
            "apply-data-change",
            "index-references",
            "analyze-impact",
            "lint-control-logic",
            "add-method",
            "close-project",
            "exit-ide",
        ),
    )
    parser.add_argument(
        "--bridge-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
    )
    parser.add_argument("--codesys-pid", type=int)
    parser.add_argument("--request-id")
    parser.add_argument("--ack", action="store_true")
    parser.add_argument("--idempotency-key")
    parser.add_argument("--max-depth", type=int, default=8)
    parser.add_argument("--max-nodes", type=int, default=1000)
    parser.add_argument("--parent-name", default="Main_PRG")
    parser.add_argument("--method-name", default="M_Test")
    parser.add_argument("--path")
    parser.add_argument("--guid")
    parser.add_argument("--parent-path")
    parser.add_argument("--parent-guid")
    parser.add_argument("--name")
    parser.add_argument(
        "--object-type",
        choices=(
            "PRG",
            "FUNCTION_BLOCK",
            "FUNCTION",
            "METHOD",
            "STRUCTURE",
            "ENUMERATION",
            "ALIAS",
            "UNION",
            "GVL",
        ),
    )
    parser.add_argument("--return-type")
    parser.add_argument("--base-type")
    parser.add_argument("--expected-hash")
    parser.add_argument(
        "--change-kind",
        choices=(
            "implementation",
            "interface",
            "rename",
            "delete",
            "type_layout",
            "enum_values",
            "global_variables",
        ),
    )
    parser.add_argument("--max-objects", type=int)
    parser.add_argument("--max-source-bytes", type=int)
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--max-references", type=int)
    parser.add_argument("--max-duration-ms", type=int)
    parser.add_argument("--boolean-threshold", type=int)
    parser.add_argument("--declaration-file", type=Path)
    parser.add_argument("--implementation-file", type=Path)
    parser.add_argument("--append-declaration-file", type=Path)
    parser.add_argument("--append-implementation-file", type=Path)
    parser.add_argument(
        "--change-operation",
        choices=("create", "update"),
    )
    parser.add_argument("--no-save", action="store_true")
    parser.add_argument("--timeout", type=float)
    options = parser.parse_args()
    if options.timeout is None:
        options.timeout = 120.0 if options.command in (
            "build-project",
            "apply-st-change",
            "apply-data-change",
        ) else (30.0 if options.command in (
            "index-references",
            "analyze-impact",
            "lint-control-logic",
        ) else 10.0)
    if options.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    bridge_directory = options.bridge_dir.resolve()

    try:
        if options.command == "status":
            ready = load_ready(bridge_directory)
            ready.setdefault("retentionPolicy", retention_policy())
            retention = read_json_if_exists(bridge_directory / "retention.json")
            if retention is not None:
                ready["retention"] = retention
            ready_pid = ready.get("codesysPid")
            ready["processAlive"] = bool(
                ready_pid and process_is_alive(int(ready_pid))
            )
            running = ready.get("status") == "running" and ready["processAlive"]
            response = {"ok": running, "result": ready}
            if not running:
                response["error"] = "Bridge is not running; start StartCodesysBridge.py in the target IDE"
        elif options.command == "request-status":
            if not options.request_id:
                raise ValueError("--request-id is required")
            response = query_request(
                bridge_directory,
                options.request_id,
                options.ack,
            )
        elif options.command == "stop":
            response = stop_bridge(
                bridge_directory,
                options.timeout,
                options.codesys_pid,
            )
        else:
            if options.command == "read-device-tree":
                command = "read_device_tree"
                command_args = {
                    "maxDepth": options.max_depth,
                    "maxNodes": options.max_nodes,
                }
            elif options.command == "project-state":
                command = "project_state"
                command_args = {}
            elif options.command == "probe-capabilities":
                command = "probe_capabilities"
                command_args = {}
            elif options.command == "list-st-objects":
                command = "st_objects"
                command_args = {"operation": "list"}
            elif options.command == "read-st-object":
                command = "st_objects"
                command_args = st_selector(options)
                command_args["operation"] = "read"
            elif options.command == "create-st-object":
                command = "st_objects"
                command_args = st_change_args(options)
                command_args["operation"] = "create"
            elif options.command == "update-st-object":
                if not options.expected_hash:
                    raise ValueError("--expected-hash is required")
                command = "st_objects"
                command_args = st_change_args(options)
                command_args["operation"] = "update"
            elif options.command == "delete-st-method":
                if not options.expected_hash:
                    raise ValueError("--expected-hash is required")
                command = "st_objects"
                command_args = st_selector(options)
                command_args["operation"] = "delete"
                command_args["expectedHash"] = options.expected_hash
                command_args["save"] = not options.no_save
            elif options.command == "list-data-objects":
                command = "data_objects"
                command_args = {"operation": "list"}
            elif options.command == "read-data-object":
                command = "data_objects"
                command_args = st_selector(options)
                command_args["operation"] = "read"
            elif options.command == "create-data-object":
                command = "data_objects"
                command_args = data_change_args(options)
                command_args["operation"] = "create"
            elif options.command == "update-data-object":
                if not options.expected_hash:
                    raise ValueError("--expected-hash is required")
                command = "data_objects"
                command_args = data_change_args(options)
                command_args["operation"] = "update"
            elif options.command == "save-project":
                command = "save_project"
                command_args = {}
            elif options.command == "build-project":
                command = "build_project"
                command_args = {"save": not options.no_save}
            elif options.command == "apply-st-change":
                if not options.change_operation:
                    raise ValueError("--change-operation is required")
                if (
                    options.change_operation == "update"
                    and not options.expected_hash
                ):
                    raise ValueError("--expected-hash is required for update")
                command = "apply_st_change"
                command_args = {
                    "changeOperation": options.change_operation,
                    "change": st_change_args(options),
                }
            elif options.command == "apply-data-change":
                if not options.change_operation:
                    raise ValueError("--change-operation is required")
                if (
                    options.change_operation == "update"
                    and not options.expected_hash
                ):
                    raise ValueError("--expected-hash is required for update")
                command = "apply_data_change"
                command_args = {
                    "changeOperation": options.change_operation,
                    "change": data_change_args(options),
                }
            elif options.command == "index-references":
                command = "reference_analysis"
                command_args = reference_analysis_args(options)
                command_args["operation"] = "index"
            elif options.command == "analyze-impact":
                if not options.path and not options.guid:
                    raise ValueError("one of --path or --guid is required")
                command = "reference_analysis"
                command_args = reference_analysis_args(options)
                command_args.update(st_selector(options))
                command_args["operation"] = "impact"
                if options.expected_hash:
                    command_args["expectedHash"] = options.expected_hash
                if options.change_kind:
                    command_args["changeKind"] = options.change_kind
            elif options.command == "lint-control-logic":
                command = "reference_analysis"
                command_args = reference_analysis_args(options)
                command_args["operation"] = "lint"
            elif options.command == "add-method":
                command = "add_method"
                command_args = {
                    "parentName": options.parent_name,
                    "methodName": options.method_name,
                    "save": not options.no_save,
                }
            elif options.command == "close-project":
                command = "close_project"
                command_args = {"save": not options.no_save}
            else:
                command = "exit_ide"
                command_args = {"save": not options.no_save}
            response = submit(
                bridge_directory,
                command,
                command_args,
                options.timeout,
                options.codesys_pid,
                options.idempotency_key,
            )
            if options.command == "exit-ide" and response.get("ok"):
                exit_pid = int(response["bridge"]["codesysPid"])
                deadline = time.time() + options.timeout
                while time.time() < deadline and process_is_alive(exit_pid):
                    time.sleep(0.05)
                exited = not process_is_alive(exit_pid)
                response.setdefault("result", {})["ideExited"] = exited
                if not exited:
                    response["ok"] = False
                    response["error"] = "CODESYS did not exit before timeout"
    except Exception as ex:
        response = {"ok": False, "error": str(ex)}

    normalize_response_fields(response)
    json.dump(response, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if response.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
