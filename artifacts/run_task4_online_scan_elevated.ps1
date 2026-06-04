$ErrorActionPreference = "Continue"
Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$log = "artifacts\task4_online_scan_runner.log"
"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

python .\scripts\host\run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --script "scripts\codesys\online_scan_targets.py" `
  --no-ui `
  --stdout "artifacts\online_scan.stdout.txt" `
  --stderr "artifacts\online_scan.stderr.txt" `
  --timeout-seconds 180 `
  *>> $log

$exit = $LASTEXITCODE
"EXIT $exit" | Add-Content -Path $log -Encoding utf8
exit $exit
