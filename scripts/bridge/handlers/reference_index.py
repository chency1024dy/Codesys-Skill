# -*- coding: utf-8 -*-
"""Conservative, bounded, read-only ST reference and impact index.

This is intentionally a lexical index rather than a CODESYS compiler or a
claim of complete semantic resolution.  Ambiguous, conditional, dynamic, and
unresolved references remain visible and make coverage incomplete.  Keep this
module compatible with IronPython 2.7 because it runs on the IDE thread.
"""

import os
import time

try:
    import imp

    def _load_local(name, filename):
        return imp.load_source(name, os.path.join(os.path.dirname(__file__), filename))
except ImportError:
    import importlib.util

    def _load_local(name, filename):
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(os.path.dirname(__file__), filename)
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


st_common = _load_local("codesys_reference_st_common", "st_common.py")
data_common = _load_local("codesys_reference_data_common", "data_common.py")
st_lexer = _load_local("codesys_reference_st_lexer", "st_lexer.py")


HARD_LIMITS = {
    "maxObjects": 2000,
    "maxSourceBytes": 4 * 1024 * 1024,
    "maxTokens": 500000,
    "maxReferences": 100000,
    "maxDurationMs": 10000,
}
DEFAULT_LIMITS = dict(HARD_LIMITS)
DEFAULT_LIMITS["maxDurationMs"] = 7500

# Internal collection limits are deliberately not request-adjustable.  They
# bound structures that can otherwise multiply the public reference limit.
MAX_ISSUES = 2000
MAX_DECLARATIONS = 100000
MAX_CANDIDATES_PER_REFERENCE = 16
MAX_REFERENCE_CANDIDATE_CELLS = 100000

VAR_SECTION_PREFIXES = (
    "VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_TEMP",
    "VAR_GLOBAL", "VAR_EXTERNAL", "VAR_STAT", "VAR_INST",
)
BUILTIN_TYPES = set((
    "BOOL", "BYTE", "WORD", "DWORD", "LWORD", "SINT", "USINT", "INT",
    "UINT", "DINT", "UDINT", "LINT", "ULINT", "REAL", "LREAL", "TIME",
    "LTIME", "DATE", "LDATE", "TIME_OF_DAY", "TOD", "LTOD",
    "DATE_AND_TIME", "DT", "LDT", "STRING", "WSTRING", "CHAR", "WCHAR",
    "ARRAY", "POINTER", "REFERENCE", "REF_TO", "TO", "OF", "ANY",
    "ANY_BIT", "ANY_INT", "ANY_REAL", "ANY_NUM", "ANY_DATE", "ANY_STRING",
))
TYPE_MODIFIERS = set((
    "ARRAY", "POINTER", "REFERENCE", "REF_TO", "CONSTANT", "RETAIN",
    "PERSISTENT", "VOLATILE", "AT", "TO", "OF",
))
TYPE_TARGET_TYPES = set((
    "STRUCTURE", "ENUMERATION", "ALIAS", "UNION", "FUNCTION_BLOCK",
    "INTERFACE",
))
NON_CALL_IDENTIFIERS = set((
    "IF", "ELSIF", "ELSE", "END_IF", "CASE", "OF", "END_CASE", "FOR",
    "TO", "BY", "DO", "END_FOR", "WHILE", "END_WHILE", "REPEAT",
    "UNTIL", "END_REPEAT", "RETURN", "EXIT", "CONTINUE", "NOT", "AND",
    "OR", "XOR", "MOD", "SIZEOF", "BITADR", "TYPEOF", "__ISVALIDREF",
))
DYNAMIC_MARKERS = set((
    "POINTER", "REFERENCE", "REF_TO", "INTERFACE", "__QUERYINTERFACE",
    "__QUERYPOINTER", "ADR", "__SYSTEM", "TYPE_CLASS", "__NEW", "__DELETE",
))
CONDITIONAL_PRAGMA_PREFIXES = (
    "{IF", "{ELSIF", "{ELSE", "{END_IF", "{END IF",
)


class _IndexLimit(Exception):
    def __init__(self, code, message, details=None):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.details = details or {}


def _now():
    return time.time()


def _normalize(value):
    return (st_common.to_text(value) or "").upper()


def _check_deadline(deadline, stage):
    if _now() > deadline:
        raise _IndexLimit(
            "duration_limit_exceeded",
            "The duration limit stopped the index",
            {"stage": stage},
        )


def _limit_value(args, name):
    value = (args or {}).get(name, DEFAULT_LIMITS[name])
    try:
        value = int(value)
    except Exception:
        raise ValueError("%s must be an integer" % name)
    if value <= 0:
        raise ValueError("%s must be greater than zero" % name)
    if value > HARD_LIMITS[name]:
        raise ValueError(
            "%s may only lower the hard limit of %s" % (name, HARD_LIMITS[name])
        )
    return value


def limits_from_args(args):
    return dict((name, _limit_value(args, name)) for name in HARD_LIMITS)


def _add_issue(issues, code, message, **details):
    """Append one bounded issue, reserving the last slot for truncation."""
    if len(issues) >= MAX_ISSUES:
        return False
    if len(issues) == MAX_ISSUES - 1 and code != "issue_limit_exceeded":
        issues.append({
            "code": "issue_limit_exceeded",
            "message": "Additional coverage issues were truncated",
            "limit": MAX_ISSUES,
        })
        return False
    row = {"code": code, "message": message}
    row.update(details)
    issues.append(row)
    return True


# Retain the old local name for callers/tests that inspect the module.
_unique_issue = _add_issue


def _record_limit(issues, error, limits):
    details = dict(error.details)
    if error.code == "duration_limit_exceeded":
        details.setdefault("limitMs", limits["maxDurationMs"])
    _add_issue(issues, error.code, error.message, **details)


def _strict_name(obj):
    value = obj.get_name(False)
    value = st_common.to_text(value)
    if not value:
        raise ValueError("Object has no readable name")
    return value


def _strict_children(obj):
    return list(obj.get_children(False))


def _strict_relative_rows(project, limits, deadline, issues):
    application = project.active_application
    if application is None:
        raise ValueError("The current project has no active application")
    rows = []
    stack = [(application, [])]
    unreadable_number = 0
    while stack:
        try:
            _check_deadline(deadline, "tree_traversal")
        except _IndexLimit as ex:
            _record_limit(issues, ex, limits)
            break
        if len(rows) >= limits["maxObjects"]:
            _add_issue(
                issues,
                "object_limit_exceeded",
                "The object limit stopped the index before all Application objects were read",
                limit=limits["maxObjects"],
                stage="tree_traversal",
            )
            break
        obj, parent_parts = stack.pop()
        try:
            name = _strict_name(obj)
        except Exception as ex:
            unreadable_number += 1
            name = "<unreadable-%s>" % unreadable_number
            _add_issue(
                issues,
                "tree_name_read_failed",
                st_common.to_text(ex),
                parentPath=".".join(parent_parts),
                guid=st_common.object_field(obj, "guid"),
            )
        parts = parent_parts + [name]
        rows.append((obj, parts))
        try:
            children = _strict_children(obj)
        except Exception as ex:
            _add_issue(
                issues,
                "tree_read_failed",
                st_common.to_text(ex),
                path=".".join(parts),
                guid=st_common.object_field(obj, "guid"),
            )
            continue
        try:
            _check_deadline(deadline, "tree_traversal")
        except _IndexLimit as ex:
            _record_limit(issues, ex, limits)
            break
        for child in reversed(children):
            stack.append((child, parts))
    return application, rows


def _infer_type_info(obj, declaration):
    """Classify text for reference analysis without granting data write access.

    Data writes require the documented ScriptObject.type DUT GUID plus a
    strict, object-name-bound declaration shape.  STRUCTURE, UNION, and ALIAS
    have distinct writable shapes; an existing ENUMERATION remains read-only
    because is_textlist=False does not prove a normal enum.  Undocumented
    subtype-like properties are retained only as rejection/conflict evidence.
    The reference index may still use the enum declaration candidate, marked
    unverified and without granting write capability.
    """
    classification = data_common.classify_type(obj, declaration)
    value = classification["objectType"]
    guid = data_common.type_guid(obj)
    if guid == data_common.DUT_TYPE_GUID:
        rejection = classification.get("rejectionCode")
        source = classification.get("classificationSource")
        if rejection == "DUT_SUBTYPE_UNKNOWN" and (
            classification.get("declarationKind") in data_common.DUT_TYPES
        ):
            source = "declaration_shape_read_only"
        result = {
            "objectType": value,
            "subtypeVerified": bool(
                classification.get("textListMarkerAvailable")
                and classification.get("isTextList") is True
            ),
            "classificationSource": source,
            "dataClassificationSource": classification.get(
                "classificationSource"
            ),
            "writeAuthorized": bool(classification.get("writeAuthorized")),
        }
        for field in (
            "typeGuid",
            "auxiliaryTypeGuids",
            "typeGuidConflict",
            "explicitSubtypeAvailable",
            "explicitSubtype",
            "explicitSubtypeCandidates",
            "explicitSubtypeError",
            "textListMarkerAvailable",
            "isTextList",
            "textListMarkerError",
            "declarationKind",
            "writeAuthorizationScope",
            "rejectionCode",
            "classificationConflicts",
        ):
            result[field] = classification.get(field)
        return result
    if value:
        return {
            "objectType": value,
            "subtypeVerified": None,
            "classificationSource": classification.get("classificationSource"),
            "dataClassificationSource": classification.get(
                "classificationSource"
            ),
            "writeAuthorized": bool(classification.get("writeAuthorized")),
            "typeGuid": classification.get("typeGuid"),
            "explicitSubtypeAvailable": False,
            "explicitSubtype": None,
            "textListMarkerAvailable": False,
            "isTextList": None,
            "textListMarkerError": None,
            "declarationKind": classification.get("declarationKind"),
            "classificationConflicts": classification.get(
                "classificationConflicts"
            ),
        }
    value = st_common.infer_type(obj)
    if value:
        return {
            "objectType": value,
            "subtypeVerified": None,
            "classificationSource": "st_declaration_or_metadata",
            "writeAuthorized": None,
        }
    # INTERFACE is read-only in this version, but recognizing it improves
    # IMPLEMENTS/type impact without granting write capability.
    first = declaration.lstrip().split(None, 1)[0].upper() if declaration.strip() else ""
    if first == "INTERFACE":
        return {
            "objectType": "INTERFACE",
            "subtypeVerified": None,
            "classificationSource": "declaration_keyword_read_only",
            "writeAuthorized": False,
        }
    return {
        "objectType": "UNSUPPORTED_TEXT",
        "subtypeVerified": None,
        "classificationSource": "unclassified_text",
        "writeAuthorized": False,
    }


def _infer_type(obj, declaration=None):
    if declaration is None:
        declaration = _read_section(obj, "textual_declaration") or ""
    return _infer_type_info(obj, declaration)["objectType"]


def _has_text_strict(obj, attr):
    marker = (
        "has_textual_declaration"
        if attr == "textual_declaration"
        else "has_textual_implementation"
    )
    try:
        return bool(getattr(obj, marker))
    except AttributeError:
        pass
    except Exception as ex:
        raise RuntimeError("Cannot read %s: %s" % (marker, st_common.to_text(ex)))
    try:
        getattr(obj, attr)
        return True
    except AttributeError:
        return False
    except Exception as ex:
        raise RuntimeError("Cannot inspect %s: %s" % (attr, st_common.to_text(ex)))


def _read_section(obj, attr):
    if not _has_text_strict(obj, attr):
        return None
    return st_common.read_document(obj, attr, True)


def _object_row(obj, parts):
    declaration = _read_section(obj, "textual_declaration")
    implementation = _read_section(obj, "textual_implementation")
    if declaration is None and implementation is None:
        return None
    declaration = declaration or ""
    implementation = implementation or ""
    type_info = _infer_type_info(obj, declaration)
    object_type = type_info["objectType"]
    if object_type in data_common.SUPPORTED_TYPES:
        object_hash = data_common.content_hash(declaration)
    else:
        object_hash = st_common.content_hash(declaration, implementation)
    row = {
        "guid": st_common.object_field(obj, "guid"),
        "path": ".".join(parts),
        "name": parts[-1],
        "parentPath": ".".join(parts[:-1]) if len(parts) > 1 else None,
        "declaration": declaration,
        "implementation": implementation,
        "contentHash": object_hash,
    }
    row.update(type_info)
    return row


def _candidate(row):
    return {
        "guid": row.get("guid"),
        "path": row.get("path"),
        "name": row.get("name"),
        "objectType": row.get("objectType"),
        "subtypeVerified": row.get("subtypeVerified"),
        "classificationSource": row.get("classificationSource"),
        "writeAuthorized": row.get("writeAuthorized"),
    }


def _location(token):
    return {
        "line": token.get("line"),
        "column": token.get("column"),
        "offset": token.get("offset"),
        "endOffset": token.get("endOffset"),
    }


def _reference(
    source,
    section,
    token,
    kind,
    candidates,
    budget,
    candidates_truncated=False,
    resolution=None,
    type_role=None,
):
    candidates = candidates or []
    candidate_limit = min(
        MAX_CANDIDATES_PER_REFERENCE,
        max(0, int(budget.get("candidateCellsRemaining", 0))),
    )
    if len(candidates) > candidate_limit:
        candidates_truncated = True
    visible = candidates[:candidate_limit]
    budget["candidateCellsRemaining"] -= len(visible)
    if resolution is None:
        if candidates_truncated:
            resolution = "ambiguous"
        elif len(visible) == 1:
            resolution = "resolved"
        elif len(visible) > 1:
            resolution = "ambiguous"
        else:
            resolution = "unresolved"
    row = {
        "sourceGuid": source.get("guid"),
        "sourcePath": source.get("path"),
        "sourceObjectType": source.get("objectType"),
        "section": section,
        "kind": kind,
        "symbol": token.get("value"),
        "normalizedSymbol": token.get("normalized") or _normalize(token.get("value")),
        "location": _location(token),
        "resolution": resolution,
        "targetCandidates": [_candidate(item) for item in visible],
        "candidatesTruncated": bool(candidates_truncated),
    }
    if type_role:
        row["typeRole"] = type_role
    return row


def _qualified_token(tokens, start):
    if start >= len(tokens) or tokens[start].get("kind") != "identifier":
        return None, start
    parts = [tokens[start]]
    index = start
    while (
        index + 2 < len(tokens)
        and tokens[index + 1].get("value") == "."
        and tokens[index + 2].get("kind") == "identifier"
    ):
        parts.append(tokens[index + 2])
        index += 2
    first = parts[0]
    last = parts[-1]
    row = {
        "kind": "identifier",
        "value": ".".join(item.get("value") for item in parts),
        "normalized": ".".join(item.get("normalized") for item in parts),
        "offset": first.get("offset"),
        "endOffset": last.get("endOffset"),
        "line": first.get("line"),
        "column": first.get("column"),
        "endLine": last.get("endLine"),
        "endColumn": last.get("endColumn"),
    }
    return row, index


def _extract_type_token(tokens):
    # Initializer expressions are not part of the declared type.
    end = len(tokens)
    for index, token in enumerate(tokens):
        if token.get("value") in (":=", ";"):
            end = index
            break
    values = tokens[:end]
    selected = None
    for index, token in enumerate(values):
        if token.get("kind") != "identifier":
            continue
        marker = token.get("normalized")
        if marker in ("OF", "TO") and index + 1 < len(values):
            following, _ = _qualified_token(values, index + 1)
            if following is not None:
                selected = following
        elif selected is None and marker not in TYPE_MODIFIERS:
            selected, _ = _qualified_token(values, index)
    return selected


def _parse_declaration_statement(statement):
    colon = None
    for index, item in enumerate(statement):
        if item.get("value") == ":":
            colon = index
            break
    if colon is None:
        return []
    before = statement[:colon]
    for index, item in enumerate(before):
        if item.get("normalized") == "AT":
            before = before[:index]
            break
    names = []
    for item in before:
        if item.get("kind") != "identifier":
            continue
        if item.get("normalized") in (
            "AT", "CONSTANT", "RETAIN", "PERSISTENT", "VOLATILE"
        ):
            continue
        names.append(item)
    type_token = _extract_type_token(statement[colon + 1:])
    if type_token is None:
        return []
    rows = []
    for name in names:
        rows.append({
            "name": name.get("value"),
            "normalizedName": name.get("normalized"),
            "typeName": type_token.get("value"),
            "normalizedTypeName": type_token.get("normalized"),
            "location": _location(name),
            "typeLocation": _location(type_token),
        })
    return rows


def _declaration_variables(tokens, deadline=None, max_variables=MAX_DECLARATIONS):
    """Extract POU/GVL variables and DUT STRUCT/UNION fields."""
    variables = []
    significant = st_lexer.significant(tokens)
    mode = None
    statement = []
    for index, token in enumerate(significant):
        if deadline is not None and index % 256 == 0:
            _check_deadline(deadline, "declaration_extraction")
        normalized = token.get("normalized")
        if mode is None and normalized in VAR_SECTION_PREFIXES:
            mode = "var"
            statement = []
            continue
        if mode is None and normalized in ("STRUCT", "UNION"):
            mode = "record"
            statement = []
            continue
        if mode == "var" and normalized == "END_VAR":
            mode = None
            statement = []
            continue
        if mode == "record" and normalized in ("END_STRUCT", "END_UNION"):
            mode = None
            statement = []
            continue
        if mode is None:
            continue
        if token.get("value") == ";":
            found = _parse_declaration_statement(statement)
            for row in found:
                if len(variables) >= max_variables:
                    return variables, True
                variables.append(row)
            statement = []
        else:
            statement.append(token)
    return variables, False


def _header_type_uses(tokens, deadline=None, max_uses=MAX_DECLARATIONS):
    significant = st_lexer.significant(tokens)
    uses = []

    def add_use(token, role):
        if token is None or token.get("normalized") in BUILTIN_TYPES:
            return False
        if len(uses) >= max_uses:
            return True
        uses.append({"token": token, "role": role})
        return False

    for index, token in enumerate(significant):
        if deadline is not None and index % 256 == 0:
            _check_deadline(deadline, "header_type_extraction")
        marker = token.get("normalized")
        if marker == "TYPE":
            cursor = index + 1
            colon = None
            while cursor < len(significant):
                current = significant[cursor]
                if current.get("normalized") == "END_TYPE":
                    break
                if current.get("value") == ":":
                    colon = cursor
                    break
                cursor += 1
            if colon is not None:
                tail = significant[colon + 1:]
                if tail and tail[0].get("normalized") not in (
                    "STRUCT", "UNION"
                ) and tail[0].get("value") != "(":
                    if add_use(_extract_type_token(tail), "alias_target"):
                        return uses, True
        elif marker in ("FUNCTION", "METHOD"):
            cursor = index + 1
            colon = None
            while cursor < len(significant):
                current = significant[cursor]
                if current.get("normalized") in VAR_SECTION_PREFIXES:
                    break
                if current.get("value") == ":":
                    colon = cursor
                    break
                cursor += 1
            if colon is not None:
                tail = []
                cursor = colon + 1
                while cursor < len(significant):
                    current = significant[cursor]
                    if current.get("normalized") in VAR_SECTION_PREFIXES:
                        break
                    tail.append(current)
                    cursor += 1
                if add_use(_extract_type_token(tail), "return_type"):
                    return uses, True
        elif marker == "FUNCTION_BLOCK":
            cursor = index + 1
            while cursor < len(significant):
                current = significant[cursor]
                current_marker = current.get("normalized")
                if current_marker in VAR_SECTION_PREFIXES:
                    break
                if current_marker == "EXTENDS":
                    value, end = _qualified_token(significant, cursor + 1)
                    if add_use(value, "extends"):
                        return uses, True
                    cursor = end + 1
                    continue
                if current_marker == "IMPLEMENTS":
                    cursor += 1
                    while cursor < len(significant):
                        value, end = _qualified_token(significant, cursor)
                        if value is None:
                            break
                        if add_use(value, "implements"):
                            return uses, True
                        cursor = end + 1
                        if cursor < len(significant) and significant[cursor].get("value") == ",":
                            cursor += 1
                            continue
                        break
                    continue
                cursor += 1
    return uses, False


def _symbol_map(objects):
    result = {}
    for row in objects:
        keys = []
        name = _normalize(row.get("name"))
        path = _normalize(row.get("path"))
        if name:
            keys.append(name)
        if path:
            keys.append(path)
            parts = path.split(".")
            if len(parts) > 1:
                keys.append(".".join(parts[1:]))
        seen = set()
        for key in keys:
            if key in seen:
                continue
            seen.add(key)
            result.setdefault(key, []).append(row)
    return result


def _bounded_rows(rows, predicate=None):
    result = []
    truncated = False
    for row in rows or []:
        if predicate is not None and not predicate(row):
            continue
        if len(result) >= MAX_CANDIDATES_PER_REFERENCE + 1:
            truncated = True
            break
        result.append(row)
    if len(result) > MAX_CANDIDATES_PER_REFERENCE:
        result = result[:MAX_CANDIDATES_PER_REFERENCE]
        truncated = True
    return result, truncated


def _type_candidates(symbols, normalized):
    return _bounded_rows(
        symbols.get(normalized, []),
        lambda row: row.get("objectType") in TYPE_TARGET_TYPES,
    )


def _call_candidates(symbols, normalized):
    return _bounded_rows(
        symbols.get(normalized, []),
        lambda row: row.get("objectType") in ("FUNCTION", "METHOD"),
    )


def _fb_candidates(symbols, normalized):
    return _bounded_rows(
        symbols.get(normalized, []),
        lambda row: row.get("objectType") == "FUNCTION_BLOCK",
    )


def _method_candidates(symbols, instance_type, method_name):
    parents = symbols.get(instance_type, [])
    parent_paths = set(row.get("path") for row in parents)
    return _bounded_rows(
        symbols.get(method_name, []),
        lambda row: (
            row.get("objectType") == "METHOD"
            and row.get("parentPath") in parent_paths
        ),
    )


def _declaration_expression_indices(tokens):
    allowed = set()
    active = False
    for index, token in enumerate(tokens):
        if token.get("value") == ":=":
            active = True
            continue
        if token.get("value") == ";":
            active = False
            continue
        if active:
            allowed.add(index)
    return allowed


def _scan_references(
    source,
    section,
    tokens,
    symbols,
    gvl_variables,
    known_variables,
    type_uses,
    budget,
    deadline,
):
    refs = []
    significant = st_lexer.significant(tokens)
    variable_types = dict(
        (row["normalizedName"], row["normalizedTypeName"])
        for row in known_variables
    )
    local_names = set(variable_types)
    allowed_declaration_indices = (
        _declaration_expression_indices(significant)
        if section == "declaration"
        else None
    )
    limit_hit = False

    def append_reference(row):
        if budget["referencesRemaining"] <= 0:
            return False
        refs.append(row)
        budget["referencesRemaining"] -= 1
        return True

    if section == "declaration":
        for use in type_uses:
            _check_deadline(deadline, "type_reference_resolution")
            token = use["token"]
            normalized = token.get("normalized")
            if normalized in BUILTIN_TYPES:
                continue
            candidates, truncated = _type_candidates(symbols, normalized)
            row = _reference(
                source,
                section,
                token,
                "type_reference",
                candidates,
                budget,
                truncated,
                type_role=use.get("role"),
            )
            if not append_reference(row):
                limit_hit = True
                return refs, limit_hit

    consumed = set()
    for index, token in enumerate(significant):
        if index % 256 == 0:
            _check_deadline(deadline, "reference_resolution")
        if token.get("kind") != "identifier" or index in consumed:
            continue
        if allowed_declaration_indices is not None and index not in allowed_declaration_indices:
            continue
        normalized = token.get("normalized")
        previous_is_dot = index > 0 and significant[index - 1].get("value") == "."
        if previous_is_dot:
            continue

        chain, chain_end = _qualified_token(significant, index)
        if chain_end > index:
            identifier_indices = range(index, chain_end + 1, 2)
            for consumed_index in identifier_indices:
                consumed.add(consumed_index)
            after_chain = chain_end + 1
            is_call = (
                after_chain < len(significant)
                and significant[after_chain].get("value") == "("
            )
            first_normalized = token.get("normalized")
            last_token = significant[chain_end]
            last_normalized = last_token.get("normalized")

            # Resolve the longest object prefix.  This covers namespace.GVL.X,
            # Enum.Member, and other project-qualified objects without treating
            # local record fields as globals.
            prefix_candidates = []
            prefix_truncated = False
            prefix_token = None
            if first_normalized not in variable_types:
                prefix_end = chain_end - 2
                while prefix_end >= index:
                    candidate_token, _ = _qualified_token(
                        significant[index:prefix_end + 1], 0
                    )
                    rows, truncated = _bounded_rows(
                        symbols.get(candidate_token.get("normalized"), [])
                    )
                    if rows or truncated:
                        prefix_candidates = rows
                        prefix_truncated = truncated
                        prefix_token = candidate_token
                        break
                    prefix_end -= 2

            if first_normalized in variable_types and is_call:
                candidates, truncated = _method_candidates(
                    symbols, variable_types[first_normalized], last_normalized
                )
                row = _reference(
                    source, section, last_token, "method_call", candidates,
                    budget, truncated,
                )
                if not append_reference(row):
                    limit_hit = True
                    break
            elif is_call:
                candidates, truncated = _call_candidates(
                    symbols, chain.get("normalized")
                )
                if candidates or truncated or not prefix_candidates:
                    row = _reference(
                        source, section, chain, "function_call", candidates,
                        budget, truncated,
                    )
                else:
                    kind = (
                        "gvl_reference"
                        if any(item.get("objectType") == "GVL" for item in prefix_candidates)
                        else "qualified_reference"
                    )
                    row = _reference(
                        source, section, prefix_token, kind, prefix_candidates,
                        budget, prefix_truncated,
                    )
                if not append_reference(row):
                    limit_hit = True
                    break
            elif prefix_candidates:
                kind = (
                    "gvl_reference"
                    if any(item.get("objectType") == "GVL" for item in prefix_candidates)
                    else "qualified_reference"
                )
                row = _reference(
                    source, section, prefix_token, kind, prefix_candidates,
                    budget, prefix_truncated,
                )
                if not append_reference(row):
                    limit_hit = True
                    break
            elif first_normalized not in variable_types:
                candidates, truncated = _bounded_rows(
                    symbols.get(chain.get("normalized"), [])
                )
                row = _reference(
                    source, section, chain, "qualified_reference", candidates,
                    budget, truncated,
                )
                if not append_reference(row):
                    limit_hit = True
                    break
            continue

        if index + 1 < len(significant) and significant[index + 1].get("value") == "(":
            if normalized in NON_CALL_IDENTIFIERS or normalized in BUILTIN_TYPES:
                continue
            if normalized in variable_types:
                candidates, truncated = _fb_candidates(
                    symbols, variable_types[normalized]
                )
                row = _reference(
                    source, section, token, "fb_instance_call", candidates,
                    budget, truncated,
                )
            else:
                candidates, truncated = _call_candidates(symbols, normalized)
                row = _reference(
                    source, section, token, "function_call", candidates,
                    budget, truncated,
                )
            if not append_reference(row):
                limit_hit = True
                break
            consumed.add(index)
            continue

        next_is_dot = (
            index + 1 < len(significant)
            and significant[index + 1].get("value") == "."
        )
        if (
            not previous_is_dot
            and not next_is_dot
            and normalized not in local_names
            and normalized in gvl_variables
        ):
            candidates, truncated = _bounded_rows(gvl_variables[normalized])
            row = _reference(
                source,
                section,
                token,
                "global_variable_reference",
                candidates,
                budget,
                truncated,
            )
            if not append_reference(row):
                limit_hit = True
                break
            consumed.add(index)

    return refs, limit_hit


def build_index(project, args=None, include_internal=False):
    limits = limits_from_args(args or {})
    started = _now()
    deadline = started + (float(limits["maxDurationMs"]) / 1000.0)
    issues = []
    application, tree_rows = _strict_relative_rows(
        project, limits, deadline, issues
    )
    objects = []
    source_bytes = 0

    for obj, parts in tree_rows:
        try:
            _check_deadline(deadline, "source_read")
            row = _object_row(obj, parts)
            _check_deadline(deadline, "source_read")
        except _IndexLimit as ex:
            _record_limit(issues, ex, limits)
            break
        except Exception as ex:
            _add_issue(
                issues,
                "source_read_failed",
                st_common.to_text(ex),
                path=".".join(parts),
                guid=st_common.object_field(obj, "guid"),
            )
            continue
        if row is None:
            continue
        row_bytes = len(row["declaration"].encode("utf-8")) + len(
            row["implementation"].encode("utf-8")
        )
        if source_bytes + row_bytes > limits["maxSourceBytes"]:
            _add_issue(
                issues,
                "source_limit_exceeded",
                "The source byte limit stopped the index",
                limit=limits["maxSourceBytes"],
                path=row["path"],
                stage="source_read",
            )
            break
        source_bytes += row_bytes
        objects.append(row)

    symbols = _symbol_map(objects)
    token_count = 0
    object_tokens = {}
    tokenization_stopped = False

    for source in objects:
        sections = {}
        for section in ("declaration", "implementation"):
            remaining = limits["maxTokens"] - token_count
            if remaining <= 0 and source[section]:
                _add_issue(
                    issues,
                    "token_limit_exceeded",
                    "The token limit stopped the index",
                    limit=limits["maxTokens"],
                    stage="tokenization",
                )
                tokenization_stopped = True
                break
            try:
                _check_deadline(deadline, "tokenization")
                result = st_lexer.lex(
                    source[section],
                    max_tokens=max(0, remaining),
                    deadline=deadline,
                    clock=_now,
                )
            except ValueError as ex:
                text = st_common.to_text(ex)
                if "token_limit_exceeded" in text:
                    _add_issue(
                        issues,
                        "token_limit_exceeded",
                        "The token limit stopped the index",
                        limit=limits["maxTokens"],
                        stage="tokenization",
                    )
                elif "duration_limit_exceeded" in text:
                    _add_issue(
                        issues,
                        "duration_limit_exceeded",
                        "The duration limit stopped the index",
                        limitMs=limits["maxDurationMs"],
                        stage="tokenization",
                    )
                else:
                    raise
                tokenization_stopped = True
                break
            except _IndexLimit as ex:
                _record_limit(issues, ex, limits)
                tokenization_stopped = True
                break
            token_count += len(result["tokens"])
            sections[section] = result["tokens"]
            normalized_tokens = set()
            symbol_values = set()
            try:
                for issue_index, issue in enumerate(result["issues"]):
                    if issue_index % 256 == 0:
                        _check_deadline(deadline, "token_issue_collection")
                    row = dict(issue)
                    code = row.pop("code")
                    message = row.pop("message")
                    row["path"] = source["path"]
                    row["section"] = section
                    _add_issue(issues, code, message, **row)
                for token_index, token in enumerate(result["tokens"]):
                    if token_index % 256 == 0:
                        _check_deadline(deadline, "token_metadata_collection")
                    symbol_values.add(token.get("value"))
                    if token.get("kind") == "identifier":
                        normalized_tokens.add(token.get("normalized"))
                    if token.get("kind") == "pragma":
                        pragma = token.get("value", "").strip().upper()
                        if pragma.startswith(CONDITIONAL_PRAGMA_PREFIXES):
                            _add_issue(
                                issues,
                                "conditional_compilation",
                                "Conditional compilation prevents complete lexical coverage",
                                path=source["path"],
                                section=section,
                                location=_location(token),
                            )
            except _IndexLimit as ex:
                _record_limit(issues, ex, limits)
                tokenization_stopped = True
                break
            if normalized_tokens.intersection(DYNAMIC_MARKERS) or "^" in symbol_values:
                _add_issue(
                    issues,
                    "dynamic_reference_possible",
                    "Pointer, reference, interface, ADR, or dereference syntax may hide a target",
                    path=source["path"],
                    section=section,
                )
        if tokenization_stopped:
            break
        object_tokens[source["guid"] or source["path"]] = sections

    declarations = []
    variables_by_key = {}
    type_uses_by_key = {}
    gvl_variables = {}
    extraction_stopped = False

    for source in objects:
        key = source["guid"] or source["path"]
        sections = object_tokens.get(key)
        if sections is None:
            continue
        try:
            remaining = MAX_DECLARATIONS - len(declarations)
            variables, variable_limit = _declaration_variables(
                sections.get("declaration", []), deadline, max(0, remaining)
            )
            remaining_type_uses = max(
                0, MAX_DECLARATIONS - len(declarations) - len(variables)
            )
            uses, use_limit = _header_type_uses(
                sections.get("declaration", []), deadline, remaining_type_uses
            )
        except _IndexLimit as ex:
            _record_limit(issues, ex, limits)
            extraction_stopped = True
            break
        variables_by_key[key] = variables
        type_uses = [
            {
                "token": {
                    "kind": "identifier",
                    "value": variable["typeName"],
                    "normalized": variable["normalizedTypeName"],
                    "line": variable["typeLocation"]["line"],
                    "column": variable["typeLocation"]["column"],
                    "offset": variable["typeLocation"]["offset"],
                    "endOffset": variable["typeLocation"]["endOffset"],
                },
                "role": "variable_or_field",
            }
            for variable in variables
        ]
        type_uses.extend(uses)
        type_uses_by_key[key] = type_uses
        for variable in variables:
            row = dict(variable)
            row.update({
                "sourceGuid": source["guid"],
                "sourcePath": source["path"],
                "section": "declaration",
            })
            declarations.append(row)
        if source["objectType"] == "GVL":
            for variable in variables:
                gvl_variables.setdefault(
                    variable["normalizedName"], []
                ).append(source)
        if variable_limit or use_limit:
            _add_issue(
                issues,
                "declaration_limit_exceeded",
                "The declaration limit stopped declaration extraction",
                limit=MAX_DECLARATIONS,
                stage="declaration_extraction",
            )
            extraction_stopped = True
            break

    references = []
    budget = {
        "referencesRemaining": limits["maxReferences"],
        "candidateCellsRemaining": MAX_REFERENCE_CANDIDATE_CELLS,
    }
    resolution_stopped = False
    for source in objects:
        key = source["guid"] or source["path"]
        sections = object_tokens.get(key)
        if sections is None or key not in variables_by_key:
            continue
        known_variables = variables_by_key[key]
        for section in ("declaration", "implementation"):
            try:
                rows_found, limit_hit = _scan_references(
                    source,
                    section,
                    sections.get(section, []),
                    symbols,
                    gvl_variables,
                    known_variables,
                    type_uses_by_key.get(key, []) if section == "declaration" else [],
                    budget,
                    deadline,
                )
            except _IndexLimit as ex:
                _record_limit(issues, ex, limits)
                resolution_stopped = True
                break
            references.extend(rows_found)
            try:
                for ref_index, ref in enumerate(rows_found):
                    if ref_index % 256 == 0:
                        _check_deadline(deadline, "reference_issue_collection")
                    if ref.get("candidatesTruncated"):
                        _add_issue(
                            issues,
                            "candidate_limit_exceeded",
                            "Candidate targets were truncated to keep the index bounded",
                            sourcePath=ref["sourcePath"],
                            symbol=ref["symbol"],
                            location=ref["location"],
                            perReferenceLimit=MAX_CANDIDATES_PER_REFERENCE,
                            remainingCandidateCells=budget["candidateCellsRemaining"],
                        )
                    if ref["resolution"] == "ambiguous":
                        _add_issue(
                            issues,
                            "ambiguous_reference",
                            "A lexical reference has more than one project target",
                            sourcePath=ref["sourcePath"],
                            symbol=ref["symbol"],
                            location=ref["location"],
                        )
                    elif ref["resolution"] == "unresolved":
                        _add_issue(
                            issues,
                            "unresolved_reference",
                            "A lexical reference could not be resolved in the project",
                            sourcePath=ref["sourcePath"],
                            symbol=ref["symbol"],
                            kind=ref["kind"],
                            location=ref["location"],
                        )
            except _IndexLimit as ex:
                _record_limit(issues, ex, limits)
                resolution_stopped = True
                break
            if limit_hit:
                _add_issue(
                    issues,
                    "reference_limit_exceeded",
                    "The reference limit stopped the index",
                    limit=limits["maxReferences"],
                    stage="reference_resolution",
                )
                resolution_stopped = True
                break
        if resolution_stopped:
            break

    public_objects = []
    for row in objects:
        public_row = {
            "guid": row.get("guid"),
            "path": row.get("path"),
            "name": row.get("name"),
            "objectType": row.get("objectType"),
            "subtypeVerified": row.get("subtypeVerified"),
            "classificationSource": row.get("classificationSource"),
            "parentPath": row.get("parentPath"),
            "contentHash": row.get("contentHash"),
            "writeAuthorized": row.get("writeAuthorized"),
        }
        for field in (
            "typeGuid",
            "explicitSubtypeAvailable",
            "explicitSubtype",
            "textListMarkerAvailable",
            "isTextList",
            "textListMarkerError",
            "declarationKind",
            "dataClassificationSource",
            "writeAuthorizationScope",
            "rejectionCode",
            "classificationConflicts",
            "auxiliaryTypeGuids",
            "typeGuidConflict",
            "explicitSubtypeCandidates",
            "explicitSubtypeError",
        ):
            public_row[field] = row.get(field)
        public_objects.append(public_row)
    completed = _now()
    if completed > deadline:
        _add_issue(
            issues,
            "duration_limit_exceeded",
            "The duration limit stopped the index",
            limitMs=limits["maxDurationMs"],
            stage="result_assembly",
        )
    result = {
        "analysisKind": "conservative_lexical_index",
        "projectPath": st_common.to_text(project.path),
        "projectDirty": bool(project.dirty),
        "activeApplication": st_common.object_name(application),
        "objects": public_objects,
        "declarations": declarations,
        "references": references,
        "coverage": {
            "complete": len(issues) == 0,
            "issues": issues,
            "limits": limits,
            "internalLimits": {
                "maxIssues": MAX_ISSUES,
                "maxDeclarations": MAX_DECLARATIONS,
                "maxCandidatesPerReference": MAX_CANDIDATES_PER_REFERENCE,
                "maxReferenceCandidateCells": MAX_REFERENCE_CANDIDATE_CELLS,
            },
            "objectCount": len(public_objects),
            "sourceBytes": source_bytes,
            "tokenCount": token_count,
            "referenceCount": len(references),
            "durationMs": int((completed - started) * 1000.0),
            "claim": (
                "Conservative lexical coverage only; this is not compiler binding "
                "or proof that a symbol has no runtime or library references"
            ),
        },
    }
    if include_internal:
        result["_internal"] = {
            "objects": objects,
            "objectTokens": object_tokens,
            "deadline": deadline,
            "tokenizationStopped": tokenization_stopped,
            "extractionStopped": extraction_stopped,
            "resolutionStopped": resolution_stopped,
        }
    return result


def _find_target(project, path, guid):
    try:
        _, obj, parts = data_common.find_object(project, path, guid, False, None)
        result = data_common.describe(obj, parts)
        type_info = _infer_type_info(obj, result.get("declaration") or "")
        result["subtypeVerified"] = type_info.get("subtypeVerified")
        result["classificationSource"] = type_info.get("classificationSource")
        result["writeAuthorized"] = type_info.get("writeAuthorized")
        return result
    except Exception as data_error:
        try:
            _, obj, parts = st_common.find_object(project, path, guid, False, None)
            declaration = _read_section(obj, "textual_declaration") or ""
            implementation = _read_section(obj, "textual_implementation") or ""
            type_info = _infer_type_info(obj, declaration)
            if type_info["objectType"] in data_common.SUPPORTED_TYPES:
                object_hash = data_common.content_hash(declaration)
            else:
                object_hash = st_common.content_hash(declaration, implementation)
            result = {
                "guid": st_common.object_field(obj, "guid"),
                "path": ".".join(parts),
                "name": st_common.object_name(obj),
                "parentPath": ".".join(parts[:-1]) if len(parts) > 1 else None,
                "contentHash": object_hash,
            }
            result.update(type_info)
            return result
        except Exception:
            raise ValueError(
                "Target object was not found or is unsupported: %s"
                % st_common.to_text(data_error)
            )


def analyze_impact(project, args):
    path = args.get("path")
    guid = args.get("guid")
    if not path and not guid:
        raise ValueError("One of guid or path is required")
    target = _find_target(project, path, guid)
    expected_hash = args.get("expectedHash")
    if expected_hash and expected_hash != target.get("contentHash"):
        raise ValueError("content_conflict: expectedHash does not match current content")
    change_kind = (st_common.to_text(args.get("changeKind")) or "interface").lower()
    if change_kind not in (
        "implementation", "interface", "rename", "delete", "type_layout",
        "enum_values", "global_variables",
    ):
        raise ValueError("Unsupported changeKind: %s" % change_kind)

    index = build_index(project, args, include_internal=True)
    internal = index.pop("_internal", {})
    deadline = internal.get("deadline")
    target_guid = st_common.guid_key(target.get("guid"))
    direct = []
    unresolved = []
    try:
        for ref_index, ref in enumerate(index["references"]):
            if ref_index % 256 == 0:
                _check_deadline(deadline, "impact_reference_filter")
            if ref.get("resolution") != "resolved":
                unresolved.append(ref)
            for candidate in ref.get("targetCandidates") or []:
                if target_guid and st_common.guid_key(candidate.get("guid")) == target_guid:
                    direct.append(ref)
                    break
                if not target_guid and candidate.get("path") == target.get("path"):
                    direct.append(ref)
                    break
    except _IndexLimit as ex:
        _record_limit(index["coverage"]["issues"], ex, index["coverage"]["limits"])
        index["coverage"]["complete"] = False

    affected_map = {}
    try:
        for ref_index, ref in enumerate(direct):
            if ref_index % 256 == 0:
                _check_deadline(deadline, "impact_affected_objects")
            key = ref.get("sourceGuid") or ref.get("sourcePath")
            if key not in affected_map:
                affected_map[key] = {
                    "guid": ref.get("sourceGuid"),
                    "path": ref.get("sourcePath"),
                    "objectType": ref.get("sourceObjectType"),
                    "referenceCount": 0,
                }
            affected_map[key]["referenceCount"] += 1
    except _IndexLimit as ex:
        _record_limit(index["coverage"]["issues"], ex, index["coverage"]["limits"])
        index["coverage"]["complete"] = False

    if change_kind == "implementation":
        expected = "Direct callers may be behaviorally affected; interface binding is unchanged."
        risk = "medium" if direct else "low"
    elif change_kind in ("rename", "delete"):
        expected = "Every resolved reference is expected to require review; Build is mandatory."
        risk = "high"
    elif change_kind in ("type_layout", "enum_values", "global_variables"):
        expected = (
            "Data layout, numeric values, recipes, persistence, and communications may be affected; "
            "resolved references and external contracts require review."
        )
        risk = "high"
    else:
        expected = "Interface consumers may fail to compile; Build is mandatory."
        risk = "high" if direct else "medium"

    complete = bool(index["coverage"]["complete"])
    if not complete:
        risk = "high"
        expected += " Lexical coverage is incomplete, so absence of a resolved caller is not low-risk evidence."
    uncertainty_codes = set((
        "dynamic_reference_possible", "conditional_compilation",
        "ambiguous_reference", "unresolved_reference", "tree_read_failed",
        "tree_name_read_failed", "source_read_failed", "object_limit_exceeded",
        "source_limit_exceeded", "token_limit_exceeded",
        "reference_limit_exceeded", "candidate_limit_exceeded",
        "duration_limit_exceeded", "declaration_limit_exceeded",
        "issue_limit_exceeded",
    ))
    coverage_uncertainties = [
        row for row in index["coverage"]["issues"]
        if row.get("code") in uncertainty_codes
    ]
    delete_safe_evidence = complete and not direct and not unresolved
    return {
        "analysisKind": "conservative_lexical_impact",
        "projectPath": st_common.to_text(project.path),
        "projectDirty": bool(project.dirty),
        "target": target,
        "changeKind": change_kind,
        "directReferences": direct,
        "affectedObjects": list(affected_map.values()),
        "possibleDynamicOrUnresolved": unresolved,
        "coverageUncertainties": coverage_uncertainties,
        "expectedCompileImpact": expected,
        "riskLevel": risk,
        "coverage": index["coverage"],
        "deleteAssessment": {
            "noKnownReferences": len(direct) == 0,
            "evidenceComplete": delete_safe_evidence,
            "deleteAuthorized": False,
            "reason": (
                "Business POU, DUT, and GVL deletion remains disabled in v1.3; "
                "a lexical index cannot prove runtime or external non-use"
            ),
        },
    }
