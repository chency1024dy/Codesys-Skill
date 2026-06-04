# Project Lifecycle APIs

## Purpose
Document the official project creation, archive, compare, import/export, and release-artifact APIs that extend the skill beyond open-save-build loops.

## Official Sources
- https://content.helpme-codesys.com/en/ScriptingEngine/idx-codesys_scripting.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProjects.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProject.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptApplication.html

## Key Object Families

### `ScriptProjects`
- Entry methods include:
  - `create()`
  - `open()`
  - `open_archive()`
  - `get_by_path()`
  - `convert()`
- Also exposes primary and open-project collections.
- Version-update flags are relevant for silent conversion and profile drift handling.

### `ScriptProject`
- Existing baseline use: open, save, save-as, save-archive, tree traversal.
- Expansion targets:
  - `compare_to(...)`
  - `export_xml(...)`
  - `import_xml(...)`
  - `export_native(...)`
  - `import_native(...)`
  - `export_doc(...)`
  - `generate_runtime_system_files(...)`

### `ScriptApplication`
- Existing baseline use: `build()`, `clean()`, `rebuild()`, `generate_code()`
- Expansion target: `create_boot_application()`

## Capability Clusters

### Project Creation and Conversion
- Create new projects through ScriptEngine instead of binary file templates
- Open project archives directly
- Convert projects between supported formats or profiles when the API is available

### Comparison
- Compare two project states before and after edits
- Use project compare summaries as part of validation and release review

### Interoperability
- Export PLCopenXML
- Import PLCopenXML
- Export CoDeSys native objects
- Import native objects when profile support is verified

### Release and Packaging
- Generate runtime system files into a destination directory
- Create boot applications when supported
- Export official project documentation

## Safety Boundaries
- Import/export workflows are interoperability tools, not guaranteed lossless round trips.
- Every mutating lifecycle workflow should operate on a copied project unless the user explicitly asks otherwise.
- Comparison and export scripts should always be safe to run read-only.

## Validation Direction
- Use copied projects and `artifacts\\task_phase1c\\` for all Phase 1 lifecycle validation.
- Distinguish unsupported APIs from failed conversions or export errors in emitted summaries.
