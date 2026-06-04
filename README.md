# CODESYS Skill

[中文说明](./README.zh-CN.md)

`codesys-skill` is a Codex skill for working with CODESYS 3.5 and HCPWorks3 PLC projects through official command-line entry points and ScriptEngine automation.

It is designed for both:

- users who want to install and use the skill in Codex
- contributors who want to extend the scripts, references, and workflows behind it

## What It Does

This skill helps Codex safely inspect, review, edit, and validate PLC projects without directly binary-editing `.project` files.

Current workflows include:

- detecting installed CODESYS or HCPWorks3 environments
- opening projects in the IDE through official launch paths
- probing ScriptEngine availability and environment details
- analyzing project trees and object structure
- extracting textual code from ST and other textual objects
- building or rebuilding applications
- collecting and normalizing build diagnostics
- reviewing PLC logic with heuristic checks
- archiving projects before modification
- patching textual code and rebuilding
- guiding compile-error diagnosis and repair loops
- scanning online PLC targets and controlling explicit online sessions
- inspecting library references, device topology, parameters, and I/O mappings
- comparing projects and exporting PLCopenXML, native, runtime, and documentation artifacts
- creating POU, GVL, and DUT objects in copied projects

## Who This Is For

Use this repository if you want to:

- add a CODESYS-focused skill to your local Codex setup
- automate read-only project inspection
- support controlled PLC code changes through ScriptEngine
- maintain a reusable toolbox for CODESYS or HCPWorks3 project workflows

## Installation

### Option 1: Use the skill folder directly

Copy `skill-workspace/codesys-skill` into your local Codex skills directory.

Example target location on Windows:

```text
%USERPROFILE%\.codex\skills\codesys-skill
```

After copying, the skill directory should contain:

- `SKILL.md`
- `references/`
- `scripts/`
- `agents/`

### Option 2: Clone this repository and copy the skill workspace

```powershell
git clone https://github.com/chency1024dy/Codesys-Skill.git
```

Then copy:

```text
skill-workspace/codesys-skill
```

into your Codex skills directory.

## Usage

Once installed, invoke the skill when you want Codex to work with a CODESYS or HCPWorks3 project.

Typical requests include:

- "Inspect this CODESYS project"
- "Extract the textual code from this PLC project"
- "Review this ST logic for risks"
- "Build this application and summarize compiler errors"
- "Patch this POU, save to a copy, and rebuild"
- "Open this HCPWorks3 project in the IDE"
- "Scan available PLC targets"
- "Compare these two projects and export release artifacts"
- "Create a new POU in a copied project"

The skill is grounded in `SKILL.md`, which directs Codex to:

1. detect the installed toolchain and profile
2. prefer official CLI and ScriptEngine APIs
3. use read-only analysis before making changes
4. archive before modification
5. rebuild and report diagnostics after edits

## Script Examples

These examples use the host launcher so paths, profile handling, stdout capture, and optional no-UI execution stay consistent.

```powershell
$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$project = "PLCPrgDemo\RobotTest.project"
```

Scan available PLC targets:

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/online_scan_targets.py --stdout artifacts/online_scan.jsonl --timeout-seconds 120
```

Inspect library dependencies and placeholders:

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/list_library_references.py --scriptargs $project --stdout artifacts/library_refs.jsonl --timeout-seconds 120
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/check_library_placeholders.py --scriptargs $project --stdout artifacts/library_placeholders.jsonl --timeout-seconds 120
```

Export I/O mapping:

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/export_io_mapping.py --scriptargs $project --stdout artifacts/io_mapping.jsonl --timeout-seconds 120
```

Compare two projects:

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/compare_projects.py --scriptargs '"left.project" "right.project"' --stdout artifacts/project_compare.jsonl --timeout-seconds 120
```

Export runtime artifacts for release:

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/export_runtime_files.py --scriptargs '"PLCPrgDemo\RobotTest.project" "artifacts\runtime"' --stdout artifacts/runtime_export.jsonl --timeout-seconds 180
```

Create a new POU in a copied project:

```powershell
python scripts/host/run_codesys_script.py --exe $exe --script scripts/codesys/create_pou.py --scriptargs '"PLCPrgDemo\RobotTest.project" "artifacts\RobotTest_with_pou.project" "<unnamed>/Device/Plc Logic/Application" "CODX_NewPou" "program"' --stdout artifacts/create_pou.jsonl --timeout-seconds 180
```

## Main Capabilities

### 1. Environment Detection

Host-side helpers identify installed CODESYS and HCPWorks3 executables and support profile-aware launches.

Relevant script:

- `scripts/host/find_codesys_install.py`

### 2. Project Launch

The skill can open a `.project` file in the visible IDE through an official launch workflow.

Relevant scripts:

- `scripts/host/open_codesys_project.py`
- `scripts/codesys/open_project_in_ide.py`

### 3. ScriptEngine Execution

Host-side launchers run ScriptEngine scripts through official `--runscript` entry points.

Relevant script:

- `scripts/host/run_codesys_script.py`

### 4. Project Analysis

The skill can inspect project trees, enumerate objects, and extract textual code for downstream analysis or review.

Relevant scripts:

- `scripts/codesys/analyze_project_tree.py`
- `scripts/codesys/extract_textual_code.py`

### 5. Build and Diagnostics

The skill can build applications, collect messages, and summarize compiler output into a more usable form.

Relevant scripts:

- `scripts/codesys/build_application.py`
- `scripts/codesys/collect_build_messages.py`

### 6. Code Review

The skill includes review guidance and heuristics for PLC logic and ST-oriented workflows.

Relevant script:

- `scripts/codesys/review_project_code.py`

### 7. Safe Editing Workflow

For modifications, the skill is structured around backup-first workflows rather than direct mutation of project binaries.

Relevant scripts:

- `scripts/codesys/save_project_archive.py`
- `scripts/codesys/patch_textual_code.py`
- `scripts/codesys/patch_and_rebuild.py`

## Repository Layout

```text
.
├── knowledge-base/              # supporting notes and CLI findings
├── scripts/                     # host and CODESYS automation scripts used in development
├── skill-workspace/
│   └── codesys-skill/
│       ├── SKILL.md             # main skill definition
│       ├── agents/              # agent config
│       ├── references/          # domain guidance loaded by the skill
│       └── scripts/             # scripts packaged with the skill
└── tests/                       # host-side tests
```

In general:

- `skill-workspace/codesys-skill/` is the installable skill payload
- top-level `scripts/` and `tests/` support local development and validation
- `references/` documents official CLI behavior, scripting boundaries, editing workflows, and troubleshooting guidance

## Development

If you want to extend the skill, the most important places to start are:

- `skill-workspace/codesys-skill/SKILL.md`
- `skill-workspace/codesys-skill/references/`
- `skill-workspace/codesys-skill/scripts/`
- `tests/test_host_scripts.py`

When adding a new workflow, keep the skill aligned across:

- `SKILL.md`
- the packaged scripts under `skill-workspace/codesys-skill/scripts/`
- any matching top-level development scripts
- tests
- reference docs when behavior or safety guidance changes

## Testing

Run the current host-side test suite with:

```powershell
python -m unittest tests.test_host_scripts tests.test_codesys_workflows
```

## Safety Notes and Limitations

- Do not directly binary-edit `.project` files.
- Prefer official CODESYS CLI options and ScriptEngine APIs.
- Treat PLCopenXML as useful but not fully lossless.
- Probe API support before relying on version-specific methods.
- Archive projects before patching or rebuilding them.
- Some workflows depend on local Windows installations of CODESYS or HCPWorks3.
- IDE launch, profile handling, elevation, and no-UI behavior may vary by installation and product version.

## References

Key packaged references include:

- `references/official-cli.md`
- `references/official-scripting.md`
- `references/project-analysis.md`
- `references/code-review.md`
- `references/compile-error-fixing.md`
- `references/editing-workflows.md`
- `references/troubleshooting.md`
- `references/hcpworks3-adapter.md`
- `references/version-compatibility.md`

## Status

Current release label: `beta1.0`.

`beta1.0` includes the expanded CODESYS automation workflows for online discovery, library and device inspection, project import/export, task and permission metadata, release artifact export, and copied-project IEC object generation.

Validation status:

- packaged skill validation reports `Skill is valid!`
- regression suite passes with `tests.test_host_scripts` and `tests.test_codesys_workflows`
- packaged scripts are synchronized with the top-level validated scripts
- HCPWorks3 ScriptEngine validation artifacts are recorded in `knowledge-base/validation/plcprgdemo.md`

This repository is an actively evolving skill workspace. The README describes the current checked-in behavior, but the safest source of truth for runtime guidance remains:

- `skill-workspace/codesys-skill/SKILL.md`
