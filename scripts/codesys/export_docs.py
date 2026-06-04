from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _generation_common as common


def export_docs_summary(project_path, output_dir, supported, success, artifacts=None, message=None):
    artifacts = artifacts or []
    return {
        "kind": "documentation_export_summary",
        "project_path": common.to_jsonable(project_path),
        "output_dir": common.to_jsonable(output_dir),
        "supported": bool(supported),
        "success": bool(success),
        "artifact_count": len(artifacts),
        "artifacts": common.to_jsonable(artifacts),
        "message": common.to_jsonable(message),
    }


def run_export_docs(project, output_dir):
    method = common.safe_get(project, "export_doc")
    if not hasattr(method, "__call__"):
        return False, False, [], "export_doc is unavailable"
    common.ensure_directory(output_dir)
    last_error = None
    for args in ([output_dir], [output_dir, None], []):
        try:
            result = method(*args)
            artifacts = common.list_files(output_dir)
            if result and not artifacts:
                artifacts = [result]
            return True, bool(artifacts), artifacts, "exported" if artifacts else "export completed but produced no artifacts"
        except Exception as exc:
            last_error = exc
    return True, False, common.list_files(output_dir), last_error


def main():
    if len(sys.argv) < 3:
        common.emit_json({"kind": "error", "message": "usage: export_docs.py <project-path> <output-dir>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    output_dir = os.path.abspath(sys.argv[2])
    common.emit_json({"kind": "start", "workflow": "export_docs", "project_path": project_path, "output_dir": output_dir})
    if "projects" not in globals():
        common.emit_json(export_docs_summary(project_path, output_dir, False, False, [], "ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project = common.open_project(projects, project_path, True)
        supported, success, artifacts, message = run_export_docs(project, output_dir)
        common.emit_json(export_docs_summary(project_path, output_dir, supported, success, artifacts, message))
        common.emit_json({"kind": "end", "workflow": "export_docs", "success": success})
        return 0
    except Exception as exc:
        common.emit_json(export_docs_summary(project_path, output_dir, False, False, [], exc))
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
