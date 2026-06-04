# Official CLI Reference

Use the host launcher to avoid hand-rendering Windows command lines:

```powershell
python scripts/host/run_codesys_script.py --exe "<CODESYS-or-HCPWorks3.exe>" --profile "<profile name>" --script "<script.py>" --scriptargs "<args>" --no-ui
```

For interactive IDE project opening, use the project launcher:

```powershell
python scripts/host/open_codesys_project.py --exe "<CODESYS-or-HCPWorks3.exe>" --profile "<profile name>" --project "<project.project>"
```

Important options:

- `--runscript=<path>` runs an IronPython ScriptEngine script.
- `--project=<path>` opens a project in the visible IDE. Do not claim a project was opened unless this argument, or an equivalent official project-open path, was used.
- `--scriptargs:<text>` passes one argument string to the script.
- `--profile="<profile name>"` selects the CODESYS/HCPWorks3 profile. HCPWorks3 noUI runs require this.
- `--noUI` suppresses the main window and routes script, warning, error, and compiler output to console streams.

Operational rules:

- Prefer absolute script paths in generated commands.
- Keep stdout and stderr artifacts separate for later diagnosis.
- For HCPWorks3 V1.3.0, use profile `HCP Works3 V1.3.0`.
- Elevated launch may be required; `WinError 740` means the executable requested elevation before ScriptEngine started.
