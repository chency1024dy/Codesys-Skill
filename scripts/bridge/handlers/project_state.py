# -*- coding: utf-8 -*-
"""Read minimal project and active-application state without modifying the IDE."""


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def object_name(value):
    if value is None:
        return None
    try:
        return to_text(value.get_name(False))
    except Exception:
        return to_text(value)


def object_guid(value):
    if value is None:
        return None
    try:
        return to_text(value.guid)
    except Exception:
        return None


def compiler_version(project):
    try:
        settings = project.project_settings
    except Exception:
        return None
    try:
        getter = settings.get_compilerversion
        return to_text(getter())
    except Exception:
        return None


def run(project, args):
    application = project.active_application
    return {
        "projectPath": to_text(project.path),
        "dirty": bool(project.dirty),
        "activeApplication": {
            "name": object_name(application),
            "guid": object_guid(application),
        },
        "compilerVersion": compiler_version(project),
    }
