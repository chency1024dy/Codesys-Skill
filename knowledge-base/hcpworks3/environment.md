# HCPWorks3 Environment Notes

## Purpose
Record the concrete HCPWorks3 executable, profile assumptions, and observed command-line and ScriptEngine behavior on this machine.

## Expected Target
- Executable: `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe`

## Phase 1 Findings

### Executable Path
- Confirmed present at `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe`.

### `--noUI` Behavior
- Verified from an elevated PowerShell wrapper.
- Required invocation shape:
  - `--profile="HCP Works3 V1.3.0"`
  - `--runscript=C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\scripts\codesys\inspect_environment.py`
  - `--scriptargs:probe`
  - `--noUI`
- Non-elevated launches still fail before startup with `WinError 740`.

### `--runscript` Behavior
- Verified from an elevated PowerShell wrapper.
- The Python host launcher attempted a direct process launch and failed before HCPWorks3 started with `WinError 740` ("the requested operation requires elevation").
- A follow-up retry confirmed the launcher now renders an absolute `--runscript=...` path correctly, but HCPWorks3 still aborts before startup with the same `WinError 740`.
- A second attempt using a `start /b /wait` style wrapper also failed to produce script output and returned exit code `1`.
- A follow-up attempt with an explicit `--profile="HCP Works3 V1.3.0"` still failed with the same `WinError 740` before HCPWorks3 began script execution.
- An elevated run with `--profile="HCP Works3 V1.3.0"` executed `inspect_environment.py` and wrote `SCRIPT_OK` to `artifacts/inspect_environment.stdout.txt`.

### Profile Requirement
- `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Profiles\HCP Works3 V1.3.0.profile.xml` exists and confirms a named HCPWorks3 profile is installed.
- A host-launcher retry with `--profile="HCP Works3 V1.3.0"` still failed before process startup, so profile selection is not the root cause of the current headless launch failure.
- HCPWorks3 requires `--profile="HCP Works3 V1.3.0"` for `--noUI` runs.
- Passing the profile without preserving quotes causes HCPWorks3 to report that `--profile="profile name"` is required.

### Observed Stdout / Stderr Behavior
- `artifacts/inspect_environment.stdout.txt`: contains `SCRIPT_OK`, `sys.argv`, Python version, `projects available: True`, `system available: True`, and `projects.primary exists: True`.
- `artifacts/inspect_environment.stderr.txt`: contains a log4net configuration warning from HCPWorks3, but the process exits `0`.
- HCPWorks3 ScriptEngine reports Python `2.7.7 (HCPWorks3.exe HCP Works3 V1.3.0, ScriptEngine.plugin 4.0.0.0)`.
- `platform.python_implementation()` cannot parse the HCPWorks3 `sys.version` string, so probes must treat that value as optional.

### Current Operational Requirement
- HCPWorks3 requires elevated launch permissions on this machine.
- HCPWorks3 requires the explicit profile `HCP Works3 V1.3.0` in `--noUI` mode.
- The host launcher uses a Windows command-line rendering path when a profile is supplied so HCPWorks3 receives profile quotes in the form its parser accepts.
