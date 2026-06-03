# Compile Error Diagnosis and Fixing

## Purpose
Describe how to classify CODESYS/HCPWorks3 compiler diagnostics and run a safe fix loop through project copies.

## Diagnostic Categories
- `unknown_identifier`: A referenced variable, POU, method, property, enum member, or namespace cannot be resolved. Check spelling, declaration scope, library availability, and namespace qualification.
- `type_mismatch`: Assignment, parameter binding, return value, or expression types are incompatible. Check implicit conversions, IEC numeric widths, enum types, and reference/value passing.
- `missing_library`: Library Manager cannot open a referenced library such as `#SM3_Robotics` or `#Standard`. Treat as an environment/dependency issue before judging ST edits.
- `invalid_fb_instance_call`: A function block call is missing required inputs, uses invalid named parameters, or calls an instance before declaration.
- `duplicate_declaration`: The same identifier is declared twice in an overlapping scope. Remove or rename the duplicate and re-check references.
- `st_syntax_error`: Structured Text parse errors such as missing semicolons, unmatched `IF/END_IF`, malformed declarations, or invalid tokens.
- `unavailable_api`: A method, property, or ScriptEngine/CODESYS API is unavailable in the active CODESYS/HCPWorks3 profile. Gate by version and use documented fallbacks.
- `version_mismatch`: Device descriptions, compiler profiles, libraries, or library versions do not match the project. Resolve repository/profile compatibility before patch evaluation.
- `script_or_environment_error`: ScriptEngine null references, log4net warnings, or localized runtime errors that are not tied to a specific ST line.

## Fix Loop
- Create or locate a broken project copy; never introduce syntax errors in the original validation project.
- Normalize build stdout/stderr into JSONL before diagnosis.
- Classify diagnostics into dependency, syntax/type, API/version, or environment buckets.
- Patch the smallest exact textual range by GUID or exact path, after confirming `old_text` is present.
- Rebuild the patched copy and compare diagnostics against the previous run.
- If new syntax/type errors disappear but pre-existing noUI ScriptEngine or environment diagnostics remain, report the repair as applied with residual automation diagnostics. Do not present those residual diagnostics as manual IDE compiler failures unless the IDE build messages show the same errors.

## Validation Notes
- `PLCPrgDemo` reports library-manager stderr records and a localized null-reference diagnostic through the elevated `--noUI` ScriptEngine automation path, while the user reported a clean manual HCPWorks3 IDE compile. Treat this as an automation-path discrepancy, not proof of PLC code compile failure.
- For this project, a controlled syntax-error loop is considered successful when the intentional edit is reversed, the patched copy differs from the broken copy, and normalized diagnostics do not add a new controlled syntax-error marker beyond the repeated automation diagnostics.
