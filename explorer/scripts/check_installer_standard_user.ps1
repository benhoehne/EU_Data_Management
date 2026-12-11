<#
B7: run check_installer.ps1 as a REAL standard user (a new local account that is not an
administrator) on a CI runner. The runner account is an administrator, so New-LocalUser works
there; on a developer machine this script needs an elevated shell and removes the account again.

    pwsh -File explorer/scripts/check_installer_standard_user.ps1 -Setup <setup.exe> -Scripts <explorer/scripts>

The account, its profile and the work folder are always removed in `finally`.
#>
param(
  [Parameter(Mandatory = $true)][string]$Setup,
  [Parameter(Mandatory = $true)][string]$Scripts
)
$ErrorActionPreference = 'Stop'
if ($env:CI -ne 'true') { throw 'refusing to run outside CI (creates and deletes a local user account)' }
$name = 'eude_ci_user'
$work = 'C:\Users\Public\eude-ci'
# a throw-away password that satisfies the complexity policy; the account lives for minutes
$plain = 'Ci-' + [Guid]::NewGuid().ToString('N') + '!aA1'
$secure = ConvertTo-SecureString $plain -AsPlainText -Force
$credential = New-Object System.Management.Automation.PSCredential("$env:COMPUTERNAME\$name", $secure)

try {
  if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { Remove-LocalUser -Name $name }
  New-LocalUser -Name $name -Password $secure -PasswordNeverExpires -AccountNeverExpires | Out-Null
  Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $name   # Users, not Administrators
  if (Test-Path $work) { Remove-Item $work -Recurse -Force }
  New-Item -ItemType Directory -Path $work | Out-Null
  Copy-Item $Setup (Join-Path $work 'setup.exe')
  Copy-Item (Join-Path $Scripts 'check_installer.ps1') $work
  Copy-Item (Join-Path $Scripts 'check_bundle_contents.py') $work
  & icacls $work /grant 'Users:(OI)(CI)M' | Out-Null
  $out = Join-Path $work 'out.txt'
  $err = Join-Path $work 'err.txt'
  $pwsh = (Get-Command pwsh).Source
  $python = (Get-Command python).Source
  $p = Start-Process -FilePath $pwsh -Credential $credential -LoadUserProfile -WorkingDirectory $work -PassThru -Wait `
    -RedirectStandardOutput $out -RedirectStandardError $err `
    -ArgumentList @('-NoProfile', '-File', (Join-Path $work 'check_installer.ps1'), '-Setup', (Join-Path $work 'setup.exe'),
                    '-ContentCheck', (Join-Path $work 'check_bundle_contents.py'), '-Python', $python, '-RequireStandardUser', '-AllowDestructive')
  Get-Content $out -ErrorAction SilentlyContinue
  Get-Content $err -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "stderr: $_" }
  if ($p.ExitCode -ne 0) { throw "the standard-user run failed (exit code $($p.ExitCode))" }
  Write-Host "OK: install, update and uninstall worked for a standard user ($name)"
} finally {
  Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'eu-data-explorer*' } | Stop-Process -Force -ErrorAction SilentlyContinue
  if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { Remove-LocalUser -Name $name }
  Get-CimInstance Win32_UserProfile -ErrorAction SilentlyContinue | Where-Object { $_.LocalPath -like "*\$name" } | Remove-CimInstance -ErrorAction SilentlyContinue
  if (Test-Path $work) { Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue }
}
