# HCPWorks3 Adapter

Validated local target:

- Executable: `C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe`
- Profile: `HCP Works3 V1.3.0`

Environment findings:

- HCPWorks3 may require elevation before ScriptEngine starts.
- `--noUI` requires the profile name; the XML profile filename form did not enter ScriptEngine in validation.
- `--profile="HCP Works3 V1.3.0"` reached ScriptEngine and printed probe output.
- Read-only project tree and textual extraction can exit `0` while stderr still contains log4net and library-manager diagnostics.
- Build automation may capture error-level noUI/ScriptEngine diagnostics that differ from manual HCPWorks3 IDE compile results.

Working convention:

- Store HCPWorks3 launch stdout/stderr under artifacts.
- Treat `PLCPrgDemo/` as a local test project unless the user explicitly asks to commit it.
