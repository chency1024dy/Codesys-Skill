$ErrorActionPreference = "Continue"
Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$profile = "HCP Works3 V1.3.0"
$project = "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project"
$runner = ".\scripts\host\run_codesys_script.py"
$taskDir = "artifacts\task_phase1c"
$log = "artifacts\task6_lifecycle_runner.log"

New-Item -ItemType Directory -Force -Path $taskDir | Out-Null
Get-ChildItem -LiteralPath $taskDir -Force | Remove-Item -Recurse -Force
"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

function Invoke-CodesysStep {
    param(
        [string]$Name,
        [string]$Script,
        [string]$ScriptArgs,
        [string]$Stdout,
        [string]$Stderr,
        [int]$TimeoutSeconds = 240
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
    Invoke-CodesysStep "archive" "scripts\codesys\save_project_archive.py" "$project $taskDir\RobotTest_task6.projectarchive" "artifacts\task6_archive.stdout.txt" "artifacts\task6_archive.stderr.txt" 240
    Invoke-CodesysStep "open-archive" "scripts\codesys\open_project_archive.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\RobotTest_task6.projectarchive C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\RobotTest_from_archive.project" "artifacts\task6_open_archive.stdout.txt" "artifacts\task6_open_archive.stderr.txt" 240
    Invoke-CodesysStep "compare-self" "scripts\codesys\compare_projects.py" "$project $project" "artifacts\task6_compare.stdout.txt" "artifacts\task6_compare.stderr.txt" 240
    Invoke-CodesysStep "export-xml" "scripts\codesys\export_plcopenxml.py" "$project C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\RobotTest.xml" "artifacts\task6_export_xml.stdout.txt" "artifacts\task6_export_xml.stderr.txt" 240
    Invoke-CodesysStep "import-xml" "scripts\codesys\import_plcopenxml.py" "$project C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\RobotTest.xml C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\RobotTest_imported.project" "artifacts\task6_import_xml.stdout.txt" "artifacts\task6_import_xml.stderr.txt" 240
    Invoke-CodesysStep "export-native" "scripts\codesys\export_native_objects.py" "$project C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\native" "artifacts\task6_export_native.stdout.txt" "artifacts\task6_export_native.stderr.txt" 240
    Invoke-CodesysStep "export-runtime" "scripts\codesys\export_runtime_files.py" "$project C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\runtime" "artifacts\task6_export_runtime.stdout.txt" "artifacts\task6_export_runtime.stderr.txt" 300
    Invoke-CodesysStep "create-project" "scripts\codesys\create_project.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\$taskDir\Created.project" "artifacts\task6_create_project.stdout.txt" "artifacts\task6_create_project.stderr.txt" 240
    "END success $(Get-Date -Format o)" | Add-Content -Path $log -Encoding utf8
    exit 0
}
catch {
    "END failure $($_.Exception.Message)" | Add-Content -Path $log -Encoding utf8
    Write-Error $_
    exit 1
}
