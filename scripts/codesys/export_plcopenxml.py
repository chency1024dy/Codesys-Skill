from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lifecycle_common as common


def export_summary(format_name, project_path, output_path, supported, success, message=None):
    return {
        "kind": "project_export_summary",
        "format": format_name,
        "project_path": common.to_jsonable(project_path),
        "output_path": common.to_jsonable(output_path),
        "supported": bool(supported),
        "success": bool(success),
        "message": common.to_jsonable(message),
    }


def run_export(project, output_path):
    method = common.safe_get(project, "export_xml")
    if not hasattr(method, "__call__"):
        return False, False, "export_xml is unavailable"
    common.ensure_parent(output_path)
    attempts = ([output_path], [None, output_path], [[], output_path], [output_path, True])
    last_error = None
    for args in attempts:
        try:
            method(*args)
            return True, True, "exported"
        except Exception as exc:
            last_error = exc
    return True, False, last_error


def main():
    if len(sys.argv) < 3:
        common.emit_json({"kind": "error", "message": "usage: export_plcopenxml.py <project-path> <output-xml>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    output_path = os.path.abspath(sys.argv[2])
    common.emit_json({"kind": "start", "workflow": "export_plcopenxml", "project_path": project_path, "output_path": output_path})
    if "projects" not in globals():
        common.emit_json(export_summary("plcopenxml", project_path, output_path, False, False, "ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project = common.open_project(projects, project_path, True)
        supported, success, message = run_export(project, output_path)
        common.emit_json(export_summary("plcopenxml", project_path, output_path, supported, success, message))
        common.emit_json({"kind": "end", "workflow": "export_plcopenxml", "success": success})
        return 0
    except Exception as exc:
        common.emit_json(export_summary("plcopenxml", project_path, output_path, False, False, exc))
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
