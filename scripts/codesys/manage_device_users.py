from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _security_common as common


MUTATING_ACTIONS = ("upload", "download", "store-to-project", "reload-from-program", "load", "save")
SUPPORTED_ACTIONS = ("list",) + MUTATING_ACTIONS


def parse_script_args(argv):
    parts = []
    for value in argv[1:]:
        parts.extend(str(value).split())
    action = "list"
    confirmed = False
    index = 0
    while index < len(parts):
        value = parts[index]
        if value == "--action":
            index += 1
            if index >= len(parts):
                raise ValueError("--action requires a value")
            action = parts[index].strip().lower()
        elif value == "--confirm":
            confirmed = True
        elif value in SUPPORTED_ACTIONS:
            action = value
        index += 1
    if action not in SUPPORTED_ACTIONS:
        raise ValueError("unsupported device user action: " + action)
    if action in MUTATING_ACTIONS and not confirmed:
        raise ValueError("device user mutation requires --action " + action + " --confirm")
    return action, confirmed


def device_user_summary(action, supported, success, users=None, groups=None, message=None):
    users = users or []
    groups = groups or []
    return {
        "kind": "device_user_summary",
        "action": action,
        "supported": bool(supported),
        "success": bool(success),
        "user_count": len(users),
        "group_count": len(groups),
        "message": common.to_jsonable(message),
    }


def user_record(user, index):
    return {
        "kind": "device_user",
        "index": index,
        "name": common.to_jsonable(common.safe_get(user, "name") or common.safe_call(user, "get_name")),
        "raw": common.to_jsonable(user),
    }


def group_record(group, index):
    return {
        "kind": "device_group",
        "index": index,
        "name": common.to_jsonable(common.safe_get(group, "name") or common.safe_call(group, "get_name")),
        "raw": common.to_jsonable(group),
    }


def find_device_user_management():
    for name in ("device_user_management", "device_users", "live_device_user_management"):
        value = globals().get(name)
        if value is not None:
            return value
    return None


def run_action(manager, action):
    if manager is None:
        return False, False, [], [], "device user management is unavailable"
    if action == "list":
        users = [user_record(user, index) for index, user in enumerate(common.iter_collection(common.safe_get(manager, "users")))]
        groups = [group_record(group, index) for index, group in enumerate(common.iter_collection(common.safe_get(manager, "groups")))]
        return True, True, users, groups, "listed"
    method_name = action.replace("-", "_")
    result = common.safe_call(manager, method_name, default=None)
    if result is None:
        return True, False, [], [], "action method is unavailable: " + method_name
    return True, True, [], [], "action executed"


def main():
    try:
        action, _confirmed = parse_script_args(sys.argv)
    except Exception as exc:
        common.emit_json({"kind": "error", "message": common.to_jsonable(exc)})
        return 2
    common.emit_json({"kind": "start", "workflow": "manage_device_users", "action": action})
    manager = find_device_user_management()
    supported, success, users, groups, message = run_action(manager, action)
    for record in users + groups:
        common.emit_json(record)
    common.emit_json(device_user_summary(action, supported, success, users, groups, message))
    common.emit_json({"kind": "end", "workflow": "manage_device_users", "success": success})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
