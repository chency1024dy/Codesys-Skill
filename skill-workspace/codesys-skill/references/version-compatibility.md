# Version Compatibility

Probe availability in the active CODESYS/HCPWorks3 profile before relying on version-specific APIs.

Known API notes:

- `ScriptProject.save_archive` supports additional categories from CODESYS `3.5.4.0`; the base archive method may exist earlier.
- `ScriptProject.export_xml` added useful options over time, including folder structure and plaintext declaration controls.
- `ScriptProject.export_native` and `import_native` are candidates for object-level workflows.
- `ScriptProject.compare_to` is a later API and should be gated.
- `ScriptProjects.open_archive`, `ScriptProjects.create`, and `ScriptProjects.convert` should be capability-probed before lifecycle automation depends on them.
- `ScriptApplication.build`, `clean`, `rebuild`, `generate_code`, and `create_boot_application` are application-level operations; inspect message memory and stderr after invocation.
- `ScriptTextualObject.has_textual_declaration`, `has_textual_implementation`, and `ScriptTextDocument.text` are the stable surfaces for ST extraction and patching.
- `ScriptTextDocument.replace` and `replace_line` should be called with explicit arguments because overload behavior can differ by profile.
- `ScriptTaskConfigObject`, `is_task_configuration`, and task/watchdog APIs are documented as added in `3.5.10.0`; gate task-export workflows accordingly.
- `ScriptDeviceConnector.io_always_mapping` is documented from `3.5.8.0`; `driver_info` is documented from `3.5.15.0`.
- `ScriptOnline` and online-application methods should be assumed profile-sensitive, especially under HCPWorks3 and `--noUI` execution.
- `ScriptUserManagement` and `ScriptDeviceUserManagement` may exist while specific mutation flags remain unsupported; inspect flags before enabling edits.
- `ScriptDeviceRepository.import_device(...)` should be called with explicit keyword arguments because the official docs warn about overload ambiguity.

Fallback pattern:

- If an API is missing, record the profile, skip destructive operations, and fall back to read-only extraction or a supported save-as/archive path.
- If an API exists but write permissions or capability flags are absent, keep the workflow read-only and report the blocked mutation explicitly.
