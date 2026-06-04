# Troubleshooting

Common issues:

- `WinError 740`: HCPWorks3/CODESYS requested elevation before ScriptEngine launched. Use an elevated wrapper.
- `--noUI` requires profile: pass `--profile="HCP Works3 V1.3.0"` for the validated HCPWorks3 environment.
- Empty stdout/stderr with nonzero exit: verify elevation, profile spelling, and argument quoting.
- `log4net:ERROR`: console configuration warning; record it but do not automatically treat it as ST compile failure.
- Library Manager cannot open `#...`: record as dependency/environment diagnostic. Compare with manual IDE messages before judging compile status.
- Localized null-reference message: classify as `script_or_environment_error` unless tied to a specific object and line.
- Controlled syntax token does not surface: the noUI automation path may return earlier diagnostics; verify patch reversal by extracting current textual code.

Recommended evidence:

- Preserve raw stdout, raw stderr, normalized JSONL diagnostics, and extracted textual JSON.
- Use manual IDE build results as a separate signal when noUI automation differs.
