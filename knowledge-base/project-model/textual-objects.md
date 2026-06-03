# Textual Objects

## Purpose
Textual object extraction provides read-only access to Structured Text declarations and implementations inside a CODESYS/HCPWorks3 project. The extraction script is intended for later review, patching, rebuild, and repair workflows without saving the source project.

## ScriptEngine Model
Use the `ScriptTextualObject` marker fields before reading textual documents:

- `has_textual_declaration`: read `textual_declaration.text` only when true.
- `has_textual_implementation`: read `textual_implementation.text` only when true.

Objects may expose only declarations, only implementations, both, or neither. Properties often expose declaration-only payloads, while methods, programs, and function blocks commonly expose both declaration and implementation.

## Output Schema
`scripts/codesys/extract_textual_code.py` writes one JSON file per textual object under the requested output directory. Each file contains:

- `kind`: always `textual_object`.
- `name`: object name from `get_name()` when available.
- `type`: CODESYS object type GUID/string.
- `guid`: stable object GUID when exposed by ScriptEngine.
- `path`: slash-separated path produced by recursive project traversal.
- `parent_path`: slash-separated parent path.
- `markers`: textual declaration and implementation marker flags.
- `declaration`: declaration text, or `null`.
- `implementation`: implementation text, or `null`.

Filenames are generated as `<guid>_<sanitized-path>.json`. The GUID prefix keeps filenames stable and prevents collisions when localized folder names sanitize to the same ASCII form.

## Validation
Validated against `PLCPrgDemo/RobotTest.project` through elevated HCPWorks3 ScriptEngine with `--profile="HCP Works3 V1.3.0"`.

- Output directory: `artifacts/plcprgdemo_text`
- Extracted JSON files: 129
- Completion record: `{"kind": "end", "extracted_count": 129, ...}`
- Project close behavior: `project.close(False)` is used so extraction remains read-only.

The run still emits the known log4net warning and unresolved library-manager warnings, but the extraction process exits `0` and produces complete textual artifacts.
