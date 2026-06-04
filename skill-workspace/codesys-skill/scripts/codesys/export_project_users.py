from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _security_common as common


def user_record(user, index):
    groups = common.safe_get(user, "groups")
    if groups is None:
        groups = common.safe_call(user, "get_groups")
    return {
        "kind": "project_user",
        "index": index,
        "name": common.to_jsonable(common.safe_get(user, "name") or common.safe_call(user, "get_name")),
        "enabled": common.to_jsonable(common.safe_get(user, "enabled")),
        "groups": common.to_jsonable(common.iter_collection(groups)),
        "raw": common.to_jsonable(user),
    }


def group_record(group, index):
    return {
        "kind": "project_group",
        "index": index,
        "name": common.to_jsonable(common.safe_get(group, "name") or common.safe_call(group, "get_name")),
        "raw": common.to_jsonable(group),
    }


def users_summary(supported, users, groups):
    return {
        "kind": "project_user_summary",
        "supported": bool(supported),
        "user_count": len(users),
        "group_count": len(groups),
    }


def collect_users(user_management):
    if user_management is None:
        return False, [], []
    users = common.iter_collection(common.safe_get(user_management, "users") or common.safe_call(user_management, "get_users"))
    groups = common.iter_collection(common.safe_get(user_management, "groups") or common.safe_call(user_management, "get_groups"))
    return True, [user_record(user, index) for index, user in enumerate(users)], [group_record(group, index) for index, group in enumerate(groups)]


def main():
    if len(sys.argv) < 2:
        common.emit_json({"kind": "error", "message": "usage: export_project_users.py <project-path>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    common.emit_json({"kind": "start", "workflow": "export_project_users", "project_path": project_path})
    if "projects" not in globals():
        common.emit_json(users_summary(False, [], []))
        common.emit_json({"kind": "end", "workflow": "export_project_users", "supported": False})
        return 0
    project = None
    try:
        project = common.open_project(projects, project_path, True)
        user_management = common.get_project_user_management(project)
        supported, users, groups = collect_users(user_management)
        for record in users + groups:
            common.emit_json(record)
        common.emit_json(users_summary(supported, users, groups))
        common.emit_json({"kind": "end", "workflow": "export_project_users", "supported": supported})
        return 0
    except Exception as exc:
        common.emit_json({"kind": "error", "message": common.to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
