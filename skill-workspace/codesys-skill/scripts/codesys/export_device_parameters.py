from __future__ import print_function

import json
import os
import sys


PARAMETER_SET_NAMES = ("device_parameters", "parameters", "parameter_set")
PARAMETER_LIST_METHODS = ("get_all_parameters", "get_parameters", "parameters")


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


def parameter_record(parameter, device_path, index):
    return {
        "kind": "device_parameter",
        "device_path": device_path,
        "index": index,
        "id": to_jsonable(safe_get(parameter, "id")),
        "name": to_jsonable(safe_get(parameter, "name")),
        "value": to_jsonable(safe_get(parameter, "value")),
        "raw": to_jsonable(parameter),
    }


def parameter_sets(obj):
    sets = []
    for name in PARAMETER_SET_NAMES:
        value = safe_get(obj, name)
        if value is None:
            value = safe_call(obj, name)
        sets.extend(iter_collection(value))
    return sets


def parameters_from_set(parameter_set):
    for name in PARAMETER_LIST_METHODS:
        value = safe_get(parameter_set, name)
        if value is None:
            value = safe_call(parameter_set, name)
        if value is not None:
            return iter_collection(value)
    return []


def collect_parameters(obj, path):
    records = []
    for parameter_set in parameter_sets(obj):
        for index, parameter in enumerate(parameters_from_set(parameter_set)):
            records.append(parameter_record(parameter, path, index))
    return records


def walk_parameters(obj, parent_path, seen, records):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        return
    seen.add(identity)

    records.extend(collect_parameters(obj, path))
    for child in child_objects(obj):
        walk_parameters(child, path, seen, records)


def parameter_summary(records):
    return {
        "kind": "device_parameter_summary",
        "parameter_count": len(records),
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
        emit_json({"kind": "error", "message": "usage: export_device_parameters.py <project-path>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    emit_json({"kind": "start", "workflow": "export_device_parameters", "project_path": project_path})
    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1
    project = None
    try:
        project = open_project(project_path)
        records = []
        walk_parameters(project, "", set(), records)
        for record in records:
            emit_json(record)
        emit_json(parameter_summary(records))
        emit_json({"kind": "end", "workflow": "export_device_parameters", "parameter_count": len(records)})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
