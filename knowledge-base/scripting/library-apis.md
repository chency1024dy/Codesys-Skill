# Library APIs

## Purpose
Capture the official library-manager and library-reference surfaces needed for proactive dependency analysis.

## Official Sources
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_access_cds_func_in_python_scripts.html
- https://content.helpme-codesys.com/en/ScriptingEngine/idx-codesys_scripting.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptLibManObject.html

## Key Object Families

### `librarymanager`
- Top-level ScriptEngine entry point for library repository handling.
- Supports repository inspection, search-order changes, and library install/remove workflows.

### `LibManager`
- Repository-level operations such as:
  - `repositories`
  - `insert_repository(...)`
  - `move_repository(...)`
  - `remove_repository(...)`
  - `update_repository(...)`
  - `get_library(...)`
  - `get_all_libraries(...)`
  - `find_library(...)`

### `LibRepository`
- Repository descriptor with `name`, `root_folder`, and `editable`.
- Useful for reporting search order and differentiating mutable vs system-managed repositories.

### `ManagedLib`
- Managed library descriptor exposing display name, company, title, version, namespace, dependencies, and categories.

### `ScriptLibManObject`
- Object-level library manager inside a project.
- Relevant methods and properties:
  - `get_libraries(recursive=False)`
  - `is_libman`
  - access to project library references and placeholders

### `ScriptLibraryReference`
- Represents a project-side library reference.
- Important fields:
  - `is_placeholder`
  - `is_managed`
  - `name`
  - `namespace`
  - `system_library`

### `ScriptPlaceholderReference`
- Placeholder-specific extension with `placeholder_name`.
- Critical for detecting unresolved or unbound placeholders before build.

## Capability Clusters

### Project Dependency Review
- List project library references
- Distinguish managed references vs placeholders
- Surface namespace and system-library flags

### Repository Health
- List repositories and search order
- Identify editable vs implicit repositories
- Future scope: install or remove libraries only with explicit user intent

### Placeholder Diagnostics
- Detect unresolved placeholders
- Detect version drift and library search-order issues
- Turn build-time surprises into pre-build diagnostics

## Skill Implications
- The skill should move from reactive library failure reporting to proactive dependency inspection.
- Repository mutation is higher risk and should not be part of the default workflow.
- Early scripts should focus on inventory and placeholder analysis.

## Validation Direction
- Validate library reference export from the demo project.
- Treat repository mutation as future opt-in work after inspection scripts prove stable.
