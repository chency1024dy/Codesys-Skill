# HCPWorks3 Environment Notes

## Purpose
Record the concrete HCPWorks3 executable, profile assumptions, and observed command-line and ScriptEngine behavior on this machine.

## Expected Target
- Executable: `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe`

## Phase 1 Findings

### Executable Path
- Confirmed present at `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe`.

### `--noUI` Behavior
- Not directly verified, because the executable could not be started from this non-elevated session.
- Planned invocation shape:
  - `--runscript=scripts\codesys\inspect_environment.py`
  - `--scriptargs:probe`
  - `--noUI`

### `--runscript` Behavior
- Not yet verified in this worktree.
- The Python host launcher attempted a direct process launch and failed before HCPWorks3 started with `WinError 740` ("the requested operation requires elevation").
- A second attempt using a `start /b /wait` style wrapper also failed to produce script output and returned exit code `1`.
- A follow-up attempt with an explicit `--profile="HCP Works3 V1.3.0"` still failed with the same `WinError 740` before HCPWorks3 began script execution.

### Profile Requirement
- `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Profiles\HCP Works3 V1.3.0.profile.xml` exists and confirms a named HCPWorks3 profile is installed.
- A host-launcher retry with `--profile="HCP Works3 V1.3.0"` still failed before process startup, so profile selection is not the root cause of the current headless launch failure.
- Whether HCPWorks3 requires this profile for successful ScriptEngine execution after elevation remains unverified.

### Observed Stdout / Stderr Behavior
- `artifacts/inspect_environment.stdout.txt`: created, zero bytes
- `artifacts/inspect_environment.stderr.txt`: created, zero bytes
- Interpretation: the launcher failed before the script emitted `SCRIPT_OK`, so there is no proof yet that stdout/stderr capture works once HCPWorks3 successfully starts.

### Current External Blocker
- HCPWorks3 appears to require elevated launch permissions on this machine.
- The blocker persists even when an explicit HCPWorks3 profile is supplied.
- Phase 1 host-side tooling is complete, but the ScriptEngine runtime probe cannot be fully validated until HCPWorks3 is started from an elevated session or its elevation requirement is removed.
