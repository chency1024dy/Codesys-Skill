from __future__ import print_function

import json
import os
import sys


LIBRARY_METHODS = ("get_libraries", "libraries", "get_library_references")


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
    if not hasattr(method, "__call__"):
        return method
    try:
        return method()
    except TypeError:
        try:
            return method(True)
        except Exception:
            return default
    except Exception:
        return default


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def iter_collection(value):
    if value is None:
        return []
    try:
        return list(value)
    except Exception:
        return [value]


def object_name(obj):
    name = safe_call(obj, "get_name")
    if name:
        return to_jsonable(name)
    return to_jsonable(safe_get(obj, "name")) or "<unnamed>"


def child_objects(obj):
    return iter_collection(safe_call(obj, "get_children", None))


def library_reference_record(library_ref, manager_path, index):
    placeholder = bool(safe_get(library_ref, "is_placeholder", False))
    name = safe_get(library_ref, "name")
    if name is None:
        name = safe_get(library_ref, "display_name")
    version = safe_get(library_ref, "version")
    if version is None:
        version = safe_get(library_ref, "effective_version")
    return {
        "kind": "library_reference",
        "index": index,
        "manager_path": manager_path,
        "name": to_jsonable(name),
        "version": to_jsonable(version),
        "namespace": to_jsonable(safe_get(library_ref, "namespace")),
        "placeholder": placeholder,
        "managed": bool(safe_get(library_ref, "is_managed", False)),
        "system_library": bool(safe_get(library_ref, "system_library", False)),
        "resolved": not placeholder or bool(name),
        "raw": to_jsonable(library_ref),
    }


def libraries_from_manager(obj):
    for method_name in LIBRARY_METHODS:
        libraries = safe_call(obj, method_name, None)
        if libraries is not None:
            return method_name, iter_collection(libraries)
    return None, []


def is_library_manager(obj):
    if bool(safe_get(obj, "is_library_manager", False)) or bool(safe_get(obj, "is_libman", False)):
        return True
    name = (object_name(obj) or "").lower()
    return "library" in name


def walk_library_managers(obj, parent_path, seen, records):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        return
    seen.add(identity)

    if is_library_manager(obj):
        source_method, libraries = libraries_from_manager(obj)
        for index, library_ref in enumerate(libraries):
            record = library_reference_record(library_ref, path, index)
            record["source_method"] = source_method
            records.append(record)

    for child in child_objects(obj):
        walk_library_managers(child, path, seen, records)


def summary(records):
    placeholders = [record for record in records if record.get("placeholder")]
    unresolved = [record for record in placeholders if not record.get("resolved")]
    return {
        "kind": "library_reference_summary",
        "reference_count": len(records),
        "placeholder_count": len(placeholders),
        "unresolved_count": len(unresolved),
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


def open_project(project_path):
    try:
        return projects.open(project_path, primary=True, allow_readonly=True)
    except TypeError:
        return projects.open(project_path)


def main():
    if len(sys.argv) < 2:
        emit_json({"kind": "error", "message": "usage: list_library_references.py <project-path>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    emit_json({"kind": "start", "workflow": "list_library_references", "project_path": project_path})
    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1
    project = None
    try:
        project = open_project(project_path)
        records = []
        walk_library_managers(project, "", set(), records)
        for record in records:
            emit_json(record)
        emit_json(summary(records))
        emit_json({"kind": "end", "workflow": "list_library_references", "reference_count": len(records)})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
