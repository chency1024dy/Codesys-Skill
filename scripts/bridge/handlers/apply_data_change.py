# -*- coding: utf-8 -*-
"""Apply one declaration-only data change and roll it back on failure."""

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


data_objects = load_source("codesys_bridge_data_objects_apply", os.path.join(HERE, "data_objects.py"))
build_project = load_source("codesys_bridge_build_data_apply", os.path.join(HERE, "build_project.py"))
reference_index = load_source(
    "codesys_bridge_reference_index_apply_data",
    os.path.join(HERE, "reference_index.py"),
)


def save_and_require_clean(project):
    project.save()
    if bool(project.dirty):
        raise RuntimeError("Project remains dirty after save")


def compile_target(change):
    current = (change or {}).get("object") or {}
    target = {"domain": "data"}
    for name in ("guid", "path", "objectType", "parentPath", "contentHash"):
        target[name] = current.get(name)
    if not target.get("guid") or not target.get("path") or not target.get("objectType"):
        raise ValueError("Changed data object does not expose an exact compile selector")
    return target


def restore_update(project, change):
    before = change.get("before") or {}
    current = change.get("object") or {}
    if not before or not current:
        return False
    return data_objects.update(project, {
        "guid": current.get("guid"),
        "path": current.get("path"),
        "objectType": current.get("objectType"),
        "expectedHash": current.get("contentHash"),
        "declaration": before.get("declaration"),
    })


def remove_created(project, change):
    current = change.get("object") or {}
    if not current or change.get("operation") != "created":
        return False
    _, obj, _ = data_objects.common.find_object(
        project,
        current.get("path"),
        current.get("guid"),
        False,
        None,
    )
    if data_objects.common.type_guid(obj) not in (
        data_objects.common.DUT_TYPE_GUID,
        data_objects.common.GVL_TYPE_GUID,
    ):
        raise ValueError("Created rollback target is not an exact DUT/GVL object")
    obj.remove()
    return {"removed": True, "object": current}


def verify_update_restored(project, change):
    before = change.get("before") or {}
    current = change.get("object") or {}
    _, obj, parts = data_objects.common.find_object(
        project,
        current.get("path"),
        current.get("guid"),
        True,
        before.get("objectType"),
    )
    restored = data_objects.common.describe(obj, parts)
    if restored.get("contentHash") != before.get("contentHash"):
        raise ValueError("Rollback verification hash does not match the pre-change data declaration")
    return restored


def verify_created_removed(project, change):
    current = change.get("object") or {}
    expected_guid = data_objects.common.guid_key(current.get("guid"))
    expected_path = current.get("path")
    _, rows = data_objects.common.relative_rows(project)
    for obj, parts in rows:
        same_guid = expected_guid and data_objects.common.guid_key(
            data_objects.common.object_field(obj, "guid")
        ) == expected_guid
        same_path = expected_path and ".".join(parts) == expected_path
        if same_guid or same_path:
            raise ValueError("Rollback verification found the created data object still present")
    return True


def run(project, args):
    change_operation = args.get("changeOperation")
    if change_operation not in ("create", "update"):
        raise ValueError("changeOperation must be create or update")
    change_args = dict(args.get("change") or {})
    change_args["operation"] = change_operation
    change = None
    build = None
    impact = None
    try:
        change = data_objects.run(project, change_args)
        current = change.get("object") or {}
        if change_operation == "create":
            change_kind = "interface"
        elif current.get("objectType") == "ENUMERATION":
            change_kind = "enum_values"
        elif current.get("objectType") == "GVL":
            change_kind = "global_variables"
        else:
            change_kind = "type_layout"
        # This scan is deliberately advisory: incomplete lexical coverage is
        # returned honestly, while the fixed all-Application check and rebuild
        # remain the authoritative compile gate.
        impact = reference_index.analyze_impact(project, {
            "guid": current.get("guid"),
            "path": current.get("path"),
            "expectedHash": current.get("contentHash"),
            "changeKind": change_kind,
        })
        save_and_require_clean(project)
        build = build_project.run(project, {"save": False}, compile_target(change))
        if not build.get("buildSucceeded"):
            build_error = ValueError("Build returned compiler errors")
            build_error.diagnostics = build.get("diagnostics")
            build_error.buildResult = build
            raise build_error
        _, obj, parts = data_objects.common.find_object(
            project,
            change["object"].get("path"),
            change["object"].get("guid"),
            False,
            None,
        )
        if change_operation == "create" and change.get("operation") == "created":
            verified = data_objects.common.describe(
                obj,
                parts,
                require_write=True,
                current_create_kind=change["object"].get("objectType"),
            )
        else:
            verified = data_objects.common.describe(obj, parts)
        if verified["contentHash"] != change["object"]["contentHash"]:
            raise ValueError("Final data verification hash does not match the saved change")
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
                rollback_error = data_objects.common.to_text(rollback_ex)
                exception_build = getattr(rollback_ex, "buildResult", None)
                if exception_build is not None:
                    rollback_build = exception_build
                rolled_back = False
        if rolled_back:
            message = "Data change failed and was rolled back: %s"
        elif change is None and getattr(ex, "rolledBack", None) is None:
            message = "Data change failed before a committed change could be verified: %s"
        else:
            message = "Data change failed and rollback was not confirmed: %s"
        error = ValueError(message % data_objects.common.to_text(ex))
        error.change = change
        error.rolledBack = rolled_back
        error.rollbackError = rollback_error
        error.rollbackBuild = rollback_build
        error.diagnostics = getattr(ex, "diagnostics", None)
        error.buildResult = getattr(ex, "buildResult", build)
        error.impactAnalysis = impact
        raise error
    return {
        "projectPath": data_objects.common.to_text(project.path),
        "operation": "apply_data_change",
        "change": change,
        "build": build,
        "impactAnalysis": impact,
        "diagnostics": build.get("diagnostics"),
        "verifiedObject": verified,
        "risks": verified.get("risks", []),
        "projectDirtyAfter": bool(project.dirty),
    }
