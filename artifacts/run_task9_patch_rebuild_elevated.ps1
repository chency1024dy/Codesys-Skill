$ErrorActionPreference = "Continue"

Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$log = "artifacts\task9_patch_rebuild_runner.log"

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

python .\scripts\host\run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --script "scripts\codesys\patch_and_rebuild.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task9\comment_patch_spec.json" `
  --no-ui `
  --stdout "artifacts\task9_patch_rebuild.stdout.txt" `
  --stderr "artifacts\task9_patch_rebuild.stderr.txt" `
  --timeout-seconds 300 `
  *>> $log

$exit = $LASTEXITCODE
"EXIT $exit" | Add-Content -Path $log -Encoding utf8
exit $exit
