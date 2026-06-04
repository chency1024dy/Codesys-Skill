# Compile Error Diagnosis And Repair

Normalize build stdout/stderr before diagnosing.

Categories:

- `unknown_identifier`: unresolved variable, POU, method, property, enum member, or namespace.
- `type_mismatch`: incompatible assignment, parameter, return, or expression types.
- `missing_library`: Library Manager cannot open a referenced library.
- `invalid_fb_instance_call`: malformed function block call or missing instance declaration.
- `duplicate_declaration`: repeated identifier in an overlapping scope.
- `st_syntax_error`: malformed ST such as missing semicolons or unmatched blocks.
- `unavailable_api`: ScriptEngine/CODESYS API unavailable in the active profile.
- `version_mismatch`: device, compiler, library, or profile mismatch.
- `script_or_environment_error`: ScriptEngine null references, log4net warnings, or runtime diagnostics not tied to an ST line.

Repair loop:

1. Work on a broken copy, never the original project.
2. Normalize diagnostics with `collect_build_messages.py`.
3. Classify dependency, syntax/type, API/version, and environment diagnostics separately.
4. Patch the smallest exact textual range by GUID or exact path.
5. Rebuild the copy and compare diagnostics.
6. If the intended ST error disappears but repeated noUI diagnostics remain, report the repair as applied with residual automation diagnostics.

Important caveat:

`--noUI` ScriptEngine diagnostics may differ from manual HCPWorks3 IDE Build messages. Do not present automation stderr as manual compiler failure unless the IDE shows the same errors.
