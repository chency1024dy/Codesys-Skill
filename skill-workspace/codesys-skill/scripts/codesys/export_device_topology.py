from __future__ import print_function

import json
import os
import sys


DEVICE_MARKERS = ("is_device", "is_application", "is_task_configuration")
CONNECTOR_FIELDS = ("id", "name", "type", "driver_info", "io_always_mapping")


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


def marker_flags(obj):
    flags = {}
    for field in DEVICE_MARKERS:
        flags[field] = bool(safe_get(obj, field, False))
    return flags


def device_record(obj, path, parent_path, depth):
    return {
        "kind": "device_node",
        "name": object_name(obj),
        "type": to_jsonable(safe_get(obj, "type")),
        "guid": to_jsonable(safe_get(obj, "guid")),
        "path": path,
        "parent_path": parent_path,
        "depth": depth,
        "markers": marker_flags(obj),
    }


def connector_record(connector, device_path, index):
    fields = {}
    for field in CONNECTOR_FIELDS:
        fields[field] = to_jsonable(safe_get(connector, field))
    return {
        "kind": "device_connector",
        "device_path": device_path,
        "index": index,
        "fields": fields,
        "raw": to_jsonable(connector),
    }


def connector_sets(obj):
    values = []
    for name in ("connectors", "connector_set", "device_connectors"):
        value = safe_get(obj, name)
        if value is None:
            value = safe_call(obj, name)
        values.extend(iter_collection(value))
    return values


def is_device_like(obj):
    if bool(safe_get(obj, "is_device", False)):
        return True
    return bool(connector_sets(obj))


def walk_devices(obj, parent_path, depth, seen, records):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        return
    seen.add(identity)

    if is_device_like(obj):
        records.append(device_record(obj, path, parent_path, depth))
        for index, connector in enumerate(connector_sets(obj)):
            records.append(connector_record(connector, path, index))

    for child in child_objects(obj):
        walk_devices(child, path, depth + 1, seen, records)


def topology_summary(records):
    return {
        "kind": "device_topology_summary",
        "device_count": len([record for record in records if record.get("kind") == "device_node"]),
        "connector_count": len([record for record in records if record.get("kind") == "device_connector"]),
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
        emit_json({"kind": "error", "message": "usage: export_device_topology.py <project-path>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    emit_json({"kind": "start", "workflow": "export_device_topology", "project_path": project_path})
    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1
    project = None
    try:
        project = open_project(project_path)
        records = []
        walk_devices(project, "", 0, set(), records)
        for record in records:
            emit_json(record)
        emit_json(topology_summary(records))
        emit_json({"kind": "end", "workflow": "export_device_topology", "record_count": len(records)})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
