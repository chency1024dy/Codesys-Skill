from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Launch CODESYS or HCPWorks3 with a ScriptEngine script."
    )
    parser.add_argument("--exe", required=True, help="Path to CODESYS.exe or HCPWorks3.exe")
    parser.add_argument("--profile", help="Optional CODESYS profile name")
    parser.add_argument(
        "--additionalfolder",
        help="Optional absolute AdditionalFolders path for Installer-based instances",
    )
    parser.add_argument("--script", required=True, help="Path to the ScriptEngine Python file")
    parser.add_argument("--scriptargs", help="Argument payload to pass through --scriptargs")
    parser.add_argument("--no-ui", action="store_true", help="Pass --noUI")
    parser.add_argument("--trace", action="store_true", help="Pass --enablescripttracing")
    parser.add_argument("--stdout", help="Write captured stdout to this file")
    parser.add_argument("--stderr", help="Write captured stderr to this file")
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=60.0,
        help="Timeout in seconds for the launched process",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print the command and exit")
    return parser


def build_command(args: argparse.Namespace) -> list[str]:
    script_path = str(Path(args.script).resolve())
    command = [args.exe]
    if args.profile:
        command.append(f'--profile="{args.profile}"')
    if args.additionalfolder:
        command.append(f'--additionalfolder={args.additionalfolder}')

    command.append(f'--runscript={script_path}')

    if args.scriptargs is not None:
        command.append(f'--scriptargs:{args.scriptargs}')
    if args.no_ui:
        command.append("--noUI")
    if args.trace:
        command.append("--enablescripttracing")
    return command


def quote_windows_value(value: str) -> str:
    return '"' + value.replace('"', r'\"') + '"'


def build_windows_command_line(command: list[str]) -> str:
    rendered: list[str] = [quote_windows_value(command[0])]
    for arg in command[1:]:
        if arg.startswith("--profile="):
            rendered.append(arg)
        elif arg.startswith("--additionalfolder="):
            rendered.append("--additionalfolder=" + quote_windows_value(arg.split("=", 1)[1]))
        elif arg.startswith("--runscript="):
            rendered.append("--runscript=" + quote_windows_value(arg.split("=", 1)[1]))
        elif arg.startswith("--scriptargs:"):
            rendered.append("--scriptargs:" + quote_windows_value(arg.split(":", 1)[1]))
        else:
            rendered.append(arg)
    return " ".join(rendered)


def write_output(path_value: str | None, content: str) -> None:
    if not path_value:
        return
    path = Path(path_value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    script_path = str(Path(args.script).resolve())
    command = build_command(args)
    payload = {
        "command": command,
        "timeout_seconds": args.timeout_seconds,
        "stdout_path": args.stdout,
        "stderr_path": args.stderr,
        "script_path": script_path,
    }

    if args.dry_run:
        print(json.dumps(payload, indent=2))
        return 0

    try:
        process_command = (
            build_windows_command_line(command)
            if os.name == "nt" and args.profile
            else command
        )
        completed = subprocess.run(
            process_command,
            capture_output=True,
            text=True,
            timeout=args.timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout_text = exc.stdout or ""
        stderr_text = exc.stderr or ""
        write_output(args.stdout, stdout_text)
        write_output(args.stderr, stderr_text)
        error_payload = {
            "status": "timeout",
            "timeout_seconds": args.timeout_seconds,
            "command": command,
            "script_path": script_path,
        }
        print(json.dumps(error_payload, indent=2), file=sys.stderr)
        return 124
    except OSError as exc:
        error_payload = {
            "status": "launch_error",
            "command": command,
            "script_path": script_path,
            "error": str(exc),
        }
        print(json.dumps(error_payload, indent=2), file=sys.stderr)
        return 1

    write_output(args.stdout, completed.stdout)
    write_output(args.stderr, completed.stderr)

    if not args.stdout and completed.stdout:
        print(completed.stdout, end="")
    if not args.stderr and completed.stderr:
        print(completed.stderr, end="", file=sys.stderr)

    if completed.returncode != 0:
        error_payload = {
            "status": "process_failed",
            "returncode": completed.returncode,
            "command": command,
            "script_path": script_path,
        }
        print(json.dumps(error_payload, indent=2), file=sys.stderr)
        return completed.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
