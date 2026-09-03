# -*- coding: utf-8 -*-
"""Shared, IronPython-compatible helpers for offline DUT and GVL operations."""

import hashlib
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


st_common = load_source(
    "codesys_bridge_st_common_for_data",
    os.path.join(HERE, "st_common.py"),
)

try:
    from scriptengine import DutType
except Exception:
    DutType = None


SUPPORTED_TYPES = ("STRUCTURE", "ENUMERATION", "ALIAS", "UNION", "GVL")
DUT_TYPES = ("STRUCTURE", "ENUMERATION", "ALIAS", "UNION")
DUT_TYPE_GUID = "2db5746d-d284-4425-9f7f-2663a34b0ebc"
GVL_TYPE_GUID = "ffbfa93a-b94d-45fc-a329-229860183b1d"
PERSISTENT_VARIABLE_LIST_TYPE_GUID = "261bd6e6-249c-4232-bb6f-84c2fbeef430"
DUT_TYPE_MEMBERS = {
    "STRUCTURE": "Structure",
    "ENUMERATION": "Enumeration",
    "ALIAS": "Alias",
    "UNION": "Union",
}
DUT_TYPE_VALUES = {
    "STRUCTURE": 1,
    "ENUMERATION": 2,
    "ALIAS": 3,
    "UNION": 4,
}
DUT_ENUMERATION_WITH_TEXT_LIST_VALUE = 5
TYPE_ALIASES = {
    "STRUCT": "STRUCTURE",
    "ENUM": "ENUMERATION",
    "DUT_STRUCTURE": "STRUCTURE",
    "DUT_ENUMERATION": "ENUMERATION",
    "DUT_ALIAS": "ALIAS",
    "DUT_UNION": "UNION",
    "GLOBAL_VARIABLE_LIST": "GVL",
}
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DataSourceReadError(ValueError):
    code = "source_read_failed"


to_text = st_common.to_text
object_name = st_common.object_name
object_field = st_common.object_field
children = st_common.children
canonical_text = st_common.canonical_text
guid_key = st_common.guid_key
relative_rows = st_common.relative_rows


def normalize_type(value):
    value = (to_text(value) or "").strip().upper().replace(" ", "_")
    return TYPE_ALIASES.get(value, value)


def type_guid(obj):
    # ScriptObject.type is the documented object-factory identity.  Similar
    # attributes exposed by a customization are evidence only and never grant
    # a data write capability.
    raw_type = object_field(obj, "type")
    return guid_key(raw_type) if raw_type else None


def _type_guid_evidence(obj):
    official = type_guid(obj)
    auxiliary = []
    for name in ("type_guid", "typeGuid", "typeguid"):
        value = object_field(obj, name)
        if value:
            candidate = guid_key(value)
            if candidate not in auxiliary:
                auxiliary.append(candidate)
    conflicts = [value for value in auxiliary if value != official]
    return {
        "typeGuid": official,
        "auxiliaryTypeGuids": auxiliary,
        "typeGuidConflict": bool(conflicts),
    }


def _mask_non_code(value):
    """Mask comments, strings, and pragmas while retaining line boundaries."""
    source = canonical_text(value)
    result = []
    index = 0
    length = len(source)
    block_depth = 0
    quote = None
    pragma = False
    while index < length:
        char = source[index]
        nxt = source[index + 1] if index + 1 < length else ""
        if block_depth:
            if char == "(" and nxt == "*":
                block_depth += 1
                result.extend((" ", " "))
                index += 2
                continue
            if char == "*" and nxt == ")":
                block_depth -= 1
                result.extend((" ", " "))
                index += 2
                continue
            result.append("\n" if char == "\n" else " ")
            index += 1
            continue
        if quote:
            if char == "$" and index + 1 < length:
                result.extend((" ", "\n" if nxt == "\n" else " "))
                index += 2
                continue
            if char == quote:
                quote = None
            result.append("\n" if char == "\n" else " ")
            index += 1
            continue
        if pragma:
            if char == "}":
                pragma = False
            result.append("\n" if char == "\n" else " ")
            index += 1
            continue
        if char == "/" and nxt == "/":
            while index < length and source[index] != "\n":
                result.append(" ")
                index += 1
            continue
        if char == "(" and nxt == "*":
            block_depth = 1
            result.extend((" ", " "))
            index += 2
            continue
        if char in ("'", '"'):
            quote = char
            result.append(" ")
            index += 1
            continue
        if char == "{":
            pragma = True
            result.append(" ")
            index += 1
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _lexically_closed(value):
    source = canonical_text(value)
    index = 0
    block_depth = 0
    quote = None
    pragma = False
    while index < len(source):
        char = source[index]
        nxt = source[index + 1] if index + 1 < len(source) else ""
        if block_depth:
            if char == "(" and nxt == "*":
                block_depth += 1
                index += 2
                continue
            if char == "*" and nxt == ")":
                block_depth -= 1
                index += 2
                continue
            index += 1
            continue
        if quote:
            if char == "$" and index + 1 < len(source):
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue
        if pragma:
            if char == "}":
                pragma = False
            index += 1
            continue
        if char == "/" and nxt == "/":
            index += 2
            while index < len(source) and source[index] != "\n":
                index += 1
            continue
        if char == "(" and nxt == "*":
            block_depth = 1
            index += 2
            continue
        if char in ("'", '"'):
            quote = char
            index += 1
            continue
        if char == "{":
            pragma = True
            index += 1
            continue
        index += 1
    return block_depth == 0 and quote is None and not pragma


def _parse_explicit_dut_value(raw):
    text = (to_text(raw) or "").strip()
    lowered = text.lower()
    # bool is an int subclass in CPython and maps similarly in IronPython;
    # accepting it as DutType.Structure would incorrectly grant capability.
    if raw is True or raw is False or lowered in ("true", "false"):
        return "INVALID_BOOLEAN_DUT_SUBTYPE"
    compact = text.upper().replace("_", "").replace(" ", "")
    if "ENUMERATIONWITHTEXTLIST" in compact:
        return "ENUMERATION_WITH_TEXT_LIST"
    for kind, member in DUT_TYPE_MEMBERS.items():
        if compact == member.upper() or compact.endswith("." + member.upper()):
            return kind
    try:
        numeric = int(raw)
    except Exception:
        numeric = None
    if numeric == DUT_ENUMERATION_WITH_TEXT_LIST_VALUE:
        return "ENUMERATION_WITH_TEXT_LIST"
    for kind, value in DUT_TYPE_VALUES.items():
        if numeric == value:
            return kind
    return "UNSUPPORTED_DUT" if text else None


def _explicit_dut_type_info(obj):
    """Collect optional subtype signals without using them as write grants."""
    candidates = []
    errors = []
    # These two spellings are retained only as consistency/rejection evidence.
    # Undocumented data_type/dataType lookalikes are deliberately ignored.
    for field in ("dut_type", "dutType"):
        try:
            raw = getattr(obj, field)
        except AttributeError:
            continue
        except Exception as ex:
            errors.append("%s: %s" % (
                field,
                to_text(ex) or ex.__class__.__name__,
            ))
            continue
        parsed = _parse_explicit_dut_value(raw)
        if parsed is not None:
            candidates.append(parsed)
    unique = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    value = unique[0] if len(unique) == 1 and not errors else None
    if len(unique) > 1:
        errors.append("conflicting explicit DutType values")
    return {
        "available": bool(candidates or errors),
        "value": value,
        "candidates": unique,
        "error": "; ".join(errors) if errors else None,
    }


def _explicit_dut_type(obj):
    return _explicit_dut_type_info(obj)["value"]


def _text_list_marker(obj):
    """Read the CODESYS ScriptTextListMarker without guessing its value.

    ScriptTextListMarker.is_textlist is available in CODESYS 3.5.11 and
    later.  Only a readable Boolean value is evidence; a missing property,
    ``None``, an unexpected value, or an accessor failure all remain unknown.
    """
    result = {
        "textListMarkerAvailable": False,
        "isTextList": None,
        "textListMarkerError": None,
    }
    try:
        raw = getattr(obj, "is_textlist")
    except AttributeError:
        return result
    except Exception as ex:
        result["textListMarkerError"] = to_text(ex) or ex.__class__.__name__
        return result
    if raw is None:
        result["textListMarkerError"] = "is_textlist returned no Boolean value"
        return result
    text = (to_text(raw) or "").strip().lower()
    if raw is True or text == "true":
        value = True
    elif raw is False or text == "false":
        value = False
    else:
        result["textListMarkerError"] = (
            "is_textlist returned a non-Boolean value"
        )
        return result
    result["textListMarkerAvailable"] = True
    result["isTextList"] = value
    return result


def _declaration_kind(declaration, expected_name=None):
    if not _lexically_closed(declaration):
        return None
    masked = _mask_non_code(declaration)
    type_matches = list(re.finditer(
        r"\bTYPE\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*",
        masked,
        re.IGNORECASE,
    ))
    if re.search(r"\bVAR_GLOBAL\b", masked, re.IGNORECASE):
        if type_matches:
            return None
        return "GVL"
    if len(type_matches) != 1:
        return None
    match = type_matches[0]
    if masked[:match.start()].strip():
        return None
    if expected_name and match.group(1).lower() != (
        to_text(expected_name) or ""
    ).lower():
        return None
    if len(re.findall(r"\bEND_TYPE\b", masked, re.IGNORECASE)) != 1:
        return None
    tail = masked[match.end():].strip()
    end_match = re.search(
        r"\bEND_TYPE\b\s*;?\s*$", tail, re.IGNORECASE
    )
    if not end_match:
        return None
    body = tail[:end_match.start()].strip()
    structure = re.match(
        r"^STRUCT\b(.*)\bEND_STRUCT\b\s*;?\s*$",
        body,
        re.IGNORECASE | re.DOTALL,
    )
    if structure:
        if not structure.group(1).strip():
            return None
        if len(re.findall(r"\bSTRUCT\b", body, re.IGNORECASE)) != 1:
            return None
        if len(re.findall(r"\bEND_STRUCT\b", body, re.IGNORECASE)) != 1:
            return None
        return "STRUCTURE"
    union = re.match(
        r"^UNION\b(.*)\bEND_UNION\b\s*;?\s*$",
        body,
        re.IGNORECASE | re.DOTALL,
    )
    if union:
        if not union.group(1).strip():
            return None
        if len(re.findall(r"\bUNION\b", body, re.IGNORECASE)) != 1:
            return None
        if len(re.findall(r"\bEND_UNION\b", body, re.IGNORECASE)) != 1:
            return None
        return "UNION"
    enum_body = body[:-1].strip() if body.endswith(";") else body
    if enum_body.startswith("(") and enum_body.endswith(")"):
        depth = 0
        closing = None
        for index, character in enumerate(enum_body):
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth < 0:
                    return None
                if depth == 0:
                    closing = index
                    break
        if closing == len(enum_body) - 1 and enum_body[1:closing].strip():
            return "ENUMERATION"
        return None
    # Alias is not a catch-all: require one non-empty type expression and its
    # terminating semicolon, with no structural delimiters.
    if body.endswith(";"):
        expression = body[:-1].strip()
        if expression and not re.search(
            r"\b(?:STRUCT|UNION|END_STRUCT|END_UNION|TYPE|END_TYPE)\b",
            expression,
            re.IGNORECASE,
        ):
            return "ALIAS"
    return None


_CURRENT_CREATE_TOKEN = object()


def _classify_type(
    obj,
    declaration=None,
    current_create_kind=None,
    current_create_token=None,
):
    """Return readable classification and independent write authorization."""
    type_evidence = _type_guid_evidence(obj)
    guid = type_evidence["typeGuid"]
    explicit_info = (
        _explicit_dut_type_info(obj)
        if guid == DUT_TYPE_GUID
        else {
            "available": False,
            "value": None,
            "candidates": [],
            "error": None,
        }
    )
    marker = (
        _text_list_marker(obj)
        if guid == DUT_TYPE_GUID
        else {
            "textListMarkerAvailable": False,
            "isTextList": None,
            "textListMarkerError": None,
        }
    )
    if declaration is None and guid in (
        DUT_TYPE_GUID,
        GVL_TYPE_GUID,
        PERSISTENT_VARIABLE_LIST_TYPE_GUID,
    ):
        declaration = read_declaration(obj)
    declaration_kind = (
        _declaration_kind(declaration, object_name(obj))
        if declaration is not None and guid == DUT_TYPE_GUID
        else _declaration_kind(declaration)
        if declaration is not None
        else None
    )
    result = {
        "typeGuid": guid,
        "auxiliaryTypeGuids": type_evidence["auxiliaryTypeGuids"],
        "typeGuidConflict": type_evidence["typeGuidConflict"],
        "explicitSubtypeAvailable": explicit_info["available"],
        "explicitSubtype": explicit_info["value"],
        "explicitSubtypeCandidates": explicit_info["candidates"],
        "explicitSubtypeError": explicit_info["error"],
        "textListMarkerAvailable": marker["textListMarkerAvailable"],
        "isTextList": marker["isTextList"],
        "textListMarkerError": marker["textListMarkerError"],
        "declarationKind": declaration_kind,
        "classificationSource": "unsupported_type_guid",
        "writeAuthorized": False,
        "writeAuthorizationScope": None,
        "rejectionCode": "UNSUPPORTED_TYPE_GUID",
        "classificationConflicts": [],
        "objectType": None,
    }
    if type_evidence["typeGuidConflict"]:
        result["classificationSource"] = "conflicting_type_guid_signals"
        result["rejectionCode"] = "TYPE_GUID_CONFLICT"
        result["classificationConflicts"].append("type_guid_conflict")
        return result
    if guid == PERSISTENT_VARIABLE_LIST_TYPE_GUID:
        result["objectType"] = "PERSISTENT_VARIABLE_LIST"
        result["classificationSource"] = "codesys_type_guid"
        result["rejectionCode"] = "PERSISTENT_VARIABLE_LIST_UNSUPPORTED"
        return result
    if guid == GVL_TYPE_GUID:
        result["objectType"] = "GVL"
        result["classificationSource"] = "codesys_type_guid"
        if declaration_kind == "GVL":
            result["writeAuthorized"] = True
            result["writeAuthorizationScope"] = "object"
            result["rejectionCode"] = None
        else:
            result["rejectionCode"] = "GVL_DECLARATION_MISMATCH"
            result["classificationConflicts"].append(
                "gvl_type_guid_declaration_mismatch"
            )
        return result
    if guid != DUT_TYPE_GUID:
        return result

    result["objectType"] = declaration_kind or "DUT"
    if marker["textListMarkerAvailable"] and marker["isTextList"]:
        result["objectType"] = "ENUMERATION_WITH_TEXT_LIST"
        result["classificationSource"] = "codesys_text_list_marker"
        result["rejectionCode"] = "ENUMERATION_WITH_TEXT_LIST_UNSUPPORTED"
        if declaration_kind != "ENUMERATION":
            result["classificationConflicts"].append(
                "text_list_marker_declaration_mismatch"
            )
        if explicit_info["value"] not in (
            None,
            "ENUMERATION_WITH_TEXT_LIST",
        ):
            result["classificationConflicts"].append(
                "text_list_marker_explicit_subtype_mismatch"
            )
        return result

    invalid_explicit = [
        value for value in explicit_info["candidates"]
        if value in ("INVALID_BOOLEAN_DUT_SUBTYPE", "UNSUPPORTED_DUT")
    ]
    if explicit_info["error"] or invalid_explicit:
        result["classificationSource"] = "invalid_explicit_dut_signals"
        result["rejectionCode"] = "DUT_SUBTYPE_SIGNAL_INVALID"
        result["classificationConflicts"].append(
            "explicit_subtype_signal_invalid"
        )
        return result

    explicit = explicit_info["value"]
    if explicit == "ENUMERATION_WITH_TEXT_LIST":
        result["objectType"] = "ENUMERATION_WITH_TEXT_LIST"
        result["classificationSource"] = "explicit_text_list_subtype_rejection"
        result["rejectionCode"] = "ENUMERATION_WITH_TEXT_LIST_UNSUPPORTED"
        if declaration_kind != "ENUMERATION":
            result["classificationConflicts"].append(
                "text_list_subtype_declaration_mismatch"
            )
        if marker["textListMarkerAvailable"] and not marker["isTextList"]:
            result["classificationConflicts"].append(
                "text_list_subtype_marker_false"
            )
        return result
    if explicit in DUT_TYPES and explicit != declaration_kind:
        result["classificationSource"] = "conflicting_dut_signals"
        result["rejectionCode"] = "DUT_SUBTYPE_MISMATCH"
        result["classificationConflicts"].append(
            "explicit_subtype_declaration_mismatch"
        )
        return result

    if declaration_kind in ("STRUCTURE", "UNION", "ALIAS"):
        result["classificationSource"] = (
            "codesys_type_guid_and_declaration_shape"
        )
        result["writeAuthorized"] = True
        result["writeAuthorizationScope"] = "object"
        result["rejectionCode"] = None
        return result
    if declaration_kind == "ENUMERATION":
        result["classificationSource"] = "codesys_type_guid_enum_candidate"
        result["rejectionCode"] = "DUT_SUBTYPE_UNKNOWN"
        if (
            current_create_token is _CURRENT_CREATE_TOKEN
            and current_create_kind == "ENUMERATION"
            and explicit in (None, "ENUMERATION")
            and not marker.get("textListMarkerError")
        ):
            result["classificationSource"] = "current_create_dut_transaction"
            result["writeAuthorized"] = True
            result["writeAuthorizationScope"] = "current_create_transaction"
            result["rejectionCode"] = None
        return result
    result["classificationSource"] = "codesys_type_guid_ambiguous_declaration"
    result["rejectionCode"] = "DUT_DECLARATION_AMBIGUOUS"
    return result


def classify_type(obj, declaration=None):
    return _classify_type(obj, declaration)


def classify_current_create(obj, declaration, kind):
    return _classify_type(
        obj,
        declaration,
        normalize_type(kind),
        _CURRENT_CREATE_TOKEN,
    )


def infer_type(obj):
    return classify_type(obj)["objectType"]


def content_hash(declaration):
    return hashlib.sha256(canonical_text(declaration).encode("utf-8")).hexdigest()


def _risk(code, message):
    return {"code": code, "severity": "warning", "message": message}


def risks_for(kind, declaration):
    masked = _mask_non_code(declaration)
    risks = []
    if kind == "ENUMERATION":
        risks.append(_risk(
            "enum_numeric_contract",
            "Changing enum values or order can affect recipes, communication contracts, and persisted data.",
        ))
    if kind == "GVL":
        for keyword, code, message in (
            ("RETAIN", "gvl_retain", "GVL contains RETAIN data whose layout or meaning may persist."),
            ("PERSISTENT", "gvl_persistent", "GVL contains PERSISTENT data whose layout or meaning may persist."),
            ("CONSTANT", "gvl_constant", "GVL contains CONSTANT declarations that may affect compile-time consumers."),
        ):
            if re.search(r"\b%s\b" % keyword, masked, re.IGNORECASE):
                risks.append(_risk(code, message))
    return risks


def _gvl_variable_names(declaration):
    masked = _mask_non_code(declaration)
    names = []
    blocks = re.findall(
        r"\bVAR_GLOBAL\b(.*?)\bEND_VAR\b",
        masked,
        re.IGNORECASE | re.DOTALL,
    )
    for block in blocks:
        block = re.sub(
            r"^\s*(?:(?:RETAIN|PERSISTENT|CONSTANT)\b\s*)+",
            "",
            block,
            flags=re.IGNORECASE,
        )
        for statement in block.split(";"):
            match = re.match(
                r"\s*([A-Za-z_][A-Za-z0-9_]*(?:\s*,\s*[A-Za-z_][A-Za-z0-9_]*)*)\s*(?:AT\s+[^:]+)?\s*:",
                statement,
                re.IGNORECASE | re.DOTALL,
            )
            if match:
                names.extend([part.strip() for part in match.group(1).split(",")])
    return names


def validate_declaration(kind, name, declaration):
    kind = normalize_type(kind)
    declaration = to_text(declaration) or ""
    actual = _declaration_kind(declaration)
    if actual != kind:
        raise ValueError(
            "Data declaration type mismatch: expected %s but found %s"
            % (kind, actual or "unsupported")
        )
    if kind in DUT_TYPES:
        match = re.search(
            r"\bTYPE\s+([A-Za-z_][A-Za-z0-9_]*)\s*:",
            _mask_non_code(declaration),
            re.IGNORECASE,
        )
        if not match or match.group(1).lower() != (to_text(name) or "").lower():
            raise ValueError("DUT declaration name must match the object name")
    if kind == "GVL":
        masked = _mask_non_code(declaration)
        if re.search(r"\bAT\s*%", masked, re.IGNORECASE):
            raise ValueError("GVL declarations using AT % absolute addressing are not supported")
        seen = {}
        for variable in _gvl_variable_names(declaration):
            key = variable.lower()
            if key in seen:
                raise ValueError(
                    "GVL variable name is duplicated case-insensitively: %s and %s"
                    % (seen[key], variable)
                )
            seen[key] = variable
    return declaration


def read_declaration(obj):
    try:
        return st_common.read_document(obj, "textual_declaration")
    except Exception as ex:
        message = to_text(ex) or ex.__class__.__name__
        error = DataSourceReadError("source_read_failed: %s" % message)
        error.originalError = message
        raise error


def replace_declaration(obj, declaration):
    if not st_common.has_text(obj, "textual_declaration"):
        raise ValueError("Object does not expose textual_declaration")
    document = getattr(obj, "textual_declaration")
    text = to_text(declaration) or ""
    try:
        document.replace(new_text=text)
    except TypeError:
        document.replace(text)


def _raise_write_rejection(classification):
    code = classification.get("rejectionCode")
    if code == "ENUMERATION_WITH_TEXT_LIST_UNSUPPORTED":
        raise ValueError("EnumerationWithTextList is not supported for writes")
    if code == "PERSISTENT_VARIABLE_LIST_UNSUPPORTED":
        raise ValueError("PersistentVariableList is not supported")
    if code == "DUT_SUBTYPE_UNKNOWN":
        raise ValueError(
            "DUT subtype is unavailable; data writes fail closed"
        )
    if code in (
        "DUT_SUBTYPE_MISMATCH",
        "DUT_SUBTYPE_SIGNAL_INVALID",
        "TYPE_GUID_CONFLICT",
    ):
        raise ValueError(
            "DUT classification signals conflict; data writes fail closed"
        )
    raise ValueError(
        "Object is not authorized for data writes: %s"
        % (code or "unsupported")
    )


def describe(obj, parts, require_write=False, current_create_kind=None):
    declaration = read_declaration(obj)
    if current_create_kind is None:
        classification = classify_type(obj, declaration)
    else:
        classification = classify_current_create(
            obj, declaration, current_create_kind
        )
    kind = classification["objectType"]
    if kind == "PERSISTENT_VARIABLE_LIST":
        raise ValueError("PersistentVariableList is not supported")
    if classification.get("typeGuid") not in (DUT_TYPE_GUID, GVL_TYPE_GUID):
        raise ValueError("Object type is not readable as a DUT/GVL data object")
    if require_write and not classification["writeAuthorized"]:
        _raise_write_rejection(classification)
    result = {
        "guid": object_field(obj, "guid"),
        "path": ".".join(parts),
        "name": object_name(obj),
        "objectType": kind,
        "parentPath": ".".join(parts[:-1]) if len(parts) > 1 else None,
        "declaration": declaration,
        "contentHash": content_hash(declaration),
        "risks": risks_for(kind, declaration),
    }
    for field in (
        "typeGuid",
        "explicitSubtypeAvailable",
        "explicitSubtype",
        "textListMarkerAvailable",
        "isTextList",
        "textListMarkerError",
        "declarationKind",
        "classificationSource",
        "writeAuthorized",
        "writeAuthorizationScope",
        "rejectionCode",
        "classificationConflicts",
        "auxiliaryTypeGuids",
        "typeGuidConflict",
        "explicitSubtypeCandidates",
        "explicitSubtypeError",
    ):
        result[field] = classification[field]
    return result


def find_object(project, path=None, guid=None, supported_only=False, expected_type=None):
    application, rows = relative_rows(project)
    path = to_text(path)
    guid = to_text(guid)
    if not path and not guid:
        raise ValueError("One of guid or path is required")
    path_matches = []
    guid_matches = []
    for obj, parts in rows:
        if path and ".".join(parts) == path:
            path_matches.append((obj, parts))
        if guid and guid_key(object_field(obj, "guid")) == guid_key(guid):
            guid_matches.append((obj, parts))
    if path and len(path_matches) > 1:
        raise ValueError("Data object path is ambiguous: %s matches %s objects" % (path, len(path_matches)))
    if guid and len(guid_matches) > 1:
        raise ValueError("Data object GUID is ambiguous: %s matches %s objects" % (guid, len(guid_matches)))
    if path and guid:
        if len(path_matches) != 1 or len(guid_matches) != 1:
            raise ValueError("Data object selector mismatch: guid and path must identify the same object")
        path_obj, _ = path_matches[0]
        guid_obj, guid_parts = guid_matches[0]
        if path_obj is not guid_obj and guid_key(object_field(path_obj, "guid")) != guid_key(object_field(guid_obj, "guid")):
            raise ValueError("Data object selector mismatch: guid and path identify different objects")
        obj, parts = guid_obj, guid_parts
    else:
        matches = guid_matches if guid else path_matches
        if not matches:
            raise ValueError("Data object not found")
        obj, parts = matches[0]
    classification = classify_type(obj)
    actual = classification["objectType"]
    if supported_only and not classification["writeAuthorized"]:
        _raise_write_rejection(classification)
    if expected_type:
        expected = normalize_type(expected_type)
        if expected not in SUPPORTED_TYPES:
            raise ValueError("Unsupported objectType: %s" % expected)
        if actual != expected:
            raise ValueError("Object type mismatch: expected %s but found %s" % (expected, actual or "unsupported"))
    return application, obj, parts


def validate_name(name):
    name = to_text(name) or ""
    if not IDENTIFIER_RE.match(name):
        raise ValueError("Invalid IEC identifier: %s" % name)
    return name


def default_declaration(kind, name, base_type=None):
    if kind == "STRUCTURE":
        return "TYPE %s :\nSTRUCT\n    CodexReserved : BOOL;\nEND_STRUCT\nEND_TYPE" % name
    if kind == "ENUMERATION":
        return "TYPE %s :\n(\n    CodexUndefined := 0\n);\nEND_TYPE" % name
    if kind == "ALIAS":
        return "TYPE %s : %s;\nEND_TYPE" % (name, base_type)
    if kind == "UNION":
        return "TYPE %s :\nUNION\n    CodexReserved : BOOL;\nEND_UNION\nEND_TYPE" % name
    if kind == "GVL":
        return "VAR_GLOBAL\nEND_VAR"
    raise ValueError("Unsupported objectType: %s" % kind)


def _dut_type_value(kind):
    if DutType is not None:
        try:
            return getattr(DutType, DUT_TYPE_MEMBERS[kind])
        except Exception:
            raise ValueError("CODESYS DutType does not expose %s" % DUT_TYPE_MEMBERS[kind])
    return DUT_TYPE_VALUES[kind]


def _strict_child_guid_snapshot(parent):
    try:
        direct_children = list(parent.get_children(False))
    except Exception as ex:
        raise RuntimeError(
            "child_snapshot_failed: %s" % (to_text(ex) or ex.__class__.__name__)
        )
    snapshot = {}
    for child in direct_children:
        key = guid_key(object_field(child, "guid"))
        if not key:
            raise RuntimeError(
                "child_snapshot_failed: child %s does not expose a GUID"
                % (object_name(child) or "<unnamed>")
            )
        if key in snapshot:
            raise RuntimeError(
                "child_snapshot_failed: duplicate child GUID %s" % key
            )
        snapshot[key] = child
    return snapshot


def _creation_delta(before, after):
    missing = [key for key in before if key not in after]
    added = [key for key in after if key not in before]
    return missing, added


def _rollback_partial_creation(parent, before, requested_name):
    try:
        after = _strict_child_guid_snapshot(parent)
        missing, added = _creation_delta(before, after)
        if missing:
            return False, (
                "creation rollback cannot restore pre-existing child GUID(s): %s"
                % ", ".join(sorted(missing))
            )
        if not added:
            return True, None
        if len(added) != 1:
            return False, (
                "creation rollback found %d new child GUIDs and cannot prove which one belongs to this request"
                % len(added)
            )
        candidate = after[added[0]]
        if (object_name(candidate) or "").lower() != requested_name.lower():
            return False, (
                "creation rollback found one new GUID but its name does not match the requested object"
            )
        candidate.remove()
        final = _strict_child_guid_snapshot(parent)
        if set(final.keys()) != set(before.keys()):
            return False, "creation rollback GUID snapshot does not match the pre-create baseline"
        return True, None
    except Exception as ex:
        return False, to_text(ex) or ex.__class__.__name__


def _with_creation_rollback(ex, rolled_back, rollback_error):
    try:
        ex.rolledBack = bool(rolled_back)
        ex.rollbackError = rollback_error
        return ex
    except Exception:
        wrapped = ValueError(to_text(ex))
        wrapped.rolledBack = bool(rolled_back)
        wrapped.rollbackError = rollback_error
        wrapped.originalError = to_text(ex)
        return wrapped


def create_object(project, parent_path, parent_guid, name, kind, base_type=None):
    kind = normalize_type(kind)
    if kind not in SUPPORTED_TYPES:
        raise ValueError("Unsupported objectType: %s" % kind)
    name = validate_name(name)
    application, parent, parent_parts = find_object(project, parent_path, parent_guid, False)
    if parent is not application:
        raise ValueError("Data objects must be created under the active Application")
    before = _strict_child_guid_snapshot(parent)
    matches = [
        child for child in before.values()
        if (object_name(child) or "").lower() == name.lower()
    ]
    if len(matches) > 1:
        raise ValueError("More than one child named %s exists" % name)
    if matches:
        return matches[0], parent_parts + [object_name(matches[0])], False
    if kind == "GVL":
        creator = getattr(parent, "create_gvl", None)
        if not callable(creator):
            raise ValueError("CODESYS version does not expose create_gvl")
    else:
        creator = getattr(parent, "create_dut", None)
        if not callable(creator):
            raise ValueError("CODESYS version does not expose create_dut")
    try:
        if kind == "GVL":
            obj = creator(name)
        else:
            obj = creator(name, type=_dut_type_value(kind), baseType=base_type)
        after = _strict_child_guid_snapshot(parent)
        missing, added = _creation_delta(before, after)
        if missing:
            raise RuntimeError(
                "CODESYS creation changed pre-existing child GUIDs"
            )
        if len(added) != 1:
            raise RuntimeError(
                "CODESYS creation must expose exactly one new child GUID; found %d"
                % len(added)
            )
        created_guid = added[0]
        if obj is not None:
            returned_guid = guid_key(object_field(obj, "guid"))
            if returned_guid != created_guid:
                raise RuntimeError(
                    "CODESYS creation returned an object that is not the unique new child GUID"
                )
        obj = after[created_guid]
        if (object_name(obj) or "").lower() != name.lower():
            raise RuntimeError(
                "CODESYS creation exposed a new object with an unexpected name"
            )
        return obj, parent_parts + [object_name(obj)], True
    except Exception as ex:
        rolled_back, rollback_error = _rollback_partial_creation(
            parent, before, name
        )
        raise _with_creation_rollback(ex, rolled_back, rollback_error)
