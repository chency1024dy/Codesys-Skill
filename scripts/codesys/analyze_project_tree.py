from __future__ import print_function

import json
import os
import sys


MARKER_FIELDS = (
    "is_application",
    "is_device",
    "is_folder",
    "is_pou",
    "is_gvl",
    "is_library_manager",
    "is_task_configuration",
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


def marker_flags(obj):
    flags = {}
    for field in MARKER_FIELDS:
        flags[field] = bool(safe_get(obj, field, False))
    return flags


def build_object_record(obj, path, parent_path, depth):
    return {
        "kind": "object",
        "name": object_name(obj),
        "type": to_jsonable(safe_get(obj, "type")),
        "guid": to_jsonable(safe_get(obj, "guid")),
        "path": path,
        "parent_path": parent_path,
        "depth": depth,
        "markers": marker_flags(obj),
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


def walk_tree(obj, parent_path, depth, seen):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        emit_json(
            {
                "kind": "cycle",
                "path": path,
                "guid": guid,
                "parent_path": parent_path,
            }
        )
        return

    seen.add(identity)
    emit_json(build_object_record(obj, path, parent_path, depth))

    for child in child_objects(obj):
        walk_tree(child, path, depth + 1, seen)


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


def active_application_name(project):
    active_app = safe_get(project, "active_application")
    if active_app is None:
        active_app = safe_call(project, "get_active_application")
    if active_app is None:
        return None
    return object_name(active_app)


def main():
    if len(sys.argv) < 2:
        print("usage: analyze_project_tree.py <project-path>", file=sys.stderr)
        return 2

    project_path = os.path.abspath(sys.argv[1])
    emit_json({"kind": "start", "project_path": project_path})

    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1

    project = None
    try:
        close_primary_project()
        project = open_project(project_path)
        emit_json(
            {
                "kind": "project",
                "project_path": project_path,
                "active_application": active_application_name(project),
            }
        )
        walk_tree(project, "", 0, set())
        emit_json({"kind": "end", "project_path": project_path})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
