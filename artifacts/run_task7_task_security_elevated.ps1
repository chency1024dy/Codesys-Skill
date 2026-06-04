$ErrorActionPreference = "Continue"
Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$profile = "HCP Works3 V1.3.0"
$project = "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project"
$runner = ".\scripts\host\run_codesys_script.py"
$log = "artifacts\task7_task_security_runner.log"

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

function Invoke-CodesysStep {
    param(
        [string]$Name,
        [string]$Script,
        [string]$ScriptArgs,
        [string]$Stdout,
        [string]$Stderr,
        [int]$TimeoutSeconds = 180
    )

    "STEP $Name START $(Get-Date -Format o)" | Add-Content -Path $log -Encoding utf8
    python $runner `
      --exe $exe `
      --profile $profile `
      --script $Script `
      --scriptargs $ScriptArgs `
      --no-ui `
      --stdout $Stdout `
      --stderr $Stderr `
      --timeout-seconds $TimeoutSeconds `
      *>> $log

    $exit = $LASTEXITCODE
    "STEP $Name EXIT $exit" | Add-Content -Path $log -Encoding utf8
    if ($exit -ne 0) {
        throw "Step $Name failed with exit $exit"
    }
}

try {
    Invoke-CodesysStep "task-config" "scripts\codesys\export_task_configuration.py" "$project" "artifacts\task7_task_configuration.stdout.txt" "artifacts\task7_task_configuration.stderr.txt"
    Invoke-CodesysStep "project-permissions" "scripts\codesys\export_project_permissions.py" "$project" "artifacts\task7_project_permissions.stdout.txt" "artifacts\task7_project_permissions.stderr.txt"
    Invoke-CodesysStep "project-users" "scripts\codesys\export_project_users.py" "$project" "artifacts\task7_project_users.stdout.txt" "artifacts\task7_project_users.stderr.txt"
    Invoke-CodesysStep "device-users-list" "scripts\codesys\manage_device_users.py" "list" "artifacts\task7_device_users.stdout.txt" "artifacts\task7_device_users.stderr.txt"
    "END success $(Get-Date -Format o)" | Add-Content -Path $log -Encoding utf8
    exit 0
}
catch {
    "END failure $($_.Exception.Message)" | Add-Content -Path $log -Encoding utf8
    Write-Error $_
    exit 1
}
