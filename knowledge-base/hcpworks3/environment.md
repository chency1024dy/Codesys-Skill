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

### Profile Requirement
- No explicit `--profile` was provided in the attempted HCPWorks3 runs.
- Whether HCPWorks3 requires a profile for headless ScriptEngine execution remains unverified because elevation blocked startup before argument-level behavior could be observed.

### Observed Stdout / Stderr Behavior
- `artifacts/inspect_environment.stdout.txt`: created, zero bytes
- `artifacts/inspect_environment.stderr.txt`: created, zero bytes
- Interpretation: the launcher failed before the script emitted `SCRIPT_OK`, so there is no proof yet that stdout/stderr capture works once HCPWorks3 successfully starts.

### Current External Blocker
- HCPWorks3 appears to require elevated launch permissions on this machine.
- Phase 1 host-side tooling is complete, but the ScriptEngine runtime probe cannot be fully validated until HCPWorks3 is started from an elevated session or its elevation requirement is removed.
