# CODESYS Skill Gap Closure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand `codesys-skill` from its current offline analysis and textual patching scope into a broader CODESYS automation skill covering online operations, device and library inspection, project migration, task configuration, permissions, and release-oriented workflows.

**Architecture:** Keep the existing three-layer structure. The host layer continues to discover installations and launch ScriptEngine scripts. The ScriptEngine layer grows by adding focused scripts per object family such as `online`, `librarymanager`, `device_repository`, and project import/export APIs. The skill layer is extended by updating `SKILL.md`, packaged references, and tests so new workflows are discoverable, documented, and safe by default.

**Tech Stack:** PowerShell, Python 3 host scripts, CODESYS ScriptEngine IronPython scripts, CODESYS 3.5 / HCPWorks3 official CLI, Markdown references, `unittest`.

---

## File Structure

- Create: `knowledge-base/scripting/online-apis.md`
  - Notes for `online`, gateway scans, login, variable read/write, file transfer, and source download.
- Create: `knowledge-base/scripting/device-and-io-apis.md`
  - Notes for device objects, parameter trees, connectors, and I/O mapping.
- Create: `knowledge-base/scripting/library-apis.md`
  - Notes for library manager, placeholders, and resolution workflows.
- Create: `knowledge-base/scripting/project-lifecycle-apis.md`
  - Notes for create, archive open, compare, import/export, runtime file generation, and documentation export.
- Create: `knowledge-base/scripting/task-and-security-apis.md`
  - Notes for task configuration, project users, device users, and permissions.
- Create: `scripts/codesys/online_scan_targets.py`
- Create: `scripts/codesys/online_login_start_stop.py`
- Create: `scripts/codesys/online_read_write_vars.py`
- Create: `scripts/codesys/online_file_transfer.py`
- Create: `scripts/codesys/list_library_references.py`
- Create: `scripts/codesys/check_library_placeholders.py`
- Create: `scripts/codesys/export_device_topology.py`
- Create: `scripts/codesys/export_device_parameters.py`
- Create: `scripts/codesys/export_io_mapping.py`
- Create: `scripts/codesys/create_project.py`
- Create: `scripts/codesys/open_project_archive.py`
- Create: `scripts/codesys/compare_projects.py`
- Create: `scripts/codesys/export_plcopenxml.py`
- Create: `scripts/codesys/import_plcopenxml.py`
- Create: `scripts/codesys/export_native_objects.py`
- Create: `scripts/codesys/export_runtime_files.py`
- Create: `scripts/codesys/export_task_configuration.py`
- Create: `scripts/codesys/export_project_permissions.py`
- Create: `scripts/codesys/manage_device_users.py`
- Create: `tests/test_codesys_workflows.py`
  - Pure-Python tests for argument parsing, payload normalization, capability probing, and summary rendering.
- Modify: `skill-workspace/codesys-skill/SKILL.md`
- Modify: `skill-workspace/codesys-skill/references/official-scripting.md`
- Modify: `skill-workspace/codesys-skill/references/version-compatibility.md`
- Modify: `skill-workspace/codesys-skill/references/project-analysis.md`
- Modify: `skill-workspace/codesys-skill/references/editing-workflows.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`

---

### Task 1: Baseline the Gap Matrix

**Files:**
- Create: `knowledge-base/skill-prep/codesys-skill-gap-matrix.md`
- Modify: `knowledge-base/skill-prep/codesys-skill-scope.md`

- [x] **Step 1: Create the gap matrix file**

Add a Markdown table with these columns:

```text
Capability family | Official object families | Current coverage | Gap summary | Planned scripts | Priority | Validation target
```

- [x] **Step 2: Seed the matrix with the capability families**

Add these rows:

```text
Online control
Device and I/O inspection
Library management
Project lifecycle import/export
IEC object generation
Task configuration
Project and device permissions
Device repository
Release and boot artifacts
Documentation export
```

- [x] **Step 3: Record the current-skill baseline**

Mark current coverage as:

```text
Covered: project open/save/archive, tree walk, textual extract, build, read-only review, textual patch
Missing: online, library manager workflows, device parameter inspection, compare/import/export, permissions, task inspection
```

- [x] **Step 4: Commit the scoping docs**

Run:

```powershell
git add knowledge-base/skill-prep
git commit -m "docs: add codesys skill gap matrix"
```

Expected: commit succeeds.

---

### Task 2: Extend the Official Reference Set

**Files:**
- Create: `knowledge-base/scripting/online-apis.md`
- Create: `knowledge-base/scripting/device-and-io-apis.md`
- Create: `knowledge-base/scripting/library-apis.md`
- Create: `knowledge-base/scripting/project-lifecycle-apis.md`
- Create: `knowledge-base/scripting/task-and-security-apis.md`
- Modify: `skill-workspace/codesys-skill/references/official-scripting.md`
- Modify: `skill-workspace/codesys-skill/references/version-compatibility.md`

- [x] **Step 1: Document the online object family**

Capture these object families and representative methods from the official index:

```text
online
ScriptOnlineDevice
ScriptOnlineApplication
ScriptOnlineManager
login / logout / start / stop / reset
read values / write prepared values / force / unforce
gateway scan / device scan / trust certificate / credential handling
```

- [x] **Step 2: Document device and I/O APIs**

Capture:

```text
ScriptDeviceObject
ScriptDeviceParameterSet
ScriptDeviceParameter
connectors
parameter tree
enumeration/range metadata
I/O mapping relevant nodes
```

- [x] **Step 3: Document library and project lifecycle APIs**

Capture:

```text
librarymanager
ScriptLibManObject
placeholders
projects.create
projects.open_archive
ScriptProject.compare_to
ScriptProject.export_xml
ScriptProject.import_xml
ScriptProject.export_native
ScriptProject.import_native
ScriptProject.export_doc
ScriptProject.generate_runtime_system_files
ScriptApplication.create_boot_application
```

- [x] **Step 4: Document task and security APIs**

Capture:

```text
ScriptTaskConfigObject
ScriptUserManagement
ScriptDeviceUserManagement
ScriptLiveDeviceUserManagement
permissions on objects and commands
```

- [x] **Step 5: Update packaged references**

Summarize the new families in:

```text
skill-workspace/codesys-skill/references/official-scripting.md
skill-workspace/codesys-skill/references/version-compatibility.md
```

- [x] **Step 6: Commit the reference expansion**

Run:

```powershell
git add knowledge-base/scripting skill-workspace/codesys-skill/references
git commit -m "docs: expand codesys scripting references for missing APIs"
```

Expected: commit succeeds.

---

### Task 3: Phase 1 Foundation Utilities

**Files:**
- Create: `scripts/codesys/_capability_probe.py`
- Create: `tests/test_codesys_workflows.py`
- Modify: `scripts/host/run_codesys_script.py`

- [x] **Step 1: Add a shared capability-probing helper**

Create `scripts/codesys/_capability_probe.py` with helper functions for:

```python
def safe_get(obj, name, default=None): ...
def safe_call(obj, name, default=None): ...
def has_attr(obj, name): ...
def first_supported_method(obj, names): ...
def to_jsonable(value): ...
```

Expected: future scripts can import or inline-copy the same method-probing contract.

- [x] **Step 2: Extend host execution metadata**

Update `scripts/host/run_codesys_script.py` so dry runs and failures include:

```json
{
  "command": ["..."],
  "timeout_seconds": 180,
  "stdout_path": "...",
  "stderr_path": "...",
  "script_path": "..."
}
```

- [x] **Step 3: Add baseline workflow tests**

Create tests for:

```python
def test_run_codesys_script_dry_run_reports_script_path(): ...
def test_normalized_summary_payload_contains_capability_name(): ...
def test_probe_helper_prefers_first_supported_method(): ...
```

- [x] **Step 4: Run the focused tests**

Run:

```powershell
python -m unittest tests.test_host_scripts tests.test_codesys_workflows
```

Expected: all tests pass.

- [x] **Step 5: Commit the utilities**

Run:

```powershell
git add scripts/host/run_codesys_script.py scripts/codesys/_capability_probe.py tests/test_codesys_workflows.py
git commit -m "test: add capability probing foundation for expanded codesys workflows"
```

Expected: commit succeeds.

---

### Task 4: Phase 1A Online Discovery and Session Control

**Files:**
- Create: `scripts/codesys/online_scan_targets.py`
- Create: `scripts/codesys/online_login_start_stop.py`
- Modify: `skill-workspace/codesys-skill/SKILL.md`

- [x] **Step 1: Implement online target scanning**

Create `online_scan_targets.py` to emit JSON lines for:

```text
gateway summary
visible targets
device names
addresses or identifiers
capabilities available in the current installation
```

- [x] **Step 2: Implement session control**

Create `online_login_start_stop.py` to support:

```text
login
logout
start
stop
reset
```

It must require an explicit action argument and print a final summary:

```json
{
  "kind": "online_session_summary",
  "action": "login",
  "success": true,
  "target": "..."
}
```

- [x] **Step 3: Validate with dry-run-safe execution first**

Run:

```powershell
python scripts/host/run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --script "scripts\codesys\online_scan_targets.py" `
  --no-ui `
  --stdout "artifacts\online_scan.stdout.txt" `
  --stderr "artifacts\online_scan.stderr.txt" `
  --timeout-seconds 180
```

Expected: script reports whether online scanning APIs are present, even if no device is reachable.

- [x] **Step 4: Update the skill workflow text**

Add trigger examples to `SKILL.md`:

```text
"scan available PLC targets"
"log in to the active application"
"start or stop the PLC from Codex"
```

- [x] **Step 5: Commit Phase 1A**

Run:

```powershell
git add scripts/codesys/online_scan_targets.py scripts/codesys/online_login_start_stop.py skill-workspace/codesys-skill/SKILL.md artifacts
git commit -m "feat: add codesys online discovery and session control"
```

Expected: commit succeeds.

---

### Task 5: Phase 1B Library and Device Inspection

**Files:**
- Create: `scripts/codesys/list_library_references.py`
- Create: `scripts/codesys/check_library_placeholders.py`
- Create: `scripts/codesys/export_device_topology.py`
- Create: `scripts/codesys/export_device_parameters.py`
- Create: `scripts/codesys/export_io_mapping.py`
- Modify: `skill-workspace/codesys-skill/references/project-analysis.md`

- [x] **Step 1: Implement library inventory**

Create `list_library_references.py` to emit:

```json
{
  "kind": "library_reference",
  "name": "...",
  "version": "...",
  "resolved": true,
  "placeholder": false
}
```

- [x] **Step 2: Implement placeholder diagnostics**

Create `check_library_placeholders.py` to summarize unresolved placeholders and version drifts.

- [x] **Step 3: Implement device topology export**

Create `export_device_topology.py` to reuse the existing tree walk and emit:

```text
device nodes
connectors
child modules
device-specific marker flags
```

- [x] **Step 4: Implement parameter and I/O export**

Create:

```text
export_device_parameters.py
export_io_mapping.py
```

The scripts should report capability availability even when a project lacks a compatible target.

- [x] **Step 5: Run the project-inspection validation**

Run:

```powershell
python -m unittest tests.test_host_scripts tests.test_codesys_workflows
```

And then run the new scripts against `PLCPrgDemo\RobotTest.project` with `run_codesys_script.py`.

Expected: each script produces a JSON summary file or a clear "capability unavailable" summary instead of crashing.

- [x] **Step 6: Commit Phase 1B**

Run:

```powershell
git add scripts/codesys skill-workspace/codesys-skill/references/project-analysis.md tests/test_codesys_workflows.py artifacts
git commit -m "feat: add library and device inspection workflows"
```

Expected: commit succeeds.

---

### Task 6: Phase 1C Project Lifecycle Import/Export

**Files:**
- Create: `scripts/codesys/create_project.py`
- Create: `scripts/codesys/open_project_archive.py`
- Create: `scripts/codesys/compare_projects.py`
- Create: `scripts/codesys/export_plcopenxml.py`
- Create: `scripts/codesys/import_plcopenxml.py`
- Create: `scripts/codesys/export_native_objects.py`
- Create: `scripts/codesys/export_runtime_files.py`
- Modify: `skill-workspace/codesys-skill/references/editing-workflows.md`

- [x] **Step 1: Implement archive open and compare workflows**

Create:

```text
open_project_archive.py
compare_projects.py
```

`compare_projects.py` must emit:

```json
{
  "kind": "project_compare_summary",
  "left_project": "...",
  "right_project": "...",
  "differences_detected": true
}
```

- [x] **Step 2: Implement XML and native export/import workflows**

Create:

```text
export_plcopenxml.py
import_plcopenxml.py
export_native_objects.py
```

Prefer exact object path or GUID targeting for object-level export/import.

- [x] **Step 3: Implement release artifact export**

Create `export_runtime_files.py` to attempt:

```text
project runtime system file generation
application boot artifact creation when supported
```

- [x] **Step 4: Validate on a project copy**

Use:

```text
PLCPrgDemo\RobotTest.project
artifacts\task_phase1c\
```

Expected:

```text
exports write only to artifacts
source project remains unchanged
summary clearly distinguishes unsupported APIs from failed operations
```

- [x] **Step 5: Commit Phase 1C**

Run:

```powershell
git add scripts/codesys skill-workspace/codesys-skill/references/editing-workflows.md tests/test_codesys_workflows.py artifacts
git commit -m "feat: add project lifecycle import export workflows"
```

Expected: commit succeeds.

---

### Task 7: Phase 2 Task Configuration and Permissions

**Files:**
- Create: `scripts/codesys/export_task_configuration.py`
- Create: `scripts/codesys/export_project_permissions.py`
- Create: `scripts/codesys/manage_device_users.py`
- Create: `scripts/codesys/export_project_users.py`
- Modify: `skill-workspace/codesys-skill/references/official-scripting.md`

- [x] **Step 1: Implement task configuration export**

Create `export_task_configuration.py` to report:

```text
task name
interval/cycle
priority
watchdog-related fields when available
bound programs or POUs
```

- [x] **Step 2: Implement project permission export**

Create `export_project_permissions.py` to list object- or command-level permissions where supported.

- [x] **Step 3: Implement user export and device-user management**

Create:

```text
export_project_users.py
manage_device_users.py
```

Support read-only listing first. Add write operations only behind an explicit `--action` gate.

- [x] **Step 4: Add tests for explicit write gating**

Add tests like:

```python
def test_manage_device_users_requires_explicit_action_for_mutation(): ...
def test_export_task_configuration_summary_is_jsonable(): ...
```

- [x] **Step 5: Commit Phase 2**

Run:

```powershell
git add scripts/codesys skill-workspace/codesys-skill/references/official-scripting.md tests/test_codesys_workflows.py artifacts
git commit -m "feat: add task configuration and permission workflows"
```

Expected: commit succeeds.

---

### Task 8: Phase 3 Generation and Release Workflows

**Files:**
- Create: `scripts/codesys/create_pou.py`
- Create: `scripts/codesys/create_gvl.py`
- Create: `scripts/codesys/create_dut.py`
- Create: `scripts/codesys/export_docs.py`
- Modify: `skill-workspace/codesys-skill/SKILL.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`

- [x] **Step 1: Implement object-creation scripts**

Create:

```text
create_pou.py
create_gvl.py
create_dut.py
```

Each script must:

```text
require target container path
require object name
save only to a copied project unless --allow-in-place is explicitly introduced later
emit created object path and guid
```

- [x] **Step 2: Implement documentation export**

Create `export_docs.py` to attempt `export_doc()` and emit output locations.

- [x] **Step 3: Update user-facing docs**

Add new examples to both READMEs:

```text
scan PLC targets
inspect library dependencies
export I/O mapping
compare two projects
export runtime artifacts
create a new POU in a copied project
```

- [x] **Step 4: Validate on throwaway copies**

Use new project copies under:

```text
artifacts\task_phase3\
```

Expected:

```text
new objects appear in copied projects
reports identify output files
no original user project is overwritten
```

- [x] **Step 5: Commit Phase 3**

Run:

```powershell
git add scripts/codesys skill-workspace/codesys-skill/SKILL.md README.md README.zh-CN.md tests/test_codesys_workflows.py artifacts
git commit -m "feat: add project generation and release workflows"
```

Expected: commit succeeds.

---

### Task 9: Packaging, Validation, and Release Readiness

**Files:**
- Modify: `skill-workspace/codesys-skill/scripts/codesys/*.py`
- Modify: `skill-workspace/codesys-skill/scripts/host/*.py`
- Modify: `skill-workspace/codesys-skill/references/*.md`
- Modify: `knowledge-base/validation/plcprgdemo.md`

- [x] **Step 1: Sync validated scripts into the packaged skill**

Copy only scripts that passed the planned validations from top-level `scripts/` into:

```text
skill-workspace/codesys-skill/scripts/codesys/
skill-workspace/codesys-skill/scripts/host/
```

- [x] **Step 2: Execute the regression suite**

Run:

```powershell
python -m unittest tests.test_host_scripts tests.test_codesys_workflows
```

Expected: all tests pass.

- [x] **Step 3: Execute the manual validation checklist**

Verify these workflows end to end:

```text
tree analysis
text extraction
build
safe patch and rebuild
online scan
library listing
device topology export
project compare
task configuration export
```

Expected: every workflow either succeeds or returns an explicit capability-unavailable summary.

- [x] **Step 4: Update the validation log**

Append command lines, dates, project targets, and observed outcomes to:

```text
knowledge-base/validation/plcprgdemo.md
```

- [x] **Step 5: Commit the packaged release candidate**

Run:

```powershell
git add skill-workspace/codesys-skill knowledge-base/validation tests
git commit -m "test: validate expanded codesys skill workflows"
```

Expected: commit succeeds.

---

## Roadmap Summary

- **Phase 1, highest ROI:** online discovery/control, library inspection, device/I-O export, project compare/import/export.
- **Phase 2, governance:** task configuration, project permissions, device-user visibility.
- **Phase 3, creation/release:** POU/GVL/DUT generation, docs export, runtime and boot artifacts.

## Acceptance Criteria

- Every new workflow has a dedicated script with JSON summary output.
- Every modifying workflow defaults to archive-first or copy-first behavior.
- Unsupported APIs are detected through capability probing and reported clearly.
- `SKILL.md` and packaged references advertise the new workflows explicitly.
- Test coverage expands beyond host launchers to workflow summaries and mutation safeguards.

## Risks and Controls

- **Version skew risk:** HCPWorks3 and stock CODESYS may expose different methods.
  Control: probe methods before use and document fallbacks in `version-compatibility.md`.
- **Unsafe online mutation risk:** online write/start/stop actions can affect real devices.
  Control: require explicit action arguments and keep read-only discovery as the default entry point.
- **Non-lossless import/export risk:** PLCopenXML and native formats may omit metadata.
  Control: document boundaries and treat import/export as opt-in workflows, not default editing paths.
- **Device-specific API gaps:** some sample projects may not expose the same parameter trees or mappings.
  Control: design scripts to emit "capability unavailable" summaries instead of failing hard.

## Suggested Delivery Order

1. Complete Tasks 1-3 in one branch and get the test foundation green.
2. Deliver Tasks 4-6 as the first usable expansion release.
3. Deliver Task 7 as a second release focused on audit and governance workflows.
4. Deliver Tasks 8-9 as the final release candidate and packaged skill refresh.
