# CODESYS API Compatibility Matrix

## Purpose
Track minimum versions, verified versions, HCPWorks3 behavior, and fallbacks for the ScriptEngine APIs used by the skill.

## Official Sources
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProject.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptApplication.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptTextualObject.html

## Notes
- Rows below are seeded from the official ScriptEngine API references. `Verified in HCPWorks3` remains `pending` until runtime probes and workflow scripts exercise each method.

## Compatibility Matrix

| API | Family | Official Minimum Version | Verified in HCPWorks3 | Phase 2 Status | Planned Fallback / Note |
| --- | --- | --- | --- | --- | --- |
| `ScriptProjects.open` | Project loading | documented, exact minimum not surfaced in current reference page | pending | documented | Core open path for `.project` files. Verify before any project traversal workflow. |
| `ScriptProjects.open_archive` | Project loading | documented, exact minimum not surfaced in current reference page | pending | documented | Use only when archive workflows begin. |
| `ScriptProject.save` | Project persistence | documented, exact minimum not surfaced in current reference page | pending | documented | Avoid on original projects in automated edits. |
| `ScriptProject.save_as` | Project persistence | documented, exact minimum not surfaced in current reference page | pending | documented | Preferred for safe copy-based edits. |
| `ScriptProject.save_archive` | Project persistence | `3.5.4.0` for `additional_categories`; base method documented earlier | pending | documented | Planned rollback baseline for modifying workflows. |
| `ScriptProject.export_xml` | Project export | `3.4.4.0` for `export_folder_structure`, `3.5.2.0` for `declarations_as_plaintext` | pending | documented | PLCopen/XML can be useful but not treated as fully lossless. |
| `ScriptProject.export_native` | Project export | `3.4.4.0` | pending | documented | Candidate for object-level extraction workflows. |
| `ScriptProject.import_native` | Project import | `3.4.4.0` | pending | documented | Candidate for controlled object import. |
| `ScriptProject.compare_to` | Project comparison | `3.5.12.0` | pending | documented | Late-version API; gate with runtime probing before use. |
| `ScriptApplication.build` | Application build | `3.5.2.0` class-level availability | pending | documented | Works only on applications in the primary project; inspect system messages for diagnostics. |
| `ScriptApplication.clean` | Application build | `3.5.2.0` class-level availability | pending | documented | Use before clean build flows when message capture is wired. |
| `ScriptApplication.rebuild` | Application build | `3.5.2.0` class-level availability | pending | documented | Primary rebuild path for patch validation. |
| `ScriptApplication.generate_code` | Application build | `3.5.2.0` class-level availability | pending | documented | Useful if build generation behavior differs by profile. |
| `ScriptApplication.create_boot_application` | Application build | `3.5.2.0` class-level availability | pending | documented | Beware `update_compile_info=True`, which can break later online change context. |
| `ScriptTextualObject.has_textual_declaration` | Textual marker | `3.5.6.0` | pending | documented | Use to gate declaration extraction safely. |
| `ScriptTextualObject.has_textual_implementation` | Textual marker | `3.5.6.0` | pending | documented | Use to gate implementation extraction safely. |
| `ScriptTextDocument.text` | Text document | `3.5.6.0` | pending | documented | Primary full-text read/write surface. |
| `ScriptTextDocument.replace` | Text document | `3.5.6.0` | pending | documented | Use keyword arguments explicitly because the method has multiple overloads. |
| `ScriptTextDocument.replace_line` | Text document | `3.5.6.0` | pending | documented | Candidate for line-targeted minimal edits. |

## Verification Rules
- Mark an API as verified only after a local ScriptEngine run succeeds in HCPWorks3.
- Record any required profile, project shape, or safety condition when a method is validated.
- If an API is missing or behaves differently, document the observed behavior and the fallback workflow here before using it in the skill.
