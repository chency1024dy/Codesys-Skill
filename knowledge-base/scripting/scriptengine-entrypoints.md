# ScriptEngine Entrypoints

## Purpose
Summarize the official ScriptEngine modules and the project automation entry points we rely on for analysis and edits.

## Official Sources
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_script_start_page.html
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_access_cds_func_in_python_scripts.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProject.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptApplication.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptTextualObject.html

## Notes
- CODESYS exposes the main scripting entry points through the `scriptengine` module and also injects them into top-level script execution.

## Official Entry Points

### `system`
- Scope: general CODESYS functionality
- Noted uses: UI messages/prompts, delay/progress control, access to message memory, exit behavior
- Phase 1 relevance: environment probing and later compiler-message collection

### `projects`
- Scope: open/create/save/close projects and navigate a unified object tree across devices, POUs, and modules
- Noted uses: `projects.primary`, `projects.open(...)`, project traversal, export/import, compile-related project APIs
- Phase 1 relevance: project-open flows begin in later phases, but availability is probed now

### `online`
- Scope: online controller/device/application operations
- Noted uses: login, access-data handling, network scans, gateway management, online application creation
- Phase 1 relevance: out of scope to execute now, but must be recorded for skill boundaries

### `librarymanager`
- Scope: library repository management and library install/remove/view operations
- Phase 1 relevance: record capability boundary for review/build diagnostics later

### `device_repository`
- Scope: device repository handling plus import/export of device descriptions
- Phase 1 relevance: important for device compatibility diagnosis in later phases

### `modulerepository`
- Scope: Application Composer module and repository management
- Phase 1 relevance: mostly future-facing, but included in the official capability map

## ScriptEngine Loading Rules
- Top-level scripts get implicit access to the ScriptEngine objects.
- Helper modules imported by those scripts must explicitly import `scriptengine` if they need CODESYS APIs.
- Environment probes should treat entry point availability as runtime facts rather than assumptions.

## Entry Point to Workflow Mapping
- `system`
  - Environment probe output
  - Compiler message collection after build/rebuild
  - Exit-state signaling for automation runs
- `projects`
  - Open/close target `.project` or `.projectarchive`
  - Traverse tree objects and locate applications, POUs, GVLs, and textual objects
  - Save copies or archives for safe editing workflows
- `online`
  - Future login/gateway workflows only after offline automation is stable
- `librarymanager`
  - Later diagnosis of missing or mismatched library references
- `device_repository`
  - Later diagnosis of unresolved or incompatible device descriptions
- `modulerepository`
  - Record as supported capability boundary, but do not make it a dependency for core project analysis
