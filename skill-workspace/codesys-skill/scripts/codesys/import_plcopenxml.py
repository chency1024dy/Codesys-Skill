from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lifecycle_common as common


def parse_script_args(argv):
    if len(argv) < 4:
        raise ValueError("usage: import_plcopenxml.py <project-path> <input-xml> <output-project-path>")
    return argv[1], argv[2], argv[3]


def import_summary(project_path, input_path, output_project_path, supported, success, message=None):
    return {
        "kind": "project_import_summary",
        "format": "plcopenxml",
        "project_path": common.to_jsonable(project_path),
        "input_path": common.to_jsonable(input_path),
        "output_project_path": common.to_jsonable(output_project_path),
        "supported": bool(supported),
        "success": bool(success),
        "message": common.to_jsonable(message),
    }


def run_import(project, input_path):
    method = common.safe_get(project, "import_xml")
    if not hasattr(method, "__call__"):
        return False, False, "import_xml is unavailable"
    attempts = ([input_path], [None, input_path], [input_path, None])
    last_error = None
    for args in attempts:
        try:
            method(*args)
            return True, True, "imported"
        except Exception as exc:
            last_error = exc
    return True, False, last_error


def main():
    try:
        project_arg, input_arg, output_arg = parse_script_args(sys.argv)
    except Exception as exc:
        common.emit_json({"kind": "error", "message": common.to_jsonable(exc)})
        return 2
    project_path = os.path.abspath(project_arg)
    input_path = os.path.abspath(input_arg)
    output_project_path = os.path.abspath(output_arg)
    common.emit_json({"kind": "start", "workflow": "import_plcopenxml", "project_path": project_path, "input_path": input_path, "output_project_path": output_project_path})
    if "projects" not in globals():
        common.emit_json(import_summary(project_path, input_path, output_project_path, False, False, "ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project = common.open_project(projects, project_path, False)
        common.save_as_copy(project, output_project_path)
        supported, success, message = run_import(project, input_path)
        if success:
            project.save()
        common.emit_json(import_summary(project_path, input_path, output_project_path, supported, success, message))
        common.emit_json({"kind": "end", "workflow": "import_plcopenxml", "success": success})
        return 0
    except Exception as exc:
        common.emit_json(import_summary(project_path, input_path, output_project_path, False, False, exc))
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
