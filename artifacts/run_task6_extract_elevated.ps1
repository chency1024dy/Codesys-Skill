$ErrorActionPreference = "Continue"

Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$log = "artifacts\task6_extract_runner.log"
$outputDir = "artifacts\plcprgdemo_text"

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

if (Test-Path -LiteralPath $outputDir) {
    Remove-Item -LiteralPath $outputDir -Recurse -Force
}

python .\scripts\host\run_codesys_script.py `
  --exe "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe" `
  --profile "HCP Works3 V1.3.0" `
  --script "scripts\codesys\extract_textual_code.py" `
  --scriptargs "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project artifacts\plcprgdemo_text" `
  --no-ui `
  --stdout "artifacts\extract_text.stdout.txt" `
  --stderr "artifacts\extract_text.stderr.txt" `
  --timeout-seconds 180 `
  *>> $log

$exit = $LASTEXITCODE
"EXIT $exit" | Add-Content -Path $log -Encoding utf8
exit $exit
