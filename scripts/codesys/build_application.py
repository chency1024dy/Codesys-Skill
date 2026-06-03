from __future__ import print_function

import json
import os
import sys


ERROR_SEVERITIES = ("error", "fatal", "exception")


def safe_get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


def safe_call(obj, name, default=None):
    try:
        method = getattr(obj, name)
    except Exception:
        return default
    try:
        return method()
    except Exception:
        return default


def safe_call_with_args(obj, name, args):
    try:
        method = getattr(obj, name)
    except Exception:
        return None
    try:
        return method(*args)
    except Exception:
        return None


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)


def object_name(obj):
    name = safe_call(obj, "get_name")
    if name:
        return to_jsonable(name)
    name = safe_get(obj, "name")
    if name:
        return to_jsonable(name)
    return "<unnamed>"


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def normalize_severity(value):
    text = (to_jsonable(value) or "").strip()
    lowered = text.lower()
    if "error" in lowered:
        return "Error"
    if "warning" in lowered or "warn" in lowered:
        return "Warning"
    if "info" in lowered:
        return "Information"
    return text or "Unknown"


def normalize_line(value):
    if value is None:
        return None
    try:
        return int(value)
    except Exception:
        return None


def first_value(obj, names):
    for name in names:
        value = safe_get(obj, name)
        if value is not None:
            return value
        value = safe_call(obj, name)
        if value is not None:
            return value
    return None


def normalize_message_object(message_obj):
    severity = first_value(message_obj, ("severity", "type", "class", "kind"))
    message = first_value(message_obj, ("message", "text", "description", "caption"))
    object_value = first_value(message_obj, ("object", "object_name", "source", "source_object"))
    line = first_value(message_obj, ("line", "line_number", "lineno"))

    raw = to_jsonable(message_obj)
    message_text = to_jsonable(message) or raw
    if message_text.startswith("{") and '"kind": "start"' in message_text:
        return None
    return {
        "kind": "build_message",
        "severity": normalize_severity(severity),
        "message": message_text,
        "object": to_jsonable(object_value),
        "line": normalize_line(line),
        "raw": raw,
    }


def normalize_text_message(raw_message):
    text = to_jsonable(raw_message) or ""
    if text.startswith("{") and '"kind": "start"' in text:
        return None
    severity = "Unknown"
    object_value = None
    message = text

    parts = text.split(":", 2)
    if len(parts) == 3 and parts[1].strip().lower() in ("error", "warning", "info"):
        object_value = parts[0].strip()
        severity = normalize_severity(parts[1])
        message = parts[2].strip()
    else:
        severity = normalize_severity(text)

    return {
        "kind": "build_message",
        "severity": severity,
        "message": message,
        "object": object_value,
        "line": None,
        "raw": text,
    }


def iter_collection(value):
    if value is None:
        return []
    try:
        return list(value)
    except Exception:
        return [value]


def collect_system_messages():
    if "system" not in globals():
        return []

    messages = []
    for method_name in ("get_message_objects", "get_messages"):
        raw_messages = safe_call(system, method_name, None)
        if raw_messages is None:
            continue
        for item in iter_collection(raw_messages):
            if method_name == "get_message_objects":
                message = normalize_message_object(item)
            else:
                message = normalize_text_message(item)
            if message is not None:
                messages.append(message)
        if messages:
            break
    return messages


def has_error_messages(messages):
    for message in messages:
        severity = (to_jsonable(message.get("severity")) or "").lower()
        for marker in ERROR_SEVERITIES:
            if marker in severity:
                return True
    return False


def build_summary(action, application_name, messages):
    return {
        "kind": "build_summary",
        "action": action,
        "application": application_name,
        "message_count": len(messages),
        "has_errors": has_error_messages(messages),
    }


def close_project(project):
    if project is None:
        return
    try:
        project.close(False)
        return
    except TypeError:
        pass
    except Exception:
        return
    try:
        project.close()
    except Exception:
        pass


def close_primary_project():
    primary = safe_get(projects, "primary")
    if primary is not None:
        close_project(primary)


def open_project(project_path):
    try:
        return projects.open(project_path, primary=True, allow_readonly=True)
    except TypeError:
        return projects.open(project_path)


def active_application(project):
    app = safe_get(project, "active_application")
    if app is None:
        app = safe_call(project, "get_active_application")
    return app


def run_build_action(application, action):
    normalized = (action or "build").lower()
    if normalized == "build":
        safe_call(application, "build")
    elif normalized == "rebuild":
        safe_call(application, "rebuild")
    elif normalized == "clean":
        safe_call(application, "clean")
    elif normalized in ("clean-build", "clean_build"):
        safe_call(application, "clean")
        safe_call(application, "build")
    elif normalized in ("generate-code", "generate_code"):
        safe_call(application, "generate_code")
    else:
        raise ValueError("unsupported build action: " + to_jsonable(action))
    return normalized


def parse_script_args(argv):
    if len(argv) >= 3:
        return argv[1], argv[2]
    if len(argv) == 2:
        parts = argv[1].split()
        if len(parts) >= 2:
            return parts[0], parts[1]
    raise ValueError("usage: build_application.py <project-path> <build|rebuild|clean|clean-build>")


def main():
    try:
        project_arg, action_arg = parse_script_args(sys.argv)
    except ValueError as exc:
        print(to_jsonable(exc), file=sys.stderr)
        return 2

    project_path = os.path.abspath(project_arg)
    emit_json({"kind": "start", "project_path": project_path, "action": action_arg})

    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1

    project = None
    messages = []
    try:
        if "system" in globals():
            safe_call(system, "clear_messages")
        close_primary_project()
        project = open_project(project_path)
        application = active_application(project)
        if application is None:
            raise RuntimeError("project has no active application")

        application_name = object_name(application)
        action = run_build_action(application, action_arg)
        messages = collect_system_messages()
        for message in messages:
            emit_json(message)
        summary = build_summary(action, application_name, messages)
        emit_json(summary)
        emit_json({"kind": "end", "project_path": project_path, "has_errors": summary["has_errors"]})
        return 1 if summary["has_errors"] else 0
    except Exception as exc:
        messages = collect_system_messages()
        for message in messages:
            emit_json(message)
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
