from __future__ import print_function

import json
import os
import re
import sys


TEXTUAL_MARKERS = (
    "has_textual_declaration",
    "has_textual_implementation",
)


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


def object_name(obj):
    name = safe_call(obj, "get_name")
    if name:
        return to_jsonable(name)
    name = safe_get(obj, "name")
    if name:
        return to_jsonable(name)
    return "<unnamed>"


def textual_flags(obj):
    flags = {}
    for field in TEXTUAL_MARKERS:
        flags[field] = bool(safe_get(obj, field, False))
    return flags


def document_text(obj, attr_name):
    document = safe_get(obj, attr_name)
    if document is None:
        return None
    text = safe_get(document, "text")
    if text is None:
        return None
    return to_jsonable(text)


def build_textual_payload(obj, path, parent_path):
    return {
        "kind": "textual_object",
        "name": object_name(obj),
        "type": to_jsonable(safe_get(obj, "type")),
        "guid": to_jsonable(safe_get(obj, "guid")),
        "path": path,
        "parent_path": parent_path,
        "markers": textual_flags(obj),
        "declaration": document_text(obj, "textual_declaration"),
        "implementation": document_text(obj, "textual_implementation"),
    }


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def child_objects(obj):
    children = safe_call(obj, "get_children", None)
    if children is None:
        return []
    try:
        return list(children)
    except Exception:
        return []


def sanitize_component(value):
    text = to_jsonable(value) or "unknown"
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", text)
    sanitized = re.sub(r"_+", "_", sanitized).strip("_")
    return sanitized or "unknown"


def safe_filename(path, guid):
    prefix = sanitize_component(guid)
    suffix = sanitize_component(path)
    filename = prefix + "_" + suffix
    if len(filename) > 180:
        filename = filename[:180].rstrip("._-")
    return filename + ".json"


def ensure_directory(path):
    if not os.path.isdir(path):
        os.makedirs(path)


def write_textual_payload(output_dir, payload):
    filename = safe_filename(payload["path"], payload["guid"])
    output_path = os.path.join(output_dir, filename)
    with open(output_path, "w") as handle:
        json.dump(payload, handle, sort_keys=True, indent=2)
        handle.write("\n")
    return filename


def is_textual_object(obj):
    flags = textual_flags(obj)
    return flags["has_textual_declaration"] or flags["has_textual_implementation"]


def walk_tree(obj, parent_path, output_dir, seen, results):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        emit_json({"kind": "cycle", "path": path, "guid": guid, "parent_path": parent_path})
        return

    seen.add(identity)

    if is_textual_object(obj):
        payload = build_textual_payload(obj, path, parent_path)
        filename = write_textual_payload(output_dir, payload)
        results.append(filename)
        emit_json(
            {
                "kind": "extracted",
                "name": payload["name"],
                "path": payload["path"],
                "guid": payload["guid"],
                "filename": filename,
            }
        )

    for child in child_objects(obj):
        walk_tree(child, path, output_dir, seen, results)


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


def parse_script_args(argv):
    if len(argv) >= 3:
        return argv[1], argv[2]
    if len(argv) == 2:
        parts = argv[1].split()
        if len(parts) >= 2:
            return parts[0], parts[1]
    raise ValueError("usage: extract_textual_code.py <project-path> <output-dir>")


def main():
    try:
        project_arg, output_arg = parse_script_args(sys.argv)
    except ValueError as exc:
        print(to_jsonable(exc), file=sys.stderr)
        return 2

    project_path = os.path.abspath(project_arg)
    output_dir = os.path.abspath(output_arg)
    emit_json({"kind": "start", "project_path": project_path, "output_dir": output_dir})

    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1

    project = None
    results = []
    try:
        ensure_directory(output_dir)
        close_primary_project()
        project = open_project(project_path)
        walk_tree(project, "", output_dir, set(), results)
        emit_json(
            {
                "kind": "end",
                "project_path": project_path,
                "output_dir": output_dir,
                "extracted_count": len(results),
            }
        )
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
