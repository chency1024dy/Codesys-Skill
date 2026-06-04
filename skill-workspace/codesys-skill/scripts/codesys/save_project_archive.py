from __future__ import print_function

import json
import os
import sys


def safe_get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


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


def ensure_parent(path):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)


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


def close_primary_project():
    primary = safe_get(projects, "primary")
    if primary is not None:
        close_project(primary)


def open_project(project_path):
    try:
        return projects.open(project_path, primary=True, allow_readonly=True)
    except TypeError:
        return projects.open(project_path)


def save_archive(project, archive_path):
    ensure_parent(archive_path)
    try:
        project.save_archive(archive_path)
        return
    except TypeError:
        pass
    project.save_archive(archive_path, None)


def parse_script_args(argv):
    if len(argv) >= 3:
        return argv[1], argv[2]
    if len(argv) == 2:
        parts = argv[1].split()
        if len(parts) >= 2:
            return parts[0], parts[1]
    raise ValueError("usage: save_project_archive.py <project-path> <archive-path>")


def main():
    try:
        project_arg, archive_arg = parse_script_args(sys.argv)
    except ValueError as exc:
        print(to_jsonable(exc), file=sys.stderr)
        return 2

    project_path = os.path.abspath(project_arg)
    archive_path = os.path.abspath(archive_arg)
    emit_json({"kind": "start", "project_path": project_path, "archive_path": archive_path})

    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1

    project = None
    try:
        close_primary_project()
        project = open_project(project_path)
        save_archive(project, archive_path)
        emit_json({"kind": "end", "project_path": project_path, "archive_path": archive_path})
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
