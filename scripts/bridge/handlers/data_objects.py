# -*- coding: utf-8 -*-
"""List, read, create, and update declaration-only DUT and GVL objects."""

import os
import re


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


common = load_source("codesys_bridge_data_common", os.path.join(HERE, "data_common.py"))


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
        kind = None
        try:
            guid = common.type_guid(obj)
            if guid not in (common.DUT_TYPE_GUID, common.GVL_TYPE_GUID):
                continue
            objects.append(common.describe(obj, parts))
        except common.DataSourceReadError as ex:
            guid = common.type_guid(obj)
            if guid == common.DUT_TYPE_GUID:
                family = "DUT"
            elif guid == common.GVL_TYPE_GUID:
                family = "GVL"
            else:
                family = kind
            objects.append({
                "guid": common.object_field(obj, "guid"),
                "path": ".".join(parts),
                "name": common.object_name(obj),
                "objectType": family,
                "errorCode": ex.code,
                "readError": common.to_text(ex),
            })
        except Exception as ex:
            if kind not in common.SUPPORTED_TYPES:
                continue
            objects.append({
                "guid": common.object_field(obj, "guid"),
                "path": ".".join(parts),
                "name": common.object_name(obj),
                "objectType": kind,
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
        False,
        None,
    )
    current = common.describe(obj, parts)
    expected = args.get("objectType")
    if expected:
        expected = common.normalize_type(expected)
        if expected not in common.SUPPORTED_TYPES:
            raise ValueError("Unsupported objectType: %s" % expected)
        if current["objectType"] != expected:
            raise ValueError(
                "Object type mismatch: expected %s but found %s"
                % (expected, current.get("objectType") or "unsupported")
            )
    return {
        "projectPath": common.to_text(project.path),
        "projectDirty": bool(project.dirty),
        "object": current,
    }


def desired_declaration(kind, name, base_type, args):
    declaration = args.get("declaration")
    if declaration is None:
        declaration = common.default_declaration(kind, name, base_type)
    declaration = common.to_text(declaration) or ""
    return common.validate_declaration(kind, name, declaration)


def _validate_base_type(kind, base_type):
    base_type = (common.to_text(base_type) or "").strip()
    if kind == "ALIAS" and not base_type:
        raise ValueError("baseType is required for ALIAS")
    if kind != "ALIAS" and base_type:
        raise ValueError("baseType is only valid for ALIAS")
    if base_type and not re.match(
        r"^[A-Za-z_][A-Za-z0-9_.]*(?:\s*\(\s*[0-9]+\s*\))?$",
        base_type,
    ):
        raise ValueError(
            "baseType must be a simple IEC type name, qualified type name, or fixed-length string type"
        )
    return base_type or None


def create(project, args):
    kind = common.normalize_type(args.get("objectType"))
    if kind not in common.SUPPORTED_TYPES:
        raise ValueError("Unsupported objectType: %s" % kind)
    name = common.validate_name(args.get("name"))
    base_type = _validate_base_type(kind, args.get("baseType"))
    declaration = desired_declaration(kind, name, base_type, args)
    desired_hash = common.content_hash(declaration)
    dirty_before = bool(project.dirty)
    obj, parts, created = common.create_object(
        project,
        args.get("parentPath"),
        args.get("parentGuid"),
        name,
        kind,
        base_type,
    )
    if created:
        try:
            # Authorize the newly created factory object before the first
            # source replacement.  In particular, a failing/true text-list
            # marker on an ENUMERATION must prevent any declaration write.
            common.describe(
                obj,
                parts,
                require_write=True,
                current_create_kind=kind,
            )
            common.replace_declaration(obj, declaration)
            after = common.describe(
                obj,
                parts,
                require_write=True,
                current_create_kind=kind,
            )
            if after["objectType"] != kind:
                raise ValueError(
                    "Requested declaration changed object type from %s to %s"
                    % (kind, after.get("objectType") or "unsupported")
                )
            if after["contentHash"] != desired_hash:
                raise ValueError("CODESYS did not retain the requested data declaration")
        except Exception as ex:
            rollback_error = None
            try:
                obj.remove()
            except Exception as rollback_ex:
                rollback_error = common.to_text(rollback_ex)
            raise with_rollback_details(ex, rollback_error is None, rollback_error)
    else:
        try:
            before = common.describe(obj, parts)
        except Exception:
            raise ValueError("conflict: an object with the same name is not a supported data object")
        if not before.get("writeAuthorized"):
            raise ValueError(
                "conflict: an existing object is readable but not authorized "
                "for this data-object kind"
            )
        if before["objectType"] != kind:
            raise ValueError(
                "conflict: an object with the same name has type %s instead of %s"
                % (before["objectType"], kind)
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
        "risks": after.get("risks", []),
    }


def _restore(obj, parts, before):
    common.replace_declaration(obj, before["declaration"])
    restored = common.describe(obj, parts, require_write=True)
    if restored["contentHash"] != before["contentHash"]:
        raise ValueError("Restored data declaration does not match the pre-change content")
    return restored


def update(project, args):
    _, obj, parts = common.find_object(
        project,
        args.get("path"),
        args.get("guid"),
        True,
        args.get("objectType"),
    )
    before = common.describe(obj, parts, require_write=True)
    expected_hash = common.to_text(args.get("expectedHash"))
    if not expected_hash:
        raise ValueError("expectedHash is required for update-data-object")
    if expected_hash != before["contentHash"]:
        raise ValueError("content_conflict: expectedHash does not match current content")
    if "declaration" not in args:
        declaration = before["declaration"]
    else:
        declaration = common.to_text(args.get("declaration")) or ""
    common.validate_declaration(before["objectType"], before["name"], declaration)
    desired_hash = common.content_hash(declaration)
    dirty_before = bool(project.dirty)
    if desired_hash == before["contentHash"]:
        after = before
        operation = "unchanged"
    else:
        try:
            common.replace_declaration(obj, declaration)
            after = common.describe(obj, parts, require_write=True)
            if after["objectType"] != before["objectType"]:
                raise ValueError("Data object type changed during update")
            if after["contentHash"] != desired_hash:
                raise ValueError("CODESYS did not retain the requested data declaration")
            operation = "updated"
        except Exception as ex:
            rollback_error = None
            try:
                _restore(obj, parts, before)
            except Exception as rollback_ex:
                rollback_error = common.to_text(rollback_ex)
            raise with_rollback_details(ex, rollback_error is None, rollback_error)
    return {
        "projectPath": common.to_text(project.path),
        "operation": operation,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": bool(project.dirty),
        "before": before,
        "object": after,
        "risks": after.get("risks", []),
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
    raise ValueError("Unsupported data operation: %s" % operation)
