# -*- coding: utf-8 -*-
"""Dispatch one allow-listed bridge request inside CODESYS.

The dispatcher owns the IDE-side half of the file queue protocol.  Requests are
claimed with an atomic rename, their state is persisted independently from the
response, and responses are retained until a client explicitly acknowledges
them.  Keep this module compatible with IronPython 2.7.
"""

import hashlib
import json
import os
import re
import time
import traceback

try:
    import imp
except ImportError:  # ``imp`` was removed from newer CPython releases.
    import importlib.util

    class _ImpCompatibility(object):
        @staticmethod
        def load_source(module_name, path):
            spec = importlib.util.spec_from_file_location(module_name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

    imp = _ImpCompatibility()

try:
    from System import Guid
    from System.Diagnostics import Process
    from System.IO import File
    from System.IO import StreamWriter
    from System.Text import UTF8Encoding
    from System.Threading import AbandonedMutexException, Mutex
except ImportError:  # Allows the queue protocol to be tested with CPython.
    import uuid

    Guid = None
    Process = None
    File = None
    StreamWriter = None
    UTF8Encoding = None
    Mutex = None
    AbandonedMutexException = None


SCHEMA_VERSION = 1
ALLOWED_HANDLERS = {
    "apply_data_change": "apply_data_change.py",
    "apply_st_change": "apply_st_change.py",
    "add_method": "add_method.py",
    "build_project": "build_project.py",
    "close_project": "close_project.py",
    "exit_ide": "exit_ide.py",
    "probe_capabilities": "probe_capabilities.py",
    "project_state": "project_state.py",
    "read_device_tree": "read_device_tree.py",
    "reference_analysis": "reference_analysis.py",
    "save_project": "save_project.py",
    "data_objects": "data_objects.py",
    "st_objects": "st_objects.py",
}
MUTATING_COMMANDS = set(
    (
        "apply_data_change",
        "apply_st_change",
        "add_method",
        "build_project",
        "close_project",
        "exit_ide",
        "save_project",
    )
)
READ_ONLY_COMMANDS = set(
    (
        "probe_capabilities",
        "project_state",
        "read_device_tree",
        "reference_analysis",
    )
)
TERMINAL_STATES = set(("completed", "failed", "expired"))
ACKNOWLEDGEABLE_STATES = set(
    ("completed", "failed", "expired", "unknown_after_timeout")
)
REQUEST_SUFFIX = ".request.json"
PROCESSING_SUFFIX = REQUEST_SUFFIX + ".processing"
ACK_SUFFIX = ".ack.json"
RETENTION_REQUEST_ID_PATTERN = re.compile(r"\A[A-Za-z0-9_-]{1,128}\Z")
ACKED_RESPONSE_RETENTION_SECONDS = 7.0 * 24.0 * 60.0 * 60.0
ACK_TOMBSTONE_RETENTION_SECONDS = 30.0 * 24.0 * 60.0 * 60.0
RETENTION_SWEEP_INTERVAL_SECONDS = 60.0 * 60.0
RETENTION_MAX_REQUESTS_PER_SWEEP = 100
RETENTION_CLOCK_SKEW_SECONDS = 60.0
MAINTENANCE_LEASE_NAME = "maintenance.json"
MAINTENANCE_MAX_TTL_SECONDS = 3600.0
MAINTENANCE_HARD_LIFETIME_SECONDS = 7200.0
MAINTENANCE_CLOCK_SKEW_SECONDS = 60.0
OPERATION_ID_PATTERN = re.compile(
    r"\A[a-z0-9](?:[a-z0-9._-]{0,126}[a-z0-9_-])?\Z"
)
AUDIT_SCHEMA_VERSION = 1
AUDIT_SOURCE_FIELDS = set(
    (
        "appenddeclaration",
        "appendimplementation",
        "declaration",
        "implementation",
        "rawsource",
        "source",
        "sourcecode",
        "sourcetext",
        "stsource",
    )
)
AUDIT_DIAGNOSTIC_CONTAINERS = set(
    (
        "completionmessage",
        "completionmessages",
        "diagnostic",
        "diagnostics",
    )
)
AUDIT_DIAGNOSTIC_TEXT_FIELDS = set(
    (
        "description",
        "detail",
        "message",
        "positiontext",
        "rawtext",
        "text",
    )
)
AUDIT_SENSITIVE_RESULT_TEXT_FIELDS = set(
    (
        "builderror",
        "buildexception",
        "diagnosticclearerror",
        "diagnosticreaderror",
        "error",
        "exception",
        "rollbackerror",
        "traceback",
    )
)
AUDIT_CLEAR_TEXT_FIELDS = set(
    (
        # Fixed protocol and operation classifications.
        "action",
        "changeoperation",
        "code",
        "command",
        "operation",
        "severity",
        "stage",
        "stageoperation",
        "status",
        # Stable CODESYS/project identity metadata.
        "actualprojectpath",
        "applicationguid",
        "applicationname",
        "expectedguid",
        "guid",
        "id",
        "name",
        "objectguid",
        "objectname",
        "objectpath",
        "objecttype",
        "operationid",
        "parentguid",
        "parentpath",
        "path",
        "projectpath",
        "requestid",
        "sessionid",
        "sourceguid",
        "sourcepath",
        "typeguid",
        # Cryptographic evidence produced or validated by Bridge.
        "afterhash",
        "beforehash",
        "contenthash",
        "expectedhash",
        "fingerprint",
        "hash",
        "projectfingerprint",
        "requestfingerprint",
        "responsesha256",
        "sha256",
        "utf8length",
        # Declared types and fixed compiler/diagnostic coordinates.
        "compilerversion",
        "datatype",
        "duttype",
        "kind",
        "column",
        "count",
        "createdatunix",
        "completedatunix",
        "durationmilliseconds",
        "elapsedmilliseconds",
        "errorcount",
        "expiresatunix",
        "length",
        "line",
        "number",
        "objectcount",
        "occurrencecount",
        "parenttype",
        "position",
        "positionoffset",
        "prefix",
        "returntype",
        "subtype",
        "type",
        "visibility",
        "warningcount",
        "pythonversion",
        "version",
    )
)

try:
    STRING_TYPES = (basestring,)
except NameError:
    STRING_TYPES = (str,)

try:
    INTEGER_TYPES = (int, long)
except NameError:
    INTEGER_TYPES = (int,)


class RequestExpiredError(ValueError):
    pass


class IdempotencyConflictError(ValueError):
    pass


class IdempotencyPendingError(ValueError):
    pass


class MutationAuditError(ValueError):
    def __init__(self, code, message, path=None):
        ValueError.__init__(self, "%s: %s" % (code, message))
        self.auditCode = code
        self.auditPath = path


class MutationAuditAlreadyExistsError(MutationAuditError):
    pass


class MutationAuditConflictError(MutationAuditError):
    pass


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def read_project_dirty(project):
    """Return dirty state, or None after handlers close the project."""
    try:
        return bool(project.dirty)
    except Exception:
        return None


def write_json_atomic(path, value):
    if Guid is not None:
        token = Guid.NewGuid().ToString("N")
    else:
        token = uuid.uuid4().hex
    temporary_path = path + "." + to_text(token) + ".tmp"
    text = json.dumps(value, ensure_ascii=False, indent=2)
    try:
        if StreamWriter is not None:
            writer = StreamWriter(temporary_path, False, UTF8Encoding(False))
            try:
                writer.Write(text)
            finally:
                writer.Close()
        else:
            with open(temporary_path, "wb") as stream:
                stream.write(text.encode("utf-8"))
        if File is None:
            os.replace(temporary_path, path)
            return
        try:
            if File.Exists(path):
                File.Replace(temporary_path, path, None)
            else:
                File.Move(temporary_path, path)
        except Exception:
            # Resolve a destination create/remove race without a delete gap.
            if File.Exists(temporary_path):
                if File.Exists(path):
                    File.Replace(temporary_path, path, None)
                else:
                    File.Move(temporary_path, path)
    finally:
        if File is None:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)
        elif File.Exists(temporary_path):
            File.Delete(temporary_path)


def read_json(path):
    with open(path, "rb") as stream:
        return json.loads(stream.read().decode("utf-8"))


def retention_policy():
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


def _finite_retention_time(value, field_name):
    try:
        value = float(value)
    except Exception:
        raise ValueError("retention_marker_invalid: %s is invalid" % field_name)
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("retention_marker_invalid: %s is not finite" % field_name)
    return value


def _validate_terminal_identity(value, request_id, error_prefix):
    operation = value.get("operation")
    session_id = value.get("sessionId")
    project_path = value.get("projectPath")
    codesys_pid = value.get("codesysPid")
    if not isinstance(operation, STRING_TYPES) or not operation:
        raise ValueError("%s: operation is invalid" % error_prefix)
    if not isinstance(session_id, STRING_TYPES) or not session_id:
        raise ValueError("%s: sessionId is invalid" % error_prefix)
    if (
        not isinstance(project_path, STRING_TYPES)
        or not project_path
        or not os.path.isabs(to_text(project_path))
    ):
        raise ValueError("%s: projectPath is invalid" % error_prefix)
    if (
        isinstance(codesys_pid, bool)
        or not isinstance(codesys_pid, INTEGER_TYPES)
        or codesys_pid <= 0
    ):
        raise ValueError("%s: codesysPid is invalid" % error_prefix)
    if value.get("requestId") != request_id or value.get("id") != request_id:
        raise ValueError("%s: requestId does not match" % error_prefix)


def _validate_terminal_matches_request(value, request, request_id, error_prefix):
    if not isinstance(request, dict):
        raise ValueError("%s: queued request is invalid" % error_prefix)
    if request.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("%s: queued request schema is invalid" % error_prefix)
    if request.get("id") != request_id:
        raise ValueError("%s: queued request id does not match" % error_prefix)
    if request.get("command") != value.get("operation"):
        raise ValueError("%s: operation does not match queued request" % error_prefix)
    target = request.get("target")
    if not isinstance(target, dict):
        raise ValueError("%s: queued request target is invalid" % error_prefix)
    target_session = target.get("sessionId")
    target_project = target.get("projectPath")
    target_pid = target.get("codesysPid")
    if not isinstance(target_session, STRING_TYPES) or not target_session:
        raise ValueError("%s: queued sessionId is invalid" % error_prefix)
    if (
        not isinstance(target_project, STRING_TYPES)
        or not target_project
        or not os.path.isabs(to_text(target_project))
    ):
        raise ValueError("%s: queued projectPath is invalid" % error_prefix)
    if (
        isinstance(target_pid, bool)
        or not isinstance(target_pid, INTEGER_TYPES)
        or target_pid <= 0
    ):
        raise ValueError("%s: queued codesysPid is invalid" % error_prefix)
    if target_session != value.get("sessionId"):
        raise ValueError("%s: sessionId does not match queued request" % error_prefix)
    if normalize_path(target_project) != normalize_path(value.get("projectPath")):
        raise ValueError("%s: projectPath does not match queued request" % error_prefix)
    if target_pid != value.get("codesysPid"):
        raise ValueError("%s: codesysPid does not match queued request" % error_prefix)


def _retention_paths(bridge_directory, request_id):
    inbox = os.path.join(bridge_directory, "inbox")
    outbox = os.path.join(bridge_directory, "outbox")
    request_path = os.path.join(inbox, request_id + REQUEST_SUFFIX)
    return {
        "request": request_path,
        "processing": request_path + ".processing",
        "expired": request_path + ".expired",
        "observation": os.path.join(
            outbox, request_id + ".observation.json"
        ),
        "status": os.path.join(outbox, request_id + ".status.json"),
        "response": os.path.join(outbox, request_id + ".response.json"),
        "ack": os.path.join(outbox, request_id + ACK_SUFFIX),
    }


def _validate_ack_marker(marker, request_id, now=None):
    if not isinstance(marker, dict):
        raise ValueError("retention_marker_invalid: marker must be an object")
    if marker.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("retention_marker_invalid: unsupported schema")
    if not RETENTION_REQUEST_ID_PATTERN.match(to_text(request_id or "")):
        raise ValueError("retention_marker_invalid: requestId is invalid")
    if marker.get("requestId") != request_id or marker.get("id") != request_id:
        raise ValueError("retention_marker_invalid: requestId does not match")
    if marker.get("status") not in ACKNOWLEDGEABLE_STATES:
        raise ValueError("retention_marker_invalid: status is not acknowledgeable")
    if not isinstance(marker.get("ok"), bool):
        raise ValueError("retention_marker_invalid: ok must be boolean")
    _validate_terminal_identity(marker, request_id, "retention_marker_invalid")
    response_hash = to_text(marker.get("responseSha256") or "").lower()
    if not re.match(r"\A[0-9a-f]{64}\Z", response_hash):
        raise ValueError("retention_marker_invalid: responseSha256 is invalid")
    acknowledged_at = _finite_retention_time(
        marker.get("acknowledgedAtUnix"), "acknowledgedAtUnix"
    )
    cleanup_at = _finite_retention_time(
        marker.get("cleanupEligibleAtUnix"), "cleanupEligibleAtUnix"
    )
    tombstone_at = _finite_retention_time(
        marker.get("tombstoneExpiresAtUnix"), "tombstoneExpiresAtUnix"
    )
    expected_cleanup = acknowledged_at + ACKED_RESPONSE_RETENTION_SECONDS
    expected_tombstone = acknowledged_at + ACK_TOMBSTONE_RETENTION_SECONDS
    if abs(cleanup_at - expected_cleanup) > 0.000001:
        raise ValueError("retention_marker_invalid: cleanup lifetime is invalid")
    if abs(tombstone_at - expected_tombstone) > 0.000001:
        raise ValueError("retention_marker_invalid: tombstone lifetime is invalid")
    current_time = time.time() if now is None else _finite_retention_time(
        now, "currentTime"
    )
    if acknowledged_at > current_time + RETENTION_CLOCK_SKEW_SECONDS:
        raise ValueError("retention_marker_invalid: acknowledgement is in the future")
    return {
        "acknowledgedAtUnix": acknowledged_at,
        "cleanupEligibleAtUnix": cleanup_at,
        "tombstoneExpiresAtUnix": tombstone_at,
        "responseSha256": response_hash,
    }


def _validate_acknowledged_response(path, marker, request_id):
    with open(path, "rb") as stream:
        raw = stream.read()
    actual_hash = hashlib.sha256(raw).hexdigest()
    expected_hash = to_text(marker.get("responseSha256") or "").lower()
    if actual_hash != expected_hash:
        raise ValueError("retention_response_mismatch: response hash changed")
    try:
        response = json.loads(raw.decode("utf-8"))
    except Exception as ex:
        raise ValueError(
            "retention_response_invalid: cannot read response: %s" % to_text(ex)
        )
    if not isinstance(response, dict):
        raise ValueError("retention_response_invalid: response must be an object")
    _validate_terminal_response(response, request_id)
    if response.get("status") != marker.get("status"):
        raise ValueError("retention_response_mismatch: response status differs")
    if bool(response.get("ok")) != bool(marker.get("ok")):
        raise ValueError("retention_response_mismatch: response result differs")
    for field_name in (
        "operation",
        "sessionId",
        "projectPath",
        "codesysPid",
    ):
        if marker.get(field_name) != response.get(field_name):
            raise ValueError(
                "retention_response_mismatch: %s differs" % field_name
            )
    return response


def _validate_terminal_response(response, request_id, request=None):
    if not isinstance(response, dict):
        raise ValueError("terminal_response_invalid: response must be an object")
    if response.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("terminal_response_invalid: unsupported schema")
    _validate_terminal_identity(
        response, request_id, "terminal_response_invalid"
    )
    if response.get("status") not in ACKNOWLEDGEABLE_STATES:
        raise ValueError("terminal_response_invalid: status is not terminal")
    if not isinstance(response.get("ok"), bool):
        raise ValueError("terminal_response_invalid: ok must be boolean")
    if request is not None:
        _validate_terminal_matches_request(
            response, request, request_id, "terminal_response_invalid"
        )
    return response


def cleanup_acknowledged_requests(
    bridge_directory,
    now=None,
    limit=RETENTION_MAX_REQUESTS_PER_SWEEP,
):
    """Purge only explicitly acknowledged request bundles.

    An acknowledgement marker is the sole cleanup capability.  Age, mtime,
    queue pressure, and disk pressure never make an unacknowledged response or
    processing request eligible.  Idempotency records are deliberately outside
    this routine because deleting one could allow a mutation to run again.
    """
    current_time = time.time() if now is None else _finite_retention_time(
        now, "currentTime"
    )
    try:
        limit = int(limit)
    except Exception:
        raise ValueError("retention_limit_invalid")
    if limit < 1 or limit > RETENTION_MAX_REQUESTS_PER_SWEEP:
        raise ValueError("retention_limit_invalid")
    bridge_directory = os.path.abspath(to_text(bridge_directory))
    outbox = os.path.join(bridge_directory, "outbox")
    report = {
        "schemaVersion": SCHEMA_VERSION,
        "ok": True,
        "policy": retention_policy(),
        "sweptAtUnix": current_time,
        "candidateCount": 0,
        "processedCount": 0,
        "deferredCount": 0,
        "retainedCount": 0,
        "bundlesPurged": 0,
        "artifactsDeleted": 0,
        "tombstonesDeleted": 0,
        "errors": [],
    }
    if not os.path.isdir(outbox):
        return report

    candidates = []
    for name in os.listdir(outbox):
        if not name.endswith(ACK_SUFFIX):
            continue
        request_id = name[: -len(ACK_SUFFIX)]
        marker_path = os.path.join(outbox, name)
        marker = None
        marker_error = None
        try:
            marker = read_json(marker_path)
            acknowledged_at = _finite_retention_time(
                marker.get("acknowledgedAtUnix"), "acknowledgedAtUnix"
            )
            sort_key = (0, acknowledged_at, request_id)
        except Exception as ex:
            marker_error = to_text(ex)
            sort_key = (1, 0.0, request_id)
        candidates.append((sort_key, request_id, marker, marker_error))
    candidates.sort(key=lambda item: item[0])
    report["candidateCount"] = len(candidates)
    selected = candidates[:limit]
    report["deferredCount"] = max(0, len(candidates) - len(selected))

    for _sort_key, request_id, marker, marker_error in selected:
        report["processedCount"] += 1
        paths = _retention_paths(bridge_directory, request_id)
        try:
            if marker_error is not None:
                raise ValueError(marker_error)
            timing = _validate_ack_marker(marker, request_id, current_time)
            if current_time < timing["cleanupEligibleAtUnix"]:
                report["retainedCount"] += 1
                continue
            response_exists = os.path.isfile(paths["response"])
            if response_exists:
                _validate_acknowledged_response(
                    paths["response"], marker, request_id
                )
            else:
                # Because response is always deleted last, a missing response
                # together with any other bundle evidence cannot be a valid
                # partial cleanup state.  Preserve ambiguous processing/status
                # evidence rather than using the marker to erase it.
                unexpected = []
                for artifact in (
                    "request",
                    "processing",
                    "expired",
                    "observation",
                    "status",
                ):
                    if os.path.exists(paths[artifact]):
                        unexpected.append(artifact)
                if unexpected:
                    raise ValueError(
                        "retention_inconsistent: response is missing while "
                        "bundle evidence remains: %s"
                        % ", ".join(unexpected)
                    )
                report["bundlesPurged"] += 1
                if current_time >= timing["tombstoneExpiresAtUnix"]:
                    os.remove(paths["ack"])
                    report["tombstonesDeleted"] += 1
                continue

            # Response is deliberately last.  A partial failure therefore
            # leaves the durable payload available and the marker makes retry
            # of this cleanup operation idempotent.
            for artifact in (
                "request",
                "processing",
                "expired",
                "observation",
                "status",
                "response",
            ):
                path = paths[artifact]
                if not os.path.exists(path):
                    continue
                try:
                    os.remove(path)
                    report["artifactsDeleted"] += 1
                except Exception as ex:
                    raise ValueError(
                        "retention_delete_failed: %s: %s"
                        % (artifact, to_text(ex))
                    )

            bundle_absent = True
            for artifact in (
                "request",
                "processing",
                "expired",
                "observation",
                "status",
                "response",
            ):
                if os.path.exists(paths[artifact]):
                    bundle_absent = False
                    break
            if bundle_absent:
                report["bundlesPurged"] += 1
                if current_time >= timing["tombstoneExpiresAtUnix"]:
                    os.remove(paths["ack"])
                    report["tombstonesDeleted"] += 1
        except Exception as ex:
            report["ok"] = False
            report["errors"].append(
                {"requestId": request_id, "error": to_text(ex)}
            )
    return report


def normalize_path(value):
    return os.path.normcase(os.path.abspath(to_text(value or "")))


def current_process_id():
    if Process is not None:
        return int(Process.GetCurrentProcess().Id)
    return int(os.getpid())


def ready_mutex_name(project_path):
    encoded = normalize_path(project_path).encode("utf-8")
    return "Local\\CodesysSkill.Ready." + hashlib.sha256(encoded).hexdigest()


def acquire_ready_mutex(project_path):
    if Mutex is None:
        return None
    mutex = Mutex(False, ready_mutex_name(project_path))
    try:
        acquired = mutex.WaitOne(5000)
    except AbandonedMutexException:
        acquired = True
    if not acquired:
        mutex.Dispose()
        raise RuntimeError("ready_owner_lock_timeout")
    return mutex


def release_ready_mutex(mutex):
    if mutex is None:
        return
    try:
        mutex.ReleaseMutex()
    finally:
        mutex.Dispose()


def ready_owner_matches(project, ready, owner=None):
    if not isinstance(ready, dict):
        return False
    if ready.get("schemaVersion") != SCHEMA_VERSION:
        return False
    if ready.get("status") != "running":
        return False
    if normalize_path(ready.get("projectPath")) != normalize_path(project.path):
        return False
    try:
        if int(ready.get("codesysPid")) != current_process_id():
            return False
    except Exception:
        return False
    if owner is not None:
        if ready.get("sessionId") != owner.get("sessionId"):
            return False
        if normalize_path(ready.get("projectPath")) != normalize_path(
            owner.get("projectPath")
        ):
            return False
        try:
            if int(ready.get("codesysPid")) != int(owner.get("codesysPid")):
                return False
        except Exception:
            return False
    return True


def validate_ready_owner(project, ready):
    if not isinstance(ready, dict):
        raise ValueError("ready.json must contain a JSON object")
    if ready.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("ready_schema_mismatch: unsupported ready.json schema")
    if ready.get("status") != "running":
        raise ValueError("bridge_not_running: ready.json is not running")
    if normalize_path(ready.get("projectPath")) != normalize_path(project.path):
        raise ValueError(
            "ready_project_mismatch: ready.json belongs to a different project"
        )
    try:
        ready_pid = int(ready.get("codesysPid"))
    except Exception:
        raise ValueError("ready_pid_mismatch: ready.json has an invalid PID")
    if ready_pid != current_process_id():
        raise ValueError(
            "ready_pid_mismatch: ready.json belongs to a different CODESYS process"
        )


def load_handler(handlers_directory, command_name):
    filename = ALLOWED_HANDLERS.get(command_name)
    if filename is None:
        raise ValueError("Unsupported command: %s" % command_name)
    handler_path = os.path.join(handlers_directory, filename)
    if not os.path.isfile(handler_path):
        raise IOError("Handler does not exist: %s" % handler_path)
    module_name = "codesys_bridge_%s_%d" % (
        command_name,
        int(time.time() * 1000),
    )
    return imp.load_source(module_name, handler_path)


def validate_request(project, request, ready, expected_request_id=None):
    if not isinstance(request, dict):
        raise ValueError("Request must be a JSON object")
    validate_ready_owner(project, ready)
    if request.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("Unsupported schemaVersion")
    request_id = to_text(request.get("id") or "")
    if not request_id:
        raise ValueError("Missing request id")
    if expected_request_id is not None and request_id != expected_request_id:
        raise ValueError("request_id_mismatch: filename and request id differ")
    command_name = request.get("command")
    if not command_name:
        raise ValueError("Missing command")
    if command_name not in ALLOWED_HANDLERS:
        raise ValueError("Unsupported command: %s" % command_name)
    target = request.get("target") or {}
    if target.get("sessionId") != ready.get("sessionId"):
        raise ValueError(
            "session_mismatch: request belongs to a different bridge session"
        )
    if normalize_path(target.get("projectPath")) != normalize_path(project.path):
        raise ValueError(
            "project_mismatch: request belongs to a different project"
        )
    if normalize_path(target.get("projectPath")) != normalize_path(
        ready.get("projectPath")
    ):
        raise ValueError(
            "project_mismatch: request target and ready.json project differ"
        )
    try:
        target_pid = int(target.get("codesysPid"))
        ready_pid = int(ready.get("codesysPid"))
    except Exception:
        raise ValueError("pid_mismatch: request has an invalid CODESYS PID")
    if target_pid != ready_pid:
        raise ValueError(
            "pid_mismatch: request belongs to a different CODESYS process"
        )
    expires_at = request.get("expiresAtUnix")
    if expires_at is not None and time.time() > float(expires_at):
        raise RequestExpiredError(
            "request_expired: command was not processed before its deadline"
        )
    return command_name


def process_request(project, handlers_directory, request, ready):
    """Validate and execute one request without queue bookkeeping."""
    command_name = validate_request(project, request, ready)
    handler = load_handler(handlers_directory, command_name)
    if not hasattr(handler, "run"):
        raise ValueError("Handler does not provide run(project, args)")
    return handler.run(project, request.get("args") or {})


def request_id_from_name(request_name):
    if request_name.endswith(REQUEST_SUFFIX):
        return request_name[: -len(REQUEST_SUFFIX)]
    return request_name


def request_sort_key(inbox_directory, request_name):
    """Use protocol timestamps plus id, never filesystem mtime, for ordering."""
    path = os.path.join(inbox_directory, request_name)
    fallback_id = request_id_from_name(request_name)
    try:
        value = read_json(path)
        created_at = float(value.get("createdAtUnix"))
        request_id = to_text(value.get("id") or fallback_id)
        return (created_at, request_id, request_name)
    except Exception:
        # Malformed requests are handled instead of permanently blocking the queue.
        return (0.0, fallback_id, request_name)


def queued_request_targets_ready(inbox_directory, request_name, ready):
    try:
        request = read_json(os.path.join(inbox_directory, request_name))
        target = request.get("target") or {}
        return (
            target.get("sessionId") == ready.get("sessionId")
            and normalize_path(target.get("projectPath"))
            == normalize_path(ready.get("projectPath"))
            and int(target.get("codesysPid")) == int(ready.get("codesysPid"))
        )
    except Exception:
        return False


def has_durable_terminal_response(inbox_directory, outbox_directory, request_name):
    request_id = request_id_from_name(request_name)
    path = os.path.join(outbox_directory, request_id + ".response.json")
    ack_path = os.path.join(outbox_directory, request_id + ACK_SUFFIX)
    if not os.path.isfile(path) and not os.path.isfile(ack_path):
        return False
    request_path = os.path.join(inbox_directory, request_name)
    try:
        request = read_json(request_path)
    except Exception as ex:
        raise ValueError(
            "terminal_response_invalid: queued request evidence was "
            "preserved: cannot read queued request: %s" % to_text(ex)
        )
    if os.path.isfile(path):
        try:
            response = read_json(path)
            _validate_terminal_response(response, request_id, request)
        except Exception as ex:
            raise ValueError(
                "terminal_response_invalid: queued request evidence was "
                "preserved: %s" % to_text(ex)
            )
        return True
    # Once a client explicitly acknowledges a durable response, the compact
    # marker remains the terminal commit evidence after payload retention
    # cleanup.  This prevents late queue evidence from being executed again.
    if os.path.isfile(ack_path):
        try:
            marker = read_json(ack_path)
            _validate_ack_marker(marker, request_id)
            _validate_terminal_matches_request(
                marker, request, request_id, "retention_marker_invalid"
            )
        except Exception as ex:
            raise ValueError(
                "retention_marker_invalid: queued request evidence was "
                "preserved: %s" % to_text(ex)
            )
        return True
    return False


def state_path(outbox_directory, request_id):
    return os.path.join(outbox_directory, request_id + ".status.json")


def write_request_state(
    outbox_directory,
    request_id,
    status,
    request=None,
    ready=None,
    **extra
):
    request = request if isinstance(request, dict) else {}
    ready = ready if isinstance(ready, dict) else {}
    target = request.get("target") or {}
    path = state_path(outbox_directory, request_id)
    previous = {}
    if os.path.isfile(path):
        try:
            previous = read_json(path)
        except Exception:
            previous = {}
    value = {
        "schemaVersion": SCHEMA_VERSION,
        "id": request_id,
        "requestId": request_id,
        "status": status,
        "operation": request.get("command") or previous.get("operation"),
        "sessionId": target.get("sessionId")
        or ready.get("sessionId")
        or previous.get("sessionId"),
        "projectPath": target.get("projectPath")
        or previous.get("projectPath"),
        "codesysPid": target.get("codesysPid")
        or ready.get("codesysPid")
        or previous.get("codesysPid"),
        "createdAtUnix": request.get("createdAtUnix")
        or previous.get("createdAtUnix"),
        "expiresAtUnix": request.get("expiresAtUnix")
        or previous.get("expiresAtUnix"),
        "updatedAtUnix": time.time(),
    }
    value.update(extra)
    write_json_atomic(path, value)
    return value


def is_mutating_request(request):
    command_name = request.get("command")
    if command_name in ("data_objects", "st_objects"):
        operation = (request.get("args") or {}).get("operation")
        return operation not in ("list", "read")
    # New allow-listed commands are exclusive by default.  A reviewer must
    # explicitly classify a handler as read-only before it can bypass a lease.
    return command_name not in READ_ONLY_COMMANDS


def validate_maintenance_lease(bridge_directory, project, request, ready, now=None):
    """Block mutations while an external project_guard maintenance lease is active."""
    if not is_mutating_request(request):
        if request.get("maintenanceToken") or request.get(
            "maintenanceOperationId"
        ):
            raise ValueError(
                "maintenance_lease_claim_invalid: read-only requests must not carry a lease claim"
            )
        return None
    has_claim = bool(request.get("maintenanceToken"))
    has_operation = bool(request.get("maintenanceOperationId"))
    if has_claim != has_operation:
        raise ValueError(
            "maintenance_lease_claim_invalid: token and operationId are both required"
        )
    lease_path = os.path.join(bridge_directory, MAINTENANCE_LEASE_NAME)
    if not os.path.isfile(lease_path):
        if has_claim:
            raise ValueError(
                "maintenance_lease_lost: guard token supplied without an active lease"
            )
        return None
    try:
        lease = read_json(lease_path)
    except Exception as ex:
        raise ValueError(
            "maintenance_lease_invalid: cannot read maintenance.json: %s"
            % to_text(ex)
        )
    if not isinstance(lease, dict) or lease.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError(
            "maintenance_lease_invalid: unsupported maintenance lease schema"
        )
    if normalize_path(lease.get("projectPath")) != normalize_path(project.path):
        raise ValueError(
            "maintenance_lease_invalid: lease belongs to a different project"
        )
    lease_operation_id = to_text(lease.get("operationId") or "")
    if not OPERATION_ID_PATTERN.match(lease_operation_id):
        raise ValueError(
            "maintenance_lease_invalid: operationId is invalid"
        )
    try:
        created_at = float(lease.get("createdAtUnix"))
        updated_at = float(lease.get("updatedAtUnix"))
        expires_at = float(lease.get("expiresAtUnix"))
        hard_expires_at = float(lease.get("hardExpiresAtUnix"))
    except Exception:
        raise ValueError("maintenance_lease_invalid: lease time fields are invalid")
    for value in (created_at, updated_at, expires_at, hard_expires_at):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("maintenance_lease_invalid: lease time is not finite")
    current_time = time.time() if now is None else float(now)
    if current_time != current_time or current_time in (
        float("inf"),
        float("-inf"),
    ):
        raise ValueError("maintenance_lease_invalid: current time is not finite")
    if (
        created_at > updated_at
        or created_at > current_time + MAINTENANCE_CLOCK_SKEW_SECONDS
        or updated_at > current_time + MAINTENANCE_CLOCK_SKEW_SECONDS
        or expires_at <= updated_at
        or expires_at - updated_at > MAINTENANCE_MAX_TTL_SECONDS
        or hard_expires_at <= created_at
        or hard_expires_at - created_at > MAINTENANCE_HARD_LIFETIME_SECONDS
        or expires_at > hard_expires_at
    ):
        raise ValueError("maintenance_lease_invalid: lease lifetime is invalid")
    if current_time >= expires_at or current_time >= hard_expires_at:
        # Do not unlink here: a concurrent guard may be atomically refreshing
        # the same path.  The next guard owner safely removes stale evidence.
        if has_claim:
            raise ValueError(
                "maintenance_lease_lost: the guard lease has expired"
            )
        return None

    supplied = to_text(request.get("maintenanceToken") or "")
    supplied_hash = hashlib.sha256(supplied.encode("utf-8")).hexdigest()
    expected_hash = to_text(lease.get("tokenSha256") or "")
    if not supplied or supplied_hash != expected_hash:
        raise ValueError(
            "maintenance_lease_active: modifying requests require the guard token"
        )

    if request.get("maintenanceOperationId") != lease.get("operationId"):
        raise ValueError(
            "maintenance_lease_owner_mismatch: operationId does not match"
        )

    target = request.get("target") or {}
    lease_session = lease.get("sessionId")
    if not lease_session or lease_session != target.get("sessionId"):
        raise ValueError(
            "maintenance_lease_owner_mismatch: sessionId does not match"
        )
    lease_pid = lease.get("codesysPid")
    if lease_pid is None:
        raise ValueError(
            "maintenance_lease_owner_mismatch: online lease codesysPid is missing"
        )
    try:
        if int(lease_pid) != int(target.get("codesysPid")):
            raise ValueError(
                "maintenance_lease_owner_mismatch: codesysPid does not match"
            )
    except (TypeError, ValueError):
        raise ValueError(
            "maintenance_lease_owner_mismatch: codesysPid does not match"
        )
    if target.get("sessionId") != ready.get("sessionId"):
        raise ValueError(
            "maintenance_lease_owner_mismatch: request is not owned by ready.json"
        )
    return lease


def canonical_fingerprint(request):
    target = request.get("target") or {}
    canonical = {
        "command": request.get("command"),
        "args": request.get("args") or {},
        "target": {
            "projectPath": normalize_path(target.get("projectPath")),
        },
    }
    maintenance_token = to_text(request.get("maintenanceToken") or "")
    if maintenance_token:
        canonical["maintenanceOperationId"] = request.get(
            "maintenanceOperationId"
        )
        canonical["maintenanceTokenSha256"] = hashlib.sha256(
            maintenance_token.encode("utf-8")
        ).hexdigest()
    text = json.dumps(
        canonical,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _audit_key(value):
    return re.sub(r"[^a-z0-9]", "", to_text(value or "").lower())


def audit_text_summary(value):
    """Return only a digest and encoded length for sensitive text."""
    if value is None:
        value = ""
    if isinstance(value, STRING_TYPES):
        text = to_text(value)
    else:
        try:
            text = json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        except Exception:
            text = to_text(value)
    raw = text.encode("utf-8")
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "utf8Length": len(raw),
    }


def _is_audit_source_field(normalized_key):
    if normalized_key in AUDIT_SOURCE_FIELDS:
        return True
    if normalized_key.endswith("declaration"):
        return True
    if normalized_key.endswith("implementation"):
        return True
    return False


def _is_audit_clear_text_field(normalized_key):
    """Return True only for low-sensitivity identifier metadata."""
    return normalized_key in AUDIT_CLEAR_TEXT_FIELDS


def redact_audit_value(value, diagnostic=False):
    """Make a JSON-safe audit copy with fail-closed string redaction.

    String values are summarized by default.  Only explicitly allow-listed
    identifier/classification metadata remains in clear text.  This prevents a
    newly added or ignored request/result field from silently becoming an audit
    channel for ST source, diagnostics, or other free-form prose.
    """
    if isinstance(value, dict):
        normalized_keys = set(_audit_key(key) for key in value.keys())
        diagnostic_object = diagnostic or "severity" in normalized_keys
        redacted = {}
        for key, item in value.items():
            text_key = to_text(key)
            normalized_key = _audit_key(text_key)
            if _is_audit_source_field(normalized_key):
                redacted[text_key] = audit_text_summary(item)
            elif normalized_key == "maintenancetoken":
                redacted[text_key] = audit_text_summary(item)
            elif normalized_key in AUDIT_SENSITIVE_RESULT_TEXT_FIELDS:
                redacted[text_key] = audit_text_summary(item)
            elif (
                diagnostic_object
                and (
                    normalized_key in AUDIT_DIAGNOSTIC_TEXT_FIELDS
                    or normalized_key.endswith("text")
                )
            ):
                redacted[text_key] = audit_text_summary(item)
            elif isinstance(item, STRING_TYPES):
                if _is_audit_clear_text_field(normalized_key):
                    redacted[text_key] = to_text(item)
                else:
                    redacted[text_key] = audit_text_summary(item)
            else:
                child_diagnostic = (
                    diagnostic_object
                    or normalized_key in AUDIT_DIAGNOSTIC_CONTAINERS
                )
                if not isinstance(item, (dict, list, tuple)):
                    # Severity, object identity, position numbers, and similar
                    # scalar metadata remain useful.  Only free-form text keys
                    # (or a bare string inside a diagnostics list) are hashed.
                    child_diagnostic = False
                redacted[text_key] = redact_audit_value(
                    item, diagnostic=child_diagnostic
                )
        return redacted
    if isinstance(value, (list, tuple)):
        return [
            redact_audit_value(item, diagnostic=diagnostic) for item in value
        ]
    if diagnostic and isinstance(value, STRING_TYPES):
        return audit_text_summary(value)
    if value is None or isinstance(value, (bool, float) + INTEGER_TYPES):
        return value
    if isinstance(value, STRING_TYPES):
        return audit_text_summary(value)
    return audit_text_summary(value)


def project_audit_fingerprint(project_path):
    canonical = normalize_path(project_path).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def mutation_audit_directory(project_path):
    local_appdata = to_text(os.environ.get("LOCALAPPDATA") or "")
    if not local_appdata or not os.path.isabs(local_appdata):
        raise MutationAuditError(
            "audit_unavailable",
            "LOCALAPPDATA is missing or is not an absolute path",
        )
    return os.path.join(
        os.path.abspath(local_appdata),
        "Codex",
        "codesysskill",
        "audit",
        "bridge",
        project_audit_fingerprint(project_path),
    )


def mutation_audit_context(project_path, request, request_id=None):
    request = request if isinstance(request, dict) else {}
    request_id = to_text(request_id or request.get("id") or "")
    canonical_project = normalize_path(project_path)
    identity = (canonical_project + "\0" + request_id).encode("utf-8")
    directory = mutation_audit_directory(canonical_project)
    return {
        "directory": directory,
        "path": os.path.join(
            directory, hashlib.sha256(identity).hexdigest() + ".json"
        ),
        "projectPath": canonical_project,
        "projectFingerprint": project_audit_fingerprint(canonical_project),
        "requestId": request_id,
        "requestFingerprint": canonical_fingerprint(request),
        "command": request.get("command"),
    }


def _ensure_audit_directory(path):
    try:
        if not os.path.isdir(path):
            os.makedirs(path)
    except Exception as ex:
        if not os.path.isdir(path):
            raise MutationAuditError(
                "audit_unavailable",
                "cannot create the fixed audit directory: %s" % to_text(ex),
                path,
            )
    if not os.path.isdir(path):
        raise MutationAuditError(
            "audit_unavailable",
            "the fixed audit directory is not a directory",
            path,
        )


def _read_mutation_audit(path):
    with open(path, "rb") as stream:
        raw = stream.read()
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("audit record must be an object")
    return raw, value


def _raise_existing_mutation_audit(context):
    path = context["path"]
    try:
        unused_raw, record = _read_mutation_audit(path)
    except Exception:
        raise MutationAuditConflictError(
            "audit_conflict",
            "existing audit evidence is unreadable or malformed",
            path,
        )
    same_request = (
        record.get("auditSchemaVersion") == AUDIT_SCHEMA_VERSION
        and record.get("requestId") == context["requestId"]
        and record.get("command") == context["command"]
        and record.get("projectFingerprint")
        == context["projectFingerprint"]
        and record.get("requestFingerprint")
        == context["requestFingerprint"]
    )
    if same_request:
        raise MutationAuditAlreadyExistsError(
            "audit_already_exists",
            "an immutable audit already exists for this request",
            path,
        )
    raise MutationAuditConflictError(
        "audit_conflict",
        "the audit path contains evidence for different request content",
        path,
    )


def prepare_mutation_audit(project_path, request, request_id=None):
    context = mutation_audit_context(project_path, request, request_id)
    _ensure_audit_directory(context["directory"])
    if os.path.lexists(context["path"]):
        _raise_existing_mutation_audit(context)
    return context


def write_mutation_audit_exclusive(context, record):
    """Create one immutable record; an existing filesystem entry always wins."""
    _ensure_audit_directory(context["directory"])
    text = json.dumps(
        record,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    raw = text.encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = None
    try:
        descriptor = os.open(context["path"], flags, 384)
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written is None or written <= 0:
                raise IOError("audit writer made no progress")
            offset += written
        if hasattr(os, "fsync"):
            os.fsync(descriptor)
    except MutationAuditError:
        raise
    except Exception as ex:
        if os.path.lexists(context["path"]):
            _raise_existing_mutation_audit(context)
        raise MutationAuditError(
            "audit_write_failed",
            "cannot create immutable audit evidence: %s" % to_text(ex),
            context["path"],
        )
    finally:
        if descriptor is not None:
            os.close(descriptor)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "status": "recorded",
        "requestId": context["requestId"],
        "projectFingerprint": context["projectFingerprint"],
        "path": context["path"],
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _result_value(result, names):
    if not isinstance(result, dict):
        return None
    for name in names:
        if name in result:
            return result.get(name)
    return None


def _collect_content_hashes(value, path=""):
    hashes = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = to_text(key)
            child_path = key_text if not path else path + "." + key_text
            normalized_key = _audit_key(key_text)
            if (
                normalized_key in ("beforehash", "afterhash", "contenthash")
                or normalized_key.endswith("contenthash")
            ) and isinstance(item, STRING_TYPES):
                hashes.append({"path": child_path, "value": to_text(item)})
            else:
                hashes.extend(_collect_content_hashes(item, child_path))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            child_path = "%s[%d]" % (path, index)
            hashes.extend(_collect_content_hashes(item, child_path))
    return hashes


def build_mutation_audit_record(
    context,
    request,
    response,
    dirty_before,
    dirty_after,
    exception=None,
):
    request = request if isinstance(request, dict) else {}
    response = response if isinstance(response, dict) else {}
    command = request.get("command")
    target = request.get("target") or {}
    result = response.get("result")
    change = getattr(exception, "change", None)
    if change is None:
        change = _result_value(result, ("change",))
    save_result = getattr(exception, "saveResult", None)
    if save_result is None:
        save_result = _result_value(result, ("saveResult", "save"))
    build_result = response.get("buildResult")
    if build_result is None:
        build_result = getattr(exception, "buildResult", None)
    if build_result is None:
        build_result = _result_value(result, ("buildResult", "build"))
    if build_result is None and isinstance(result, dict) and (
        command == "build_project" or "buildSucceeded" in result
    ):
        build_result = result
    if save_result is None and isinstance(result, dict):
        if command == "save_project":
            save_result = result
        else:
            save_observation = {"evidenceOnly": True}
            for field_name in (
                "saved",
                "savedBeforeBuild",
                "projectDirtyBefore",
                "projectDirtyAfter",
                "finalProjectClean",
            ):
                if field_name in result:
                    save_observation[field_name] = result.get(field_name)
            if len(save_observation) > 1:
                save_result = save_observation
    rollback_build = response.get("rollbackBuild")
    if rollback_build is None:
        rollback_build = getattr(exception, "rollbackBuild", None)
    redacted_result = redact_audit_value(result)
    redacted_change = redact_audit_value(change)
    record = {
        "schemaVersion": SCHEMA_VERSION,
        "auditSchemaVersion": AUDIT_SCHEMA_VERSION,
        "recordType": "codesys_bridge_mutation",
        "createdAtUnix": time.time(),
        "requestId": context["requestId"],
        "command": request.get("command"),
        "requestFingerprint": context["requestFingerprint"],
        "projectFingerprint": context["projectFingerprint"],
        "actualProjectPath": context["projectPath"],
        "target": {
            "sessionId": target.get("sessionId"),
            "projectPath": target.get("projectPath"),
            "codesysPid": target.get("codesysPid"),
        },
        "requestCreatedAtUnix": request.get("createdAtUnix"),
        "requestExpiresAtUnix": request.get("expiresAtUnix"),
        "requestArgs": redact_audit_value(request.get("args") or {}),
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": dirty_after,
        "status": response.get("status"),
        "outcome": {
            "ok": bool(response.get("ok")),
            "status": response.get("status"),
            "errorSummary": (
                audit_text_summary(response.get("error"))
                if response.get("error") is not None
                else None
            ),
        },
        "result": redacted_result,
        "change": redacted_change,
        "saveResult": redact_audit_value(save_result),
        "buildResult": redact_audit_value(build_result),
        "diagnostics": redact_audit_value(
            response.get("diagnostics"), diagnostic=True
        ),
        "rollback": {
            "rolledBack": response.get("rolledBack"),
            "errorSummary": (
                audit_text_summary(response.get("rollbackError"))
                if response.get("rollbackError") is not None
                else None
            ),
            "buildResult": redact_audit_value(rollback_build),
        },
        "diagnosticInfrastructure": {
            "clearErrorSummary": (
                audit_text_summary(response.get("diagnosticClearError"))
                if response.get("diagnosticClearError") is not None
                else None
            ),
            "readErrorSummary": (
                audit_text_summary(response.get("diagnosticReadError"))
                if response.get("diagnosticReadError") is not None
                else None
            ),
        },
    }
    if request.get("idempotencyKey") is not None:
        record["idempotencyKeySummary"] = audit_text_summary(
            request.get("idempotencyKey")
        )
    if request.get("maintenanceOperationId") is not None:
        record["maintenance"] = {
            "operationId": request.get("maintenanceOperationId"),
            "tokenSummary": audit_text_summary(
                request.get("maintenanceToken") or ""
            ),
        }
    record["contentHashes"] = _collect_content_hashes(
        {"result": redacted_result, "change": redacted_change}
    )
    return record


def verify_replayed_mutation_audit(project_path, request, response):
    original_request_id = to_text(response.get("replayedFromRequestId") or "")
    if not original_request_id:
        raise MutationAuditConflictError(
            "audit_conflict",
            "idempotent replay does not identify its original request",
        )
    context = mutation_audit_context(
        project_path, request, request_id=original_request_id
    )
    path = context["path"]
    if not os.path.isfile(path):
        raise MutationAuditError(
            "audit_missing",
            "the original immutable audit record is missing",
            path,
        )
    try:
        raw, record = _read_mutation_audit(path)
    except Exception:
        raise MutationAuditConflictError(
            "audit_conflict",
            "the original immutable audit record is unreadable",
            path,
        )
    expected = response.get("audit")
    actual_hash = hashlib.sha256(raw).hexdigest()
    valid = (
        isinstance(expected, dict)
        and expected.get("requestId") == original_request_id
        and expected.get("sha256") == actual_hash
        and normalize_path(expected.get("path")) == normalize_path(path)
        and record.get("auditSchemaVersion") == AUDIT_SCHEMA_VERSION
        and record.get("requestId") == original_request_id
        and record.get("command") == request.get("command")
        and record.get("projectFingerprint")
        == context["projectFingerprint"]
        and record.get("requestFingerprint")
        == context["requestFingerprint"]
        and isinstance(record.get("outcome"), dict)
        and bool(record["outcome"].get("ok")) == bool(response.get("ok"))
        and record["outcome"].get("status") == response.get("status")
    )
    if not valid:
        raise MutationAuditConflictError(
            "audit_conflict",
            "the original audit content does not match the replayed result",
            path,
        )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "status": "replayed",
        "requestId": original_request_id,
        "projectFingerprint": context["projectFingerprint"],
        "path": path,
        "sha256": actual_hash,
        "replayed": True,
    }


def audit_error_payload(error, operation_may_have_executed=False):
    return {
        "code": getattr(error, "auditCode", "audit_write_failed"),
        "message": to_text(error),
        "path": getattr(error, "auditPath", None),
        "operationMayHaveExecuted": bool(operation_may_have_executed),
    }


def fail_response_for_audit(
    response, error, operation_may_have_executed=False
):
    original = {
        "ok": bool(response.get("ok")),
        "status": response.get("status"),
        "error": response.get("error"),
    }
    response["auditOperationOutcome"] = original
    response["auditError"] = audit_error_payload(
        error, operation_may_have_executed
    )
    response["ok"] = False
    response["status"] = "failed"
    if original["ok"] or response.get("error") is None:
        response["error"] = to_text(error)
    return response


def persist_mutation_audit(
    context,
    request,
    response,
    dirty_before,
    dirty_after,
    exception=None,
):
    record = build_mutation_audit_record(
        context,
        request,
        response,
        dirty_before,
        dirty_after,
        exception=exception,
    )
    response["audit"] = write_mutation_audit_exclusive(context, record)
    response["auditError"] = None
    return response


def idempotency_record_path(outbox_directory, project_path, key):
    directory = os.path.join(outbox_directory, "idempotency")
    if not os.path.isdir(directory):
        os.makedirs(directory)
    identity = (normalize_path(project_path) + "\0" + to_text(key)).encode(
        "utf-8"
    )
    digest = hashlib.sha256(identity).hexdigest()
    return os.path.join(directory, digest + ".json")


def begin_idempotent_request(outbox_directory, request):
    key = request.get("idempotencyKey")
    if not key or not is_mutating_request(request):
        return (None, None)
    key = to_text(key)
    if len(key) > 256:
        raise ValueError("idempotency_key_invalid: maximum length is 256")
    target = request.get("target") or {}
    session_id = target.get("sessionId")
    project_path = target.get("projectPath")
    path = idempotency_record_path(outbox_directory, project_path, key)
    fingerprint = canonical_fingerprint(request)
    if os.path.isfile(path):
        record = read_json(path)
        if record.get("fingerprint") != fingerprint:
            raise IdempotencyConflictError(
                "idempotency_conflict: key was already used for different content"
            )
        if record.get("status") in TERMINAL_STATES and isinstance(
            record.get("response"), dict
        ):
            cached = dict(record["response"])
            original_id = cached.get("requestId") or cached.get("id")
            current_id = to_text(request.get("id"))
            cached["id"] = current_id
            cached["requestId"] = current_id
            cached["sessionId"] = session_id
            cached["projectPath"] = project_path
            cached["codesysPid"] = target.get("codesysPid")
            cached["idempotencyKey"] = key
            cached["idempotencyReplayed"] = True
            cached["replayedFromRequestId"] = original_id
            cached.setdefault("result", None)
            cached.setdefault("diagnostics", None)
            cached.setdefault("error", None)
            return (cached, None)
        pending = IdempotencyPendingError(
            "idempotency_in_progress: the original result is not yet known"
        )
        pending.relatedRequestId = record.get("requestId")
        raise pending
    record = {
        "schemaVersion": SCHEMA_VERSION,
        "sessionId": session_id,
        "projectPath": project_path,
        "idempotencyKey": key,
        "fingerprint": fingerprint,
        "requestId": request.get("id"),
        "status": "processing",
        "createdAtUnix": time.time(),
    }
    write_json_atomic(path, record)
    return (None, (path, record))


def complete_idempotent_request(context, response, status):
    if context is None:
        return
    path, record = context
    record["status"] = status
    record["completedAtUnix"] = time.time()
    record["response"] = response
    write_json_atomic(path, record)


def make_response(
    request_id,
    request,
    ready,
    project_path,
    dirty_before,
    dirty_after,
    ok,
    status,
    result=None,
    error=None,
    exception=None,
):
    request = request if isinstance(request, dict) else {}
    ready = ready if isinstance(ready, dict) else {}
    target = request.get("target") or {}
    response = {
        "schemaVersion": SCHEMA_VERSION,
        "id": request_id,
        "requestId": request_id,
        "ok": bool(ok),
        "status": status,
        "operation": request.get("command"),
        "sessionId": target.get("sessionId") or ready.get("sessionId"),
        "projectPath": target.get("projectPath") or project_path,
        "codesysPid": target.get("codesysPid") or ready.get("codesysPid"),
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": dirty_after,
        "result": result if ok else None,
        "diagnostics": (
            result.get("diagnostics")
            if ok and isinstance(result, dict)
            else getattr(exception, "diagnostics", None)
        ),
        "error": None if ok else error,
    }
    if not ok:
        response["rolledBack"] = getattr(exception, "rolledBack", None)
        response["rollbackError"] = getattr(exception, "rollbackError", None)
        response["rollbackBuild"] = getattr(exception, "rollbackBuild", None)
        response["buildResult"] = getattr(exception, "buildResult", None)
        response["diagnosticClearError"] = getattr(
            exception, "diagnosticClearError", None
        )
        response["diagnosticReadError"] = getattr(
            exception, "diagnosticReadError", None
        )
        response["relatedRequestId"] = getattr(
            exception, "relatedRequestId", None
        )
        response["traceback"] = traceback.format_exc()
    if request.get("idempotencyKey"):
        response["idempotencyKey"] = request.get("idempotencyKey")
    return response


def reject_queued_request_for_other_owner(
    project,
    project_path,
    dirty_before,
    inbox_directory,
    outbox_directory,
    request_name,
    ready,
):
    request_id = request_id_from_name(request_name)
    request_path = os.path.join(inbox_directory, request_name)
    request = {}
    error = "session_mismatch: bridge restarted or was superseded"
    try:
        request = read_json(request_path)
        if not isinstance(request, dict):
            request = {}
            error = "invalid_request: request must be a JSON object"
        else:
            target = request.get("target") or {}
            if normalize_path(target.get("projectPath")) != normalize_path(
                project_path
            ):
                error = "project_mismatch: request targets a different project"
            else:
                try:
                    if int(target.get("codesysPid")) != int(
                        ready.get("codesysPid")
                    ):
                        error = "pid_mismatch: bridge process was superseded"
                except Exception:
                    error = "pid_mismatch: request has an invalid CODESYS PID"
            if to_text(request.get("id") or "") != request_id:
                error = "request_id_mismatch: filename and request id differ"
    except Exception as ex:
        error = "invalid_request: %s" % to_text(ex)
        request = {}

    status = "failed"
    try:
        expires_at = request.get("expiresAtUnix")
        if expires_at is not None and time.time() > float(expires_at):
            status = "expired"
            error = "request_expired: stale request was not processed"
    except Exception:
        pass
    exception = ValueError(error)
    response = make_response(
        request_id,
        request,
        ready,
        project_path,
        dirty_before,
        read_project_dirty(project),
        False,
        status,
        error=error,
        exception=exception,
    )
    response["traceback"] = None
    if isinstance(request, dict) and is_mutating_request(request):
        try:
            audit_context = prepare_mutation_audit(
                project_path, request, request_id=request_id
            )
            persist_mutation_audit(
                audit_context,
                request,
                response,
                dirty_before,
                read_project_dirty(project),
                exception=exception,
            )
        except Exception as audit_ex:
            fail_response_for_audit(
                response,
                audit_ex,
                operation_may_have_executed=False,
            )
            status = "failed"
    response_path = os.path.join(
        outbox_directory, request_id + ".response.json"
    )
    write_request_state(
        outbox_directory,
        request_id,
        status,
        request,
        ready,
        ok=False,
        rejectionReason=error,
        completedAtUnix=time.time(),
    )
    # The response is the terminal commit marker and is published last.
    write_json_atomic(response_path, response)
    if os.path.exists(request_path):
        os.remove(request_path)
    return response


def process_one(project, bridge_directory, owner=None):
    if project is None:
        raise RuntimeError("The bridge project is no longer available")
    project_path = to_text(project.path)
    project_dirty_before = read_project_dirty(project)
    handlers_directory = os.path.join(bridge_directory, "handlers")
    inbox_directory = os.path.join(bridge_directory, "inbox")
    outbox_directory = os.path.join(bridge_directory, "outbox")
    status_path = os.path.join(bridge_directory, "last_dispatch.json")
    ready_path = os.path.join(bridge_directory, "ready.json")

    request_name = None
    request_path = None
    processing_path = None
    ready = {}
    mutex = acquire_ready_mutex(project_path)
    try:
        try:
            ready = read_json(ready_path)
        except Exception:
            ready = None
        if not ready_owner_matches(project, ready, owner):
            return {
                "_bridgeSuperseded": True,
                "requestClaimed": False,
            }

        request_names = [
            name
            for name in os.listdir(inbox_directory)
            if name.endswith(REQUEST_SUFFIX)
        ]
        request_names.sort(
            key=lambda name: request_sort_key(inbox_directory, name)
        )
        active_request_names = []
        for name in request_names:
            if has_durable_terminal_response(
                inbox_directory, outbox_directory, name
            ):
                stale_path = os.path.join(inbox_directory, name)
                if os.path.exists(stale_path):
                    os.remove(stale_path)
                continue
            active_request_names.append(name)
        request_names = active_request_names
        if owner is not None:
            owned_request_names = []
            for name in request_names:
                if queued_request_targets_ready(inbox_directory, name, ready):
                    owned_request_names.append(name)
                else:
                    reject_queued_request_for_other_owner(
                        project,
                        project_path,
                        project_dirty_before,
                        inbox_directory,
                        outbox_directory,
                        name,
                        ready,
                    )
            request_names = owned_request_names
        if not request_names:
            return None

        request_name = request_names[0]
        request_path = os.path.join(inbox_directory, request_name)
        processing_path = request_path + ".processing"
        try:
            os.rename(request_path, processing_path)
        except OSError:
            # A timed-out CLI may have atomically withdrawn the queued request.
            if not os.path.exists(request_path):
                return None
            raise
        ready_after_claim = read_json(ready_path)
        if not ready_owner_matches(project, ready_after_claim, owner):
            released = False
            try:
                if not os.path.exists(request_path):
                    os.rename(processing_path, request_path)
                    released = True
            except Exception:
                released = False
            return {
                "_bridgeSuperseded": True,
                "requestClaimed": True,
                "requestReleased": released,
            }
        ready = ready_after_claim
    finally:
        release_ready_mutex(mutex)

    request_id = request_id_from_name(request_name)
    response_path = os.path.join(outbox_directory, request_id + ".response.json")
    request = None
    response = None
    terminal_status = "failed"
    idempotency_context = None
    response_written = False
    mutation_request = False
    audit_context = None
    audit_preflight_error = False
    idempotency_replay = False
    handler_started = False
    operation_exception = None

    try:
        request = read_json(processing_path)
        mutation_request = (
            isinstance(request, dict) and is_mutating_request(request)
        )
        write_request_state(
            outbox_directory,
            request_id,
            "processing",
            request,
            ready,
            processingAtUnix=time.time(),
        )
        command_name = validate_request(
            project, request, ready, expected_request_id=request_id
        )
        validate_maintenance_lease(
            bridge_directory,
            project,
            request,
            ready,
        )
        replay, idempotency_context = begin_idempotent_request(
            outbox_directory, request
        )
        if replay is not None:
            idempotency_replay = True
            response = replay
            terminal_status = response.get("status") or (
                "completed" if response.get("ok") else "failed"
            )
            if mutation_request:
                try:
                    response["audit"] = verify_replayed_mutation_audit(
                        project_path, request, response
                    )
                    response["auditError"] = None
                except Exception as audit_ex:
                    fail_response_for_audit(
                        response,
                        audit_ex,
                        operation_may_have_executed=True,
                    )
                    terminal_status = "failed"
        else:
            if mutation_request:
                audit_context = prepare_mutation_audit(
                    project_path, request, request_id=request_id
                )
            handler = load_handler(handlers_directory, command_name)
            if not hasattr(handler, "run"):
                raise ValueError("Handler does not provide run(project, args)")
            handler_started = True
            result = handler.run(project, request.get("args") or {})
            terminal_status = "completed"
            response = make_response(
                request_id,
                request,
                ready,
                project_path,
                project_dirty_before,
                read_project_dirty(project),
                True,
                terminal_status,
                result=result,
            )
    except Exception as ex:
        operation_exception = ex
        # A handler may coincidentally raise the same exception class.  Treat
        # only an error that occurred before both audit-context creation and
        # handler entry as an audit preflight failure; otherwise preserve a
        # normal failure audit for the operation that may already have run.
        audit_preflight_error = (
            isinstance(ex, MutationAuditError)
            and audit_context is None
            and not handler_started
        )
        if isinstance(ex, RequestExpiredError):
            terminal_status = "expired"
        elif isinstance(ex, IdempotencyPendingError):
            terminal_status = "unknown_after_timeout"
        else:
            terminal_status = "failed"
        response = make_response(
            request_id,
            request or {},
            ready,
            project_path,
            project_dirty_before,
            read_project_dirty(project),
            False,
            terminal_status,
            error=to_text(ex),
            exception=ex,
        )

    if mutation_request and not idempotency_replay:
        if audit_preflight_error:
            fail_response_for_audit(
                response,
                operation_exception,
                operation_may_have_executed=handler_started,
            )
            terminal_status = "failed"
        else:
            if audit_context is None:
                try:
                    audit_context = prepare_mutation_audit(
                        project_path, request, request_id=request_id
                    )
                except Exception as audit_ex:
                    fail_response_for_audit(
                        response,
                        audit_ex,
                        operation_may_have_executed=handler_started,
                    )
                    terminal_status = "failed"
            if audit_context is not None and response.get("auditError") is None:
                try:
                    persist_mutation_audit(
                        audit_context,
                        request,
                        response,
                        response.get("projectDirtyBefore"),
                        response.get("projectDirtyAfter"),
                        exception=operation_exception,
                    )
                except Exception as audit_ex:
                    fail_response_for_audit(
                        response,
                        audit_ex,
                        operation_may_have_executed=handler_started,
                    )
                    terminal_status = "failed"
        terminal_status = response.get("status") or terminal_status

    try:
        complete_idempotent_request(
            idempotency_context, response, terminal_status
        )
        write_request_state(
            outbox_directory,
            request_id,
            terminal_status,
            request,
            ready,
            ok=bool(response.get("ok")),
            completedAtUnix=time.time(),
        )
        # A durable response means all terminal metadata is already durable.
        write_json_atomic(response_path, response)
        response_written = True
    finally:
        # Never erase evidence of an operation unless its response was durable.
        if response_written and os.path.exists(processing_path):
            os.remove(processing_path)

    project_dirty_after = read_project_dirty(project)
    write_json_atomic(
        status_path,
        {
            "schemaVersion": SCHEMA_VERSION,
            "status": terminal_status,
            "requestId": request_id,
            "ok": bool(response and response.get("ok")),
            "projectPath": project_path,
            "projectDirtyBefore": project_dirty_before,
            "projectDirtyAfter": project_dirty_after,
            "completedAtUnix": time.time(),
        },
    )
    return response
