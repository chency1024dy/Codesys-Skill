# CODESYS Scripting Manual Notes

## Purpose
Working notes sourced from the official CODESYS Scripting and ScriptEngine manuals for host-to-ScriptEngine automation.

## Official Sources
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_script_start_page.html
- https://content.helpme-codesys.com/en/CODESYS%20Scripting/_cds_access_cds_func_in_python_scripts.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProject.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptApplication.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptTextualObject.html

## Notes
- CODESYS injects ScriptEngine objects into scripts through an implicit `from scriptengine import *`.
- Modules imported by the script do not inherit that implicit import; they must import `scriptengine` themselves if they need CODESYS APIs.

## Entry Point Summary
- `system`: general CODESYS functions, UI helpers, delay/progress helpers, and message memory access including compiler messages
- `projects`: project open/create/save/close and tree navigation across devices, POUs, and modules
- `online`: device/application login, access data, network scans, and gateway management
- `librarymanager`: library repositories plus install/remove/view operations
- `device_repository`: import/export and repository handling for device descriptions
- `modulerepository`: Application Composer module and repository handling

## API Families Relevant to This Skill
- `ScriptProjects`: create/open/open archive/query primary project
- `ScriptProject`: save, save-as, archive, export/import, compare, active application access
- `ScriptApplication`: clean, build, rebuild, code generation, boot application generation
- `ScriptTextualObjectMarker`: textual declaration and implementation capability checks
- `ScriptTextDocument`: text read/replace primitives for controlled edits

## Validation Follow-Up
- Confirm which of the documented APIs are present and callable in HCPWorks3 V1.3.0.
- Record any compatibility gaps in the version matrix before using version-specific methods in later phases.
