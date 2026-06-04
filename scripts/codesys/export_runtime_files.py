from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lifecycle_common as common


def runtime_summary(project_path, output_dir, supported, success, artifacts=None, message=None):
    artifacts = artifacts or []
    return {
        "kind": "runtime_export_summary",
        "project_path": common.to_jsonable(project_path),
        "output_dir": common.to_jsonable(output_dir),
        "supported": bool(supported),
        "success": bool(success),
        "artifact_count": len(artifacts),
        "artifacts": common.to_jsonable(artifacts),
        "message": common.to_jsonable(message),
    }


def run_runtime_export(project, output_dir):
    common.ensure_directory(output_dir)
    supported = False
    messages = []
    method = common.safe_get(project, "generate_runtime_system_files")
    if hasattr(method, "__call__"):
        supported = True
        try:
            method(output_dir)
            messages.append("runtime system files generated")
        except Exception as exc:
            messages.append(common.to_jsonable(exc))
    app = common.active_application(project)
    boot_method = common.safe_get(app, "create_boot_application") if app is not None else None
    if hasattr(boot_method, "__call__"):
        supported = True
        boot_path = os.path.join(output_dir, "Application.bootproject")
        try:
            boot_method(boot_path)
            messages.append("boot application generated")
        except TypeError:
            try:
                boot_method()
                messages.append("boot application generated")
            except Exception as exc:
                messages.append(common.to_jsonable(exc))
        except Exception as exc:
            messages.append(common.to_jsonable(exc))
    artifacts = common.list_files(output_dir)
    success = supported and bool(artifacts)
    return supported, success, artifacts, "; ".join(messages) if messages else "runtime export APIs are unavailable"


def main():
    if len(sys.argv) < 3:
        common.emit_json({"kind": "error", "message": "usage: export_runtime_files.py <project-path> <output-dir>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    output_dir = os.path.abspath(sys.argv[2])
    common.emit_json({"kind": "start", "workflow": "export_runtime_files", "project_path": project_path, "output_dir": output_dir})
    if "projects" not in globals():
        common.emit_json(runtime_summary(project_path, output_dir, False, False, [], "ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project = common.open_project(projects, project_path, True)
        supported, success, artifacts, message = run_runtime_export(project, output_dir)
        common.emit_json(runtime_summary(project_path, output_dir, supported, success, artifacts, message))
        common.emit_json({"kind": "end", "workflow": "export_runtime_files", "success": success})
        return 0
    except Exception as exc:
        common.emit_json(runtime_summary(project_path, output_dir, False, False, [], exc))
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
