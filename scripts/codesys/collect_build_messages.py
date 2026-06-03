from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


MESSAGE_LINE_RE = re.compile(r"^(?P<object>[^:]+):\s*(?P<severity>Error|Warning|Info|Information|Text):\s*(?P<message>.*)$")


def normalize_severity(value: Any) -> str:
    text = str(value or "").strip()
    lowered = text.lower()
    if "error" in lowered or "错误" in lowered:
        return "Error"
    if "warning" in lowered or "warn" in lowered or "警告" in lowered:
        return "Warning"
    if "info" in lowered or "信息" in lowered:
        return "Information"
    if "text" in lowered:
        return "Text"
    return text or "Unknown"


def normalize_line(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize_json_record(record: dict[str, Any], raw: str) -> dict[str, Any] | None:
    kind = record.get("kind")
    if kind not in {"build_message", "message"}:
        return None
    message_text = str(record.get("message") or "")
    if message_text.startswith("{") and '"kind": "start"' in message_text:
        return None
    return {
        "severity": normalize_severity(record.get("severity")),
        "message": message_text,
        "object": record.get("object"),
        "line": normalize_line(record.get("line")),
        "raw": raw,
    }


def normalize_text_line(line: str) -> dict[str, Any] | None:
    text = line.strip()
    if not text:
        return None

    match = MESSAGE_LINE_RE.match(text)
    if match:
        return {
            "severity": normalize_severity(match.group("severity")),
            "message": match.group("message").strip(),
            "object": match.group("object").strip(),
            "line": None,
            "raw": text,
        }

    severity = normalize_severity(text)
    if severity == "Unknown":
        return None
    return {
        "severity": severity,
        "message": text,
        "object": None,
        "line": None,
        "raw": text,
    }


def normalize_line_record(line: str) -> dict[str, Any] | None:
    text = line.strip()
    if not text:
        return None
    try:
        record = json.loads(text)
    except ValueError:
        return normalize_text_line(text)
    if isinstance(record, dict):
        return normalize_json_record(record, text)
    return None


def normalize_lines(lines: list[str]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for line in lines:
        message = normalize_line_record(line)
        if message is not None:
            messages.append(message)
    return messages


def read_lines(paths: list[str]) -> list[str]:
    lines: list[str] = []
    for path_value in paths:
        path = Path(path_value)
        if not path.exists():
            continue
        lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
    return lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Normalize CODESYS build output into JSON lines.")
    parser.add_argument("paths", nargs="*", help="stdout/stderr files to parse")
    parser.add_argument("--output", help="Optional file to write normalized JSON lines")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    source_lines = read_lines(args.paths) if args.paths else sys.stdin.read().splitlines()
    messages = normalize_lines(source_lines)
    output = "".join(json.dumps(message, ensure_ascii=False, sort_keys=True) + "\n" for message in messages)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 1 if any(message["severity"] == "Error" for message in messages) else 0


if __name__ == "__main__":
    raise SystemExit(main())
