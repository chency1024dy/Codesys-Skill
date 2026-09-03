# -*- coding: utf-8 -*-
"""List, read, create, and update supported Structured Text objects."""

import os

try:
    import imp
    common = imp.load_source(
        "codesys_bridge_st_common",
        os.path.join(os.path.dirname(__file__), "st_common.py"),
    )
except ImportError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "codesys_bridge_st_common",
        os.path.join(os.path.dirname(__file__), "st_common.py"),
    )
    common = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(common)


def with_rollback_details(ex, rolled_back, rollback_error):
    try:
        ex.rolledBack = rolled_back
        ex.rollbackError = rollback_error
        return ex
    except Exception:
        wrapped = ValueError(common.to_text(ex))
        wrapped.rolledBack = rolled_back
        wrapped.rollbackError = rollback_error
        wrapped.originalError = common.to_text(ex)
        return wrapped


def list_objects(project):
    application, rows = common.relative_rows(project)
    objects = []
    for obj, parts in rows:
        if common.infer_type(obj) in common.SUPPORTED_TYPES:
            try:
                objects.append(common.describe(obj, parts))
            except Exception as ex:
                objects.append({
                    "guid": common.object_field(obj, "guid"),
                    "path": ".".join(parts),
                    "name": common.object_name(obj),
                    "objectType": common.infer_type(obj),
                    "readError": common.to_text(ex),
                })
    return {
        "projectPath": common.to_text(project.path),
        "activeApplication": common.object_name(application),
        "projectDirty": bool(project.dirty),
        "objects": objects,
    }


def read_object(project, args):
    _, obj, parts = common.find_object(
        project,
        args.get("path"),
        args.get("guid"),
        True,
        args.get("objectType"),
    )
    return {
        "projectPath": common.to_text(project.path),
        "projectDirty": bool(project.dirty),
        "object": common.describe(obj, parts),
    }


def desired_text(kind, name, args):
    declaration = args.get("declaration")
    if declaration is None:
        declaration = common.default_declaration(kind, name, args.get("returnType"))
    implementation = args.get("implementation")
    if implementation is None:
        implementation = ""
    return common.to_text(declaration), common.to_text(implementation)


def create(project, args):
    kind = common.normalize_type(args.get("objectType"))
    name = common.validate_name(args.get("name"))
    return_type = common.to_text(args.get("returnType"))
    if return_type is not None:
        return_type = return_type.strip()
    if kind == "FUNCTION" and not return_type:
        raise ValueError("returnType is required for FUNCTION")
    declaration, implementation = desired_text(kind, name, args)
    dirty_before = bool(project.dirty)
    obj, parts, created = common.create_object(
        project, args.get("parentPath"), args.get("parentGuid"), name, kind, return_type
    )
    desired_hash = common.content_hash(declaration, implementation)
    if created:
        try:
            actual_type = common.infer_type(obj)
            if actual_type != kind:
                raise ValueError(
                    "Created object type mismatch: expected %s but found %s"
                    % (kind, actual_type or "unsupported")
                )
            common.replace_document(obj, "textual_declaration", declaration)
            common.replace_document(obj, "textual_implementation", implementation)
            after = common.describe(obj, parts)
            if after["objectType"] != kind:
                raise ValueError(
                    "Requested declaration changed object type from %s to %s"
                    % (kind, after["objectType"] or "unsupported")
                )
            if after["contentHash"] != desired_hash:
                raise ValueError("CODESYS did not retain the requested ST text")
        except Exception as ex:
            rollback_error = None
            try:
                obj.remove()
            except Exception as rollback_ex:
                rollback_error = common.to_text(rollback_ex)
            raise with_rollback_details(ex, rollback_error is None, rollback_error)
    else:
        before = common.describe(obj, parts)
        if before["objectType"] != kind:
            raise ValueError(
                "conflict: an object with the same name has type %s instead of %s"
                % (before["objectType"] or "unsupported", kind)
            )
        if before["contentHash"] != desired_hash:
            raise ValueError("conflict: an object with the same name has different content")
        after = before
    return {
        "projectPath": common.to_text(project.path),
        "operation": "created" if created else "unchanged",
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": bool(project.dirty),
        "object": after,
    }


def update(project, args):
    _, obj, parts = common.find_object(
        project,
        args.get("path"),
        args.get("guid"),
        True,
        args.get("objectType"),
    )
    before = common.describe(obj, parts)
    expected_hash = common.to_text(args.get("expectedHash"))
    if not expected_hash:
        raise ValueError("expectedHash is required for update-st-object")
    if expected_hash != before["contentHash"]:
        raise ValueError("content_conflict: expectedHash does not match current content")
    if "declaration" in args and "appendDeclaration" in args:
        raise ValueError("declaration and appendDeclaration are mutually exclusive")
    if "implementation" in args and "appendImplementation" in args:
        raise ValueError("implementation and appendImplementation are mutually exclusive")
    declaration = common.to_text(args.get("declaration")) if "declaration" in args else before["declaration"]
    implementation = common.to_text(args.get("implementation")) if "implementation" in args else before["implementation"]
    if "appendDeclaration" in args:
        declaration += common.to_text(args.get("appendDeclaration")) or ""
    if "appendImplementation" in args:
        implementation += common.to_text(args.get("appendImplementation")) or ""
    desired_hash = common.content_hash(declaration, implementation)
    dirty_before = bool(project.dirty)
    if desired_hash == before["contentHash"]:
        operation = "unchanged"
    else:
        try:
            common.replace_document(obj, "textual_declaration", declaration)
            common.replace_document(obj, "textual_implementation", implementation)
            operation = "updated"
        except Exception as ex:
            rollback_error = None
            try:
                common.replace_document(obj, "textual_declaration", before["declaration"])
                common.replace_document(obj, "textual_implementation", before["implementation"])
                restored = common.describe(obj, parts)
                if restored["contentHash"] != before["contentHash"]:
                    raise ValueError("Restored ST text does not match the pre-change content")
            except Exception as rollback_ex:
                rollback_error = common.to_text(rollback_ex)
            raise with_rollback_details(ex, rollback_error is None, rollback_error)
    after = common.describe(obj, parts)
    if after["contentHash"] != desired_hash:
        error = ValueError("CODESYS did not retain the requested ST text")
        rollback_error = None
        try:
            common.replace_document(obj, "textual_declaration", before["declaration"])
            common.replace_document(obj, "textual_implementation", before["implementation"])
            restored = common.describe(obj, parts)
            if restored["contentHash"] != before["contentHash"]:
                raise ValueError("Restored ST text does not match the pre-change content")
        except Exception as rollback_ex:
            rollback_error = common.to_text(rollback_ex)
        error.rolledBack = rollback_error is None
        error.rollbackError = rollback_error
        raise error
    return {
        "projectPath": common.to_text(project.path),
        "operation": operation,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": bool(project.dirty),
        "before": before,
        "object": after,
    }


def delete(project, args):
    _, obj, parts = common.find_object(
        project,
        args.get("path"),
        args.get("guid"),
        True,
        args.get("objectType"),
    )
    before = common.describe(obj, parts)
    if before["objectType"] != "METHOD":
        raise ValueError("Only METHOD objects may be deleted by this command")
    expected_hash = common.to_text(args.get("expectedHash"))
    if not expected_hash:
        raise ValueError("expectedHash is required for delete-st-method")
    if expected_hash != before["contentHash"]:
        raise ValueError("content_conflict: expectedHash does not match current content")
    dirty_before = bool(project.dirty)
    obj.remove()
    save_requested = bool(args.get("save", True))
    saved = False
    if save_requested and project.dirty:
        project.save()
        saved = True
    return {
        "projectPath": common.to_text(project.path),
        "operation": "deleted",
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": bool(project.dirty),
        "saveRequested": save_requested,
        "saved": saved,
        "deletedObject": before,
    }


def run(project, args):
    operation = common.to_text(args.get("operation"))
    if operation == "list":
        return list_objects(project)
    if operation == "read":
        return read_object(project, args)
    if operation == "create":
        return create(project, args)
    if operation == "update":
        return update(project, args)
    if operation == "delete":
        return delete(project, args)
    raise ValueError("Unsupported ST operation: %s" % operation)
