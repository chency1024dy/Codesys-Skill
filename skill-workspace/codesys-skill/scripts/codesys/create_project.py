from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lifecycle_common as common


def create_summary(output_project_path, supported, success, message=None):
    return {
        "kind": "project_create_summary",
        "output_project_path": common.to_jsonable(output_project_path),
        "supported": bool(supported),
        "success": bool(success),
        "message": common.to_jsonable(message),
    }


def create_project(projects_obj, output_project_path):
    method = common.safe_get(projects_obj, "create")
    if not hasattr(method, "__call__"):
        return None, False, "projects.create is unavailable"
    last_error = None
    for args in ([], [output_project_path]):
        try:
            project = method(*args)
            common.save_as_copy(project, output_project_path)
            return project, True, "created"
        except Exception as exc:
            last_error = exc
    return None, True, last_error


def main():
    if len(sys.argv) < 2:
        common.emit_json({"kind": "error", "message": "usage: create_project.py <output-project-path>"})
        return 2
    output_project_path = os.path.abspath(sys.argv[1])
    common.emit_json({"kind": "start", "workflow": "create_project", "output_project_path": output_project_path})
    if "projects" not in globals():
        common.emit_json(create_summary(output_project_path, False, False, "ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project, supported, message = create_project(projects, output_project_path)
        success = project is not None and os.path.exists(output_project_path)
        common.emit_json(create_summary(output_project_path, supported, success, message))
        common.emit_json({"kind": "end", "workflow": "create_project", "success": success})
        return 0
    except Exception as exc:
        common.emit_json(create_summary(output_project_path, False, False, exc))
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
