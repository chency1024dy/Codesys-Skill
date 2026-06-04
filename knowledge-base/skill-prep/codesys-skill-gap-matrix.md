# codesys-skill Gap Matrix

## Purpose
Track the gap between the official CODESYS scripting surface and the currently implemented `codesys-skill` workflows so roadmap decisions stay concrete and testable.

## Current Skill Baseline
- Covered: project open/save/archive, tree walk, textual extract, build, read-only review, textual patch
- Missing: online, library manager workflows, device parameter inspection, compare/import/export, permissions, task inspection

## Capability Matrix

| Capability family | Official object families | Current coverage | Gap summary | Planned scripts | Priority | Validation target |
| --- | --- | --- | --- | --- | --- | --- |
| Online control | `online`, `ScriptOnlineDevice`, `ScriptOnlineApplication`, `ScriptOnlineManager` | Not implemented | No target scan, session control, variable read/write, or online file transfer workflow exists in the skill today. | `online_scan_targets.py`, `online_login_start_stop.py`, `online_read_write_vars.py`, `online_file_transfer.py` | P0 | Probe API availability under HCPWorks3; scan targets without mutating a PLC. |
| Device and I/O inspection | `ScriptDeviceObject`, `ScriptDeviceParameterSet`, `ScriptDeviceParameter` | Partial | Tree analysis can spot device markers, but it cannot export parameter sets, connector metadata, or I/O mapping details. | `export_device_topology.py`, `export_device_parameters.py`, `export_io_mapping.py` | P0 | Run against `PLCPrgDemo\\RobotTest.project` and confirm JSON summaries or explicit capability-unavailable output. |
| Library management | `librarymanager`, `ScriptLibManObject`, library placeholders and references | Partial | Build diagnostics can reveal missing libraries after the fact, but there is no proactive library inventory or placeholder analysis. | `list_library_references.py`, `check_library_placeholders.py` | P0 | Export resolved and unresolved library references from the demo project. |
| Project lifecycle import/export | `projects`, `ScriptProject`, `ScriptApplication` import/export and compare APIs | Partial | The skill can open, save, archive, and build, but it cannot compare projects or use XML/native import-export paths. | `create_project.py`, `open_project_archive.py`, `compare_projects.py`, `export_plcopenxml.py`, `import_plcopenxml.py`, `export_native_objects.py`, `export_runtime_files.py` | P0 | Execute on copied projects only and write outputs to `artifacts\\task_phase1c\\`. |
| IEC object generation | `ScriptIecLanguageObjectContainer` and related creation APIs | Not implemented | Text replacement supports edits, but the skill cannot create POUs, GVLs, DUTs, or folders through ScriptEngine object creation APIs. | `create_pou.py`, `create_gvl.py`, `create_dut.py` | P1 | Create objects in copied projects and verify object paths in emitted summaries. |
| Task configuration | `ScriptTaskConfigObject` | Marker only | Tree analysis can label task configurations, but it does not export cycle time, priority, watchdog, or task-to-program bindings. | `export_task_configuration.py` | P1 | Read task metadata from demo or capability-probe gracefully when absent. |
| Project and device permissions | `ScriptUserManagement`, `ScriptDeviceUserManagement`, `ScriptLiveDeviceUserManagement` | Not implemented | There is no workflow to inspect project users, device users, or permission assignments. | `export_project_permissions.py`, `export_project_users.py`, `manage_device_users.py` | P1 | Read-only export first; require explicit action gate for mutations. |
| Device repository | `device_repository`, `ScriptDeviceRepository`, `ScriptDeviceDescription` | Not implemented | The skill cannot inspect installed device descriptions or diagnose repository-level mismatches before opening/building projects. | `list_device_repository_sources.py`, `check_missing_device_descriptions.py`, `import_device_description.py` | P2 | Verify repository enumeration without altering installed descriptions by default. |
| Release and boot artifacts | `ScriptProject.generate_runtime_system_files`, `ScriptApplication.create_boot_application` | Not implemented | Build output exists, but release packaging and boot artifact generation are not exposed through the skill. | `export_runtime_files.py`, `create_boot_application.py` | P1 | Generate artifacts only from copied projects into `artifacts\\task_phase3\\`. |
| Documentation export | `ScriptProject.export_doc` | Not implemented | Review reports are custom Markdown, but there is no workflow to call the official documentation export path. | `export_docs.py` | P2 | Export docs to `artifacts\\task_phase3\\` and report exact output files. |

## Priority Rules
- `P0`: Highest-return coverage that expands the skill beyond offline analysis.
- `P1`: High-value operational and governance features after the Phase 1 base is stable.
- `P2`: Useful but lower-priority enhancements that should follow core workflow validation.
