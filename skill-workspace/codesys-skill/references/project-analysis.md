# Project Analysis

Use read-only analysis before making changes.

Recommended flow:

1. Detect the installation and profile with `scripts/host/find_codesys_install.py`.
2. Run `inspect_environment.py` through the host launcher.
3. Run `analyze_project_tree.py` to emit project/object JSONL records.
4. Run `extract_textual_code.py` to emit textual object JSON files.
5. For dependency and hardware analysis, run library, device, parameter, and I/O mapping export scripts.
6. Close projects without saving.

Expected artifacts:

- Project summary, active application, object path/type/GUID records, and final `kind: end`.
- Extracted declaration and implementation text for POUs, methods, properties, GVLs, tasks, and other textual objects when available.
- Library reference summaries from `list_library_references.py` and placeholder summaries from `check_library_placeholders.py`.
- Device topology records from `export_device_topology.py`, parameter records from `export_device_parameters.py`, and mapping summaries from `export_io_mapping.py`.

Interpretation:

- Library-manager stderr during open can be a validation caveat even when read-only extraction succeeds.
- Use ScriptEngine-extracted current text as authoritative for textual object state; `.project` binaries may retain stale historical strings.
- Treat zero library, parameter, or I/O mapping records as a valid read-only result when the profile or project does not expose the corresponding API surface.
- Prefer explicit JSON summaries over hard failures when device-specific APIs are unavailable.
