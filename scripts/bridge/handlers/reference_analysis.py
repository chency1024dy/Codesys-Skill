# -*- coding: utf-8 -*-
"""Read-only reference, impact, and industrial ST review handler."""

import os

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


reference_index = _load_local(
    "codesys_bridge_reference_index", "reference_index.py"
)
st_common = reference_index.st_common
st_lexer = reference_index.st_lexer


ACTION_PREFIXES = (
    "CMD", "DO_", "Q_", "OUT_", "START", "ENABLE", "MOVE", "OPEN",
    "CLOSE", "EXTEND", "RETRACT",
)
COMMUNICATION_MARKERS = (
    "COMM", "OPC", "MQTT", "MODBUS", "PROFINET", "ETHERCAT", "S7", "ADS",
    "TCP", "UDP", "SERIAL",
)


def _normalize(value):
    return (st_common.to_text(value) or "").upper()


def _normalized_identifiers(tokens, deadline=None):
    values = set()
    for index, row in enumerate(tokens):
        if deadline is not None and index % 256 == 0:
            reference_index._check_deadline(deadline, "lint_analysis")
        if row.get("kind") == "identifier":
            values.add(row.get("normalized"))
    return values


def _has_fragment(values, fragments):
    for value in values:
        for fragment in fragments:
            if fragment in value:
                return True
    return False


def _has_word_marker(values, markers):
    for value in values:
        for marker in markers:
            if (
                value == marker
                or value.startswith(marker + "_")
                or value.endswith("_" + marker)
                or ("_" + marker + "_") in value
            ):
                return True
    return False


def _assignment_targets(tokens, deadline=None):
    significant = st_lexer.significant(tokens)
    rows = []
    for index, token in enumerate(significant[:-1]):
        if deadline is not None and index % 256 == 0:
            reference_index._check_deadline(deadline, "lint_analysis")
        if token.get("kind") != "identifier":
            continue
        if significant[index + 1].get("value") == ":=":
            rows.append(token)
    return rows


def _finding(rule_id, path, token, message, evidence, safety_relevant=False):
    return {
        "ruleId": rule_id,
        "severity": "review",
        "confidence": "heuristic",
        "path": path,
        "location": {
            "line": token.get("line") if token else None,
            "column": token.get("column") if token else None,
        },
        "message": message,
        "evidence": evidence,
        "safetyRelevant": bool(safety_relevant),
        "autoFixAvailable": False,
    }


def lint_control_logic(project, args):
    # Reuse the bounded source/token snapshot from the index.  Re-reading and
    # re-lexing every object here would bypass the source, token, and duration
    # limits that make this handler safe on the IDE Timer thread.
    index = reference_index.build_index(project, args, include_internal=True)
    internal = index.pop("_internal", {})
    deadline = internal.get("deadline")
    threshold = args.get("booleanThreshold", 20)
    try:
        threshold = int(threshold)
    except Exception:
        raise ValueError("booleanThreshold must be an integer")
    if threshold < 5 or threshold > 100:
        raise ValueError("booleanThreshold must be between 5 and 100")

    declarations_by_path = {}
    for row in index["declarations"]:
        declarations_by_path.setdefault(row["sourcePath"], []).append(row)

    findings = []
    for summary in internal.get("objects", []):
        path = summary.get("path")
        if summary.get("objectType") not in (
            "PRG", "FUNCTION_BLOCK", "FUNCTION", "METHOD"
        ):
            continue
        try:
            reference_index._check_deadline(deadline, "lint_analysis")
        except reference_index._IndexLimit as ex:
            reference_index._record_limit(
                index["coverage"]["issues"],
                ex,
                index["coverage"]["limits"],
            )
            index["coverage"]["complete"] = False
            break
        key = summary.get("guid") or path
        sections = internal.get("objectTokens", {}).get(key)
        if sections is None:
            # The index already records why this bounded snapshot is absent.
            continue
        declaration_tokens = sections.get("declaration", [])
        implementation_tokens = sections.get("implementation", [])

        try:
            identifiers = _normalized_identifiers(
                declaration_tokens + implementation_tokens, deadline
            )
            assignments = _assignment_targets(implementation_tokens, deadline)
        except reference_index._IndexLimit as ex:
            reference_index._record_limit(
                index["coverage"]["issues"],
                ex,
                index["coverage"]["limits"],
            )
            index["coverage"]["complete"] = False
            break
        assigned_names = set(row.get("normalized") for row in assignments)

        bool_variables = [
            row for row in declarations_by_path.get(path, [])
            if row.get("normalizedTypeName") == "BOOL"
        ]
        if len(bool_variables) >= threshold:
            findings.append(
                _finding(
                    "maintainability.boolean_state_scatter", path, None,
                    "Many BOOL declarations may be replacing an explicit state model",
                    "%s BOOL declarations (threshold %s)" % (
                        len(bool_variables), threshold
                    ),
                )
            )

        if "CASE" in identifiers:
            has_error = _has_fragment(identifiers, ("ERROR", "FAULT"))
            has_reset = _has_fragment(identifiers, ("RESET", "RECOVER"))
            if not has_error or not has_reset:
                findings.append(
                    _finding(
                        "state_machine.missing_error_or_reset", path, None,
                        "CASE-based sequence has no lexically visible Error/Fault and Reset/Recover branch",
                        "errorBranch=%s, resetBranch=%s" % (has_error, has_reset),
                        True,
                    )
                )

        action_targets = [
            row for row in assignments
            if row.get("normalized", "").startswith(ACTION_PREFIXES)
        ]
        if action_targets:
            has_timeout = _has_fragment(
                identifiers, ("TIMEOUT", "TIMER", "TON", "TOF", "TP")
            )
            if not has_timeout:
                findings.append(
                    _finding(
                        "action.timeout_not_visible", path, action_targets[0],
                        "An action assignment has no lexically visible timeout handling",
                        "target=%s" % action_targets[0].get("value"), True,
                    )
                )
            has_interlock = _has_word_marker(
                identifiers,
                ("INTERLOCK", "PERMIT", "SAFE", "READY", "ENABLE_CONDITION"),
            )
            if not has_interlock:
                findings.append(
                    _finding(
                        "action.interlock_not_visible", path, action_targets[0],
                        "An action assignment has no lexically visible permit/interlock condition",
                        "target=%s" % action_targets[0].get("value"), True,
                    )
                )

        alarm_targets = [
            row for row in assignments
            if "ALARM" in row.get("normalized", "")
            or row.get("normalized", "").startswith("ALM")
        ]
        if alarm_targets and not _has_fragment(
            identifiers, ("RESET", "ACK", "LATCH", "HOLD")
        ):
            findings.append(
                _finding(
                    "alarm.reset_or_latch_not_visible", path, alarm_targets[0],
                    "Alarm assignment has no lexically visible latch, acknowledge, or reset handling",
                    "target=%s" % alarm_targets[0].get("value"), True,
                )
            )

        # Feedback-looking symbols should normally be inputs, not assignment
        # targets.  This check reports only; it never rewrites control logic.
        feedback_targets = [
            name for name in assigned_names
            if name.startswith("FB_") or name.startswith("FEEDBACK")
        ]
        if feedback_targets:
            token = [
                row for row in assignments
                if row.get("normalized") in feedback_targets
            ][0]
            findings.append(
                _finding(
                    "command_feedback.feedback_is_written", path, token,
                    "A feedback-looking symbol is assigned by control logic",
                    "target=%s" % token.get("value"), True,
                )
            )

        identity = _normalize("%s %s" % (summary.get("name"), path))
        if _has_fragment(set((identity,)), COMMUNICATION_MARKERS) and not _has_fragment(
            identifiers,
            ("QUALITY", "VALID", "TIMESTAMP", "STALE", "HEARTBEAT", "WATCHDOG"),
        ):
            findings.append(
                _finding(
                    "communication.freshness_not_visible", path, None,
                    "Communication-related object has no lexically visible quality/freshness state",
                    "object=%s" % summary.get("name"),
                )
            )

    try:
        reference_index._check_deadline(deadline, "lint_result_assembly")
    except reference_index._IndexLimit as ex:
        reference_index._record_limit(
            index["coverage"]["issues"],
            ex,
            index["coverage"]["limits"],
        )
        index["coverage"]["complete"] = False

    return {
        "analysisKind": "conservative_industrial_st_review",
        "projectPath": st_common.to_text(project.path),
        "projectDirty": bool(project.dirty),
        "findingCount": len(findings),
        "findings": findings,
        "coverage": index["coverage"],
        "limitations": [
            "Findings are lexical heuristics and require an engineer to inspect process context.",
            "Absence of a finding is not proof of safe interlocks, timing, alarm, or communications.",
            "The command is read-only and never modifies safety-related logic.",
        ],
    }


def run(project, args, context=None):
    operation = (args or {}).get("operation")
    dirty_before = bool(project.dirty)
    if operation == "index":
        result = reference_index.build_index(project, args)
    elif operation == "impact":
        result = reference_index.analyze_impact(project, args)
    elif operation == "lint":
        result = lint_control_logic(project, args)
    else:
        raise ValueError("Unsupported reference analysis operation: %s" % operation)
    dirty_after = bool(project.dirty)
    if dirty_after != dirty_before:
        raise RuntimeError("Read-only reference analysis changed project dirty state")
    return {
        "operation": operation,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": dirty_after,
        "result": result,
        "diagnostics": [],
    }
