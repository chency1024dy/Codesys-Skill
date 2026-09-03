# -*- coding: utf-8 -*-
"""Save the bridge project."""


def to_text(value):
    try:
        return unicode(value)
    except Exception:
        return str(value)


def run(project, args):
    dirty_before = bool(project.dirty)
    saved = False
    if dirty_before:
        project.save()
        saved = True
    result = {
        "projectPath": to_text(project.path),
        "saved": saved,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": bool(project.dirty),
    }
    if saved and result["projectDirtyAfter"]:
        error = RuntimeError("Project remains dirty after save")
        error.saveResult = result
        raise error
    return result
