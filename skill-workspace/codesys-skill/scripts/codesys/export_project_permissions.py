from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _security_common as common


PERMISSION_METHODS = (
    "get_user_management_permission",
    "get_object_permission",
    "get_command_permission",
    "get_factory_permission",
)


def permission_record(name, permission_obj, index):
    return {
        "kind": "permission",
        "index": index,
        "name": name,
        "state": common.to_jsonable(common.safe_get(permission_obj, "state")),
        "available": permission_obj is not None,
        "raw": common.to_jsonable(permission_obj),
    }


def permission_summary(supported, records):
    return {
        "kind": "project_permission_summary",
        "supported": bool(supported),
        "permission_count": len(records),
    }


def collect_permissions(user_management):
    records = []
    if user_management is None:
        return False, records
    for index, method_name in enumerate(PERMISSION_METHODS):
        permission = common.safe_call(user_management, method_name)
        records.append(permission_record(method_name, permission, index))
    return True, records


def main():
    if len(sys.argv) < 2:
        common.emit_json({"kind": "error", "message": "usage: export_project_permissions.py <project-path>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    common.emit_json({"kind": "start", "workflow": "export_project_permissions", "project_path": project_path})
    if "projects" not in globals():
        common.emit_json(permission_summary(False, []))
        common.emit_json({"kind": "end", "workflow": "export_project_permissions", "supported": False})
        return 0
    project = None
    try:
        project = common.open_project(projects, project_path, True)
        user_management = common.get_project_user_management(project)
        supported, records = collect_permissions(user_management)
        for record in records:
            common.emit_json(record)
        common.emit_json(permission_summary(supported, records))
        common.emit_json({"kind": "end", "workflow": "export_project_permissions", "supported": supported})
        return 0
    except Exception as exc:
        common.emit_json({"kind": "error", "message": common.to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
