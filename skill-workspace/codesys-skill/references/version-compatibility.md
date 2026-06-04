# Version Compatibility

Probe availability in the active CODESYS/HCPWorks3 profile before relying on version-specific APIs.

Known API notes:

- `ScriptProject.save_archive` supports additional categories from CODESYS `3.5.4.0`; the base archive method may exist earlier.
- `ScriptProject.export_xml` added useful options over time, including folder structure and plaintext declaration controls.
- `ScriptProject.export_native` and `import_native` are candidates for object-level workflows.
- `ScriptProject.compare_to` is a later API and should be gated.
- `ScriptApplication.build`, `clean`, `rebuild`, `generate_code`, and `create_boot_application` are application-level operations; inspect message memory and stderr after invocation.
- `ScriptTextualObject.has_textual_declaration`, `has_textual_implementation`, and `ScriptTextDocument.text` are the stable surfaces for ST extraction and patching.
- `ScriptTextDocument.replace` and `replace_line` should be called with explicit arguments because overload behavior can differ by profile.

Fallback pattern:

- If an API is missing, record the profile, skip destructive operations, and fall back to read-only extraction or a supported save-as/archive path.
