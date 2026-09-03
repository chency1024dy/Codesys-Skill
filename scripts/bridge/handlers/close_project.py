# -*- coding: utf-8 -*-
"""Save by default, close the bridge project, and stop its Timer."""


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def run(project, args):
    save_project = bool(args.get("save", True))
    project_path = to_text(project.path)
    dirty_before = bool(project.dirty)
    saved = False
    if save_project and dirty_before:
        project.save()
        saved = True
    dirty_after_save = bool(project.dirty)
    result = {
        "projectPath": project_path,
        "dirtyBefore": dirty_before,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfterSave": dirty_after_save,
        "projectDirtyAfter": None,
        "saveRequested": save_project,
        "saved": saved,
        "projectClosed": False,
        "ideExitRequested": False,
        "_bridgeAction": "stop_bridge",
    }
    project.close()
    result["projectClosed"] = True
    return result
