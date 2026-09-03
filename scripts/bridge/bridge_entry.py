# -*- coding: utf-8 -*-
"""Start the durable Timer request pump inside the current CODESYS IDE."""

import hashlib
import json
import os
import re
import time
import traceback

try:
    import imp
except ImportError:
    import importlib.util

    class _ImpCompatibility(object):
        @staticmethod
        def load_source(module_name, path):
            spec = importlib.util.spec_from_file_location(module_name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

    imp = _ImpCompatibility()

import clr
import scriptengine

clr.AddReference("System.Windows.Forms")

from System import AppDomain, Guid
from System.Diagnostics import Process
from System.IO import File, StreamWriter
from System.Text import UTF8Encoding
from System.Threading import AbandonedMutexException, Mutex
from System.Windows.Forms import Timer


SCHEMA_VERSION = 1
INTERVAL_MS = 250
TIMER_KEY_PREFIX = "CodesysSkill.Bridge.Timer.v1:"
STATE_KEY_PREFIX = "CodesysSkill.Bridge.State.v1:"
LEGACY_TIMER_KEY = "CodesysSkill.Bridge.Timer.v1"
LEGACY_STATE_KEY = "CodesysSkill.Bridge.State.v1"
ACK_SUFFIX = ".ack.json"
ACKED_RESPONSE_RETENTION_SECONDS = 7.0 * 24.0 * 60.0 * 60.0
ACK_TOMBSTONE_RETENTION_SECONDS = 30.0 * 24.0 * 60.0 * 60.0
RETENTION_SWEEP_INTERVAL_SECONDS = 60.0 * 60.0
RETENTION_MAX_REQUESTS_PER_SWEEP = 100
RETENTION_CLOCK_SKEW_SECONDS = 60.0

try:
    STRING_TYPES = (basestring,)
except NameError:
    STRING_TYPES = (str,)

try:
    INTEGER_TYPES = (int, long)
except NameError:
    INTEGER_TYPES = (int,)


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def write_json_atomic(path, value):
    temporary_path = (
        path + "." + Guid.NewGuid().ToString("N") + ".tmp"
    )
    text = json.dumps(value, ensure_ascii=False, indent=2)
    try:
        writer = StreamWriter(temporary_path, False, UTF8Encoding(False))
        try:
            writer.Write(text)
        finally:
            writer.Close()
        try:
            if File.Exists(path):
                File.Replace(temporary_path, path, None)
            else:
                File.Move(temporary_path, path)
        except Exception:
            if File.Exists(temporary_path):
                if File.Exists(path):
                    File.Replace(temporary_path, path, None)
                else:
                    File.Move(temporary_path, path)
    finally:
        if File.Exists(temporary_path):
            File.Delete(temporary_path)


def read_json_if_exists(path):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as stream:
        return json.loads(stream.read().decode("utf-8"))


def normalize_path(value):
    return os.path.normcase(os.path.abspath(to_text(value or "")))


def terminal_identity_is_valid(value, request_id):
    if not isinstance(value, dict):
        return False
    operation = value.get("operation")
    session_id = value.get("sessionId")
    project_path = value.get("projectPath")
    codesys_pid = value.get("codesysPid")
    if not isinstance(operation, STRING_TYPES) or not operation:
        return False
    if not isinstance(session_id, STRING_TYPES) or not session_id:
        return False
    if (
        not isinstance(project_path, STRING_TYPES)
        or not project_path
        or not os.path.isabs(to_text(project_path))
    ):
        return False
    if (
        isinstance(codesys_pid, bool)
        or not isinstance(codesys_pid, INTEGER_TYPES)
        or codesys_pid <= 0
    ):
        return False
    return value.get("id") == request_id and value.get("requestId") == request_id


def terminal_identity_matches_request(value, request, request_id):
    if not isinstance(request, dict):
        return False
    if request.get("schemaVersion") != SCHEMA_VERSION:
        return False
    if request.get("id") != request_id:
        return False
    if request.get("command") != value.get("operation"):
        return False
    target = request.get("target")
    if not isinstance(target, dict):
        return False
    session_id = target.get("sessionId")
    project_path = target.get("projectPath")
    codesys_pid = target.get("codesysPid")
    if not isinstance(session_id, STRING_TYPES) or not session_id:
        return False
    if (
        not isinstance(project_path, STRING_TYPES)
        or not project_path
        or not os.path.isabs(to_text(project_path))
    ):
        return False
    if (
        isinstance(codesys_pid, bool)
        or not isinstance(codesys_pid, INTEGER_TYPES)
        or codesys_pid <= 0
    ):
        return False
    return (
        session_id == value.get("sessionId")
        and normalize_path(project_path) == normalize_path(value.get("projectPath"))
        and codesys_pid == value.get("codesysPid")
    )


def ack_marker_is_valid(marker, request_id, now=None):
    if not isinstance(marker, dict):
        return False
    if marker.get("schemaVersion") != SCHEMA_VERSION:
        return False
    if marker.get("id") != request_id or marker.get("requestId") != request_id:
        return False
    if marker.get("status") not in (
        "completed",
        "failed",
        "expired",
        "unknown_after_timeout",
    ):
        return False
    if not isinstance(marker.get("ok"), bool):
        return False
    if not terminal_identity_is_valid(marker, request_id):
        return False
    response_hash = to_text(marker.get("responseSha256") or "").lower()
    if not re.match(r"\A[0-9a-f]{64}\Z", response_hash):
        return False
    try:
        acknowledged_at = float(marker.get("acknowledgedAtUnix"))
        cleanup_at = float(marker.get("cleanupEligibleAtUnix"))
        tombstone_at = float(marker.get("tombstoneExpiresAtUnix"))
        current_time = time.time() if now is None else float(now)
    except Exception:
        return False
    for value in (
        acknowledged_at,
        cleanup_at,
        tombstone_at,
        current_time,
    ):
        if value != value or value in (float("inf"), float("-inf")):
            return False
    if acknowledged_at > current_time + RETENTION_CLOCK_SKEW_SECONDS:
        return False
    if abs(
        cleanup_at
        - (acknowledged_at + ACKED_RESPONSE_RETENTION_SECONDS)
    ) > 0.000001:
        return False
    if abs(
        tombstone_at
        - (acknowledged_at + ACK_TOMBSTONE_RETENTION_SECONDS)
    ) > 0.000001:
        return False
    return True


def terminal_response_is_valid(response, request_id, request=None):
    if not isinstance(response, dict):
        return False
    if response.get("schemaVersion") != SCHEMA_VERSION:
        return False
    if not terminal_identity_is_valid(response, request_id):
        return False
    if response.get("status") not in (
        "completed",
        "failed",
        "expired",
        "unknown_after_timeout",
    ):
        return False
    if not isinstance(response.get("ok"), bool):
        return False
    if request is not None and not terminal_identity_matches_request(
        response, request, request_id
    ):
        return False
    return True


def next_retention_sweep_from_schedule(schedule, project_path, now=None):
    current_time = time.time() if now is None else float(now)
    if current_time != current_time or current_time in (
        float("inf"),
        float("-inf"),
    ):
        raise ValueError("retention_schedule_invalid: current time is invalid")
    if schedule is None:
        return 0.0
    if not isinstance(schedule, dict):
        raise ValueError("retention_schedule_invalid: schedule must be an object")
    if schedule.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("retention_schedule_invalid: unsupported schema")
    if normalize_path(schedule.get("projectPath")) != normalize_path(project_path):
        raise ValueError("retention_schedule_invalid: project does not match")
    try:
        started_at = float(schedule.get("sweepStartedAtUnix"))
        next_at = float(schedule.get("nextSweepEligibleAtUnix"))
    except Exception:
        raise ValueError("retention_schedule_invalid: time is invalid")
    for value in (started_at, next_at):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("retention_schedule_invalid: time is not finite")
    if started_at > current_time + RETENTION_CLOCK_SKEW_SECONDS:
        raise ValueError("retention_schedule_invalid: start time is in the future")
    if abs(
        next_at - (started_at + RETENTION_SWEEP_INTERVAL_SECONDS)
    ) > 0.000001:
        raise ValueError("retention_schedule_invalid: interval is invalid")
    return next_at


def build_retention_sweep_reservation(project_path, sweep_time):
    sweep_time = float(sweep_time)
    if sweep_time != sweep_time or sweep_time in (
        float("inf"),
        float("-inf"),
    ):
        raise ValueError("retention_schedule_invalid: sweep time is invalid")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "projectPath": project_path,
        "sweepStartedAtUnix": sweep_time,
        "nextSweepEligibleAtUnix": (
            sweep_time + RETENTION_SWEEP_INTERVAL_SECONDS
        ),
        "maxRequestsReserved": RETENTION_MAX_REQUESTS_PER_SWEEP,
    }


def recover_retention_schedule(schedule, project_path, now=None):
    current_time = time.time() if now is None else float(now)
    try:
        return (
            next_retention_sweep_from_schedule(
                schedule, project_path, current_time
            ),
            None,
        )
    except Exception as ex:
        # Corrupt throttle state must delay cleanup, never reset it to an
        # immediately runnable state that bridge restarts could exploit.
        return (
            current_time + RETENTION_SWEEP_INTERVAL_SECONDS,
            to_text(ex),
        )


def recover_retention_schedule_file(path, project_path, now=None):
    current_time = time.time() if now is None else float(now)
    try:
        schedule = read_json_if_exists(path)
    except Exception as ex:
        # Malformed JSON is recovery input, not a bridge-start failure.
        return (
            current_time + RETENTION_SWEEP_INTERVAL_SECONDS,
            "retention_schedule_invalid: cannot read schedule: %s"
            % to_text(ex),
        )
    return recover_retention_schedule(schedule, project_path, current_time)


def initialize_retention_schedule(path, project_path, now=None):
    """Repair corrupt throttle state once while the caller holds ready mutex."""
    current_time = time.time() if now is None else float(now)
    next_sweep_at, recovery_error = recover_retention_schedule_file(
        path, project_path, current_time
    )
    if recovery_error is None:
        return next_sweep_at, None
    reservation = build_retention_sweep_reservation(project_path, current_time)
    write_json_atomic(path, reservation)
    return reservation["nextSweepEligibleAtUnix"], recovery_error


def ready_mutex_name(value):
    encoded = normalize_path(value).encode("utf-8")
    return "Local\\CodesysSkill.Ready." + hashlib.sha256(encoded).hexdigest()


def owner_matches(value, owner):
    if not isinstance(value, dict):
        return False
    if value.get("schemaVersion") != SCHEMA_VERSION:
        return False
    if value.get("status") != "running":
        return False
    if value.get("sessionId") != owner.get("sessionId"):
        return False
    if normalize_path(value.get("projectPath")) != normalize_path(
        owner.get("projectPath")
    ):
        return False
    try:
        return int(value.get("codesysPid")) == int(owner.get("codesysPid"))
    except Exception:
        return False


def stop_matches_owner(value, owner):
    if not isinstance(value, dict):
        return False
    if value.get("schemaVersion") != SCHEMA_VERSION:
        return False
    if value.get("sessionId") != owner.get("sessionId"):
        return False
    if normalize_path(value.get("projectPath")) != normalize_path(
        owner.get("projectPath")
    ):
        return False
    try:
        return int(value.get("codesysPid")) == int(owner.get("codesysPid"))
    except Exception:
        return False


def mark_orphaned_processing(inbox, outbox, current_session_id, current_pid):
    """Keep crash evidence and make its ambiguous state queryable.

    A manually restarted Timer cannot safely assume whether a leftover
    ``.processing`` request changed the project.  It must not delete or rerun
    that request.
    """
    suffix = ".request.json.processing"
    for name in os.listdir(inbox):
        if not name.endswith(suffix):
            continue
        request_id = name[: -len(suffix)]
        processing_path = os.path.join(inbox, name)
        try:
            request = read_json_if_exists(processing_path) or {}
        except Exception:
            request = {}
        response_path = os.path.join(outbox, request_id + ".response.json")
        status_path = os.path.join(outbox, request_id + ".status.json")
        if os.path.isfile(response_path):
            try:
                response = read_json_if_exists(response_path) or {}
            except Exception:
                response = {}
            if terminal_response_is_valid(response, request_id, request):
                # A durable terminal response makes leftover queue evidence safe
                # to remove.  Keep the response for explicit client ack.
                request_path = os.path.join(
                    inbox, request_id + ".request.json"
                )
                expired_path = request_path + ".expired"
                for stale_path in (
                    processing_path,
                    request_path,
                    expired_path,
                ):
                    if os.path.exists(stale_path):
                        os.remove(stale_path)
            continue
        # An ack marker without its response is not enough to erase queue
        # evidence.  Response is deleted last by retention, so this combination
        # is inconsistent and the ambiguous processing file must be preserved.
        ack_path = os.path.join(outbox, request_id + ACK_SUFFIX)
        ack_marker_present = os.path.isfile(ack_path)
        ack_marker_valid = False
        if ack_marker_present:
            try:
                ack_marker_valid = ack_marker_is_valid(
                    read_json_if_exists(ack_path) or {}, request_id
                )
            except Exception:
                ack_marker_valid = False
        previous = read_json_if_exists(status_path) or {}
        target = request.get("target") or {}
        try:
            if int(target.get("codesysPid")) != int(current_pid):
                # Another live/superseded IDE owns this evidence.
                continue
        except Exception:
            continue
        write_json_atomic(
            status_path,
            {
                "schemaVersion": SCHEMA_VERSION,
                "id": request_id,
                "requestId": request_id,
                "status": "unknown_after_timeout",
                "operation": request.get("command")
                or previous.get("operation"),
                "sessionId": target.get("sessionId")
                or previous.get("sessionId"),
                "projectPath": target.get("projectPath")
                or previous.get("projectPath"),
                "codesysPid": target.get("codesysPid")
                or previous.get("codesysPid"),
                "createdAtUnix": request.get("createdAtUnix")
                or previous.get("createdAtUnix"),
                "expiresAtUnix": request.get("expiresAtUnix")
                or previous.get("expiresAtUnix"),
                "lastKnownStatus": previous.get("status") or "processing",
                "reason": "orphaned_processing_from_previous_bridge_session",
                "acknowledgementMarkerPresent": ack_marker_present,
                "acknowledgementMarkerValid": ack_marker_valid,
                "observedBySessionId": current_session_id,
                "updatedAtUnix": time.time(),
            },
        )


project = projects.primary
if project is None:
    raise RuntimeError("The current CODESYS IDE has no primary project")

project_path = to_text(project.path)
project_directory = os.path.dirname(project_path)
bridge_directory = os.path.join(project_directory, ".codesys-bridge")
inbox_directory = os.path.join(bridge_directory, "inbox")
outbox_directory = os.path.join(bridge_directory, "outbox")
dispatcher_path = os.path.join(bridge_directory, "bridge_dispatcher.py")
ready_path = os.path.join(bridge_directory, "ready.json")
stop_path = os.path.join(bridge_directory, "stop")
error_path = os.path.join(bridge_directory, "bridge_error.json")
retention_path = os.path.join(bridge_directory, "retention.json")
retention_error_path = os.path.join(
    bridge_directory, "retention_error.json"
)
retention_schedule_path = os.path.join(
    bridge_directory, "retention_schedule.json"
)

for directory in (inbox_directory, outbox_directory):
    if not os.path.isdir(directory):
        os.makedirs(directory)
if not os.path.isfile(dispatcher_path):
    raise IOError("Dispatcher does not exist: %s" % dispatcher_path)

key_suffix = os.path.normcase(os.path.abspath(project_path))
timer_key = TIMER_KEY_PREFIX + key_suffix
state_key = STATE_KEY_PREFIX + key_suffix
domain = AppDomain.CurrentDomain
existing_timer = domain.GetData(timer_key)
legacy_timer = domain.GetData(LEGACY_TIMER_KEY)
restarted = existing_timer is not None or legacy_timer is not None
for previous_timer in (existing_timer, legacy_timer):
    if previous_timer is not None:
        try:
            previous_timer.Stop()
            previous_timer.Dispose()
        except Exception:
            pass
domain.SetData(LEGACY_TIMER_KEY, None)
domain.SetData(LEGACY_STATE_KEY, None)

current_pid = int(Process.GetCurrentProcess().Id)
ready_mutex = Mutex(False, ready_mutex_name(project_path))


def acquire_ready_lock():
    try:
        acquired = ready_mutex.WaitOne(5000)
    except AbandonedMutexException:
        acquired = True
    if not acquired:
        raise RuntimeError("ready_owner_lock_timeout")


def release_ready_lock():
    ready_mutex.ReleaseMutex()


acquire_ready_lock()
try:
    initial_retention_sweep_at, schedule_recovery_error = (
        initialize_retention_schedule(retention_schedule_path, project_path)
    )
finally:
    release_ready_lock()
state = {
    "busy": False,
    "dispatchCount": 0,
    "sessionId": Guid.NewGuid().ToString("N"),
    "startedAtUnix": time.time(),
    "nextRetentionSweepAtUnix": initial_retention_sweep_at,
    "retentionLastSweepAtUnix": None,
    "retentionLastResult": None,
    "retentionScheduleRecoveryError": schedule_recovery_error,
}
owner = {
    "sessionId": state["sessionId"],
    "codesysPid": current_pid,
    "projectPath": project_path,
}
try:
    mark_orphaned_processing(
        inbox_directory,
        outbox_directory,
        state["sessionId"],
        current_pid,
    )
except Exception as ex:
    # A damaged historical status file must not prevent a new bridge session.
    state["orphanRecoveryError"] = to_text(ex)
timer = Timer()
timer.Interval = INTERVAL_MS
def owns_ready_file():
    try:
        return owner_matches(read_json_if_exists(ready_path), owner)
    except Exception:
        return False


def dispose_timer(sender):
    sender.Stop()
    sender.Dispose()
    if domain.GetData(timer_key) is sender:
        domain.SetData(timer_key, None)
        domain.SetData(state_key, None)


def run_retention_sweep(now=None):
    sweep_time = time.time() if now is None else float(now)
    module_name = "codesys_bridge_retention_%d" % int(sweep_time * 1000)
    dispatcher = imp.load_source(module_name, dispatcher_path)
    report = dispatcher.cleanup_acknowledged_requests(
        bridge_directory,
        now=sweep_time,
        limit=RETENTION_MAX_REQUESTS_PER_SWEEP,
    )
    write_json_atomic(retention_path, report)
    state["retentionLastSweepAtUnix"] = sweep_time
    state["retentionLastResult"] = report
    try:
        if os.path.exists(retention_error_path):
            os.remove(retention_error_path)
    except Exception:
        pass
    return report


def finish_timer(sender, status):
    acquire_ready_lock()
    try:
        still_owner = owns_ready_file()
        dispose_timer(sender)
        if not still_owner:
            return False
        write_json_atomic(
            ready_path,
            {
                "schemaVersion": SCHEMA_VERSION,
                "status": status,
                "mode": "winforms_timer",
                "codesysPid": current_pid,
                "projectPath": project_path,
                "sessionId": state["sessionId"],
                "dispatchCount": state["dispatchCount"],
                "retentionPolicy": {
                    "schemaVersion": SCHEMA_VERSION,
                    "requiresExplicitAcknowledgement": True,
                    "unacknowledgedResponsesExpire": False,
                    "acknowledgedResponseRetentionSeconds": (
                        ACKED_RESPONSE_RETENTION_SECONDS
                    ),
                    "ackTombstoneRetentionSeconds": (
                        ACK_TOMBSTONE_RETENTION_SECONDS
                    ),
                    "sweepIntervalSeconds": RETENTION_SWEEP_INTERVAL_SECONDS,
                    "maxRequestsPerSweep": (
                        RETENTION_MAX_REQUESTS_PER_SWEEP
                    ),
                    "idempotencyRecordsExpire": False,
                },
                "retentionLastSweepAtUnix": state.get(
                    "retentionLastSweepAtUnix"
                ),
                "retentionScheduleRecoveryError": state.get(
                    "retentionScheduleRecoveryError"
                ),
                "updatedAtUnix": time.time(),
            },
        )
        return True
    finally:
        release_ready_lock()


def on_tick(sender, event_args):
    if state["busy"]:
        return
    acquire_ready_lock()
    try:
        still_owner = owns_ready_file()
        consume_stop = False
        if still_owner and os.path.exists(stop_path):
            try:
                stop_request = read_json_if_exists(stop_path)
            except Exception:
                stop_request = None
            if stop_matches_owner(stop_request, owner):
                os.remove(stop_path)
                consume_stop = True
    finally:
        release_ready_lock()
    if not still_owner:
        dispose_timer(sender)
        return
    if consume_stop:
        finish_timer(sender, "stopped")
        return

    sweep_time = time.time()
    if sweep_time >= float(state.get("nextRetentionSweepAtUnix") or 0.0):
        state["busy"] = True
        retention_lock_acquired = False
        try:
            # Re-read and reserve the persistent throttle while holding the
            # same cross-process mutex that protects ready.json ownership.
            # This closes the session-handoff gap between owner validation and
            # the first deletion.
            acquire_ready_lock()
            retention_lock_acquired = True
            if not owns_ready_file():
                dispose_timer(sender)
                return
            next_sweep_at, recovery_error = initialize_retention_schedule(
                retention_schedule_path,
                project_path,
                sweep_time,
            )
            state["retentionScheduleRecoveryError"] = recovery_error
            should_run_sweep = False
            if recovery_error is not None:
                # Replace corrupt throttle state with a valid reserved window,
                # but do not clean in that window.  Recovery is automatic and
                # still fail closed for a full hour.
                state["nextRetentionSweepAtUnix"] = next_sweep_at
            elif sweep_time < next_sweep_at:
                state["nextRetentionSweepAtUnix"] = next_sweep_at
            else:
                reservation = build_retention_sweep_reservation(
                    project_path, sweep_time
                )
                # Reserve before deleting anything.  A bridge restart or crash
                # therefore cannot obtain another batch in the same hour.
                write_json_atomic(retention_schedule_path, reservation)
                state["nextRetentionSweepAtUnix"] = reservation[
                    "nextSweepEligibleAtUnix"
                ]
                should_run_sweep = True
            # Even a non-cooperating writer that ignores the mutex must not be
            # able to supersede this Timer between reservation and cleanup.
            if not owns_ready_file():
                dispose_timer(sender)
                return
            if should_run_sweep:
                run_retention_sweep(sweep_time)
        except Exception as ex:
            state["retentionLastSweepAtUnix"] = sweep_time
            state["retentionLastResult"] = {
                "schemaVersion": SCHEMA_VERSION,
                "ok": False,
                "sweptAtUnix": sweep_time,
                "error": to_text(ex),
            }
            try:
                write_json_atomic(
                    retention_error_path,
                    {
                        "schemaVersion": SCHEMA_VERSION,
                        "status": "error",
                        "error": to_text(ex),
                        "traceback": traceback.format_exc(),
                        "codesysPid": current_pid,
                        "projectPath": project_path,
                        "sessionId": state["sessionId"],
                        "updatedAtUnix": time.time(),
                    },
                )
            except Exception:
                pass
        finally:
            if retention_lock_acquired:
                release_ready_lock()
            state["nextRetentionSweepAtUnix"] = max(
                float(state.get("nextRetentionSweepAtUnix") or 0.0),
                sweep_time + RETENTION_SWEEP_INTERVAL_SECONDS,
            )
            state["busy"] = False

    try:
        has_request = any(
            name.endswith(".request.json")
            for name in os.listdir(inbox_directory)
        )
    except Exception:
        has_request = False
    if not has_request:
        return

    state["busy"] = True
    try:
        module_name = "codesys_bridge_dispatcher_%d" % int(time.time() * 1000)
        dispatcher = imp.load_source(module_name, dispatcher_path)
        response = dispatcher.process_one(project, bridge_directory, owner)
        if response and response.get("_bridgeSuperseded"):
            dispose_timer(sender)
            return
        if response is None:
            return
        state["dispatchCount"] += 1
        result = response.get("result") if response else None
        action = result.get("_bridgeAction") if result else None
        if action == "stop_bridge":
            finish_timer(sender, "stopped")
            return
        if action == "exit_ide":
            finish_timer(sender, "exiting")
            scriptengine.system.exit(0)
            return
    except Exception as ex:
        error_text = to_text(ex)
        error_traceback = traceback.format_exc()
        acquire_ready_lock()
        try:
            if owns_ready_file():
                write_json_atomic(
                    error_path,
                    {
                        "schemaVersion": SCHEMA_VERSION,
                        "status": "error",
                        "error": error_text,
                        "traceback": error_traceback,
                        "codesysPid": current_pid,
                        "projectPath": project_path,
                        "sessionId": state["sessionId"],
                        "updatedAtUnix": time.time(),
                    },
                )
        finally:
            release_ready_lock()
    finally:
        state["busy"] = False


timer.Tick += on_tick
domain.SetData(timer_key, timer)
domain.SetData(state_key, state)

acquire_ready_lock()
try:
    write_json_atomic(
        ready_path,
        {
            "schemaVersion": SCHEMA_VERSION,
            "status": "running",
            "mode": "winforms_timer",
            "restarted": restarted,
            "codesysPid": current_pid,
            "projectPath": project_path,
            "sessionId": state["sessionId"],
            "intervalMs": INTERVAL_MS,
            "startedAtUnix": state["startedAtUnix"],
            "retentionPolicy": {
                "schemaVersion": SCHEMA_VERSION,
                "requiresExplicitAcknowledgement": True,
                "unacknowledgedResponsesExpire": False,
                "acknowledgedResponseRetentionSeconds": (
                    ACKED_RESPONSE_RETENTION_SECONDS
                ),
                "ackTombstoneRetentionSeconds": (
                    ACK_TOMBSTONE_RETENTION_SECONDS
                ),
                "sweepIntervalSeconds": RETENTION_SWEEP_INTERVAL_SECONDS,
                "maxRequestsPerSweep": RETENTION_MAX_REQUESTS_PER_SWEEP,
                "idempotencyRecordsExpire": False,
            },
            "orphanRecoveryError": state.get("orphanRecoveryError"),
            "retentionScheduleRecoveryError": state.get(
                "retentionScheduleRecoveryError"
            ),
            "updatedAtUnix": time.time(),
        },
    )
finally:
    release_ready_lock()

timer.Start()
