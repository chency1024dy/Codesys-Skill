# Safe Editing Workflow

## Purpose
Describe the backup, patch, save, build, and rollback rules for modifying CODESYS projects safely.

## Notes
- Phase 1 seeds the workflow document; later phases add archive, patch, and rebuild rules.

## Build Validation
- Build validation is read-only by default. `build_application.py` opens the target project, selects the active application, runs the requested build action, and closes the project with `project.close(False)`.
- Supported actions are `build`, `rebuild`, `clean`, `clean-build`, and `generate-code`.
- A non-zero process exit means the workflow observed build errors or could not complete the build script. Inspect `artifacts/build.stdout.txt`, `artifacts/build.stderr.txt`, and normalized JSONL output before deciding whether a project edit is safe.
- `collect_build_messages.py` is the host-side fallback normalizer. It parses ScriptEngine JSON lines and localized HCPWorks3 stderr lines into records with `severity`, `message`, `object`, `line`, and `raw`.

## Safe Editing Rule
- Before any automated patch workflow, run tree/text extraction to identify the target object, archive or copy the project, patch only the copy, then run the build workflow against that copy.
- Treat unresolved library-manager errors as environmental blockers for compile-success claims. They can still be captured as diagnostics, but a patch must not be reported as build-clean while those errors remain.
- Never call `project.save()` on the original validation project from unattended automation. Later edit workflows should prefer archive/copy/save-as flows before rebuild.
