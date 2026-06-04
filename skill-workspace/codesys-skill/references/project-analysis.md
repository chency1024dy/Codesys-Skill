# Project Analysis

Use read-only analysis before making changes.

Recommended flow:

1. Detect the installation and profile with `scripts/host/find_codesys_install.py`.
2. Run `inspect_environment.py` through the host launcher.
3. Run `analyze_project_tree.py` to emit project/object JSONL records.
4. Run `extract_textual_code.py` to emit textual object JSON files.
5. Close projects without saving.

Expected artifacts:

- Project summary, active application, object path/type/GUID records, and final `kind: end`.
- Extracted declaration and implementation text for POUs, methods, properties, GVLs, tasks, and other textual objects when available.

Interpretation:

- Library-manager stderr during open can be a validation caveat even when read-only extraction succeeds.
- Use ScriptEngine-extracted current text as authoritative for textual object state; `.project` binaries may retain stale historical strings.
