# -*- coding: utf-8 -*-
"""Read the device subtree from the project supplied by the bridge."""

import os


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def object_name(obj):
    try:
        return to_text(obj.get_name(False))
    except Exception:
        return to_text(obj)


def object_field(obj, field_name):
    try:
        return to_text(getattr(obj, field_name))
    except Exception:
        return None


def object_bool(obj, field_name):
    try:
        return bool(getattr(obj, field_name))
    except Exception:
        return False


def text_capability(obj, has_field, document_field):
    """Probe text access without changing the CODESYS object."""
    advertised = object_bool(obj, has_field)
    capability = {
        "advertised": advertised,
        "readable": False,
        "writable": False,
        "error": None,
    }
    if not advertised:
        return capability
    try:
        document = getattr(obj, document_field)
        # Accessing .text is the same read surface used by the ST/data handlers;
        # the value is deliberately not returned in the tree response.
        to_text(document.text)
        capability["readable"] = True
        capability["writable"] = callable(getattr(document, "replace", None))
    except Exception as ex:
        capability["error"] = to_text(ex)
    return capability


def text_list_marker_capability(obj):
    """Expose ScriptTextListMarker evidence without reading source text."""
    capability = {
        "available": False,
        "isTextList": None,
        "error": None,
    }
    try:
        raw = getattr(obj, "is_textlist")
    except AttributeError:
        return capability
    except Exception as ex:
        capability["error"] = to_text(ex)
        return capability
    if raw is None:
        capability["error"] = "is_textlist returned no Boolean value"
        return capability
    text = (to_text(raw) or "").strip().lower()
    if raw is True or text == "true":
        value = True
    elif raw is False or text == "false":
        value = False
    else:
        capability["error"] = "is_textlist returned a non-Boolean value"
        return capability
    capability["available"] = True
    capability["isTextList"] = value
    return capability


def is_device(obj):
    try:
        return bool(obj.is_device)
    except Exception:
        return object_name(obj) == "Device"


def add_truncation_reason(truncation, reason):
    if reason not in truncation["reasons"]:
        truncation["reasons"].append(reason)


def read_node(
    obj,
    parent_path,
    depth,
    max_depth,
    max_nodes,
    counter,
    truncation,
):
    if counter[0] >= max_nodes:
        add_truncation_reason(truncation, "max_nodes")
        return None
    name = object_name(obj)
    path_parts = parent_path + [name]
    counter[0] += 1
    node = {
        "name": name,
        "path": ".".join(part for part in path_parts if part),
        "type": object_field(obj, "type"),
        "guid": object_field(obj, "guid"),
        "hasTextualDeclaration": object_bool(obj, "has_textual_declaration"),
        "hasTextualImplementation": object_bool(obj, "has_textual_implementation"),
        "textCapabilities": {
            "declaration": text_capability(
                obj, "has_textual_declaration", "textual_declaration"
            ),
            "implementation": text_capability(
                obj, "has_textual_implementation", "textual_implementation"
            ),
        },
        "textListMarker": text_list_marker_capability(obj),
        "children": [],
    }
    try:
        children = list(obj.get_children(False))
    except Exception as ex:
        node["childrenError"] = to_text(ex)
        return node
    if depth >= max_depth:
        if children:
            node["truncated"] = "max_depth"
            add_truncation_reason(truncation, "max_depth")
        return node
    for child in children:
        if counter[0] >= max_nodes:
            node["truncated"] = "max_nodes"
            add_truncation_reason(truncation, "max_nodes")
            break
        child_node = read_node(
            child,
            path_parts,
            depth + 1,
            max_depth,
            max_nodes,
            counter,
            truncation,
        )
        if child_node is not None:
            node["children"].append(child_node)
    return node


def run(project, args):
    max_depth = int(args.get("maxDepth", 8))
    max_nodes = int(args.get("maxNodes", 1000))
    if max_depth < 1 or max_depth > 32:
        raise ValueError("maxDepth must be between 1 and 32")
    if max_nodes < 1 or max_nodes > 10000:
        raise ValueError("maxNodes must be between 1 and 10000")

    project_name = os.path.basename(to_text(project.path))
    top_level = list(project.get_children(False))
    devices = [obj for obj in top_level if is_device(obj)]
    if not devices:
        raise ValueError("The current project has no top-level Device object")
    counter = [0]
    truncation = {"reasons": []}
    trees = []
    for device in devices:
        if counter[0] >= max_nodes:
            add_truncation_reason(truncation, "max_nodes")
            break
        tree = read_node(
            device,
            [project_name],
            0,
            max_depth,
            max_nodes,
            counter,
            truncation,
        )
        if tree is not None:
            trees.append(tree)
    active_application = None
    try:
        active_application = object_name(project.active_application)
    except Exception:
        pass
    return {
        "projectPath": to_text(project.path),
        "projectDirty": bool(project.dirty),
        "activeApplication": active_application,
        "topLevelDeviceCount": len(devices),
        "returnedTopLevelDeviceCount": len(trees),
        "omittedTopLevelDeviceCount": len(devices) - len(trees),
        "maxDepth": max_depth,
        "maxNodes": max_nodes,
        "returnedNodeCount": counter[0],
        "truncated": bool(truncation["reasons"]),
        "truncationReasons": truncation["reasons"],
        "devices": trees,
    }
