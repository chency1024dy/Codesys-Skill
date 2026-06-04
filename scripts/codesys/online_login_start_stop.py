from __future__ import print_function

import json
import sys


SUPPORTED_ACTIONS = ("login", "logout", "start", "stop", "reset")
ONLINE_APPLICATION_METHODS = (
    "create_online_application",
    "get_online_application",
    "online_application",
)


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


def is_callable(value):
    return hasattr(value, "__call__")


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def parse_script_args(argv):
    if len(argv) < 2:
        raise ValueError("usage: online_login_start_stop.py <login|logout|start|stop|reset> [target]")
    parts = []
    for value in argv[1:]:
        parts.extend(str(value).split())
    if not parts:
        raise ValueError("online action is required")
    action = parts[0].strip().lower()
    if action not in SUPPORTED_ACTIONS:
        raise ValueError("unsupported online action: " + action)
    target = parts[1] if len(parts) > 1 else None
    return action, target


def session_summary(action, success, target=None, message=None):
    return {
        "kind": "online_session_summary",
        "action": action,
        "success": bool(success),
        "target": to_jsonable(target),
        "message": to_jsonable(message),
    }


def active_application(projects_obj):
    if projects_obj is None:
        return None
    project = safe_get(projects_obj, "primary")
    if project is None:
        return None
    app = safe_get(project, "active_application")
    if app is None:
        app = safe_call(project, "get_active_application")
    return app


def create_online_application(online_obj, application):
    if online_obj is None or application is None:
        return None
    for method_name in ONLINE_APPLICATION_METHODS:
        method = safe_get(online_obj, method_name)
        if not is_callable(method):
            continue
        try:
            return method(application)
        except TypeError:
            try:
                return method()
            except Exception:
                pass
        except Exception:
            pass
    return None


def run_application_action(application, action):
    if application is None:
        return False, "active application is unavailable"
    method = safe_get(application, action)
    if not is_callable(method):
        return False, "application does not support action: " + action
    try:
        method()
    except Exception as exc:
        return False, to_jsonable(exc)
    return True, "action executed"


def run_session_action(online_obj, projects_obj, action):
    application = active_application(projects_obj)
    online_application = create_online_application(online_obj, application)
    target_application = online_application if online_application is not None else application
    return run_application_action(target_application, action)


def main():
    try:
        action, target = parse_script_args(sys.argv)
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc)})
        return 2

    emit_json({"kind": "start", "workflow": "online_login_start_stop", "action": action})
    if "online" not in globals():
        emit_json(session_summary(action, False, target, "online entrypoint is unavailable"))
        return 1

    success, message = run_session_action(globals().get("online"), globals().get("projects"), action)
    emit_json(session_summary(action, success, target, message))
    emit_json({"kind": "end", "workflow": "online_login_start_stop", "success": success})
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
