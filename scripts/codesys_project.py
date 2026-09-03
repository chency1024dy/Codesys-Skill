#!/usr/bin/env python3
"""Discover CODESYS once, cache its path per project, and open the project."""

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


CACHE_NAME = ".codesys-ide.json"
SCHEMA_VERSION = 1


def resolve_project_file(value: str) -> Path:
    candidate = Path(value).expanduser().resolve()
    if candidate.is_file():
        if candidate.suffix.lower() != ".project":
            raise ValueError("Expected a .project file: %s" % candidate)
        return candidate
    if candidate.is_dir():
        matches = sorted(candidate.glob("*.project"))
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise ValueError("No .project file exists in %s" % candidate)
        raise ValueError(
            "More than one .project file exists in %s; pass one file path"
            % candidate
        )
    raise ValueError("Project path does not exist: %s" % candidate)


def write_json_atomic(path: Path, value: dict) -> None:
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_path, path)


def valid_executable(value) -> Path | None:
    if not value:
        return None
    candidate = Path(str(value).strip().strip('"')).expanduser()
    try:
        candidate = candidate.resolve()
    except OSError:
        return None
    if candidate.is_file() and candidate.name.lower() == "codesys.exe":
        return candidate
    return None


def load_cache(project_file: Path) -> dict | None:
    cache_path = project_file.parent / CACHE_NAME
    if not cache_path.is_file():
        return None
    try:
        value = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    executable = valid_executable(value.get("exePath"))
    if value.get("schemaVersion") != SCHEMA_VERSION or executable is None:
        return None
    value["exePath"] = str(executable)
    value["cachePath"] = str(cache_path)
    value["cacheUsed"] = True
    return value


def strip_display_icon(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith('"') and '"' in text[1:]:
        text = text[1 : text.find('"', 1)]
    else:
        text = text.split(",", 1)[0].strip().strip('"')
    return text


def add_candidate(candidates: list, executable, **metadata) -> None:
    path = valid_executable(executable)
    if path is None:
        return
    key = os.path.normcase(str(path))
    if any(item["key"] == key for item in candidates):
        return
    item = {
        "key": key,
        "exePath": str(path),
        "displayName": metadata.get("displayName"),
        "displayVersion": metadata.get("displayVersion"),
        "fileVersion": metadata.get("fileVersion"),
        "profile": metadata.get("profile"),
        "culture": metadata.get("culture"),
        "discoverySource": metadata.get("discoverySource"),
    }
    candidates.append(item)


def registry_candidates() -> list:
    if os.name != "nt":
        return []
    import winreg

    candidates = []
    locations = (
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
        (winreg.HKEY_CURRENT_USER, 0),
    )
    uninstall_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive, view in locations:
        try:
            root = winreg.OpenKey(hive, uninstall_path, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        try:
            key_count = winreg.QueryInfoKey(root)[0]
            for index in range(key_count):
                try:
                    child_name = winreg.EnumKey(root, index)
                    child = winreg.OpenKey(root, child_name)
                except OSError:
                    continue
                try:
                    def read_value(name):
                        try:
                            return winreg.QueryValueEx(child, name)[0]
                        except OSError:
                            return None

                    display_name = read_value("DisplayName")
                    if "codesys" not in str(display_name or "").lower():
                        continue
                    display_version = read_value("DisplayVersion")
                    install_location = read_value("InstallLocation")
                    display_icon = strip_display_icon(read_value("DisplayIcon"))
                    metadata = {
                        "displayName": display_name,
                        "displayVersion": display_version,
                        "fileVersion": None,
                        "profile": None,
                        "culture": None,
                        "discoverySource": "UninstallRegistry",
                    }
                    add_candidate(candidates, display_icon, **metadata)
                    if install_location:
                        root_path = Path(str(install_location))
                        for relative in (
                            Path("CODESYS/Common/CODESYS.exe"),
                            Path("Common/CODESYS.exe"),
                            Path("CODESYS.exe"),
                        ):
                            add_candidate(
                                candidates,
                                root_path / relative,
                                **metadata,
                            )
                finally:
                    child.Close()
        finally:
            root.Close()
    return candidates


def filesystem_candidates(existing: list) -> list:
    candidates = list(existing)
    roots = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(variable)
        if value:
            roots.append(Path(value))
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        roots.append(Path(local_app_data) / "Programs")
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in (
            "CODESYS*/CODESYS/Common/CODESYS.exe",
            "CODESYS*/Common/CODESYS.exe",
        ):
            for executable in root.glob(pattern):
                add_candidate(
                    candidates,
                    executable,
                    displayName=executable.parent.parent.name,
                    displayVersion=None,
                    fileVersion=None,
                    profile=None,
                    culture=None,
                    discoverySource="ProgramFilesScan",
                )
    path_executable = shutil.which("CODESYS.exe")
    if path_executable:
        add_candidate(
            candidates,
            path_executable,
            displayName="CODESYS",
            displayVersion=None,
            fileVersion=None,
            profile=None,
            culture=None,
            discoverySource="PATH",
        )
    return candidates


def version_key(candidate: dict) -> tuple:
    value = " ".join(
        str(candidate.get(name) or "")
        for name in ("displayVersion", "fileVersion", "displayName", "exePath")
    )
    numbers = [int(part) for part in re.findall(r"\d+", value)]
    return tuple((numbers + [0] * 8)[:8])


def discover_executable(explicit_path=None) -> dict:
    if explicit_path:
        executable = valid_executable(explicit_path)
        if executable is None:
            raise ValueError("Invalid CODESYS executable: %s" % explicit_path)
        return {
            "schemaVersion": SCHEMA_VERSION,
            "exePath": str(executable),
            "displayName": executable.parent.parent.name,
            "displayVersion": None,
            "fileVersion": None,
            "profile": None,
            "culture": None,
            "discoverySource": "ExplicitPath",
            "cacheUsed": False,
        }

    candidates = filesystem_candidates(registry_candidates())
    if not candidates:
        raise RuntimeError("No CODESYS.exe installation was found")
    candidates.sort(key=version_key, reverse=True)
    selected = dict(candidates[0])
    selected.pop("key", None)
    selected["schemaVersion"] = SCHEMA_VERSION
    selected["cacheUsed"] = False
    return selected


def save_cache(project_file: Path, metadata: dict) -> Path:
    cache_path = project_file.parent / CACHE_NAME
    value = {
        "schemaVersion": SCHEMA_VERSION,
        "exePath": metadata.get("exePath"),
        "displayName": metadata.get("displayName"),
        "displayVersion": metadata.get("displayVersion"),
        "fileVersion": metadata.get("fileVersion"),
        "profile": metadata.get("profile"),
        "culture": metadata.get("culture"),
        "discoverySource": metadata.get("discoverySource"),
        "discoveredAtUtc": datetime.now(timezone.utc).isoformat(),
    }
    write_json_atomic(cache_path, value)
    return cache_path


def window_title_matches_project(title, project_file: Path) -> bool:
    """Match one complete project filename in a CODESYS window title."""
    title = str(title or "")
    if re.search(r"\bCODESYS\b", title, re.IGNORECASE) is None:
        return False
    project_name = Path(project_file).name
    if not project_name:
        return False
    pattern = r"(?<![\w.-])%s(?![\w.-])" % re.escape(project_name)
    return re.search(pattern, title, re.IGNORECASE) is not None


def find_project_windows(project_file: Path) -> list:
    if os.name != "nt":
        return []
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HWND,
        wintypes.LPARAM,
    )
    matches = []

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buffer, len(title_buffer))
        title = title_buffer.value
        if window_title_matches_project(title, project_file):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            matches.append(
                {"pid": pid.value, "windowHandle": int(hwnd), "title": title}
            )
        return True

    callback_ref = callback_type(callback)
    user32.EnumWindows(callback_ref, 0)
    return matches


def choose_metadata(project_file, explicit_path, refresh) -> dict:
    if not refresh and not explicit_path:
        cached = load_cache(project_file)
        if cached is not None:
            return cached
    return discover_executable(explicit_path)


def open_project(project_file, metadata, culture, wait_seconds, dry_run) -> dict:
    existing = find_project_windows(project_file)
    arguments = [metadata["exePath"]]
    selected_culture = culture or metadata.get("culture")
    if selected_culture:
        arguments.append("--culture=%s" % selected_culture)
    arguments.append("--project=%s" % project_file)

    if existing:
        if not dry_run and not metadata.get("cacheUsed"):
            save_cache(project_file, metadata)
        return {
            "ok": True,
            "action": "already_open",
            "projectFile": str(project_file),
            "codesysExe": metadata["exePath"],
            "cacheUsed": bool(metadata.get("cacheUsed")),
            "window": existing[0],
            "arguments": arguments,
            "dryRun": dry_run,
        }

    if dry_run:
        return {
            "ok": True,
            "action": "would_open",
            "projectFile": str(project_file),
            "codesysExe": metadata["exePath"],
            "cacheUsed": bool(metadata.get("cacheUsed")),
            "arguments": arguments,
            "dryRun": True,
        }

    process = subprocess.Popen(arguments, cwd=str(project_file.parent))
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        windows = find_project_windows(project_file)
        if windows:
            cache_path = save_cache(project_file, metadata)
            return {
                "ok": True,
                "action": "opened",
                "projectFile": str(project_file),
                "codesysExe": metadata["exePath"],
                "cachePath": str(cache_path),
                "cacheUsed": bool(metadata.get("cacheUsed")),
                "launcherPid": process.pid,
                "window": windows[0],
                "arguments": arguments,
                "dryRun": False,
            }
        if process.poll() is not None:
            raise RuntimeError(
                "CODESYS exited before opening the project (exit code %s)"
                % process.returncode
            )
        time.sleep(0.2)
    raise TimeoutError(
        "Timed out waiting for the CODESYS project window; use --wait-seconds"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("discover", "open"))
    parser.add_argument("project", help="Path to a .project file or directory")
    parser.add_argument("--codesys-exe")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--culture")
    parser.add_argument("--wait-seconds", type=float, default=30.0)
    parser.add_argument("--dry-run", action="store_true")
    options = parser.parse_args()

    try:
        project_file = resolve_project_file(options.project)
        metadata = choose_metadata(
            project_file,
            options.codesys_exe,
            options.refresh,
        )
        if options.command == "discover":
            cache_path = None
            if not options.dry_run:
                cache_path = save_cache(project_file, metadata)
            result = {
                "ok": True,
                "action": "discovered",
                "projectFile": str(project_file),
                "codesysExe": metadata["exePath"],
                "cacheUsed": bool(metadata.get("cacheUsed")),
                "cachePath": str(cache_path) if cache_path else None,
                "metadata": metadata,
                "dryRun": options.dry_run,
            }
        else:
            result = open_project(
                project_file,
                metadata,
                options.culture,
                options.wait_seconds,
                options.dry_run,
            )
    except Exception as ex:
        result = {"ok": False, "error": str(ex)}

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
