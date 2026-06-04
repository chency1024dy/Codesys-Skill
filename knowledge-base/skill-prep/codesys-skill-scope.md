# codesys-skill Scope

## Purpose
Define the final `codesys-skill` scope, supported triggers, and boundaries before packaging the skill workspace.

## Current Scope
- Implemented workflows focus on offline project automation.
- Current baseline covers project open/save/archive, project tree walk, textual extraction, build, read-only review, and textual patch workflows.
- Current baseline does not yet cover online sessions, device parameter inspection, proactive library analysis, project compare/import/export, task metadata export, or permission management.

## Target Scope Expansion
- Phase 1 extends the skill into online discovery and control, library inspection, device/I-O inspection, and project lifecycle import/export.
- Phase 2 extends the skill into task configuration visibility and project/device security workflows.
- Phase 3 extends the skill into project generation, release artifacts, and documentation export.

## Supported Trigger Direction
- Read-only analysis: inspect this CODESYS project, export textual code, review the PLC logic, summarize build diagnostics.
- Operational expansion: scan PLC targets, inspect library dependencies, export I/O mapping, compare two projects.
- Controlled modification: patch this textual object in a copied project, create a new POU in a copied project, export runtime artifacts from a safe copy.

## Safety Boundaries
- Never directly binary-edit `.project` files.
- Prefer official CLI and ScriptEngine APIs over reverse-engineered formats.
- Default mutating workflows to archive-first or copy-first behavior.
- Treat online write, start, stop, and user-management workflows as explicit opt-in actions with clear command arguments.
- Treat PLCopenXML and native exports as useful interoperability paths, not guaranteed lossless round trips.

## Notes
- This document tracks the intended skill boundary; the detailed gap inventory lives in `knowledge-base/skill-prep/codesys-skill-gap-matrix.md`.
- Later phases should refine trigger examples and validation targets after the corresponding scripts are implemented.
