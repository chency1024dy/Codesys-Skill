from __future__ import print_function

import json
import os
import sys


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


def open_project(project_path):
    try:
        return projects.open(project_path, primary=True, allow_readonly=False)
    except TypeError:
        return projects.open(project_path)


def ensure_parent(path):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)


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


def load_patch_spec(path):
    with open(path, "r") as handle:
        spec = json.load(handle)
    required = ("project_path", "output_project_path", "section", "old_text", "new_text")
    for field in required:
        if field not in spec:
            raise ValueError("patch spec missing field: " + field)
    if not spec.get("target_guid") and not spec.get("target_path"):
        raise ValueError("patch spec requires target_guid or target_path")
    return spec


def apply_patch_spec(spec):
    project_path = os.path.abspath(spec["project_path"])
    output_project_path = os.path.abspath(spec["output_project_path"])
    project = None
    try:
        close_primary_project()
        project = open_project(project_path)
        save_source_as_copy(project, output_project_path)
        emit_json({"kind": "patch_progress", "step": "opened_copy", "project_path": output_project_path})
        target, target_path = find_textual_object(project, "", spec, set())
        if target is None:
            raise ValueError("target textual object was not found")
        emit_json({"kind": "patch_progress", "step": "target_found", "target_path": target_path})
        document = document_for_section(target, spec["section"])
        if document is None:
            raise ValueError("target object has no requested text section")
        replacement = replace_document_text(document, spec["old_text"], spec["new_text"])
        emit_json({"kind": "patch_progress", "step": "text_replaced", "target_path": target_path})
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
    finally:
        close_project(project)


def parse_script_args(argv):
    if len(argv) >= 2:
        return argv[1]
    raise ValueError("usage: patch_textual_code.py <patch-spec-json>")


def main():
    try:
        spec_path = os.path.abspath(parse_script_args(sys.argv))
        spec = load_patch_spec(spec_path)
        emit_json({"kind": "start", "spec_path": spec_path})
        if "projects" not in globals():
            emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
            return 1
        summary = apply_patch_spec(spec)
        emit_json(summary)
        emit_json({"kind": "end", "changed": True, "output_project_path": summary["output_project_path"]})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
