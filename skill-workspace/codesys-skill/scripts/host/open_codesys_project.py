from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Launch CODESYS or HCPWorks3 and open a project in the IDE."
    )
    parser.add_argument("--exe", required=True, help="Path to CODESYS.exe or HCPWorks3.exe")
    parser.add_argument("--profile", help="Optional CODESYS profile name")
    parser.add_argument(
        "--additionalfolder",
        help="Optional absolute AdditionalFolders path for Installer-based instances",
    )
    parser.add_argument("--project", required=True, help="Path to the .project file to open")
    parser.add_argument("--dry-run", action="store_true", help="Print the command and exit")
    return parser


def build_command(args: argparse.Namespace) -> list[str]:
    project_path = str(Path(args.project).resolve())
    script_path = str((Path(__file__).resolve().parents[1] / "codesys" / "open_project_in_ide.py").resolve())
    command = [args.exe]
    if args.profile:
        command.append(f'--profile="{args.profile}"')
    if args.additionalfolder:
        command.append(f"--additionalfolder={args.additionalfolder}")
    command.append(f"--runscript={script_path}")
    command.append(f"--scriptargs:{project_path}")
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


def quote_powershell_single(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_elevated_powershell_command(command: list[str]) -> str:
    argument_list = "@(" + ", ".join(quote_powershell_single(arg) for arg in command[1:]) + ")"
    return (
        "$process = Start-Process "
        "-FilePath "
        + quote_powershell_single(command[0])
        + " -ArgumentList "
        + argument_list
        + " -Verb RunAs -PassThru; "
        + "if ($process) { $process.Id }"
    )


def launch_elevated(command: list[str]) -> tuple[int, str, str]:
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            build_elevated_powershell_command(command),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode, completed.stdout, completed.stderr


def main() -> int:
    args = build_parser().parse_args()
    command = build_command(args)
    payload = {"command": command}

    if args.dry_run:
        print(json.dumps(payload, indent=2))
        return 0

    project_path = Path(args.project)
    if not project_path.exists():
        print(
            json.dumps(
                {
                    "status": "project_not_found",
                    "project_path": str(project_path),
                    "command": command,
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2

    try:
        process_command = build_windows_command_line(command) if os.name == "nt" else command
        process = subprocess.Popen(process_command)
    except OSError as exc:
        if os.name == "nt" and getattr(exc, "winerror", None) == 740:
            returncode, stdout_text, stderr_text = launch_elevated(command)
            if returncode == 0:
                print(
                    json.dumps(
                        {
                            "status": "elevated_start_requested",
                            "pid": stdout_text.strip() or None,
                            "command": command,
                            "project_path": str(project_path.resolve()),
                        },
                        indent=2,
                    )
                )
                return 0
            print(
                json.dumps(
                    {
                        "status": "elevation_failed",
                        "command": command,
                        "stdout": stdout_text,
                        "stderr": stderr_text,
                    },
                    indent=2,
                ),
                file=sys.stderr,
            )
            return returncode or 1
        print(
            json.dumps(
                {
                    "status": "launch_error",
                    "command": command,
                    "error": str(exc),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 1

    print(
        json.dumps(
            {
                "status": "started",
                "pid": process.pid,
                "command": command,
                "project_path": str(project_path.resolve()),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
