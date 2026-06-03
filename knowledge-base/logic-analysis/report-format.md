# Logic Analysis Report Format

## Purpose
Define the analysis report shape used by read-only project inspection and later review workflows.

## Notes
- Phase 1 seeds the document; later phases define section-level report requirements.

## Project Analysis Report Sections

### Project summary
- Source project path
- Active application name
- ScriptEngine profile and HCPWorks3 version when known
- Analysis timestamp and artifact paths

### Applications
- Application objects discovered in the tree
- Active application marker
- Application parent device or logic node

### Task to program map
- Task configuration objects
- Task objects beneath task configuration
- Program call objects assigned beneath each task

### POU inventory
- Program, function block, function, method, action, property, and accessor objects
- Object path, name, type GUID, object GUID, and parent path
- Textual declaration and implementation capability flags

### Textual objects
- Objects where `has_textual_declaration` or `has_textual_implementation` is true
- Declaration-only, implementation-only, and declaration-plus-implementation categories
- Exact object path and GUID to support later extraction and patching

### Libraries
- Library Manager object path
- Library-related stderr diagnostics emitted while opening the project
- Missing or unresolved library references recorded as warnings, not as tree-analysis failure by default

### Device tree
- Device and fieldbus objects
- I/O, EtherCAT, local module, axis, and resource objects
- Device object paths and type GUIDs

### I/O mapping candidates
- Device-tree objects likely to contain I/O mappings
- EtherCAT, expansion module, high-speed I/O, and local module objects
- Candidate paths for later targeted inspection

### Editable targets
- Textual objects with stable path and GUID
- Objects under the active application preferred over generated/device metadata objects
- Exclude original project overwrite operations; later edits must target copies or archives

### Unknown or unsupported objects
- Objects with missing name/type/guid
- Objects that cannot be traversed through `get_children`
- Objects whose type GUID is not yet mapped to a friendly category
