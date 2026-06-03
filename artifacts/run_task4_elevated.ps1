$ErrorActionPreference = "Continue"
Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$log = "artifacts\elevated_task4_runner.log"
"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

python .\scripts\host\run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --script "scripts\codesys\inspect_environment.py" `
  --scriptargs "probe" `
  --no-ui `
  --stdout "artifacts\inspect_environment.stdout.txt" `
  --stderr "artifacts\inspect_environment.stderr.txt" `
  --timeout-seconds 120 `
  *>> $log

$exit = $LASTEXITCODE
"EXIT $exit" | Add-Content -Path $log -Encoding utf8
exit $exit
