# -*- coding: utf-8 -*-
"""Apply one ST change, save, build, and roll back on build failure."""

import os


HERE = os.path.dirname(__file__)


def load_source(name, path):
    try:
        import imp
        return imp.load_source(name, path)
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


st_objects = load_source("codesys_bridge_st_objects_apply", os.path.join(HERE, "st_objects.py"))
build_project = load_source("codesys_bridge_build_apply", os.path.join(HERE, "build_project.py"))


def save_and_require_clean(project):
    project.save()
    if bool(project.dirty):
        raise RuntimeError("Project remains dirty after save")


def compile_target(change):
    """Create the exact in-process selector accepted by build_project.run."""
    current = (change or {}).get("object") or {}
    target = {}
    for name in ("guid", "path", "objectType", "parentPath", "contentHash"):
        target[name] = current.get(name)
    if not target.get("guid") or not target.get("path") or not target.get("objectType"):
        raise ValueError("Changed ST object does not expose an exact compile selector")
    return target


def restore_update(project, change):
    before = change.get("before")
    current = change.get("object")
    if not before or not current:
        return False
    restored = st_objects.update(project, {
        "guid": current.get("guid"),
        "path": current.get("path"),
        "expectedHash": current.get("contentHash"),
        "declaration": before.get("declaration"),
        "implementation": before.get("implementation"),
    })
    return restored


def remove_created(project, change):
    current = change.get("object")
    if not current or change.get("operation") != "created":
        return False
    _, obj, _ = st_objects.common.find_object(project, current.get("path"), current.get("guid"), True)
    obj.remove()
    return {"removed": True, "object": current}


def verify_update_restored(project, change):
    before = change.get("before") or {}
    current = change.get("object") or {}
    _, obj, parts = st_objects.common.find_object(
        project,
        current.get("path"),
        current.get("guid"),
        True,
        before.get("objectType"),
    )
    restored = st_objects.common.describe(obj, parts)
    if restored.get("contentHash") != before.get("contentHash"):
        raise ValueError("Rollback verification hash does not match the pre-change content")
    return restored


def verify_created_removed(project, change):
    current = change.get("object") or {}
    expected_guid = st_objects.common.guid_key(current.get("guid"))
    expected_path = current.get("path")
    _, rows = st_objects.common.relative_rows(project)
    for obj, parts in rows:
        same_guid = expected_guid and st_objects.common.guid_key(
            st_objects.common.object_field(obj, "guid")
        ) == expected_guid
        same_path = expected_path and ".".join(parts) == expected_path
        if same_guid or same_path:
            raise ValueError("Rollback verification found the created object still present")
    return True


def run(project, args):
    change_operation = args.get("changeOperation")
    if change_operation not in ("create", "update"):
        raise ValueError("changeOperation must be create or update")
    change_args = dict(args.get("change") or {})
    change_args["operation"] = change_operation
    change = None
    build = None
    try:
        change = st_objects.run(project, change_args)
        save_and_require_clean(project)
        build = build_project.run(
            project,
            {"save": False},
            compile_target(change),
        )
        if not build.get("buildSucceeded"):
            build_error = ValueError("Build returned compiler errors")
            build_error.diagnostics = build.get("diagnostics")
            build_error.buildResult = build
            raise build_error
        _, obj, parts = st_objects.common.find_object(
            project,
            change["object"].get("path"),
            change["object"].get("guid"),
            True,
        )
        verified = st_objects.common.describe(obj, parts)
        if verified["contentHash"] != change["object"]["contentHash"]:
            raise ValueError("Final ST verification hash does not match the saved change")
    except Exception as ex:
        internal_rollback = bool(getattr(ex, "rolledBack", False))
        rolled_back = internal_rollback
        rollback_error = getattr(ex, "rollbackError", None)
        rollback_build = None
        if change is not None or internal_rollback:
            try:
                if change is not None:
                    if change_operation == "update":
                        restore_update(project, change)
                    elif change.get("operation") == "created":
                        remove_created(project, change)
                save_and_require_clean(project)
                rollback_build = build_project.run(project, {"save": False})
                if not rollback_build.get("buildSucceeded"):
                    rollback_build_error = ValueError("Rollback build returned compiler errors")
                    rollback_build_error.buildResult = rollback_build
                    rollback_build_error.diagnostics = rollback_build.get("diagnostics")
                    raise rollback_build_error
                if change is not None and change_operation == "update":
                    verify_update_restored(project, change)
                elif change is not None and change.get("operation") == "created":
                    verify_created_removed(project, change)
                rolled_back = True
            except Exception as rollback_ex:
                rollback_error = st_objects.common.to_text(rollback_ex)
                exception_build = getattr(rollback_ex, "buildResult", None)
                if exception_build is not None:
                    rollback_build = exception_build
                rolled_back = False
        if rolled_back:
            message = "ST change failed and was rolled back: %s"
        elif change is None and getattr(ex, "rolledBack", None) is None:
            message = "ST change failed before a committed change could be verified: %s"
        else:
            message = "ST change failed and rollback was not confirmed: %s"
        error = ValueError(message % st_objects.common.to_text(ex))
        error.change = change
        error.rolledBack = rolled_back
        error.rollbackError = rollback_error
        error.rollbackBuild = rollback_build
        error.diagnostics = getattr(ex, "diagnostics", None)
        error.buildResult = getattr(ex, "buildResult", build)
        raise error
    return {
        "projectPath": st_objects.common.to_text(project.path),
        "operation": "apply_st_change",
        "change": change,
        "build": build,
        "diagnostics": build.get("diagnostics"),
        "verifiedObject": verified,
        "projectDirtyAfter": bool(project.dirty),
    }
