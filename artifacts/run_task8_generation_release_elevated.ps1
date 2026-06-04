$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$profile = "HCP Works3 V1.3.0"
$project = Join-Path $repo "PLCPrgDemo\RobotTest.project"
$phaseDir = Join-Path $repo "artifacts\task_phase3"
$containerPath = "Application"
$launcher = Join-Path $repo "scripts\host\run_codesys_script.py"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Task 8 HCPWorks3 validation must run from an elevated PowerShell session."
}

if (Test-Path -LiteralPath $phaseDir) {
    Remove-Item -LiteralPath $phaseDir -Recurse -Force
}
New-Item -ItemType Directory -Path $phaseDir | Out-Null

function Invoke-CodesysScript {
    param(
        [string] $Name,
        [string] $Script,
        [string] $ScriptArgs,
        [int] $TimeoutSeconds = 180
    )

    $stdout = Join-Path $phaseDir "$Name.jsonl"
    $stderr = Join-Path $phaseDir "$Name.stderr.txt"

    $arguments = @(
        $launcher,
        "--exe", $exe,
        "--profile", $profile,
        "--script", (Join-Path $repo $Script),
        "--scriptargs", $ScriptArgs,
        "--no-ui",
        "--stdout", $stdout,
        "--stderr", $stderr,
        "--timeout-seconds", $TimeoutSeconds
    )

    & python @arguments

    $exit = $LASTEXITCODE
    if ($exit -ne 0) {
        throw "Step $Name failed with exit $exit"
    }

    return [pscustomobject]@{
        name = $Name
        stdout = $stdout
        stderr = $stderr
        exitCode = $exit
    }
}

$results = @()
$results += Invoke-CodesysScript `
    -Name "create_pou" `
    -Script "scripts\codesys\create_pou.py" `
    -ScriptArgs "`"$project`" `"$(Join-Path $phaseDir "RobotTest_create_pou.project")`" `"$containerPath`" `"CODX_Task8_POU`" `"program`""

$results += Invoke-CodesysScript `
    -Name "create_gvl" `
    -Script "scripts\codesys\create_gvl.py" `
    -ScriptArgs "`"$project`" `"$(Join-Path $phaseDir "RobotTest_create_gvl.project")`" `"$containerPath`" `"CODX_Task8_GVL`""

$results += Invoke-CodesysScript `
    -Name "create_dut" `
    -Script "scripts\codesys\create_dut.py" `
    -ScriptArgs "`"$project`" `"$(Join-Path $phaseDir "RobotTest_create_dut.project")`" `"$containerPath`" `"CODX_Task8_DUT`" `"struct`""

$results += Invoke-CodesysScript `
    -Name "export_docs" `
    -Script "scripts\codesys\export_docs.py" `
    -ScriptArgs "`"$project`" `"$(Join-Path $phaseDir "docs")`"" `
    -TimeoutSeconds 180

$results | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $phaseDir "task8_run_summary.json") -Encoding UTF8
$results | Format-Table -AutoSize
