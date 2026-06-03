$ErrorActionPreference = "Continue"

Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$log = "artifacts\task8_review_runner.log"

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

python .\scripts\host\run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --script "scripts\codesys\review_project_code.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project artifacts\plcprgdemo_review.md" `
  --no-ui `
  --stdout "artifacts\review.stdout.txt" `
  --stderr "artifacts\review.stderr.txt" `
  --timeout-seconds 180 `
  *>> $log

$exit = $LASTEXITCODE
"EXIT $exit" | Add-Content -Path $log -Encoding utf8
exit $exit
