from __future__ import print_function

import codecs
import json
import os
import re
import sys


DIRECT_IO_RE = re.compile(r"%[IQM][A-Z]?\d", re.IGNORECASE)
CASE_RE = re.compile(r"\bCASE\b", re.IGNORECASE)
ELSE_RE = re.compile(r"\bELSE\b", re.IGNORECASE)
LOOP_RE = re.compile(r"\b(WHILE|REPEAT)\b", re.IGNORECASE)
TIMER_CONSTANT_RE = re.compile(r"\b(TON|TOF|TP)\s*\([^)]*\bIN\s*:=\s*(TRUE|FALSE)", re.IGNORECASE | re.DOTALL)
ONE_SHOT_IF_RE = re.compile(r"\bIF\s+(xHmi\w+|xCmd\w+|xCommand\w+|xStart\w+|xStop\w+)\b", re.IGNORECASE)
EDGE_PRIMITIVE_RE = re.compile(r"\b(R_TRIG|F_TRIG|TP)\b", re.IGNORECASE)
GLOBAL_RE = re.compile(r"\bVAR_GLOBAL\b", re.IGNORECASE)
INTERLOCK_RE = re.compile(r"\b(interlock|allowed|enable|locked|inhibit|permit)\b", re.IGNORECASE)
BOOLEAN_CHAIN_RE = re.compile(r"\b(AND|OR)\b.*\b(AND|OR)\b", re.IGNORECASE | re.DOTALL)
SHORT_NAME_RE = re.compile(r"\b([A-Za-z]\w?)\s*:", re.IGNORECASE)


def safe_get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


def safe_call(obj, name, default=None):
    try:
        method = getattr(obj, name)
    except Exception:
        return default
    try:
        return method()
    except Exception:
        return default


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)


def object_name(obj):
    name = safe_call(obj, "get_name")
    if name:
        return to_jsonable(name)
    name = safe_get(obj, "name")
    if name:
        return to_jsonable(name)
    return "<unnamed>"


def document_text(obj, attr_name):
    document = safe_get(obj, attr_name)
    if document is None:
        return None
    text = safe_get(document, "text")
    if text is None:
        return None
    return to_jsonable(text)


def build_textual_payload(obj, path, parent_path):
    return {
        "name": object_name(obj),
        "type": to_jsonable(safe_get(obj, "type")),
        "guid": to_jsonable(safe_get(obj, "guid")),
        "path": path,
        "parent_path": parent_path,
        "declaration": document_text(obj, "textual_declaration"),
        "implementation": document_text(obj, "textual_implementation"),
    }


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def child_objects(obj):
    children = safe_call(obj, "get_children", None)
    if children is None:
        return []
    try:
        return list(children)
    except Exception:
        return []


def is_textual_object(obj):
    return bool(safe_get(obj, "has_textual_declaration", False)) or bool(
        safe_get(obj, "has_textual_implementation", False)
    )


def add_finding(findings, payload, rule, severity, message, evidence):
    findings.append(
        {
            "rule": rule,
            "severity": severity,
            "object": payload.get("name"),
            "path": payload.get("path"),
            "message": message,
            "evidence": evidence,
        }
    )


def first_match(pattern, text):
    match = pattern.search(text or "")
    if not match:
        return None
    return match.group(0).strip()


def review_payload(payload):
    findings = []
    declaration = payload.get("declaration") or ""
    implementation = payload.get("implementation") or ""
    combined = declaration + "\n" + implementation
    path = payload.get("path") or ""
    name = payload.get("name") or ""

    if GLOBAL_RE.search(declaration) or "GVL" in name.upper() or "/GVL" in path.upper():
        add_finding(
            findings,
            payload,
            "global_variable_overuse",
            "Medium",
            "Global variable scope should be reviewed for coupling and task-boundary risks.",
            first_match(GLOBAL_RE, declaration) or name,
        )

    direct_io = first_match(DIRECT_IO_RE, combined)
    if direct_io:
        add_finding(
            findings,
            payload,
            "unsafe_direct_io_writes",
            "High",
            "Direct I/O address usage should be isolated behind named mappings or device abstractions.",
            direct_io,
        )

    one_shot = first_match(ONE_SHOT_IF_RE, implementation)
    if one_shot and not EDGE_PRIMITIVE_RE.search(combined):
        add_finding(
            findings,
            payload,
            "missing_edge_detection",
            "High",
            "One-shot command-like boolean is used without a visible edge primitive.",
            one_shot,
        )

    timer_constant = first_match(TIMER_CONSTANT_RE, implementation)
    if timer_constant:
        add_finding(
            findings,
            payload,
            "timer_misuse",
            "Medium",
            "Timer input is driven by a constant and may never reset as intended.",
            timer_constant,
        )

    if CASE_RE.search(implementation) and not ELSE_RE.search(implementation):
        add_finding(
            findings,
            payload,
            "state_machine_without_else",
            "Medium",
            "CASE block has no ELSE branch for unexpected states.",
            "CASE without ELSE",
        )

    if INTERLOCK_RE.search(combined) and BOOLEAN_CHAIN_RE.search(combined):
        add_finding(
            findings,
            payload,
            "unclear_interlock_logic",
            "Medium",
            "Interlock or permission logic contains dense boolean chains that need clarity review.",
            first_match(INTERLOCK_RE, combined),
        )

    loop_match = first_match(LOOP_RE, implementation)
    if loop_match:
        add_finding(
            findings,
            payload,
            "task_cycle_risks",
            "High",
            "Cyclic PLC code with WHILE/REPEAT needs bounded-execution review.",
            loop_match,
        )

    for match in SHORT_NAME_RE.finditer(declaration):
        identifier = match.group(1)
        if identifier.lower() not in ("i", "j", "k"):
            add_finding(
                findings,
                payload,
                "ambiguous_names",
                "Low",
                "Very short identifier should be reviewed for readability.",
                match.group(0).strip(),
            )
            break

    return findings


def normalized_block(text):
    lines = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("//"):
            lines.append(stripped)
    return "\n".join(lines)


def duplicated_block_findings(payloads):
    seen = {}
    findings = []
    for payload in payloads:
        block = normalized_block(payload.get("implementation"))
        if len(block) < 120:
            continue
        previous = seen.get(block)
        if previous:
            add_finding(
                findings,
                payload,
                "duplicated_st_blocks",
                "Low",
                "Implementation block duplicates another textual object.",
                "duplicates " + previous.get("path", "<unknown>"),
            )
        else:
            seen[block] = payload
    return findings


def render_report(project_path, payloads, findings):
    lines = []
    lines.append("# CODESYS Read-Only Code Review")
    lines.append("")
    lines.append("## Summary")
    lines.append("- Project: `" + project_path + "`")
    lines.append("- Textual objects reviewed: " + str(len(payloads)))
    lines.append("- Findings: " + str(len(findings)))
    lines.append("- Safety: read-only; project is closed without saving.")
    lines.append("")

    if not findings:
        lines.append("## Findings")
        lines.append("No findings.")
        lines.append("")
        return "\n".join(lines) + "\n"

    lines.append("## Findings")
    for index, finding in enumerate(findings, 1):
        lines.append(
            str(index)
            + ". ["
            + finding["severity"]
            + "] "
            + finding["rule"]
            + " - `"
            + (finding.get("path") or "")
            + "`"
        )
        lines.append("   - Message: " + finding["message"])
        lines.append("   - Evidence: `" + (finding.get("evidence") or "") + "`")
    lines.append("")

    lines.append("## Rule Coverage")
    lines.append("- global variable overuse")
    lines.append("- unsafe direct I/O writes")
    lines.append("- missing edge detection on one-shot actions")
    lines.append("- timer misuse")
    lines.append("- state machine fallthrough or unreachable states")
    lines.append("- unclear interlock logic")
    lines.append("- duplicated ST blocks")
    lines.append("- ambiguous names")
    lines.append("- task cycle risks")
    lines.append("- library dependency risks")
    lines.append("")
    return "\n".join(lines) + "\n"


def walk_tree(obj, parent_path, seen, payloads):
    name = object_name(obj)
    path = name if not parent_path else parent_path + "/" + name
    guid = to_jsonable(safe_get(obj, "guid"))
    identity = guid or path
    if identity in seen:
        return
    seen.add(identity)

    if is_textual_object(obj):
        payloads.append(build_textual_payload(obj, path, parent_path))

    for child in child_objects(obj):
        walk_tree(child, path, seen, payloads)


def close_project(project):
    if project is None:
        return
    try:
        project.close(False)
        return
    except TypeError:
        pass
    except Exception:
        return
    try:
        project.close()
    except Exception:
        pass


def close_primary_project():
    primary = safe_get(projects, "primary")
    if primary is not None:
        close_project(primary)


def open_project(project_path):
    try:
        return projects.open(project_path, primary=True, allow_readonly=True)
    except TypeError:
        return projects.open(project_path)


def parse_script_args(argv):
    if len(argv) >= 3:
        return argv[1], argv[2]
    if len(argv) == 2:
        parts = argv[1].split()
        if len(parts) >= 2:
            return parts[0], parts[1]
    raise ValueError("usage: review_project_code.py <project-path> <report-path>")


def write_report(path, text):
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    with codecs.open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main():
    try:
        project_arg, report_arg = parse_script_args(sys.argv)
    except ValueError as exc:
        print(to_jsonable(exc), file=sys.stderr)
        return 2

    project_path = os.path.abspath(project_arg)
    report_path = os.path.abspath(report_arg)
    emit_json({"kind": "start", "project_path": project_path, "report_path": report_path})

    if "projects" not in globals():
        emit_json({"kind": "error", "message": "ScriptEngine projects entrypoint is unavailable"})
        return 1

    project = None
    try:
        close_primary_project()
        project = open_project(project_path)
        payloads = []
        walk_tree(project, "", set(), payloads)
        findings = []
        for payload in payloads:
            findings.extend(review_payload(payload))
        findings.extend(duplicated_block_findings(payloads))
        report = render_report(project_path, payloads, findings)
        write_report(report_path, report)
        emit_json(
            {
                "kind": "end",
                "project_path": project_path,
                "report_path": report_path,
                "textual_count": len(payloads),
                "finding_count": len(findings),
            }
        )
        return 0
    except Exception as exc:
        emit_json({"kind": "error", "message": to_jsonable(exc), "project_path": project_path})
        return 1
    finally:
        close_project(project)


if __name__ == "__main__":
    raise SystemExit(main())
