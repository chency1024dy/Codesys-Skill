# codesys-skill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reusable `codesys-skill` for Codex that can analyze, review, modify, build, diagnose, and fix CODESYS 3.5 / HCPWorks3 PLC projects through the official CODESYS CLI and ScriptEngine Python APIs.

**Architecture:** Use a three-layer design. The host layer runs normal Windows Python to discover CODESYS/HCPWorks3 installations and launch the IDE with official CLI options. The CODESYS layer contains IronPython scripts executed by `--runscript` to open projects, inspect object trees, extract ST code, patch textual objects, build applications, and collect compiler messages. The skill layer keeps `SKILL.md` concise and loads detailed references or scripts only when needed.

**Tech Stack:** PowerShell, Git, Python 3 host scripts, CODESYS ScriptEngine IronPython scripts, CODESYS CLI, CODESYS 3.5 ScriptEngine API, HCPWorks3 V1.3.0 based on CODESYS 3.5 SP17, Markdown references.

---

## File Structure

- Create: `knowledge-base/official-manuals/cli.md`
  - Store sourced notes from the official CODESYS command-line help.
- Create: `knowledge-base/official-manuals/scripting.md`
  - Store sourced notes from the official CODESYS Scripting and ScriptEngine help.
- Create: `knowledge-base/command-line/official-options.md`
  - Catalog supported CLI options and usage templates.
- Create: `knowledge-base/scripting/scriptengine-entrypoints.md`
  - Summarize `system`, `projects`, `online`, `librarymanager`, `device_repository`, and related entry points.
- Create: `knowledge-base/version-matrix/api-compatibility.md`
  - Track API minimum versions, verified versions, HCPWorks3 status, and fallbacks.
- Create: `knowledge-base/hcpworks3/environment.md`
  - Record HCPWorks3 executable path, profile assumptions, and observed behavior.
- Create: `knowledge-base/validation/plcprgdemo.md`
  - Record all validation commands and results against `PLCPrgDemo/RobotTest.project`.
- Create: `knowledge-base/logic-analysis/report-format.md`
  - Define the project analysis report structure.
- Create: `knowledge-base/editing-workflows/safe-editing.md`
  - Define backup, patch, save, build, and rollback rules.
- Create: `knowledge-base/skill-prep/codesys-skill-scope.md`
  - Define final skill scope and trigger examples.
- Create: `scripts/host/find_codesys_install.py`
  - Locate HCPWorks3 and standard CODESYS installations.
- Create: `scripts/host/run_codesys_script.py`
  - Launch CODESYS/HCPWorks3 with `--runscript`, `--scriptargs`, and `--noUI`.
- Create: `scripts/codesys/inspect_environment.py`
  - Run inside ScriptEngine and print environment facts.
- Create: `scripts/codesys/analyze_project_tree.py`
  - Open a project and emit project tree inventory.
- Create: `scripts/codesys/extract_textual_code.py`
  - Extract textual declaration and implementation content.
- Create: `scripts/codesys/build_application.py`
  - Build or rebuild the active application and emit compiler messages.
- Create: `scripts/codesys/patch_textual_code.py`
  - Apply controlled textual changes to CODESYS textual objects.
- Create: `scripts/codesys/save_project_archive.py`
  - Save rollback archives before modifications.
- Create: `scripts/codesys/collect_build_messages.py`
  - Normalize build messages for diagnosis.
- Create: `scripts/codesys/review_project_code.py`
  - Produce a read-only code review report.
- Create: `scripts/codesys/patch_and_rebuild.py`
  - Apply a patch, save, rebuild, and report the result.
- Create: `skill-workspace/codesys-skill/SKILL.md`
  - Draft the final skill body.
- Create: `skill-workspace/codesys-skill/references/*.md`
  - Convert knowledge-base material into skill references.
- Create: `skill-workspace/codesys-skill/scripts/host/*.py`
  - Copy stable host scripts.
- Create: `skill-workspace/codesys-skill/scripts/codesys/*.py`
  - Copy stable ScriptEngine scripts.

---

### Task 1: Knowledge Base Skeleton

**Files:**
- Create: `knowledge-base/official-manuals/cli.md`
- Create: `knowledge-base/official-manuals/scripting.md`
- Create: `knowledge-base/command-line/official-options.md`
- Create: `knowledge-base/scripting/scriptengine-entrypoints.md`
- Create: `knowledge-base/version-matrix/api-compatibility.md`
- Create: `knowledge-base/hcpworks3/environment.md`
- Create: `knowledge-base/validation/plcprgdemo.md`
- Create: `knowledge-base/logic-analysis/report-format.md`
- Create: `knowledge-base/editing-workflows/safe-editing.md`
- Create: `knowledge-base/skill-prep/codesys-skill-scope.md`

- [ ] **Step 1: Create directories**

Run:

```powershell
New-Item -ItemType Directory -Force `
  knowledge-base/official-manuals, `
  knowledge-base/command-line, `
  knowledge-base/scripting, `
  knowledge-base/version-matrix, `
  knowledge-base/hcpworks3, `
  knowledge-base/validation, `
  knowledge-base/logic-analysis, `
  knowledge-base/editing-workflows, `
  knowledge-base/skill-prep
```

Expected: directories are created without errors.

- [ ] **Step 2: Create source note files**

Create the files listed above with headings and source links. Include these official source URLs:

```text
https://content.helpme-codesys.com/en/CODESYS%20Development%20System/_cds_commandline.html
https://content.helpme-codesys.com/en/CODESYS%20Scripting/_script_start_page.html
https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_starting_script_via_command_line.html
https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_access_cds_func_in_python_scripts.html
https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProject.html
https://content.helpme-codesys.com/en/ScriptingEngine/ScriptApplication.html
https://content.helpme-codesys.com/en/ScriptingEngine/ScriptTextualObject.html
```

- [ ] **Step 3: Commit skeleton**

Run:

```powershell
git add knowledge-base
git commit -m "docs: add codesys knowledge base skeleton"
```

Expected: commit succeeds.

---

### Task 2: Official CLI and Scripting Reference

**Files:**
- Modify: `knowledge-base/official-manuals/cli.md`
- Modify: `knowledge-base/official-manuals/scripting.md`
- Modify: `knowledge-base/command-line/official-options.md`
- Modify: `knowledge-base/scripting/scriptengine-entrypoints.md`
- Modify: `knowledge-base/version-matrix/api-compatibility.md`

- [ ] **Step 1: Document CLI options**

Add official option entries for:

```text
--profile
--additionalfolder
--culture
--project
--projectarchive
--runscript
--scriptargs
--noUI
--enablescripttracing
--textPrompts
--compare
--ignorewhitespace
--ignorecomments
--ignoreproperties
--skipunlicensedplugins
--enableEventLog
--ForceDisconnectAfterInactivity
```

Each entry must include purpose, syntax, when to use, and risks.

- [ ] **Step 2: Document official launch templates**

Add these templates:

```powershell
& "<CODESYS install>\CODESYS\Common\CODESYS.exe" `
  --profile="CODESYS V3.5 SP17" `
  --runscript="<script.py>" `
  --scriptargs:'<args>' `
  --noUI
```

```powershell
& "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --runscript="<script.py>" `
  --scriptargs:'<args>' `
  --noUI
```

- [ ] **Step 3: Document ScriptEngine entry points**

Record that scripts can use:

```text
system: UI, messages, compiler messages, exit behavior
projects: open/create/save/close projects, object tree, export/import, compile-related object APIs
online: login, scans, gateway and online operations
librarymanager: library repositories and libraries
device_repository: device descriptions
modulerepository: Application Composer modules
```

- [ ] **Step 4: Document API compatibility**

Add rows for:

```text
ScriptProjects.open
ScriptProjects.open_archive
ScriptProject.save
ScriptProject.save_as
ScriptProject.save_archive
ScriptProject.export_xml
ScriptProject.export_native
ScriptProject.import_native
ScriptProject.compare_to
ScriptApplication.build
ScriptApplication.clean
ScriptApplication.rebuild
ScriptApplication.generate_code
ScriptApplication.create_boot_application
ScriptTextualObject.has_textual_declaration
ScriptTextualObject.has_textual_implementation
ScriptTextDocument.text
ScriptTextDocument.replace
ScriptTextDocument.replace_line
```

- [ ] **Step 5: Commit reference docs**

Run:

```powershell
git add knowledge-base
git commit -m "docs: document official codesys cli and scripting APIs"
```

Expected: commit succeeds.

---

### Task 3: Host Launcher Scripts

**Files:**
- Create: `scripts/host/find_codesys_install.py`
- Create: `scripts/host/run_codesys_script.py`

- [ ] **Step 1: Write `find_codesys_install.py`**

Implement a Python 3 script that checks:

```text
C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe
C:\Program Files\CODESYS*
C:\Program Files (x86)\CODESYS*
```

Output JSON:

```json
{
  "installations": [
    {
      "kind": "hcpworks3",
      "exe": "C:\\Program Files\\HCPWorks3_V1.3.0\\CODESYS\\Common\\HCPWorks3.exe",
      "exists": true
    }
  ]
}
```

- [ ] **Step 2: Run install detection**

Run:

```powershell
python scripts/host/find_codesys_install.py
```

Expected: JSON includes the HCPWorks3 executable path with `exists: true`.

- [ ] **Step 3: Write `run_codesys_script.py`**

Implement arguments:

```text
--exe
--profile
--additionalfolder
--script
--scriptargs
--no-ui
--trace
--stdout
--stderr
--timeout-seconds
```

The script must call the executable as an argument list, not a shell-built string.

- [ ] **Step 4: Validate argument rendering with a dry run**

Add `--dry-run` support and run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\inspect_environment.py" `
  --scriptargs "hello world" `
  --no-ui `
  --dry-run
```

Expected: printed JSON command array includes `--runscript`, `--scriptargs`, and `--noUI`.

- [ ] **Step 5: Commit host scripts**

Run:

```powershell
git add scripts/host
git commit -m "feat: add codesys host launcher scripts"
```

Expected: commit succeeds.

---

### Task 4: CODESYS Environment Probe

**Files:**
- Create: `scripts/codesys/inspect_environment.py`
- Modify: `knowledge-base/hcpworks3/environment.md`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [ ] **Step 1: Write `inspect_environment.py`**

The script must run inside ScriptEngine and print:

```text
SCRIPT_OK
sys.argv
Python version
whether projects is available
whether system is available
whether projects.primary exists
```

- [ ] **Step 2: Run through HCPWorks3**

Run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\inspect_environment.py" `
  --scriptargs "probe" `
  --no-ui `
  --stdout "artifacts\inspect_environment.stdout.txt" `
  --stderr "artifacts\inspect_environment.stderr.txt" `
  --timeout-seconds 120
```

Expected: stdout contains `SCRIPT_OK`.

- [ ] **Step 3: Document environment findings**

Update `knowledge-base/hcpworks3/environment.md` with:

```text
Executable path
Whether --noUI works
Whether --runscript works
Any required profile
Observed stdout/stderr behavior
```

- [ ] **Step 4: Commit environment probe**

Run:

```powershell
git add scripts/codesys/inspect_environment.py knowledge-base/hcpworks3/environment.md knowledge-base/validation/plcprgdemo.md
git commit -m "feat: add codesys scriptengine environment probe"
```

Expected: commit succeeds.

---

### Task 5: Project Opening and Tree Analysis

**Files:**
- Create: `scripts/codesys/analyze_project_tree.py`
- Modify: `knowledge-base/logic-analysis/report-format.md`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [ ] **Step 1: Write project tree script**

Implement `analyze_project_tree.py` to:

```text
read project path from sys.argv
close any primary project if needed
open project with projects.open(path)
print project path
print active application name if present
walk project tree recursively
emit JSON lines for object name, type, guid, parent path, and marker flags
close project without saving
```

- [ ] **Step 2: Run against PLCprgDemo**

Run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\analyze_project_tree.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project" `
  --no-ui `
  --stdout "artifacts\plcprgdemo_tree.stdout.txt" `
  --stderr "artifacts\plcprgdemo_tree.stderr.txt" `
  --timeout-seconds 180
```

Expected: stdout includes project object records.

- [ ] **Step 3: Define report format**

Update `knowledge-base/logic-analysis/report-format.md` with sections:

```text
Project summary
Applications
Task to program map
POU inventory
Textual objects
Libraries
Device tree
I/O mapping candidates
Editable targets
Unknown or unsupported objects
```

- [ ] **Step 4: Commit tree analysis**

Run:

```powershell
git add scripts/codesys/analyze_project_tree.py knowledge-base/logic-analysis/report-format.md knowledge-base/validation/plcprgdemo.md artifacts
git commit -m "feat: analyze codesys project tree"
```

Expected: commit succeeds.

---

### Task 6: Textual Code Extraction

**Files:**
- Create: `scripts/codesys/extract_textual_code.py`
- Modify: `knowledge-base/project-model/textual-objects.md`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [ ] **Step 1: Write extraction script**

Implement `extract_textual_code.py` to:

```text
open project from sys.argv
walk all objects
for objects with has_textual_declaration, emit declaration text
for objects with has_textual_implementation, emit implementation text
write one JSON file per object under an output directory passed in sys.argv
close project without saving
```

- [ ] **Step 2: Run extraction**

Run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\extract_textual_code.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project artifacts\plcprgdemo_text" `
  --no-ui `
  --stdout "artifacts\extract_text.stdout.txt" `
  --stderr "artifacts\extract_text.stderr.txt" `
  --timeout-seconds 180
```

Expected: `artifacts/plcprgdemo_text` contains extracted textual object JSON files.

- [ ] **Step 3: Commit extraction**

Run:

```powershell
git add scripts/codesys/extract_textual_code.py knowledge-base/project-model/textual-objects.md knowledge-base/validation/plcprgdemo.md artifacts/plcprgdemo_text
git commit -m "feat: extract codesys textual code"
```

Expected: commit succeeds.

---

### Task 7: Build and Compile Message Collection

**Files:**
- Create: `scripts/codesys/build_application.py`
- Create: `scripts/codesys/collect_build_messages.py`
- Modify: `knowledge-base/validation/plcprgdemo.md`
- Modify: `knowledge-base/editing-workflows/safe-editing.md`

- [ ] **Step 1: Write build script**

Implement `build_application.py` to:

```text
open project
select active application
run clean/build or rebuild based on sys.argv
collect system messages after build
print normalized messages as JSON lines
return a non-zero script-level status marker if errors exist
close project without saving unless explicitly requested
```

- [ ] **Step 2: Run build**

Run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\build_application.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project build" `
  --no-ui `
  --stdout "artifacts\build.stdout.txt" `
  --stderr "artifacts\build.stderr.txt" `
  --timeout-seconds 300
```

Expected: build messages are captured and can be parsed.

- [ ] **Step 3: Write message normalizer**

Implement `collect_build_messages.py` to normalize captured output into:

```json
{
  "severity": "Error",
  "message": "...",
  "object": "...",
  "line": null,
  "raw": "..."
}
```

- [ ] **Step 4: Commit build workflow**

Run:

```powershell
git add scripts/codesys/build_application.py scripts/codesys/collect_build_messages.py knowledge-base/validation/plcprgdemo.md knowledge-base/editing-workflows/safe-editing.md artifacts
git commit -m "feat: build codesys project and collect messages"
```

Expected: commit succeeds.

---

### Task 8: Read-Only Code Review Workflow

**Files:**
- Create: `knowledge-base/logic-analysis/code-review-rules.md`
- Create: `scripts/codesys/review_project_code.py`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [ ] **Step 1: Define review rules**

Document review checks for:

```text
global variable overuse
unsafe direct I/O writes
missing edge detection on one-shot actions
timer misuse
state machine fallthrough or unreachable states
unclear interlock logic
duplicated ST blocks
ambiguous names
task cycle risks
library dependency risks
```

- [ ] **Step 2: Write review script**

Implement `review_project_code.py` to extract textual code and produce a read-only Markdown report. It must not save or modify the project.

- [ ] **Step 3: Run review**

Run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\review_project_code.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project artifacts\plcprgdemo_review.md" `
  --no-ui `
  --stdout "artifacts\review.stdout.txt" `
  --stderr "artifacts\review.stderr.txt" `
  --timeout-seconds 180
```

Expected: `artifacts/plcprgdemo_review.md` exists and contains findings or an explicit no-findings result.

- [ ] **Step 4: Commit review workflow**

Run:

```powershell
git add knowledge-base/logic-analysis/code-review-rules.md scripts/codesys/review_project_code.py knowledge-base/validation/plcprgdemo.md artifacts/plcprgdemo_review.md
git commit -m "feat: add codesys code review workflow"
```

Expected: commit succeeds.

---

### Task 9: Safe Patch and Rebuild Workflow

**Files:**
- Create: `scripts/codesys/save_project_archive.py`
- Create: `scripts/codesys/patch_textual_code.py`
- Create: `scripts/codesys/patch_and_rebuild.py`
- Modify: `knowledge-base/editing-workflows/safe-editing.md`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [ ] **Step 1: Write archive script**

Implement `save_project_archive.py` to:

```text
open project
save a .projectarchive to the requested output path
close project without modifying source project
```

- [ ] **Step 2: Write patch script**

Implement `patch_textual_code.py` to:

```text
open project
find a textual object by exact object path or GUID
verify original text contains expected old text
replace with new text
save as a new project path, never overwrite by default
print changed object and replacement summary
```

- [ ] **Step 3: Write patch-and-rebuild script**

Implement `patch_and_rebuild.py` to:

```text
archive original project
apply patch to a project copy
build active application
collect compiler messages
print final result summary
```

- [ ] **Step 4: Validate with a harmless metadata or comment-only change**

Use a comment-only ST change in `PLCPrgDemo` if an editable textual object exists.

Expected:

```text
archive is created
project copy is saved
build runs
report states success or exact compile errors
original project is unchanged
```

- [ ] **Step 5: Commit patch workflow**

Run:

```powershell
git add scripts/codesys/save_project_archive.py scripts/codesys/patch_textual_code.py scripts/codesys/patch_and_rebuild.py knowledge-base/editing-workflows/safe-editing.md knowledge-base/validation/plcprgdemo.md artifacts
git commit -m "feat: add safe codesys patch and rebuild workflow"
```

Expected: commit succeeds.

---

### Task 10: Compile Error Diagnosis and Fix Loop

**Files:**
- Create: `knowledge-base/editing-workflows/compile-error-fixing.md`
- Modify: `scripts/codesys/patch_and_rebuild.py`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [ ] **Step 1: Document diagnosis rules**

Document error handling for:

```text
unknown identifier
type mismatch
missing library
invalid FB instance call
duplicate declaration
syntax error in ST
method or property unavailable in current CODESYS version
device or library version mismatch
```

- [ ] **Step 2: Create a controlled broken project copy**

Use `patch_textual_code.py` to create a copy of `PLCPrgDemo` with a known harmless ST syntax error.

Expected: original project remains unchanged.

- [ ] **Step 3: Build broken copy**

Run `build_application.py` against the broken copy.

Expected: build fails and messages are captured.

- [ ] **Step 4: Fix broken copy**

Use `patch_and_rebuild.py` to reverse the controlled syntax error.

Expected: rebuild passes or returns only pre-existing project warnings.

- [ ] **Step 5: Commit diagnosis workflow**

Run:

```powershell
git add knowledge-base/editing-workflows/compile-error-fixing.md scripts/codesys/patch_and_rebuild.py knowledge-base/validation/plcprgdemo.md artifacts
git commit -m "feat: add compile error diagnosis workflow"
```

Expected: commit succeeds.

---

### Task 11: Build the `codesys-skill` Package

**Files:**
- Create: `skill-workspace/codesys-skill/SKILL.md`
- Create: `skill-workspace/codesys-skill/agents/openai.yaml`
- Create: `skill-workspace/codesys-skill/references/official-cli.md`
- Create: `skill-workspace/codesys-skill/references/official-scripting.md`
- Create: `skill-workspace/codesys-skill/references/version-compatibility.md`
- Create: `skill-workspace/codesys-skill/references/project-analysis.md`
- Create: `skill-workspace/codesys-skill/references/code-review.md`
- Create: `skill-workspace/codesys-skill/references/compile-error-fixing.md`
- Create: `skill-workspace/codesys-skill/references/editing-workflows.md`
- Create: `skill-workspace/codesys-skill/references/troubleshooting.md`
- Create: `skill-workspace/codesys-skill/references/hcpworks3-adapter.md`
- Create: `skill-workspace/codesys-skill/scripts/host/*.py`
- Create: `skill-workspace/codesys-skill/scripts/codesys/*.py`

- [ ] **Step 1: Initialize skill**

Use the skill creator initialization script if available in the current Codex environment. Create the skill name exactly:

```text
codesys-skill
```

Include resources:

```text
scripts,references
```

- [ ] **Step 2: Write `SKILL.md` frontmatter**

Use exactly:

```yaml
---
name: codesys-skill
description: Work with CODESYS 3.5 and HCPWorks3 PLC projects through official CODESYS CLI and ScriptEngine automation. Use for project analysis, vibe coding, ST/POU/GVL/Task/I-O inspection and editing, code review, build automation, compiler error diagnosis and repair, project import/export, project archive backup, and validation against CODESYS or HCPWorks3 installations.
---
```

- [ ] **Step 3: Write concise skill workflow**

`SKILL.md` must contain:

```text
1. Detect installation and profile.
2. Prefer official CODESYS CLI and ScriptEngine APIs.
3. For read-only analysis, run project tree and textual extraction scripts.
4. For code review, extract textual code and apply review rules.
5. For modifications, archive first, patch through ScriptEngine, save to a copy, build, and report.
6. For compile errors, collect messages, map to objects, patch, and rebuild.
7. Never directly binary-edit .project files.
8. Treat PLCopenXML as useful but not fully lossless.
9. Probe API support before using version-specific methods.
```

- [ ] **Step 4: Copy stable scripts and references**

Copy only validated scripts from `scripts/` into `skill-workspace/codesys-skill/scripts/`.

Convert knowledge-base docs into concise skill references.

- [ ] **Step 5: Commit skill package**

Run:

```powershell
git add skill-workspace/codesys-skill
git commit -m "feat: package codesys skill"
```

Expected: commit succeeds.

---

### Task 12: End-to-End Skill Validation

**Files:**
- Modify: `knowledge-base/validation/plcprgdemo.md`
- Modify: `skill-workspace/codesys-skill/SKILL.md`
- Modify: `skill-workspace/codesys-skill/references/*.md`
- Modify: `skill-workspace/codesys-skill/scripts/**/*.py`

- [ ] **Step 1: Validate read-only project analysis**

Run the skill scripts against:

```text
C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project
```

Expected:

```text
project tree report exists
textual code extraction exists
analysis report identifies applications, POUs, and textual objects
```

- [ ] **Step 2: Validate code review**

Run the review workflow.

Expected:

```text
review report exists
findings are tied to object names or exact extracted code locations when available
no project modifications occur
```

- [ ] **Step 3: Validate build**

Run the build workflow.

Expected:

```text
compiler messages are captured
success/failure is explicitly detected
```

- [ ] **Step 4: Validate safe patch**

Run a comment-only or no-op textual patch on a project copy.

Expected:

```text
archive created
copy modified
original unchanged
build result captured
```

- [ ] **Step 5: Validate compile error repair**

Create a controlled broken copy, build it, repair it, and rebuild.

Expected:

```text
failure is diagnosed
repair changes only the intended textual object
rebuild verifies the repair
```

- [ ] **Step 6: Run final git status**

Run:

```powershell
git status --short --branch
```

Expected: only intentional files are changed or the working tree is clean after final commit.

- [ ] **Step 7: Commit validation updates**

Run:

```powershell
git add knowledge-base skill-workspace scripts artifacts
git commit -m "test: validate codesys skill with PLCprgDemo"
```

Expected: commit succeeds.

---

## Execution Notes

- Use `PLCPrgDemo/RobotTest.project` as the fixed validation project.
- Treat `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe` as the first concrete executable target.
- Keep CODESYS 3.5 full-version compatibility by recording API minimum versions and probing before use.
- Follow official manuals first, local HCPWorks3 behavior second, and unverified assumptions last.
- Do not overwrite original PLC projects during development or validation.
- Prefer project archives and saved project copies for every modifying operation.
- Commit after every task that produces a working, validated increment.

