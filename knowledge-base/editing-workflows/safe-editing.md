# Safe Editing Workflow

## Purpose
Describe the backup, patch, save, build, and rollback rules for modifying CODESYS projects safely.

## Notes
- Phase 1 seeds the workflow document; later phases add archive, patch, and rebuild rules.

## Build Validation
- Build validation is read-only by default. `build_application.py` opens the target project, selects the active application, runs the requested build action, and closes the project with `project.close(False)`.
- Supported actions are `build`, `rebuild`, `clean`, `clean-build`, and `generate-code`.
- A non-zero process exit means the workflow observed error-level automation diagnostics or could not complete the build script. Inspect `artifacts/build.stdout.txt`, `artifacts/build.stderr.txt`, normalized JSONL output, and any manual IDE build result before deciding whether a project edit is safe.
- `collect_build_messages.py` is the host-side fallback normalizer. It parses ScriptEngine JSON lines and localized HCPWorks3 stderr lines into records with `severity`, `message`, `object`, `line`, and `raw`.

## Safe Editing Rule
- Before any automated patch workflow, run tree/text extraction to identify the target object, archive or copy the project, patch only the copy, then run the build workflow against that copy.
- Report unresolved library-manager/log4net/noUI stderr diagnostics separately from ST compiler diagnostics. They reduce confidence in unattended automation, but they do not prove manual IDE compile failure unless the same errors appear in IDE build messages.
- Never call `project.save()` on the original validation project from unattended automation. Later edit workflows should prefer archive/copy/save-as flows before rebuild.

## Patch and Rebuild Workflow
- Create a `.projectarchive` before applying any text patch.
- Generate the editable project copy through `ScriptProject.save_as(...)` rather than raw file copying. HCPWorks3 may keep project lock metadata in copied `.project` files, while `save_as` creates a clean copy managed by the IDE.
- Apply textual replacements only after matching an exact GUID or object path and verifying that `old_text` exists in the selected declaration or implementation.
- Save and build the copy, never the original project. If the original project is already open in HCPWorks3, keep using read-only open plus `save_as` to avoid taking a writable lock on the original.
- Treat build stderr and host-normalized diagnostics as authoritative for the unattended automation run. Keep that conclusion separate from manual HCPWorks3 IDE compile status, which may differ because UI profile state and message routing are not identical to `--noUI` ScriptEngine execution.
