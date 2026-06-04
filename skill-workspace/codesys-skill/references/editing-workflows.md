# Editing Workflows

Never directly binary-edit `.project` files.

Safe patch workflow:

1. Run tree/text extraction to identify the target object.
2. Create a `.projectarchive` before any modification.
3. Create an editable copy with `ScriptProject.save_as(...)`.
4. Patch only an exact declaration or implementation text match.
5. Save and build the copy, never the original validation project.
6. Normalize diagnostics and report both patch result and validation caveats.

Rules:

- Require an exact GUID or object path plus exact `old_text`.
- Abort if `old_text` is absent or matches multiple unexpected targets.
- Close original projects without saving from unattended automation.
- Keep log4net, library-manager, and noUI stderr diagnostics separate from ST compiler diagnostics.
- If the original project is already open in HCPWorks3, avoid taking a writable lock on it; use read-only open plus save-as copy.
