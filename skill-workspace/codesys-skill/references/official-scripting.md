# Official Scripting Reference

Use ScriptEngine object families rather than direct binary project editing.

Core families:

- `projects`: open, save, save-as, archive, close, and access `projects.primary`.
- `system`: access message memory, UI helpers, progress helpers, and script output.
- `ScriptProject`: traverse objects and persist copies or archives.
- `ScriptApplication`: run `build`, `rebuild`, `clean`, `clean-build`, and `generate-code` style workflows.
- `ScriptTextualObject` and `ScriptTextDocument`: read or replace declaration and implementation text.
- `librarymanager` and device repositories: diagnose library and device/profile compatibility.

Safety rules:

- Close opened validation projects with no-save semantics when running read-only automation.
- Save edits only to an archive-backed copy.
- Probe method availability before using APIs with version gates.
- Treat PLCopenXML as useful for inspection and transfer, but not as fully lossless for all project metadata.
