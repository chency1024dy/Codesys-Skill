from __future__ import print_function

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _security_common as common


TASK_COLLECTION_NAMES = ("tasks", "get_tasks")
WATCHDOG_FIELDS = ("enabled", "time", "time_unit", "sensitivity")


def watchdog_record(watchdog):
    if watchdog is None:
        return None
    result = {}
    for field in WATCHDOG_FIELDS:
        result[field] = common.to_jsonable(common.safe_get(watchdog, field))
    return result


def task_record(task, task_config_path, index):
    watchdog = common.safe_get(task, "watchdog")
    if watchdog is None:
        watchdog = common.safe_call(task, "get_watchdog")
    pous = common.safe_get(task, "pous")
    if pous is None:
        child_names = [common.object_name(child) for child in common.child_objects(task)]
        pous = [name for name in child_names if name]
    return {
        "kind": "task",
        "index": index,
        "task_config_path": common.to_jsonable(task_config_path),
        "name": common.to_jsonable(common.safe_get(task, "name") or common.safe_call(task, "get_name")),
        "kind_of_task": common.to_jsonable(common.safe_get(task, "kind_of_task")),
        "event_pou_guid": common.to_jsonable(common.safe_get(task, "event_pou_guid")),
        "priority": common.to_jsonable(common.safe_get(task, "priority")),
        "interval": common.to_jsonable(common.safe_get(task, "interval")),
        "parent_synchron_task": common.to_jsonable(common.safe_get(task, "parent_synchron_task")),
        "pous": common.to_jsonable(pous),
        "watchdog": watchdog_record(watchdog),
        "raw": common.to_jsonable(task),
    }


def task_config_record(obj, path):
    return {
        "kind": "task_configuration",
        "name": common.object_name(obj),
        "path": path,
        "guid": common.to_jsonable(common.safe_get(obj, "guid")),
        "type": common.to_jsonable(common.safe_get(obj, "type")),
    }


def task_configuration_summary(records):
    return {
        "kind": "task_configuration_summary",
        "task_configuration_count": len([record for record in records if record.get("kind") == "task_configuration"]),
        "task_count": len([record for record in records if record.get("kind") == "task"]),
    }


def task_items(obj):
    for name in TASK_COLLECTION_NAMES:
        value = common.safe_get(obj, name)
        if value is None:
            value = common.safe_call(obj, name)
        if value is not None:
            return common.iter_collection(value)
    return common.child_objects(obj)


def is_task_configuration(obj):
    return bool(common.safe_get(obj, "is_task_configuration", False))


def collect_task_records(project):
    records = []

    def visit(obj, path, _parent_path):
        if is_task_configuration(obj):
            records.append(task_config_record(obj, path))
            for index, task in enumerate(task_items(obj)):
                records.append(task_record(task, path, index))

    common.walk_tree(project, "", set(), visit)
    return records


def main():
    if len(sys.argv) < 2:
        common.emit_json({"kind": "error", "message": "usage: export_task_configuration.py <project-path>"})
        return 2
    project_path = os.path.abspath(sys.argv[1])
    common.emit_json({"kind": "start", "workflow": "export_task_configuration", "project_path": project_path})
    if "projects" not in globals():
        common.emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1
    project = None
    try:
        project = common.open_project(projects, project_path, True)
        records = collect_task_records(project)
        for record in records:
            common.emit_json(record)
        common.emit_json(task_configuration_summary(records))
        common.emit_json({"kind": "end", "workflow": "export_task_configuration", "record_count": len(records)})
        return 0
    except Exception as exc:
        common.emit_json({"kind": "error", "message": common.to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        common.close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
