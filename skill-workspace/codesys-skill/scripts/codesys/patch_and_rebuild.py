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


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def object_name(obj):
    name = safe_call(obj, "get_name")
    if name:
        return to_jsonable(name)
    name = safe_get(obj, "name")
    if name:
        return to_jsonable(name)
    return "<unnamed>"


def ensure_parent(path):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)


def child_objects(obj):
    children = safe_call(obj, "get_children", None)
    if children is None:
        return []
    try:
        return list(children)
    except Exception:
        return []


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


def open_project(project_path, readonly):
    try:
        return projects.open(project_path, primary=True, allow_readonly=readonly)
    except TypeError:
        return projects.open(project_path)


def save_archive(project, archive_path):
    ensure_parent(archive_path)
    try:
        project.save_archive(archive_path)
        return
    except TypeError:
        pass
    project.save_archive(archive_path, None)


def document_for_section(obj, section):
    if section == "declaration":
        return safe_get(obj, "textual_declaration")
    if section == "implementation":
        return safe_get(obj, "textual_implementation")
    raise ValueError("unsupported section: " + to_jsonable(section))


def document_text(document):
    text = safe_get(document, "text")
    if text is None:
        raise ValueError("text document has no text")
    return to_jsonable(text)


def apply_text_replacement(text, old_text, new_text):
    if old_text not in text:
        raise ValueError("old_text was not found in target text")
    replacement_count = text.count(old_text)
    return text.replace(old_text, new_text, 1), {
        "replacement_count": 1,
        "available_matches": replacement_count,
        "old_length": len(old_text),
        "new_length": len(new_text),
    }


def replace_document_text(document, old_text, new_text):
    current_text = document_text(document)
    updated_text, summary = apply_text_replacement(current_text, old_text, new_text)
    try:
        document.replace(new_text=updated_text)
        return summary
    except Exception:
        pass
    try:
        document.replace(newtext=updated_text)
        return summary
    except Exception:
        pass
    try:
        document.replace(updated_text)
        return summary
    except Exception:
        try:
            document.text = updated_text
        except Exception:
            raise
    return summary


def target_matches(obj, path, spec):
    target_guid = spec.get("target_guid")
    target_path = spec.get("target_path")
    guid = to_jsonable(safe_get(obj, "guid"))
    if target_guid and guid == target_guid:
        return True
    if target_path and path == target_path:
        return True
    return False


def find_textual_object(obj, parent_path, spec, seen):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        return None, None
    seen.add(identity)

    if target_matches(obj, path, spec):
        return obj, path

    for child in child_objects(obj):
        found, found_path = find_textual_object(child, path, spec, seen)
        if found is not None:
            return found, found_path
    return None, None


def active_application(project):
    app = safe_get(project, "active_application")
    if app is None:
        app = safe_call(project, "get_active_application")
    return app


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


def classify_message(message_text):
    text = (to_jsonable(message_text) or "").lower()
    if "cannot open library" in text or "can't open library" in text or "#sm3_" in text or "#standard" in text:
        return "missing_library"
    if "syntax" in text or "parse" in text or "expected" in text or "unexpected" in text:
        return "st_syntax_error"
    if "unknown identifier" in text or "undeclared" in text or "not defined" in text:
        return "unknown_identifier"
    if "type mismatch" in text or "cannot convert" in text:
        return "type_mismatch"
    if "duplicate" in text and "declaration" in text:
        return "duplicate_declaration"
    if "version" in text and ("library" in text or "device" in text):
        return "version_mismatch"
    if "not available" in text or "not supported" in text or "method" in text and "not found" in text:
        return "unavailable_api"
    if "null" in text or "object reference" in text or "log4net" in text:
        return "script_or_environment_error"
    return "unclassified"


def diagnosis_counts(messages):
    counts = {}
    for message in messages:
        category = message.get("diagnosis") or "unclassified"
        counts[category] = counts.get(category, 0) + 1
    return counts


def normalize_text_message(raw_message):
    text = to_jsonable(raw_message) or ""
    if text.startswith("{"):
        return None
    parts = text.split(":", 2)
    if len(parts) == 3 and parts[1].strip().lower() in ("error", "warning", "info", "text"):
        message = {
            "kind": "build_message",
            "severity": normalize_severity(parts[1]),
            "message": parts[2].strip(),
            "object": parts[0].strip(),
            "line": None,
            "raw": text,
        }
        message["diagnosis"] = classify_message(message["message"])
        return message
    severity = normalize_severity(text)
    if severity == "Unknown":
        severity = "Error"
    message = {
        "kind": "build_message",
        "severity": severity,
        "message": text,
        "object": None,
        "line": None,
        "raw": text,
    }
    message["diagnosis"] = classify_message(message["message"])
    return message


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
    raw_messages = safe_call(system, "get_messages", None)
    for item in iter_collection(raw_messages):
        message = normalize_text_message(item)
        if message is not None:
            messages.append(message)
    return messages


def has_error_messages(messages):
    for message in messages:
        severity = (to_jsonable(message.get("severity")) or "").lower()
        for marker in ERROR_SEVERITIES:
            if marker in severity:
                return True
        if severity and severity not in ("warning", "information", "info", "text", "unknown"):
            return True
    return False


def workflow_summary(archive_path, output_project_path, patch_summary, build_messages):
    return {
        "kind": "patch_rebuild_summary",
        "archive_path": archive_path,
        "output_project_path": output_project_path,
        "patch_changed": bool(patch_summary.get("changed")),
        "build_message_count": len(build_messages),
        "build_has_errors": has_error_messages(build_messages),
        "diagnosis_counts": diagnosis_counts(build_messages),
    }


def load_patch_spec(path):
    with open(path, "r") as handle:
        spec = json.load(handle)
    required = (
        "project_path",
        "archive_path",
        "output_project_path",
        "section",
        "old_text",
        "new_text",
    )
    for field in required:
        if field not in spec:
            raise ValueError("patch spec missing field: " + field)
    if not spec.get("target_guid") and not spec.get("target_path"):
        raise ValueError("patch spec requires target_guid or target_path")
    return spec


def save_open_project(project, output_project_path):
    try:
        project.save()
    except Exception:
        project.save_as(output_project_path)


def save_source_as_copy(project, output_project_path):
    ensure_parent(output_project_path)
    if os.path.exists(output_project_path):
        raise ValueError("output project already exists: " + output_project_path)
    project.save_as(output_project_path)


def apply_patch_to_open_project(project, spec):
    target, target_path = find_textual_object(project, "", spec, set())
    if target is None:
        raise ValueError("target textual object was not found")
    emit_json({"kind": "patch_progress", "step": "target_found", "target_path": target_path})
    document = document_for_section(target, spec["section"])
    if document is None:
        raise ValueError("target object has no requested text section")
    replacement = replace_document_text(document, spec["old_text"], spec["new_text"])
    emit_json({"kind": "patch_progress", "step": "text_replaced", "target_path": target_path})
    output_project_path = os.path.abspath(spec["output_project_path"])
    save_open_project(project, output_project_path)
    return {
        "kind": "patch_summary",
        "changed": True,
        "target_path": target_path,
        "target_guid": to_jsonable(safe_get(target, "guid")),
        "section": spec["section"],
        "output_project_path": output_project_path,
        "replacement": replacement,
    }


def build_open_project(project):
    if "system" in globals():
        safe_call(system, "clear_messages")
    app = active_application(project)
    if app is None:
        raise ValueError("project has no active application")
    safe_call(app, "build")
    return collect_system_messages()


def run_workflow(spec):
    project_path = os.path.abspath(spec["project_path"])
    archive_path = os.path.abspath(spec["archive_path"])
    output_project_path = os.path.abspath(spec["output_project_path"])

    close_primary_project()
    archive_project = None
    try:
        archive_project = open_project(project_path, True)
        save_archive(archive_project, archive_path)
        save_source_as_copy(archive_project, output_project_path)
        emit_json({"kind": "patch_progress", "step": "opened_copy", "project_path": output_project_path})
        patch_summary = apply_patch_to_open_project(archive_project, spec)
        build_messages = build_open_project(archive_project)
        summary = workflow_summary(archive_path, output_project_path, patch_summary, build_messages)
        return patch_summary, build_messages, summary
    finally:
        close_project(archive_project)


def parse_script_args(argv):
    if len(argv) >= 2:
        return argv[1]
    raise ValueError("usage: patch_and_rebuild.py <patch-spec-json>")


def main():
    try:
        spec_path = os.path.abspath(parse_script_args(sys.argv))
        spec = load_patch_spec(spec_path)
        emit_json({"kind": "start", "spec_path": spec_path})
        if "projects" not in globals():
            emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
            return 1
        patch_summary, build_messages, summary = run_workflow(spec)
        emit_json(patch_summary)
        for message in build_messages:
            emit_json(message)
        emit_json(summary)
        emit_json({"kind": "end", "build_has_errors": summary["build_has_errors"]})
        return 1 if summary["build_has_errors"] else 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
