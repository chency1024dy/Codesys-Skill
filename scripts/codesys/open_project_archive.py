from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lifecycle_common as common


def open_archive_summary(archive_path, output_project_path, success, message=None):
    return {
        "kind": "project_archive_summary",
        "archive_path": common.to_jsonable(archive_path),
        "output_project_path": common.to_jsonable(output_project_path),
        "success": bool(success),
        "message": common.to_jsonable(message),
    }


def open_archive(projects_obj, archive_path):
    method = common.safe_get(projects_obj, "open_archive")
    if not hasattr(method, "__call__"):
        raise RuntimeError("open_archive is unavailable")
    project_dir = os.path.dirname(archive_path)
    keyword_attempts = (
        {"stArchiveFile": archive_path, "stProjectPath": project_dir, "bOverwrite": True},
        {"archivefile": archive_path, "projectpath": project_dir, "overwrite": True},
    )
    for kwargs in keyword_attempts:
        try:
            return method(**kwargs)
        except Exception:
            pass
    for args in ([archive_path, project_dir, True], [archive_path, project_dir], [archive_path]):
        try:
            return method(*args)
        except Exception:
            pass
    raise RuntimeError("open_archive failed")


def main():
    if len(sys.argv) < 2:
        common.emit_json({"kind": "error", "message": "usage: open_project_archive.py <archive-path> [output-project-path]"})
        return 2
    archive_path = os.path.abspath(sys.argv[1])
    output_project_path = os.path.abspath(sys.argv[2]) if len(sys.argv) >= 3 else None
    common.emit_json({"kind": "start", "workflow": "open_project_archive", "archive_path": archive_path, "output_project_path": output_project_path})
    if "projects" not in globals():
        common.emit_json(open_archive_summary(archive_path, output_project_path, False, "ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project = open_archive(projects, archive_path)
        if output_project_path:
            common.save_as_copy(project, output_project_path)
        common.emit_json(open_archive_summary(archive_path, output_project_path, True, "opened"))
        common.emit_json({"kind": "end", "workflow": "open_project_archive", "success": True})
        return 0
    except Exception as exc:
        common.emit_json(open_archive_summary(archive_path, output_project_path, False, exc))
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
