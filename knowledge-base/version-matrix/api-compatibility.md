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

| API | Family | Official Reference | Verified in HCPWorks3 | Phase 1 Status | Planned Fallback / Note |
| --- | --- | --- | --- | --- | --- |
| `ScriptProjects.open` | Project loading | `ScriptProject` API reference | pending | documented | Core open path for `.project` files. |
| `ScriptProjects.open_archive` | Project loading | `ScriptProject` API reference | pending | documented | Use only when archive workflows begin. |
| `ScriptProject.save` | Project persistence | `ScriptProject` API reference | pending | documented | Avoid on original projects in automated edits. |
| `ScriptProject.save_as` | Project persistence | `ScriptProject` API reference | pending | documented | Preferred for safe copy-based edits. |
| `ScriptProject.save_archive` | Project persistence | `ScriptProject` API reference | pending | documented | Planned rollback baseline for modifying workflows. |
| `ScriptProject.export_xml` | Project export | `ScriptProject` API reference | pending | documented | PLCopen/XML can be useful but not treated as fully lossless. |
| `ScriptProject.export_native` | Project export | `ScriptProject` API reference | pending | documented | Candidate for object-level extraction workflows. |
| `ScriptProject.import_native` | Project import | `ScriptProject` API reference | pending | documented | Candidate for controlled object import. |
| `ScriptProject.compare_to` | Project comparison | `ScriptProject` API reference | pending | documented | May support future before/after analysis. |
| `ScriptApplication.build` | Application build | `ScriptApplication` API reference | pending | documented | Required in later build validation. |
| `ScriptApplication.clean` | Application build | `ScriptApplication` API reference | pending | documented | Used before clean build flows. |
| `ScriptApplication.rebuild` | Application build | `ScriptApplication` API reference | pending | documented | Primary rebuild path for patch validation. |
| `ScriptApplication.generate_code` | Application build | `ScriptApplication` API reference | pending | documented | Useful if build generation behavior differs by profile. |
| `ScriptApplication.create_boot_application` | Application build | `ScriptApplication` API reference | pending | documented | Candidate deliverable for deployment workflows. |
| `ScriptTextualObject.has_textual_declaration` | Textual marker | `ScriptTextualObject` API reference | pending | documented | Use to gate declaration extraction safely. |
| `ScriptTextualObject.has_textual_implementation` | Textual marker | `ScriptTextualObject` API reference | pending | documented | Use to gate implementation extraction safely. |
| `ScriptTextDocument.text` | Text document | `ScriptTextualObject` API reference | pending | documented | Primary full-text read/write surface. |
| `ScriptTextDocument.replace` | Text document | `ScriptTextualObject` API reference | pending | documented | Candidate for controlled search/replace operations. |
| `ScriptTextDocument.replace_line` | Text document | `ScriptTextualObject` API reference | pending | documented | Candidate for line-targeted minimal edits. |

## Verification Rules
- Mark an API as verified only after a local ScriptEngine run succeeds in HCPWorks3.
- Record any required profile, project shape, or safety condition when a method is validated.
- If an API is missing or behaves differently, document the observed behavior and the fallback workflow here before using it in the skill.
