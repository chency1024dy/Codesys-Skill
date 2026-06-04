from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _generation_common as common


def parse_script_args(argv):
    return common.parse_creation_args(argv, "create_pou.py <source-project> <output-project> <target-container-path> <object-name> [pou-kind]")


def creation_summary(*args, **kwargs):
    return common.creation_summary(*args, **kwargs)


def pou_candidates(object_name_value, pou_kind):
    kind = pou_kind or "program"
    return [
        ("create_pou", [[object_name_value], [object_name_value, kind]]),
        ("create_program", [[object_name_value]]),
        ("create_function_block", [[object_name_value]]),
        ("create_function", [[object_name_value]]),
        ("create_object", [[object_name_value], [object_name_value, kind]]),
    ]


def main():
    try:
        source_project_path, output_project_path, target_container_path, object_name_value, pou_kind = parse_script_args(sys.argv)
    except ValueError as exc:
        common.emit_json({"kind": "error", "message": common.to_jsonable(exc)})
        return 2
    common.emit_json({"kind": "start", "workflow": "create_pou", "source_project_path": source_project_path, "output_project_path": output_project_path})
    if "projects" not in globals():
        common.emit_json(common.creation_summary("pou", source_project_path, output_project_path, target_container_path, object_name_value, False, False, message="ScriptEngine projects entrypoint is unavailable"))
        return 0
    project = None
    try:
        project, supported, success, created_path, created_guid, message = common.create_object_in_copy(projects, source_project_path, output_project_path, target_container_path, object_name_value, pou_candidates(object_name_value, pou_kind))
        common.emit_json(common.creation_summary("pou", source_project_path, output_project_path, target_container_path, object_name_value, supported, success, created_path, created_guid, message))
        common.emit_json({"kind": "end", "workflow": "create_pou", "success": success})
        return 0
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
