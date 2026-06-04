$ErrorActionPreference = "Continue"

Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$profile = "HCP Works3 V1.3.0"
$runner = ".\skill-workspace\codesys-skill\scripts\host\run_codesys_script.py"
$codesysScripts = "skill-workspace\codesys-skill\scripts\codesys"
$project = "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\PLCPrgDemo\RobotTest.project"
$taskDir = "artifacts\task12"
$log = "artifacts\task12_skill_validation_runner.log"

New-Item -ItemType Directory -Force -Path $taskDir | Out-Null
Get-ChildItem -LiteralPath $taskDir -Force |
  Where-Object { $_.Name -notlike "*_spec.json" } |
  Remove-Item -Recurse -Force

"START $(Get-Date -Format o)" | Set-Content -Path $log -Encoding utf8

function Invoke-CodesysStep {
    param(
        [string]$Name,
        [string]$Script,
        [string]$ScriptArgs,
        [string]$Stdout,
        [string]$Stderr,
        [int]$TimeoutSeconds,
        [bool]$AllowNonZero = $false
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
    if (($exit -ne 0) -and (-not $AllowNonZero)) {
        throw "Step $Name failed with exit $exit"
    }
}

try {
    Invoke-CodesysStep "tree" "$codesysScripts\analyze_project_tree.py" "$project" "artifacts\task12_tree.stdout.txt" "artifacts\task12_tree.stderr.txt" 180 $false
    Invoke-CodesysStep "extract" "$codesysScripts\extract_textual_code.py" "$project artifacts\task12_text" "artifacts\task12_extract.stdout.txt" "artifacts\task12_extract.stderr.txt" 180 $false
    Invoke-CodesysStep "review" "$codesysScripts\review_project_code.py" "$project artifacts\task12_review.md" "artifacts\task12_review.stdout.txt" "artifacts\task12_review.stderr.txt" 180 $false
    Invoke-CodesysStep "build" "$codesysScripts\build_application.py" "$project build" "artifacts\task12_build.stdout.txt" "artifacts\task12_build.stderr.txt" 300 $true
    python ".\skill-workspace\codesys-skill\scripts\codesys\collect_build_messages.py" "artifacts\task12_build.stdout.txt" "artifacts\task12_build.stderr.txt" --output "artifacts\task12_build.normalized.jsonl" *>> $log
    "STEP normalize-build EXIT $LASTEXITCODE" | Add-Content -Path $log -Encoding utf8

    Invoke-CodesysStep "safe-patch" "$codesysScripts\patch_and_rebuild.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task12\comment_patch_spec.json" "artifacts\task12_patch_rebuild.stdout.txt" "artifacts\task12_patch_rebuild.stderr.txt" 300 $true
    python ".\skill-workspace\codesys-skill\scripts\codesys\collect_build_messages.py" "artifacts\task12_patch_rebuild.stdout.txt" "artifacts\task12_patch_rebuild.stderr.txt" --output "artifacts\task12_patch_rebuild.normalized.jsonl" *>> $log
    "STEP normalize-patch EXIT $LASTEXITCODE" | Add-Content -Path $log -Encoding utf8

    Invoke-CodesysStep "break-copy" "$codesysScripts\patch_textual_code.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task12\break_syntax_spec.json" "artifacts\task12_break.stdout.txt" "artifacts\task12_break.stderr.txt" 180 $false
    Invoke-CodesysStep "build-broken" "$codesysScripts\build_application.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task12\RobotTest_task12_broken.project build" "artifacts\task12_build_broken.stdout.txt" "artifacts\task12_build_broken.stderr.txt" 300 $true
    python ".\skill-workspace\codesys-skill\scripts\codesys\collect_build_messages.py" "artifacts\task12_build_broken.stdout.txt" "artifacts\task12_build_broken.stderr.txt" --output "artifacts\task12_build_broken.normalized.jsonl" *>> $log
    "STEP normalize-broken EXIT $LASTEXITCODE" | Add-Content -Path $log -Encoding utf8

    Invoke-CodesysStep "fix-rebuild" "$codesysScripts\patch_and_rebuild.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task12\fix_syntax_spec.json" "artifacts\task12_fix_rebuild.stdout.txt" "artifacts\task12_fix_rebuild.stderr.txt" 300 $true
    python ".\skill-workspace\codesys-skill\scripts\codesys\collect_build_messages.py" "artifacts\task12_fix_rebuild.stdout.txt" "artifacts\task12_fix_rebuild.stderr.txt" --output "artifacts\task12_fix_rebuild.normalized.jsonl" *>> $log
    "STEP normalize-fix EXIT $LASTEXITCODE" | Add-Content -Path $log -Encoding utf8

    Invoke-CodesysStep "extract-fixed" "$codesysScripts\extract_textual_code.py" "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\artifacts\task12\RobotTest_task12_fixed.project artifacts\task12_fixed_text" "artifacts\task12_extract_fixed.stdout.txt" "artifacts\task12_extract_fixed.stderr.txt" 180 $false

    "END success $(Get-Date -Format o)" | Add-Content -Path $log -Encoding utf8
    exit 0
}
catch {
    "END failure $($_.Exception.Message)" | Add-Content -Path $log -Encoding utf8
    Write-Error $_
    exit 1
}
