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


def close_primary_project(projects_obj):
    primary = safe_get(projects_obj, "primary")
    close_project(primary)


def open_project(projects_obj, project_path, readonly=True):
    try:
        return projects_obj.open(project_path, primary=True, allow_readonly=readonly)
    except TypeError:
        return projects_obj.open(project_path)


def save_project(project):
    method = safe_get(project, "save")
    if hasattr(method, "__call__"):
        method()


def save_as_copy(project, output_project_path):
    ensure_parent(output_project_path)
    if os.path.exists(output_project_path):
        raise ValueError("output project already exists: " + output_project_path)
    method = safe_get(project, "save_as")
    if not hasattr(method, "__call__"):
        raise ValueError("project.save_as is unavailable")
    method(output_project_path)


def object_name(obj):
    name = safe_call(obj, "get_name")
    if name:
        return to_jsonable(name)
    name = safe_get(obj, "name")
    if name:
        return to_jsonable(name)
    return "<unnamed>"


def object_guid(obj):
    guid = safe_get(obj, "guid")
    if guid:
        return to_jsonable(guid)
    return safe_call(obj, "get_guid")


def child_objects(obj):
    children = safe_call(obj, "get_children")
    if children is None:
        children = safe_get(obj, "children")
    if children is None:
        return []
    try:
        return list(children)
    except Exception:
        return []


def normalize_path(path):
    return "/".join([part for part in path.replace("\\", "/").split("/") if part])


def walk_tree(obj, parent_path, depth, seen):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = object_guid(obj)
    identity = guid or path
    if identity in seen:
        return
    seen.add(identity)
    yield obj, path, parent_path, depth
    for child in child_objects(obj):
        for item in walk_tree(child, path, depth + 1, seen):
            yield item


def find_object_by_path(root, target_path):
    wanted = normalize_path(target_path)
    for obj, path, _parent_path, _depth in walk_tree(root, "", 0, set()):
        current = normalize_path(path)
        if current == wanted or current.endswith("/" + wanted):
            return obj, path
    return None, None


def invoke_first_available(obj, candidates):
    attempted = []
    for method_name, arg_sets in candidates:
        method = safe_get(obj, method_name)
        if not hasattr(method, "__call__"):
            continue
        for args in arg_sets:
            attempted.append(method_name + "(" + str(len(args)) + " args)")
            try:
                return method(*args), True, "created with " + method_name, attempted
            except Exception as exc:
                attempted.append(method_name + " failed: " + to_jsonable(exc))
    if attempted:
        return None, True, "; ".join(attempted[-4:]), attempted
    return None, False, "creation API is unavailable", attempted


def parse_creation_args(argv, usage):
    if len(argv) < 5:
        raise ValueError("usage: " + usage)
    source_project_path = os.path.abspath(argv[1])
    output_project_path = os.path.abspath(argv[2])
    target_container_path = argv[3]
    object_name_value = argv[4]
    object_type = argv[5] if len(argv) > 5 else None
    if os.path.normcase(source_project_path) == os.path.normcase(output_project_path):
        raise ValueError("output project must be a separate copy, not the source project")
    return source_project_path, output_project_path, target_container_path, object_name_value, object_type


def creation_summary(
    object_kind,
    source_project_path,
    output_project_path,
    target_container_path,
    object_name_value,
    supported,
    success,
    created_path=None,
    created_guid=None,
    message=None,
):
    return {
        "kind": "object_creation_summary",
        "object_kind": object_kind,
        "source_project_path": to_jsonable(source_project_path),
        "output_project_path": to_jsonable(output_project_path),
        "target_container_path": to_jsonable(target_container_path),
        "object_name": to_jsonable(object_name_value),
        "supported": bool(supported),
        "success": bool(success),
        "created_path": to_jsonable(created_path),
        "created_guid": to_jsonable(created_guid),
        "message": to_jsonable(message),
    }


def create_object_in_copy(projects_obj, source_project_path, output_project_path, target_container_path, object_name_value, candidates):
    close_primary_project(projects_obj)
    project = open_project(projects_obj, source_project_path, readonly=False)
    try:
        save_as_copy(project, output_project_path)
        target, resolved_target_path = find_object_by_path(project, target_container_path)
        if target is None:
            return project, False, False, None, None, "target container not found: " + target_container_path
        created, supported, message, _attempted = invoke_first_available(target, candidates)
        if created is None:
            return project, supported, False, None, None, message
        save_project(project)
        created_name = object_name(created)
        created_path = resolved_target_path + "/" + created_name if resolved_target_path else created_name
        return project, supported, True, created_path, object_guid(created), message
    except Exception as exc:
        return project, False, False, None, None, exc
