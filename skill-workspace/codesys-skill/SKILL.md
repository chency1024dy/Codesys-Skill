---
name: codesys-skill
description: Work with CODESYS 3.5 and HCPWorks3 PLC projects through official CODESYS CLI and ScriptEngine automation. Use for project analysis, vibe coding, ST/POU/GVL/Task/I-O inspection and editing, code review, build automation, compiler error diagnosis and repair, project import/export, project archive backup, and validation against CODESYS or HCPWorks3 installations.
---

# CODESYS Skill

Use this skill to inspect, review, edit, and validate CODESYS 3.5 or HCPWorks3 PLC projects through official command-line and ScriptEngine automation.

## Core Workflow

1. Detect installation and profile.
2. Prefer official CODESYS CLI and ScriptEngine APIs.
3. For read-only analysis, run project tree and textual extraction scripts.
4. For code review, extract textual code and apply review rules.
5. For modifications, archive first, patch through ScriptEngine, save to a copy, build, and report.
6. For compile errors, collect messages, map to objects, patch, and rebuild.
7. Never directly binary-edit .project files.
8. Treat PLCopenXML as useful but not fully lossless.
9. Probe API support before using version-specific methods.

## Script Map

- Detect installations with `scripts/host/find_codesys_install.py`.
- Open projects interactively with `scripts/host/open_codesys_project.py`.
- Launch ScriptEngine scripts with `scripts/host/run_codesys_script.py`.
- Probe environment with `scripts/codesys/inspect_environment.py`.
- Analyze project tree with `scripts/codesys/analyze_project_tree.py`.
- Extract ST/textual objects with `scripts/codesys/extract_textual_code.py`.
- Build or rebuild applications with `scripts/codesys/build_application.py`.
- Normalize diagnostics with `scripts/codesys/collect_build_messages.py`.
- Review logic heuristically with `scripts/codesys/review_project_code.py`.
- Archive, patch, and rebuild safely with `save_project_archive.py`, `patch_textual_code.py`, and `patch_and_rebuild.py`.
- Scan available PLC targets with `scripts/codesys/online_scan_targets.py`.
- Run explicit online session actions with `scripts/codesys/online_login_start_stop.py`.
- Inspect library dependencies with `list_library_references.py` and `check_library_placeholders.py`.
- Inspect device topology, parameters, and I/O mapping with `export_device_topology.py`, `export_device_parameters.py`, and `export_io_mapping.py`.
- Run project lifecycle import/export with `create_project.py`, `open_project_archive.py`, `compare_projects.py`, `export_plcopenxml.py`, `import_plcopenxml.py`, `export_native_objects.py`, and `export_runtime_files.py`.
- Export task/security metadata with `export_task_configuration.py`, `export_project_permissions.py`, `export_project_users.py`, and `manage_device_users.py`.
- Create copied-project POU/GVL/DUT objects with `create_pou.py`, `create_gvl.py`, and `create_dut.py`.
- Export generated project documentation with `export_docs.py`.

## Online Workflow Triggers

- "scan available PLC targets"
- "log in to the active application"
- "start or stop the PLC from Codex"

## Generation and Release Workflow Triggers

- "create a POU/GVL/DUT in a copied project"
- "generate project documentation"
- "export runtime artifacts for release"
- "compare these two CODESYS projects"

## References

- Load `references/official-cli.md` for command-line flags and launch forms.
- Load `references/official-scripting.md` for ScriptEngine object families and API boundaries.
- Load `references/version-compatibility.md` before using version-specific APIs.
- Load `references/project-analysis.md` for project tree and textual extraction expectations.
- Load `references/code-review.md` for PLC/ST review rules and report format.
- Load `references/compile-error-fixing.md` for diagnostic classification and repair loops.
- Load `references/editing-workflows.md` before modifying any project.
- Load `references/troubleshooting.md` when noUI, profile, elevation, or message capture behaves unexpectedly.
- Load `references/hcpworks3-adapter.md` for HCPWorks3-specific profile and environment findings.
