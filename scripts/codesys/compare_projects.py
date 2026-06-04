from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lifecycle_common as common


def compare_summary(left_project, right_project, supported, differences_detected, message=None):
    return {
        "kind": "project_compare_summary",
        "left_project": common.to_jsonable(left_project),
        "right_project": common.to_jsonable(right_project),
        "supported": bool(supported),
        "differences_detected": differences_detected,
        "message": common.to_jsonable(message),
    }


def compare_projects(left_project, right_project, same_project=False):
    method = common.safe_get(left_project, "compare_to")
    if not hasattr(method, "__call__"):
        return False, None, "compare_to is unavailable"
    if same_project:
        return True, False, "same project path"
    result = None
    for args in ([right_project], [right_project, None], []):
        try:
            result = method(*args)
            break
        except Exception as exc:
            result = exc
    if isinstance(result, Exception):
        return True, None, common.to_jsonable(result)
    text = common.to_jsonable(result)
    return True, bool(text and text not in ("False", "0", "[]", "{}")), text


def open_compare_projects(projects_obj, left_path, right_path):
    left_project = common.open_project(projects_obj, left_path, True)
    if os.path.abspath(left_path).lower() == os.path.abspath(right_path).lower():
        return left_project, left_project
    right_project = common.open_project(projects_obj, right_path, True)
    return left_project, right_project


def main():
    if len(sys.argv) < 3:
        common.emit_json({"kind": "error", "message": "usage: compare_projects.py <left-project> <right-project>"})
        return 2
    left_path = os.path.abspath(sys.argv[1])
    right_path = os.path.abspath(sys.argv[2])
    common.emit_json({"kind": "start", "workflow": "compare_projects", "left_project": left_path, "right_project": right_path})
    if "projects" not in globals():
        common.emit_json(compare_summary(left_path, right_path, False, None, "ScriptEngine projects entrypoint is unavailable"))
        return 0
    left_project = None
    right_project = None
    try:
        left_project, right_project = open_compare_projects(projects, left_path, right_path)
        same_project = os.path.abspath(left_path).lower() == os.path.abspath(right_path).lower()
        supported, different, message = compare_projects(left_project, right_project, same_project)
        common.emit_json(compare_summary(left_path, right_path, supported, different, message))
        common.emit_json({"kind": "end", "workflow": "compare_projects"})
        return 0
    except Exception as exc:
        common.emit_json(compare_summary(left_path, right_path, False, None, exc))
        return 0
    finally:
        if right_project is not left_project:
            common.close_project(right_project)
        common.close_project(left_project)


if __name__ == "__main__":
    raise SystemExit(main())
