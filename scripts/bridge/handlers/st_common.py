# -*- coding: utf-8 -*-
"""Shared, IronPython-compatible helpers for offline ST object operations."""

import hashlib
import re


SUPPORTED_TYPES = ("PRG", "FUNCTION_BLOCK", "FUNCTION", "METHOD")
TYPE_ALIASES = {
    "PROGRAM": "PRG",
    "POU": "FUNCTION_BLOCK",
    "FUNCTIONBLOCK": "FUNCTION_BLOCK",
}
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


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


def object_field(obj, name):
    try:
        return to_text(getattr(obj, name))
    except Exception:
        return None


def children(obj):
    try:
        return list(obj.get_children(False))
    except Exception:
        return []


def normalize_type(value):
    value = (to_text(value) or "").upper().replace(" ", "_")
    return TYPE_ALIASES.get(value, value)


def infer_type(obj):
    declaration = read_document(obj, "textual_declaration", False) or ""
    source = declaration.lstrip()
    while source:
        if source.startswith("(*"):
            end = source.find("*)", 2)
            if end < 0:
                break
            source = source[end + 2:].lstrip()
            continue
        if source.startswith("//"):
            end = source.find("\n")
            source = source[end + 1:].lstrip() if end >= 0 else ""
            continue
        if source.startswith("{"):
            end = source.find("}", 1)
            if end < 0:
                break
            source = source[end + 1:].lstrip()
            continue
        break
    first = source.split(None, 1)[0].upper() if source else ""
    if first == "PROGRAM":
        return "PRG"
    if first in ("FUNCTION_BLOCK", "FUNCTION", "METHOD"):
        return first
    raw = (object_field(obj, "type") or "").upper().replace(" ", "_")
    if "METHOD" in raw:
        return "METHOD"
    if "FUNCTION_BLOCK" in raw or "FUNCTIONBLOCK" in raw:
        return "FUNCTION_BLOCK"
    if "FUNCTION" in raw:
        return "FUNCTION"
    if "PROGRAM" in raw or raw.endswith("PRG"):
        return "PRG"
    return None


def has_text(obj, attr):
    marker = "has_textual_declaration" if attr == "textual_declaration" else "has_textual_implementation"
    try:
        return bool(getattr(obj, marker))
    except Exception:
        try:
            getattr(obj, attr)
            return True
        except Exception:
            return False


def read_document(obj, attr, required=True):
    if not has_text(obj, attr):
        if required:
            raise ValueError("Object does not expose %s" % attr)
        return None
    document = getattr(obj, attr)
    try:
        value = document.text
        if value is not None:
            return to_text(value)
    except Exception:
        pass
    try:
        value = document.get_text()
        if value is not None:
            return to_text(value)
    except Exception:
        pass
    if required:
        raise ValueError("Cannot read %s" % attr)
    return None


def replace_document(obj, attr, text):
    if not has_text(obj, attr):
        raise ValueError("Object does not expose %s" % attr)
    getattr(obj, attr).replace(to_text(text) or "")


def canonical_text(value):
    return (to_text(value) or "").replace("\r\n", "\n").replace("\r", "\n")


def content_hash(declaration, implementation):
    payload = (
        canonical_text(declaration) + "\x00" + canonical_text(implementation)
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def walk(root):
    rows = []

    def visit(obj, parent_parts):
        name = object_name(obj)
        parts = parent_parts + [name]
        rows.append((obj, parts))
        for child in children(obj):
            visit(child, parts)

    visit(root, [])
    return rows


def relative_rows(project):
    application = project.active_application
    if application is None:
        raise ValueError("The current project has no active application")
    return application, walk(application)


def guid_key(value):
    value = (to_text(value) or "").strip().lower()
    if value.startswith("{") and value.endswith("}"):
        value = value[1:-1]
    return value


def find_object(project, path=None, guid=None, supported_only=False, expected_type=None):
    application, rows = relative_rows(project)
    path = to_text(path)
    guid = to_text(guid)
    if not guid and not path:
        raise ValueError("One of guid or path is required")

    path_matches = []
    guid_matches = []
    for obj, parts in rows:
        row_path = ".".join(parts)
        if path and row_path == path:
            path_matches.append((obj, parts))
        if guid and guid_key(object_field(obj, "guid")) == guid_key(guid):
            guid_matches.append((obj, parts))

    if path and len(path_matches) > 1:
        raise ValueError(
            "ST object path is ambiguous: %s matches %s objects" % (path, len(path_matches))
        )
    if guid and len(guid_matches) > 1:
        raise ValueError(
            "ST object GUID is ambiguous: %s matches %s objects" % (guid, len(guid_matches))
        )

    if path and guid:
        if len(path_matches) != 1 or len(guid_matches) != 1:
            raise ValueError("ST object selector mismatch: guid and path must identify the same object")
        path_obj, path_parts = path_matches[0]
        guid_obj, guid_parts = guid_matches[0]
        if path_obj is not guid_obj and guid_key(object_field(path_obj, "guid")) != guid_key(
            object_field(guid_obj, "guid")
        ):
            raise ValueError("ST object selector mismatch: guid and path identify different objects")
        obj, parts = guid_obj, guid_parts
    else:
        matches = guid_matches if guid else path_matches
        if not matches:
            raise ValueError("ST object not found")
        obj, parts = matches[0]

    actual_type = infer_type(obj)
    if supported_only and actual_type not in SUPPORTED_TYPES:
        raise ValueError("Object type is not supported in v1")
    if expected_type:
        expected_type = normalize_type(expected_type)
        if expected_type not in SUPPORTED_TYPES:
            raise ValueError("Unsupported objectType: %s" % expected_type)
        if actual_type != expected_type:
            raise ValueError(
                "Object type mismatch: expected %s but found %s"
                % (expected_type, actual_type or "unsupported")
            )
    return application, obj, parts


def describe(obj, parts):
    declaration = read_document(obj, "textual_declaration")
    implementation = read_document(obj, "textual_implementation")
    return {
        "guid": object_field(obj, "guid"),
        "path": ".".join(parts),
        "name": object_name(obj),
        "objectType": infer_type(obj),
        "parentPath": ".".join(parts[:-1]) if len(parts) > 1 else None,
        "declaration": declaration,
        "implementation": implementation,
        "contentHash": content_hash(declaration, implementation),
        "hasTextualDeclaration": has_text(obj, "textual_declaration"),
        "hasTextualImplementation": has_text(obj, "textual_implementation"),
    }


def validate_name(name):
    name = to_text(name) or ""
    if not IDENTIFIER_RE.match(name):
        raise ValueError("Invalid IEC identifier: %s" % name)
    return name


def default_declaration(kind, name, return_type=None):
    if kind == "PRG":
        return "PROGRAM %s\nVAR\nEND_VAR" % name
    if kind == "FUNCTION_BLOCK":
        return "FUNCTION_BLOCK %s\nVAR\nEND_VAR" % name
    if kind == "FUNCTION":
        if not return_type:
            raise ValueError("returnType is required for FUNCTION")
        return "FUNCTION %s : %s\nVAR_INPUT\nEND_VAR" % (name, return_type)
    if kind == "METHOD":
        suffix = " : %s" % return_type if return_type else ""
        return "METHOD %s%s\nVAR_INPUT\nEND_VAR" % (name, suffix)
    raise ValueError("Unsupported objectType: %s" % kind)


def create_object(project, parent_path, parent_guid, name, kind, return_type=None):
    kind = normalize_type(kind)
    if kind not in SUPPORTED_TYPES:
        raise ValueError("Unsupported objectType: %s" % kind)
    name = validate_name(name)
    application, parent, parent_parts = find_object(project, parent_path, parent_guid, False)
    if kind == "METHOD":
        if infer_type(parent) not in ("PRG", "FUNCTION_BLOCK", "FUNCTION"):
            raise ValueError("METHOD parent must be a supported POU")
        if not callable(getattr(parent, "create_method", None)):
            raise ValueError("Parent object cannot contain METHOD objects")
    elif parent is not application:
        raise ValueError("PRG, FUNCTION_BLOCK and FUNCTION must be created under the active Application")
    existing = [
        child for child in children(parent)
        if (object_name(child) or "").lower() == name.lower()
    ]
    if len(existing) > 1:
        raise ValueError("More than one child named %s exists" % name)
    if existing:
        return existing[0], parent_parts + [object_name(existing[0])], False
    if kind == "METHOD":
        creator = getattr(parent, "create_method", None)
        obj = creator(name, return_type) if return_type else creator(name)
    else:
        named_creator = {
            "PRG": "create_program",
            "FUNCTION_BLOCK": "create_function_block",
            "FUNCTION": "create_function",
        }[kind]
        creator = getattr(parent, named_creator, None)
        if creator is not None:
            obj = creator(name, return_type) if kind == "FUNCTION" else creator(name)
        else:
            legacy = getattr(parent, "create_pou", None)
            if legacy is None:
                raise ValueError("CODESYS version does not expose a compatible POU creation API")
            try:
                from scriptengine import PouType
                legacy_type = {
                    "PRG": PouType.Program,
                    "FUNCTION_BLOCK": PouType.FunctionBlock,
                    "FUNCTION": PouType.Function,
                }[kind]
                obj = legacy(name, legacy_type, return_type) if kind == "FUNCTION" else legacy(name, legacy_type)
            except Exception:
                raise ValueError("Legacy create_pou API is unavailable; update CODESYS Scripting")
    return obj, parent_parts + [name], True
