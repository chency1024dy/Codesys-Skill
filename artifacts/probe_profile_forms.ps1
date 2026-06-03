$ErrorActionPreference = "Continue"
Set-Location "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI"

$exe = "C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"
$script = "C:\Users\CHENCHANGYI\Documents\Codex\Codesys_CLI\scripts\codesys\inspect_environment.py"
$summary = "artifacts\profile_forms_summary.log"
"START $(Get-Date -Format o)" | Set-Content -Path $summary -Encoding utf8

$forms = @(
  @{
    Name = "equals_quoted_value"
    Args = @('--profile="HCP Works3 V1.3.0"', "--runscript=$script", "--scriptargs:probe", "--noUI")
  },
  @{
    Name = "separate_value"
    Args = @("--profile", "HCP Works3 V1.3.0", "--runscript=$script", "--scriptargs:probe", "--noUI")
  },
  @{
    Name = "equals_profile_xml"
    Args = @('--profile="HCP Works3 V1.3.0.profile.xml"', "--runscript=$script", "--scriptargs:probe", "--noUI")
  },
  @{
    Name = "equals_profile_stem_no_quotes"
    Args = @("--profile=HCP Works3 V1.3.0", "--runscript=$script", "--scriptargs:probe", "--noUI")
  }
)

foreach ($form in $forms) {
  $name = $form.Name
  $out = "artifacts\profile_form_$name.stdout.txt"
  $err = "artifacts\profile_form_$name.stderr.txt"
  "RUN $name" | Add-Content -Path $summary -Encoding utf8
  "ARGS $($form.Args -join ' | ')" | Add-Content -Path $summary -Encoding utf8
  $process = Start-Process -FilePath $exe -ArgumentList $form.Args -RedirectStandardOutput $out -RedirectStandardError $err -Wait -PassThru
  $exit = $process.ExitCode
  "EXIT $name $exit" | Add-Content -Path $summary -Encoding utf8
}

"END $(Get-Date -Format o)" | Add-Content -Path $summary -Encoding utf8
