from __future__ import print_function

import json
import os
import sys


try:
    import list_library_references as libraries
except Exception:
    libraries = None


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)


def placeholder_record(record):
    placeholder_name = record.get("name") or record.get("placeholder_name")
    return {
        "kind": "library_placeholder",
        "name": to_jsonable(placeholder_name),
        "manager_path": to_jsonable(record.get("manager_path")),
        "resolved": bool(record.get("resolved")),
        "raw": to_jsonable(record.get("raw")),
    }


def placeholder_summary(records):
    placeholders = [record for record in records if record.get("kind") == "library_placeholder"]
    unresolved = [record for record in placeholders if not record.get("resolved")]
    return {
        "kind": "library_placeholder_summary",
        "placeholder_count": len(placeholders),
        "unresolved_count": len(unresolved),
    }


def main():
    if len(sys.argv) < 2:
        emit_json({"kind": "error", "message": "usage: check_library_placeholders.py <project-path>"})
        return 2
    if libraries is None:
        emit_json({"kind": "error", "message": "library helper import is unavailable"})
        return 1
    project_path = os.path.abspath(sys.argv[1])
    emit_json({"kind": "start", "workflow": "check_library_placeholders", "project_path": project_path})
    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1
    libraries.projects = globals().get("projects")
    project = None
    try:
        project = libraries.open_project(project_path)
        refs = []
        libraries.walk_library_managers(project, "", set(), refs)
        placeholders = [placeholder_record(record) for record in refs if record.get("placeholder")]
        for placeholder in placeholders:
            emit_json(placeholder)
        emit_json(placeholder_summary(placeholders))
        emit_json({"kind": "end", "workflow": "check_library_placeholders", "placeholder_count": len(placeholders)})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        if project is not None:
            libraries.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
