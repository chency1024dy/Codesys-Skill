from __future__ import print_function

import json
import os
import sys


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def open_project(project_path):
    try:
        return projects.open(project_path, primary=True, allow_readonly=False)
    except TypeError:
        return projects.open(project_path)


def main():
    if len(sys.argv) < 2:
        print("usage: open_project_in_ide.py <project-path>", file=sys.stderr)
        return 2

    project_path = os.path.abspath(sys.argv[1])
    emit_json({"kind": "start", "project_path": project_path})

    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1

    try:
        project = open_project(project_path)
        emit_json({"kind": "opened", "project_path": project_path, "project": to_jsonable(project)})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
