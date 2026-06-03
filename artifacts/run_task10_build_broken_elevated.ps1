$ErrorActionPreference = "Continue"

Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$log = "artifacts\task10_build_broken_runner.log"

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

python .\scripts\host\run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --script "scripts\codesys\build_application.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task10\RobotTest_task10_broken.project build" `
  --no-ui `
  --stdout "artifacts\task10_build_broken.stdout.txt" `
  --stderr "artifacts\task10_build_broken.stderr.txt" `
  --timeout-seconds 300 `
  *>> $log

$exit = $LASTEXITCODE
"EXIT $exit" | Add-Content -Path $log -Encoding utf8
exit $exit
