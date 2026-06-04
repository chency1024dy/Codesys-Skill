from __future__ import print_function

import json
import os


def safe_get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


def safe_call(obj, name, args=None, default=None):
    args = args or []
    try:
        method = getattr(obj, name)
    except Exception:
        return default
    if not hasattr(method, "__call__"):
        return method
    try:
        return method(*args)
    except Exception:
        return default


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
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


def open_project(projects_obj, project_path, readonly=True):
    try:
        return projects_obj.open(project_path, primary=True, allow_readonly=readonly)
    except TypeError:
        return projects_obj.open(project_path)


def get_project_user_management(project):
    for name in ("user_management", "users", "user_manager", "usermanagement"):
        value = safe_get(project, name)
        if value is not None:
            return value
        value = safe_call(project, name)
        if value is not None:
            return value
    return None


def walk_tree(obj, parent_path, seen, visit):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        return
    seen.add(identity)
    visit(obj, path, parent_path)
    for child in child_objects(obj):
        walk_tree(child, path, seen, visit)
