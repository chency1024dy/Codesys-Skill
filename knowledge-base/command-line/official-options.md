# Official CODESYS CLI Options

## Purpose
Catalog supported official command-line options, usage templates, and execution caveats for host launchers.

## Official Sources
- https://content.helpme-codesys.com/en/CODESYS%20Development%20System/_cds_commandline.html
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_starting_script_via_command_line.html

## Notes
- All entries below are sourced from the official CODESYS command-line reference and are intended to drive the host launcher interface.

## Launch Templates

### Standard CODESYS
```powershell
& "<CODESYS install>\CODESYS\Common\CODESYS.exe" `
  --profile="CODESYS V3.5 SP17" `
  --runscript="<script.py>" `
  --scriptargs:'<args>' `
  --noUI
```

### HCPWorks3
```powershell
& "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile="HCP Works3 V1.3.0" `
  --runscript="<script.py>" `
  --scriptargs:'<args>' `
  --noUI
```

### Interactive Project Open
```powershell
python scripts\host\open_codesys_project.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --project "<path-to-project>\RobotTest.project"
```

## Option Catalog

| Option | Purpose | Syntax | When to Use | Risks / Caveats |
| --- | --- | --- | --- | --- |
| `--profile` | Launch a specific CODESYS profile directly. | `--profile="<profile name>"` | Required when multiple profiles exist or when scripts must bind to a specific runtime/toolchain. | Profile name must match exactly; wrong profile may block startup or load the wrong toolchain. |
| `--additionalfolder` | Select a specific instance installed through the CODESYS Installer. | `--additionalfolder="<absolute AdditionalFolders path>"` | Use with `--profile` when multiple instances of the same version are installed. | Path must be absolute and instance-specific; invalid paths can launch the wrong instance or fail startup. |
| `--culture` | Start the UI in a specific language. | `--culture=<culture>` | Useful for predictable UI language and message output during manual runs. | Can change localized output strings, which may affect log parsing. |
| `--project` | Open a project file on launch. | `--project="<path to .project>"` | Use for interactive debugging or project-targeted automation that does not need archive extraction. | Opens the project in place; later workflows must avoid accidental in-place saves. |
| `--projectarchive` | Extract and open a project archive. | `--projectarchive="<path to .projectarchive>"` | Use when validating archive-based rollback or imports. | Extraction location and resulting project path need to be observed; archives may expand generated content. |
| `--runscript` | Execute a Python ScriptEngine file at startup. | `--runscript="<full path to script.py>"` | Primary automation entry point for this skill. | Requires full path; runtime behavior depends on profile/plugins and ScriptEngine availability. |
| `--scriptargs` | Pass positional arguments to the script. | `--scriptargs:'<arg1> <arg2> ... <argn>'` | Use whenever the ScriptEngine script needs a project path, output path, mode, or other parameters. | Quoting rules are easy to get wrong; the host launcher should treat this as one CLI token and let CODESYS populate `sys.argv`. |
| `--noUI` | Run script mode without opening the main window. | `--noUI` | Default for unattended automation and artifact capture. | Prompts are auto-confirmed unless `--textPrompts` is also set; scripts must not depend on interactive UI state. |
| `--enablescripttracing` | Echo each script command in the output. | `--enablescripttracing` | Use when diagnosing ScriptEngine failures or argument handling. | Trace noise can make stdout parsing harder; keep optional in the host launcher. |
| `--textPrompts` | Route prompt dialogs to the command line under `--noUI`. | `--textPrompts` | Use for scripts that intentionally ask the user questions in headless mode. | Without careful input handling, unattended runs may block waiting for console input. |
| `--compare` | Start project comparison immediately. | `--compare="<project1>" "<project2>"` | Useful later for before/after comparisons or archive validation. | Launches comparison mode instead of normal scripting flow; follow-on automation differs. |
| `--ignorewhitespace` | Ignore whitespace differences during project comparison. | `--compare="<project1>" "<project2>" --ignorewhitespace="true"|"false"` | Use for structural comparisons where formatting changes are noise. | Semantically relevant spaces, such as inside string literals, still matter. |
| `--ignorecomments` | Ignore comments during project comparison. | `--compare="<project1>" "<project2>" --ignorecomments="true"|"false"` | Useful for comment-only patch validation. | Can hide intentionally changed documentation or review annotations. |
| `--ignoreproperties` | Ignore object properties during project comparison. | `--compare="<project1>" "<project2>" --ignoreproperties="true"|"false"` | Use when focusing on logic/text changes instead of project metadata. | Can mask meaningful compile settings, permissions, or bitmap/resource differences. |
| `--skipunlicensedplugins` | Skip loading unlicensed components without prompting. | `--skipunlicensedplugins` | Use in unattended automation where plugin prompts would block. | Missing plugins may remove required project capabilities and produce incomplete environments. |
| `--enableEventLog` | Log command executions to the Windows Event Log. | `--enableEventLog="CommandManager"` | Useful for auditing or difficult startup diagnostics. | First use may require admin rights; writes machine-level logs outside the repo. |
| `--ForceDisconnectAfterInactivity` | Override the controller disconnect timeout for the current session. | `--ForceDisconnectAfterInactivity="<seconds>"` | Use for long-running online sessions that need deterministic timeout behavior. | Session-scoped override can alter online behavior; `0` disables auto-disconnect, while valid nonzero values are `10..10800`. |

## Launcher Rules Derived from the Official Docs
- Keep `--profile` before `--additionalfolder` when both are present so the selected instance is unambiguous.
- Pass `--scriptargs:'...'` as one argument payload from the host wrapper; do not let PowerShell split user arguments before CODESYS receives them.
- Reserve `--compare` and its ignore flags for dedicated comparison workflows, not mixed with ScriptEngine runs.
- Prefer `--noUI` for scripted runs and enable `--enablescripttracing` only during diagnosis because trace output increases parsing noise.
