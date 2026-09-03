# -*- coding: utf-8 -*-
"""Build the active application with fail-closed compiler diagnostics."""

import os
import time

try:
    import scriptengine
except ImportError:
    scriptengine = None

try:
    from System import Guid
except Exception:
    Guid = None


HERE = os.path.dirname(__file__)
COMPILE_CATEGORY = "{97F48D64-A2A3-4856-B640-75C046E37EA9}"
CHECK_ALL_APPLICATION_STAGE = "check_all_application_objects"
FINAL_STAGE = "active_application_rebuild"
TARGET_VALIDATE_STAGE = "target_selector_validation"
TARGET_READBACK_STAGE = "target_selector_readback"
CHECK_ALL_APPLICATION_CATEGORY = "project"
CHECK_ALL_APPLICATION_COMMAND = "checkallapplicationobjects"
CHECK_ALL_APPLICATION_GUID = "{F165BF3D-E77A-4AB8-B1BD-3B6AA9233459}"
CHECK_ALL_APPLICATION_TOKENS = (
    CHECK_ALL_APPLICATION_CATEGORY,
    CHECK_ALL_APPLICATION_COMMAND,
)
CHECK_ALL_APPLICATION_OPERATION = (
    "scriptengine.system.commands['project', "
    "'checkallapplicationobjects'].execute()"
)


def load_source(name, path):
    try:
        import imp
        return imp.load_source(name, path)
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


st_common = load_source(
    "codesys_bridge_st_common_build",
    os.path.join(HERE, "st_common.py"),
)


data_common = None
TARGET_DOMAINS = ("st", "data")
DATA_TARGET_TYPES = ("STRUCTURE", "ENUMERATION", "ALIAS", "UNION", "GVL")


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def severity_name(value, severity):
    try:
        for name in ("FatalError", "Error", "Warning", "Information", "Text"):
            if value == getattr(severity, name):
                return name
    except Exception:
        pass
    text = to_text(value) or ""
    for name in ("FatalError", "Error", "Warning", "Information", "Text"):
        if name.lower() in text.lower():
            return name
    return text or "Unknown"


def diagnostic_object_path_map(project):
    """Resolve compiler object GUIDs to stable Application-relative paths."""
    result = {}
    try:
        _, rows = st_common.relative_rows(project)
    except Exception:
        return result
    for obj, parts in rows:
        key = st_common.guid_key(st_common.object_field(obj, "guid"))
        if not key:
            continue
        path = ".".join(parts)
        if key in result and result[key] != path:
            # Duplicate GUID evidence is ambiguous; never guess a path.
            result[key] = None
        else:
            result[key] = path
    return result


def read_messages(runtime_system, severity, object_paths=None):
    try:
        category = Guid(COMPILE_CATEGORY) if Guid is not None else COMPILE_CATEGORY
        messages = list(
            runtime_system.get_message_objects(
                category,
                severity.FatalError
                | severity.Error
                | severity.Warning
                | severity.Information
                | severity.Text,
            )
        )
    except Exception as ex:
        return [], to_text(ex)
    rows = []
    try:
        for message in messages:
            message_object = getattr(message, "object", None)
            row = {
                "severity": severity_name(getattr(message, "severity", None), severity),
                "prefix": to_text(getattr(message, "prefix", None)),
                "number": to_text(getattr(message, "number", None)),
                "text": to_text(getattr(message, "text", None)),
                "object": to_text(message_object),
            }
            # Preserve the compiler-provided diagnostic text under an explicit
            # contract field as well as the backwards-compatible ``text`` key.
            # This is intentionally not reconstructed or localized by Bridge.
            row["rawDiagnosticText"] = row["text"]
            if message_object is not None:
                try:
                    row["objectName"] = to_text(message_object.get_name(False))
                except Exception:
                    row["objectName"] = None
                try:
                    row["objectGuid"] = to_text(message_object.guid)
                except Exception:
                    row["objectGuid"] = None
                row["objectPath"] = (object_paths or {}).get(
                    st_common.guid_key(row.get("objectGuid"))
                )
            else:
                row["objectName"] = None
                row["objectPath"] = None
                row["objectGuid"] = None
            for source, target in (
                ("position", "position"),
                ("position_text", "positionText"),
                ("position_offset", "positionOffset"),
                ("length", "length"),
                ("line", "line"),
                ("column", "column"),
            ):
                try:
                    row[target] = to_text(getattr(message, source))
                except Exception:
                    pass
            rows.append(row)
    except Exception as ex:
        return rows, to_text(ex)
    return rows, None


def clear_compile_messages(runtime_system):
    try:
        category = Guid(COMPILE_CATEGORY) if Guid is not None else COMPILE_CATEGORY
        runtime_system.clear_messages(category)
        return None
    except Exception as ex:
        return to_text(ex)


def verify_check_all_application_command(command, lookup_name):
    if command is None:
        raise RuntimeError(
            "CODESYS command project/checkallapplicationobjects is unavailable "
            "from %s lookup" % lookup_name
        )
    try:
        tokens = tuple(to_text(value) for value in list(command.tokens))
    except Exception as ex:
        raise RuntimeError(
            "Cannot verify project/checkallapplicationobjects command tokens from "
            "%s lookup: %s" % (lookup_name, to_text(ex))
        )
    if tokens != CHECK_ALL_APPLICATION_TOKENS:
        raise RuntimeError(
            "Resolved CODESYS command tokens from %s lookup do not exactly match "
            "project/checkallapplicationobjects" % lookup_name
        )
    try:
        command_guid = to_text(command.guid)
    except Exception as ex:
        raise RuntimeError(
            "Cannot verify project/checkallapplicationobjects command GUID from "
            "%s lookup: %s" % (lookup_name, to_text(ex))
        )
    if st_common.guid_key(command_guid) != st_common.guid_key(
        CHECK_ALL_APPLICATION_GUID
    ):
        raise RuntimeError(
            "Resolved CODESYS command GUID from %s lookup does not exactly match %s"
            % (lookup_name, CHECK_ALL_APPLICATION_GUID)
        )
    return command


def resolve_check_all_application_command(runtime_system):
    """Resolve the one fixed command by both token pair and known GUID.

    The command interface is intentionally not parameterized by request data.  The
    token and GUID lookups below are kept literal so neither callers nor bridge
    payloads can select another IDE command.
    """
    try:
        commands = runtime_system.commands
    except Exception as ex:
        raise RuntimeError(
            "scriptengine.system.commands is unavailable: %s" % to_text(ex)
        )
    if commands is None:
        raise RuntimeError("scriptengine.system.commands is unavailable")
    try:
        token_command = commands["project", "checkallapplicationobjects"]
    except Exception as ex:
        raise RuntimeError(
            "CODESYS command project/checkallapplicationobjects is unavailable: %s"
            % to_text(ex)
        )
    token_command = verify_check_all_application_command(
        token_command,
        "token",
    )
    try:
        command_guid = (
            Guid(CHECK_ALL_APPLICATION_GUID)
            if Guid is not None
            else CHECK_ALL_APPLICATION_GUID
        )
        guid_command = commands[command_guid]
    except Exception as ex:
        raise RuntimeError(
            "CODESYS command %s is unavailable: %s"
            % (CHECK_ALL_APPLICATION_GUID, to_text(ex))
        )
    guid_command = verify_check_all_application_command(
        guid_command,
        "GUID",
    )
    if st_common.guid_key(token_command.guid) != st_common.guid_key(
        guid_command.guid
    ):
        raise RuntimeError(
            "Token and GUID lookups resolved different CODESYS commands"
        )
    try:
        execute = token_command.execute
    except Exception as ex:
        raise RuntimeError(
            "CODESYS command project/checkallapplicationobjects has no executable "
            "entry point: %s" % to_text(ex)
        )
    if not callable(execute):
        raise RuntimeError(
            "CODESYS command project/checkallapplicationobjects execute entry point "
            "is not callable"
        )
    return token_command, execute


def command_descriptor(command):
    """Return stable audit metadata without exposing an alternate command path."""
    try:
        name = to_text(command.name)
    except Exception:
        name = None
    try:
        guid = to_text(command.guid)
    except Exception:
        guid = None
    return {
        "category": CHECK_ALL_APPLICATION_CATEGORY,
        "command": CHECK_ALL_APPLICATION_COMMAND,
        "tokens": list(CHECK_ALL_APPLICATION_TOKENS),
        "expectedGuid": CHECK_ALL_APPLICATION_GUID,
        "name": name,
        "guid": guid,
        "executeCallable": True,
        "commandInterface": "fixed_internal_command",
    }


def invoke_check_all_application_objects(execute, project, expected_dirty):
    """Invoke the fixed command and prove it did not change project dirty state."""
    dirty_before = bool(project.dirty)
    if dirty_before != bool(expected_dirty):
        raise RuntimeError(
            "Project dirty state changed before check-all command invocation"
        )
    try:
        result = execute()
    except Exception:
        if bool(project.dirty) != dirty_before:
            raise RuntimeError(
                "Project dirty state changed while check-all command failed"
            )
        raise
    if bool(project.dirty) != dirty_before:
        raise RuntimeError(
            "Project dirty state changed during check-all command invocation"
        )
    if result is not None and (to_text(result) or "").strip().lower() == "false":
        raise RuntimeError(
            "CODESYS command project/checkallapplicationobjects returned false"
        )
    return result


def application_name(application):
    try:
        return to_text(application.get_name(False))
    except Exception:
        return to_text(application)


def application_guid(application):
    try:
        return to_text(application.guid)
    except Exception:
        return None


def utc_now_text():
    """Return an IronPython 2 compatible, sortable UTC timestamp."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def elapsed_ms(started_at):
    if started_at is None:
        return 0
    return max(0, int((time.time() - started_at) * 1000))


DIAGNOSTIC_KEY_FIELDS = (
    "severity",
    "prefix",
    "number",
    "text",
    "rawDiagnosticText",
    "objectGuid",
    "objectName",
    "objectPath",
    "object",
    "position",
    "positionText",
    "positionOffset",
    "length",
    "line",
    "column",
)


def diagnostic_key(row):
    return tuple((to_text(row.get(name)) or "") for name in DIAGNOSTIC_KEY_FIELDS)


def stage_diagnostics(rows, stage_name, operation):
    """Add ownership and deterministically collapse identical messages."""
    unique = {}
    for source in list(rows or []):
        row = dict(source)
        row["stage"] = stage_name
        row["stageOperation"] = operation
        key = diagnostic_key(row)
        existing = unique.get(key)
        if existing is None:
            row["occurrenceCount"] = 1
            unique[key] = row
        else:
            existing["occurrenceCount"] += 1
    return [unique[key] for key in sorted(unique)]


def merge_diagnostics(stages):
    """Merge stage diagnostics while retaining every owning stage."""
    unique = {}
    ordered_keys = []
    for stage in stages:
        for source in stage.get("diagnostics") or []:
            key = diagnostic_key(source)
            existing = unique.get(key)
            if existing is None:
                row = dict(source)
                row["stages"] = [stage["name"]]
                row["stageOperations"] = [stage["operation"]]
                unique[key] = row
                ordered_keys.append(key)
            else:
                if stage["name"] not in existing["stages"]:
                    existing["stages"].append(stage["name"])
                    existing["stageOperations"].append(stage["operation"])
                existing["occurrenceCount"] += source.get("occurrenceCount", 1)
    return [unique[key] for key in ordered_keys]


def collect_completion_evidence(stages):
    rows = []
    for stage in stages:
        evidence = stage.get("completionEvidence")
        if evidence is None:
            continue
        row = dict(evidence)
        row["stage"] = stage.get("name")
        row["operation"] = stage.get("operation")
        rows.append(row)
    return rows


def compile_stage(
    runtime_system, severity, name, operation, callback, object_paths=None
):
    started_at_utc = utc_now_text()
    started_at = time.time()
    clear_error = clear_compile_messages(runtime_system)
    invocation_started = False
    invocation_succeeded = False
    invocation_exception = None
    diagnostics = []
    read_error = None
    if clear_error is None:
        invocation_started = True
        try:
            callback()
            invocation_succeeded = True
        except Exception as ex:
            invocation_exception = to_text(ex)
        diagnostics, read_error = read_messages(
            runtime_system, severity, object_paths
        )
        diagnostics = stage_diagnostics(diagnostics, name, operation)
    completed_at_utc = utc_now_text()
    failures = [
        row for row in diagnostics
        if row.get("severity") in ("FatalError", "Error")
    ]
    warnings = [row for row in diagnostics if row.get("severity") == "Warning"]
    completion_messages = [
        row for row in diagnostics
        if row.get("severity") in ("Information", "Text")
    ]
    information_count = len(
        [row for row in completion_messages if row.get("severity") == "Information"]
    )
    text_count = len(
        [row for row in completion_messages if row.get("severity") == "Text"]
    )
    diagnostics_available = invocation_started and read_error is None
    diagnostics_reliable = diagnostics_available and clear_error is None
    if diagnostics_reliable:
        provenance = "current_stage"
    elif diagnostics_available:
        provenance = "mixed_or_unknown"
    else:
        provenance = "unavailable"
    if clear_error is not None:
        status = "diagnostic_clear_failed"
    elif read_error is not None:
        status = "diagnostic_read_failed"
    elif invocation_exception is not None:
        status = "invocation_failed"
    elif failures:
        status = "compiler_errors"
    else:
        status = "succeeded"
    return {
        "kind": "compile",
        "name": name,
        "operation": operation,
        "status": status,
        "startedAtUtc": started_at_utc,
        "completedAtUtc": completed_at_utc,
        "durationMs": elapsed_ms(started_at),
        "invocationStarted": invocation_started,
        "invocationSucceeded": invocation_succeeded,
        "succeeded": status == "succeeded",
        "exception": invocation_exception,
        "errorCount": len(failures),
        "warningCount": len(warnings),
        "diagnosticCount": len(diagnostics),
        "diagnostics": diagnostics,
        "diagnosticsAvailable": diagnostics_available,
        "diagnosticsReliable": diagnostics_reliable,
        "diagnosticProvenance": provenance,
        "diagnosticClearError": clear_error,
        "diagnosticReadError": read_error,
        "completionEvidence": {
            "invocationReturned": invocation_succeeded,
            "diagnosticReadCompleted": bool(invocation_started and read_error is None),
            "informationCount": information_count,
            "textCount": text_count,
            "completionMessageCount": len(completion_messages),
            "completionMessages": completion_messages,
            "zeroCompletionMessagesAllowed": True,
            "basis": (
                "information_or_text_messages"
                if completion_messages
                else "synchronous_invocation_return_and_diagnostic_read"
            ),
        },
    }


def state_stage(name, operation, callback):
    started_at_utc = utc_now_text()
    started_at = time.time()
    details = None
    exception = None
    try:
        details = callback()
    except Exception as ex:
        exception = to_text(ex)
    return {
        "kind": "state",
        "name": name,
        "operation": operation,
        "status": "succeeded" if exception is None else "failed",
        "startedAtUtc": started_at_utc,
        "completedAtUtc": utc_now_text(),
        "durationMs": elapsed_ms(started_at),
        "succeeded": exception is None,
        "exception": exception,
        "details": details,
    }


def selector_domain(selector):
    """Return the canonical internal selector domain.

    ST selectors predate the domain field, so an omitted value remains ``st``.
    Data selectors must opt in explicitly with the exact ``data`` value.
    """
    value = selector.get("domain")
    if value is None:
        return "st"
    value = to_text(value)
    if value not in TARGET_DOMAINS:
        raise ValueError(
            "Internal target domain must be one of: %s"
            % ", ".join(TARGET_DOMAINS)
        )
    return value


def target_common(domain):
    """Load the fixed common module for one allow-listed target domain."""
    if domain == "st":
        return st_common
    if domain != "data":
        raise ValueError("Unsupported internal target domain: %s" % domain)
    global data_common
    if data_common is None:
        data_common = load_source(
            "codesys_bridge_data_common_build",
            os.path.join(HERE, "data_common.py"),
        )
    return data_common


def resolve_target(project, selector):
    """Resolve an in-process ST or data selector without project mutation."""
    if bool(project.dirty):
        raise RuntimeError("Target readback requires a clean saved project")
    if not isinstance(selector, dict):
        raise ValueError("Internal target must be an object selector")
    domain = selector_domain(selector)
    guid = to_text(selector.get("guid"))
    path = to_text(selector.get("path"))
    object_type = to_text(selector.get("objectType"))
    if not guid or not path or not object_type:
        raise ValueError("Internal target requires guid, path, and objectType")
    if domain == "st" and object_type not in st_common.SUPPORTED_TYPES:
        raise ValueError("Unsupported ST target objectType: %s" % object_type)
    if domain == "data" and object_type not in DATA_TARGET_TYPES:
        raise ValueError("Unsupported data target objectType: %s" % object_type)
    common = target_common(domain)
    _, target, parts = common.find_object(
        project,
        path,
        guid,
        True,
        object_type,
    )
    described = common.describe(target, parts)
    for name in ("guid", "path", "objectType"):
        if to_text(described.get(name)) != to_text(selector.get(name)):
            raise ValueError("Internal target %s changed before Build readback" % name)
    expected_parent = to_text(selector.get("parentPath"))
    if (
        expected_parent is not None
        and to_text(described.get("parentPath")) != expected_parent
    ):
        raise ValueError("Internal target parentPath changed before Build readback")
    expected_hash = to_text(selector.get("contentHash"))
    if (
        expected_hash is not None
        and to_text(described.get("contentHash")) != expected_hash
    ):
        raise ValueError("Internal target contentHash changed before Build readback")
    return {
        "domain": domain,
        "guid": described.get("guid"),
        "path": described.get("path"),
        "name": described.get("name"),
        "objectType": described.get("objectType"),
        "parentPath": described.get("parentPath"),
        "contentHash": described.get("contentHash"),
    }


def target_diagnostic_matches(stages, target):
    """Return diagnostics that can be attributed to the exact target GUID."""
    expected_guid = st_common.guid_key((target or {}).get("guid"))
    if not expected_guid:
        return []
    matches = []
    for stage in stages:
        for row in stage.get("diagnostics") or []:
            if st_common.guid_key(row.get("objectGuid")) == expected_guid:
                matches.append(row)
    return matches


def joined_stage_error(stages, field):
    values = []
    for stage in stages:
        value = stage.get(field)
        if value:
            values.append("%s: %s" % (stage.get("name"), value))
    return "; ".join(values) if values else None


def first_stage_exception(stages):
    for stage in stages:
        if stage.get("exception"):
            return "%s: %s" % (stage.get("name"), stage.get("exception"))
    return None


def coverage_result(stages, targeted_compile):
    by_name = dict((stage["name"], stage) for stage in stages)
    check_all = by_name.get(CHECK_ALL_APPLICATION_STAGE)
    final = by_name.get(FINAL_STAGE)
    target = (targeted_compile or {}).get("target")
    target_domain = (target or {}).get("domain")
    matches = target_diagnostic_matches(stages, target)
    target_failures = [
        row for row in matches
        if row.get("severity") in ("FatalError", "Error")
    ]
    check_all_completed = bool(
        check_all
        and check_all.get("invocationSucceeded")
        and check_all.get("diagnosticsReliable")
    )
    selector_validated = bool(
        (targeted_compile or {}).get("selectorValidated")
    )
    readback_verified = bool(
        (targeted_compile or {}).get("readbackVerified")
    )
    target_coverage_proven = bool(check_all_completed and selector_validated)
    if not target_coverage_proven:
        target_status = "not_covered_by_check_all_application_objects"
    elif target_failures:
        target_status = "failed_in_check_all_application_objects"
    elif check_all.get("succeeded") and readback_verified:
        target_status = "covered_by_check_all_application_objects"
    elif check_all.get("succeeded"):
        target_status = "checked_by_check_all_application_objects_pending_readback"
    else:
        target_status = "checked_by_check_all_application_objects_build_failed"
    return {
        "applicationObjects": {
            "scope": "all_objects_of_active_application",
            "operation": CHECK_ALL_APPLICATION_OPERATION,
            "commandTokens": list(CHECK_ALL_APPLICATION_TOKENS),
            "invocationCompleted": bool(
                check_all and check_all.get("invocationSucceeded")
            ),
            "diagnosticsReliable": bool(
                check_all and check_all.get("diagnosticsReliable")
            ),
            "succeeded": bool(check_all and check_all.get("succeeded")),
            "allApplicationObjectsChecked": check_all_completed,
            "allApplicationObjectsClaimed": check_all_completed,
            "projectPropertiesMutated": False,
            "commandInterface": "fixed_internal_command",
        },
        "targetedApplicationObject": (
            {
                "scope": (
                    "exact_data_selector_with_all_application_objects_check"
                    if target_domain == "data"
                    else "exact_selector_with_all_application_objects_check"
                ),
                "domain": target_domain,
                "status": target_status,
                "target": target,
                "selectorValidated": selector_validated,
                "readbackVerified": readback_verified,
                "diagnosticObjectMatchCount": len(matches),
                "compileCoverageProven": target_coverage_proven,
                "projectPropertiesMutated": False,
            }
            if targeted_compile is not None
            else None
        ),
        "activeApplication": {
            "scope": "reachable_application_graph",
            "operation": "active_application.rebuild",
            "succeeded": bool(final and final.get("succeeded")),
        },
        "allApplicationObjectsClaimed": check_all_completed,
        "projectPropertiesMutated": False,
        "commandInterface": "fixed_internal_command",
    }


def make_result(
    project,
    application,
    dirty_before,
    build_mode,
    stages,
    build_exception,
    build_started_at_utc,
    build_completed_at_utc,
    duration_ms,
    saved_before_build,
    required_compile_stages,
    targeted_compile=None,
    clean_required=False,
    unavailable_reason=None,
):
    diagnostics = merge_diagnostics(stages)
    failures = [
        row for row in diagnostics
        if row.get("severity") in ("FatalError", "Error")
    ]
    warnings = [row for row in diagnostics if row.get("severity") == "Warning"]
    compile_stages = [stage for stage in stages if stage.get("kind") == "compile"]
    by_name = dict((stage["name"], stage) for stage in compile_stages)
    pipeline_complete = all(name in by_name for name in required_compile_stages)
    invocation_succeeded = pipeline_complete and all(
        by_name[name].get("invocationSucceeded") for name in required_compile_stages
    )
    diagnostics_available = bool(compile_stages) and all(
        stage.get("diagnosticsAvailable") for stage in compile_stages
    )
    diagnostics_reliable = diagnostics_available and all(
        stage.get("diagnosticsReliable") for stage in compile_stages
    )
    if diagnostics_reliable:
        provenance = "current_build"
    elif any(stage.get("diagnosticsReliable") for stage in compile_stages):
        provenance = "partial_current_build"
    else:
        provenance = "unavailable"
    state_succeeded = all(
        stage.get("succeeded") for stage in stages if stage.get("kind") == "state"
    )
    project_dirty_after = bool(project.dirty)
    clean_satisfied = not clean_required or not project_dirty_after
    target_readback_satisfied = (
        targeted_compile is None
        or bool(targeted_compile.get("readbackVerified"))
    )
    build_succeeded = (
        invocation_succeeded
        and all(by_name[name].get("succeeded") for name in required_compile_stages)
        and state_succeeded
        and diagnostics_reliable
        and not failures
        and build_exception is None
        and clean_satisfied
        and target_readback_satisfied
    )
    read_error = joined_stage_error(stages, "diagnosticReadError")
    clear_error = joined_stage_error(stages, "diagnosticClearError")
    return {
        "projectPath": to_text(project.path),
        "activeApplication": application_name(application),
        "applicationGuid": application_guid(application),
        "buildMode": build_mode,
        "buildStartedAtUtc": build_started_at_utc,
        "buildCompletedAtUtc": build_completed_at_utc,
        "durationMs": duration_ms,
        "savedBeforeBuild": bool(saved_before_build),
        "buildInvocationSucceeded": bool(invocation_succeeded),
        "pipelineComplete": bool(pipeline_complete),
        "requiredCompileStages": list(required_compile_stages),
        "stages": list(stages),
        "completionEvidence": collect_completion_evidence(stages),
        "limitation": {
            "commandInterface": "fixed_internal_command",
            "detail": (
                "The fixed CODESYS command execute interface is runtime-probed "
                "because it is not a public scripting API"
            ),
        },
        "coverage": coverage_result(stages, targeted_compile),
        "targetedCompile": targeted_compile,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": project_dirty_after,
        "finalProjectClean": not project_dirty_after,
        "buildSucceeded": bool(build_succeeded),
        "buildException": build_exception,
        "errorCount": len(failures),
        "warningCount": len(warnings),
        "diagnosticCount": len(diagnostics),
        "diagnostics": diagnostics,
        "diagnosticsAvailable": diagnostics_available,
        "diagnosticsReliable": diagnostics_reliable,
        "diagnosticProvenance": provenance,
        "diagnosticReadError": read_error,
        "diagnosticClearError": clear_error,
        "diagnosticUnavailableReason": unavailable_reason,
    }


def raise_failed_result(result, prefix="Build failed"):
    if result.get("diagnosticClearError") or result.get("diagnosticReadError"):
        error = RuntimeError(
            "%s: result is indeterminate because compiler diagnostics could not be established reliably"
            % prefix
        )
    elif result.get("buildException"):
        error_type = RuntimeError if result.get("buildMode") == "not_started" else ValueError
        error = error_type("%s: %s" % (prefix, result.get("buildException")))
    elif result.get("errorCount"):
        error = ValueError(
            "%s with %d compiler error(s)" % (prefix, result.get("errorCount"))
        )
    else:
        error = RuntimeError("%s: required compiler stages did not complete" % prefix)
    error.diagnostics = result.get("diagnostics")
    error.messageReadError = result.get("diagnosticReadError")
    error.diagnosticReadError = result.get("diagnosticReadError")
    error.diagnosticClearError = result.get("diagnosticClearError")
    error.buildResult = result
    raise error


def run(project, args, target=None):
    """Run the fixed all-Application-objects check, then Application rebuild.

    ``target`` is deliberately a third, in-process-only argument. Bridge requests
    invoke handlers with only ``project`` and JSON ``args``; only the fixed
    apply_st_change/apply_data_change handlers can provide a freshly read selector
    used for attribution and exact readback.  The selector never changes project
    properties or broadens Build inclusion.
    """
    for name in ("target", "compileTarget", "targetObject", "targetSelector"):
        if name in args:
            raise ValueError(
                "Targeted compile selectors are accepted only from "
                "apply_st_change or apply_data_change"
            )
    runtime_system = getattr(scriptengine, "system", None) if scriptengine else None
    severity = getattr(scriptengine, "Severity", None) if scriptengine else None
    if runtime_system is None or severity is None:
        raise RuntimeError("CODESYS scripting runtime does not expose system/Severity")
    application = project.active_application
    if application is None:
        raise ValueError("The current project has no active application")
    dirty_before = bool(project.dirty)
    save_requested = bool(args.get("save", True))
    saved_before_build = False
    required = [CHECK_ALL_APPLICATION_STAGE, FINAL_STAGE]

    if save_requested and dirty_before:
        project.save()
        saved_before_build = True
        if bool(project.dirty):
            build_exception = "Project remains dirty after save; build was not started"
            result = make_result(
                project,
                application,
                dirty_before,
                "not_started",
                [],
                build_exception,
                None,
                None,
                0,
                saved_before_build,
                required,
                clean_required=target is not None,
                unavailable_reason=(
                    "Compiler diagnostics were not collected because Build was not started"
                ),
            )
            raise_failed_result(result)

    try:
        check_all_command, check_all_execute = resolve_check_all_application_command(
            runtime_system
        )
    except Exception as ex:
        check_all_command = None
        check_all_execute = None
        capability_error = to_text(ex)
    else:
        capability_error = None
    try:
        rebuild = getattr(application, "rebuild")
    except Exception as ex:
        rebuild = None
        rebuild_error = "active_application.rebuild is unavailable: %s" % to_text(ex)
    else:
        rebuild_error = None
        if not callable(rebuild):
            rebuild_error = "active_application.rebuild is not callable"
    preflight_error = capability_error or rebuild_error
    if preflight_error is not None:
        result = make_result(
            project,
            application,
            dirty_before,
            "not_started",
            [],
            preflight_error,
            None,
            None,
            0,
            saved_before_build,
            required,
            clean_required=target is not None,
            unavailable_reason=(
                "Compiler diagnostics were not collected because a required API is unavailable"
            ),
        )
        raise_failed_result(result)

    stages = []
    targeted_compile = None
    if target is not None:
        validate_stage = state_stage(
            TARGET_VALIDATE_STAGE,
            "resolve exact internal object selector without mutation",
            lambda: resolve_target(project, target),
        )
        stages.append(validate_stage)
        targeted_compile = {
            "role": "selector_attribution_and_readback_only",
            "target": validate_stage.get("details"),
            "domain": (
                (validate_stage.get("details") or {}).get("domain")
            ),
            "selectorValidated": bool(validate_stage.get("succeeded")),
            "readbackVerified": False,
            "projectPropertiesMutated": False,
        }
        if not validate_stage.get("succeeded"):
            result = make_result(
                project,
                application,
                dirty_before,
                "not_started",
                stages,
                first_stage_exception(stages),
                None,
                None,
                0,
                saved_before_build,
                required,
                targeted_compile,
                True,
                "Compiler diagnostics were not collected because target validation failed",
            )
            raise_failed_result(result, "Target selector validation failed")

    build_started_at_utc = utc_now_text()
    build_started_at = time.time()
    object_paths = diagnostic_object_path_map(project)
    check_all_dirty_before = bool(project.dirty)
    check_all_stage = compile_stage(
        runtime_system,
        severity,
        CHECK_ALL_APPLICATION_STAGE,
        CHECK_ALL_APPLICATION_OPERATION,
        lambda: invoke_check_all_application_objects(
            check_all_execute,
            project,
            check_all_dirty_before,
        ),
        object_paths,
    )
    check_all_stage["command"] = command_descriptor(check_all_command)
    check_all_stage["projectDirtyBefore"] = check_all_dirty_before
    check_all_stage["projectDirtyAfter"] = bool(project.dirty)
    check_all_stage["projectDirtyUnchanged"] = (
        check_all_dirty_before == bool(project.dirty)
    )
    stages.append(check_all_stage)
    build_mode = "check_all_application_objects"
    if not check_all_stage.get("succeeded"):
        result = make_result(
            project,
            application,
            dirty_before,
            build_mode,
            stages,
            first_stage_exception(stages),
            build_started_at_utc,
            utc_now_text(),
            elapsed_ms(build_started_at),
            saved_before_build,
            required,
            targeted_compile,
            clean_required=target is not None,
        )
        raise_failed_result(result, "Check-all-Application-Objects failed")

    final_stage = compile_stage(
        runtime_system,
        severity,
        FINAL_STAGE,
        "active_application.rebuild",
        rebuild,
        object_paths,
    )
    stages.append(final_stage)
    build_mode = "check_all_application_objects_then_application_rebuild"
    if target is not None:
        readback_stage = state_stage(
            TARGET_READBACK_STAGE,
            "resolve exact internal object selector after Build without mutation",
            lambda: resolve_target(project, target),
        )
        stages.append(readback_stage)
        targeted_compile["readback"] = readback_stage.get("details")
        targeted_compile["readbackVerified"] = bool(readback_stage.get("succeeded"))
        build_mode = (
            "check_all_application_objects_then_application_rebuild_"
            "with_target_readback"
        )
    result = make_result(
        project,
        application,
        dirty_before,
        build_mode,
        stages,
        first_stage_exception(stages),
        build_started_at_utc,
        utc_now_text(),
        elapsed_ms(build_started_at),
        saved_before_build,
        required,
        targeted_compile,
        clean_required=target is not None,
    )
    if not result.get("buildSucceeded"):
        raise_failed_result(result)
    return result
