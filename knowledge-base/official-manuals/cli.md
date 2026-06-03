# CODESYS CLI Manual Notes

## Purpose
Working notes sourced from the official CODESYS command-line manual for Phase 1 validation and later skill references.

## Official Sources
- https://content.helpme-codesys.com/en/CODESYS%20Development%20System/_cds_commandline.html
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_starting_script_via_command_line.html

## Notes
- The command-line entry point is `CODESYS.exe` with `--<Option>` arguments.
- If multiple instances are installed via the CODESYS Installer, `--additionalfolder` is required in addition to `--profile`.
- Paths or option parameters containing spaces or slash-like characters must be quoted.

## Officially Confirmed Options for Phase 1
- Launch targeting: `--profile`, `--additionalfolder`, `--culture`
- Project open/archive: `--project`, `--projectarchive`
- Script execution: `--runscript`, `--scriptargs`, `--noUI`, `--enablescripttracing`, `--textPrompts`
- Comparison mode: `--compare`, `--ignorewhitespace`, `--ignorecomments`, `--ignoreproperties`
- Session behavior: `--skipunlicensedplugins`, `--enableEventLog`, `--ForceDisconnectAfterInactivity`

## Official Launch Notes
- `--profile` must match the profile name exactly as shown by the installed development system.
- When multiple instances of the same CODESYS version were installed with the CODESYS Installer, `--additionalfolder` must be supplied together with `--profile` to bind to the intended instance.
- `--runscript` requires a full script path.
- `--scriptargs` passes arguments into `sys.argv`.
- `--noUI` suppresses the main window and routes script, warning, error, and compiler output to the console streams.
- `--textPrompts` only has effect together with `--noUI`; otherwise default prompt values are accepted automatically.
- `--enableEventLog="CommandManager"` writes command executions to the Windows Event Log and may need an elevated first run.
- `--ForceDisconnectAfterInactivity="<seconds>"` overrides the online disconnect timeout for the current session only.

## Execution Implications for This Skill
- Prefer argument-list launching from the host Python wrapper so quoting is delegated to the CODESYS executable instead of PowerShell string parsing.
- Treat `--noUI` plus redirected stdout/stderr as the default automation mode for read-only probes, extraction, and builds.
- Keep `--textPrompts` opt-in only; unattended runs should not depend on console responses.
- Record whether HCPWorks3 mirrors these options exactly or requires a profile-specific workaround before expanding modifying workflows.

## Validation Follow-Up
- Confirm whether HCPWorks3 accepts the same argument forms unchanged.
- Confirm whether HCPWorks3 requires an explicit `--profile` for `--runscript` in this environment.
