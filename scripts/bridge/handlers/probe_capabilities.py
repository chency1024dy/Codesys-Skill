# -*- coding: utf-8 -*-
"""Read CODESYS scripting capabilities without modifying the project."""

import sys

import scriptengine

try:
    import __builtin__ as builtins
except ImportError:
    import builtins


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def callable_attr(obj, name):
    try:
        return callable(getattr(obj, name))
    except Exception:
        return False


def safe_call(obj, name):
    try:
        method = getattr(obj, name)
        return to_text(method())
    except Exception as ex:
        return "<error: %s>" % to_text(ex)


def run(project, args):
    application = project.active_application
    runtime_system = getattr(scriptengine, "system", None)
    builtin_severity = getattr(builtins, "Severity", None)
    scriptengine_severity = getattr(scriptengine, "Severity", None)
    settings = getattr(project, "project_settings", None)
    return {
        "projectPath": to_text(project.path),
        "projectDirty": bool(project.dirty),
        "pythonVersion": to_text(sys.version),
        "compilerVersion": (
            safe_call(settings, "get_compilerversion")
            if settings is not None
            else None
        ),
        "runtime": {
            "scriptengineSystem": runtime_system is not None,
            "systemGetMessageObjects": callable_attr(runtime_system, "get_message_objects"),
            "systemClearMessages": callable_attr(runtime_system, "clear_messages"),
            "builtinSeverity": builtin_severity is not None,
            "scriptengineSeverity": scriptengine_severity is not None,
            "severityType": to_text(type(builtin_severity or scriptengine_severity)),
        },
        "project": {
            "checkAllPoolObjects": callable_attr(project, "check_all_pool_objects"),
        },
        "application": {
            "name": to_text(application.get_name(False)) if application is not None else None,
            "build": callable_attr(application, "build"),
            "clean": callable_attr(application, "clean"),
            "rebuild": callable_attr(application, "rebuild"),
            "checkAllPoolObjects": callable_attr(application, "check_all_pool_objects"),
            "createProgram": callable_attr(application, "create_program"),
            "createFunctionBlock": callable_attr(application, "create_function_block"),
            "createFunction": callable_attr(application, "create_function"),
            "createPou": callable_attr(application, "create_pou"),
            "createDut": callable_attr(application, "create_dut"),
            "createGvl": callable_attr(application, "create_gvl"),
        },
    }
