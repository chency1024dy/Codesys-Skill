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


def ensure_parent(path):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)


def ensure_directory(path):
    if path and not os.path.isdir(path):
        os.makedirs(path)


def list_files(root):
    if not root or not os.path.isdir(root):
        return []
    results = []
    for base, _dirs, files in os.walk(root):
        for filename in files:
            results.append(os.path.join(base, filename))
    return results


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


def save_as_copy(project, output_project_path):
    ensure_parent(output_project_path)
    if os.path.exists(output_project_path):
        raise ValueError("output project already exists: " + output_project_path)
    project.save_as(output_project_path)


def active_application(project):
    app = safe_get(project, "active_application")
    if app is None:
        app = safe_call(project, "get_active_application")
    return app
