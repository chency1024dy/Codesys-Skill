$ErrorActionPreference = "Continue"
Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$profile = "HCP Works3 V1.3.0"
$project = "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project"
$runner = ".\scripts\host\run_codesys_script.py"
$log = "artifacts\task5_library_device_runner.log"

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

function Invoke-CodesysStep {
    param(
        [string]$Name,
        [string]$Script,
        [string]$Stdout,
        [string]$Stderr
    )

    "STEP $Name START $(Get-Date -Format o)" | Add-Content -Path $log -Encoding utf8
    python $runner `
      --exe $exe `
      --profile $profile `
      --script $Script `
      --scriptargs $project `
      --no-ui `
      --stdout $Stdout `
      --stderr $Stderr `
      --timeout-seconds 180 `
      *>> $log

    $exit = $LASTEXITCODE
    "STEP $Name EXIT $exit" | Add-Content -Path $log -Encoding utf8
    if ($exit -ne 0) {
        throw "Step $Name failed with exit $exit"
    }
}

try {
    Invoke-CodesysStep "library-references" "scripts\codesys\list_library_references.py" "artifacts\task5_library_references.stdout.txt" "artifacts\task5_library_references.stderr.txt"
    Invoke-CodesysStep "library-placeholders" "scripts\codesys\check_library_placeholders.py" "artifacts\task5_library_placeholders.stdout.txt" "artifacts\task5_library_placeholders.stderr.txt"
    Invoke-CodesysStep "device-topology" "scripts\codesys\export_device_topology.py" "artifacts\task5_device_topology.stdout.txt" "artifacts\task5_device_topology.stderr.txt"
    Invoke-CodesysStep "device-parameters" "scripts\codesys\export_device_parameters.py" "artifacts\task5_device_parameters.stdout.txt" "artifacts\task5_device_parameters.stderr.txt"
    Invoke-CodesysStep "io-mapping" "scripts\codesys\export_io_mapping.py" "artifacts\task5_io_mapping.stdout.txt" "artifacts\task5_io_mapping.stderr.txt"
    "END success $(Get-Date -Format o)" | Add-Content -Path $log -Encoding utf8
    exit 0
}
catch {
    "END failure $($_.Exception.Message)" | Add-Content -Path $log -Encoding utf8
    Write-Error $_
    exit 1
}
