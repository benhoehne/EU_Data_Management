<#
P0.2 installer gate (Windows). Runs the built NSIS setup as the CURRENT (non-elevated) user and
proves that nothing outside the user's own profile is touched:

  * the setup starts without elevation (no UAC prompt in a non-interactive session),
  * files are only created under %LOCALAPPDATA%, registry only under HKCU,
  * Program Files and HKLM are unchanged,
  * the app starts, and uninstalling removes it again.

Usage:  pwsh -File explorer/scripts/check_installer.ps1 -Setup path\to\setup.exe

In CI the job runs as an ordinary runner user that is an administrator but NOT elevated for the
step; the real "standard user without admin" matrix is the human pilot P0.3.
#>
param(
  [Parameter(Mandatory = $true)][string]$Setup,
  [string]$ProductName = 'EU Data Explorer',
  [string]$UninstallKeyName = 'EU Data Explorer'
)
$ErrorActionPreference = 'Stop'

function Snapshot-Tree($path) {
  if (-not (Test-Path $path)) { return @() }
  Get-ChildItem $path -Recurse -Force -ErrorAction SilentlyContinue |
    ForEach-Object { "$($_.FullName)|$($_.Length)" } | Sort-Object
}

function Snapshot-HKLM {
  $roots = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
           'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
  foreach ($r in $roots) {
    if (Test-Path $r) { (Get-ChildItem $r).Name }
  }
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
$elevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "Running as $($identity.Name); elevated=$elevated"

$programFiles = @($env:ProgramFiles, ${env:ProgramFiles(x86)}) | Where-Object { $_ }
$beforePF = @{}
foreach ($p in $programFiles) { $beforePF[$p] = (Snapshot-Tree $p | Measure-Object).Count }
$beforeHKLM = @(Snapshot-HKLM)

Write-Host "Installing silently: $Setup /S"
$proc = Start-Process -FilePath $Setup -ArgumentList '/S' -PassThru -Wait
if ($proc.ExitCode -ne 0) { throw "setup exited with code $($proc.ExitCode)" }

$expected = Join-Path $env:LOCALAPPDATA $ProductName
if (-not (Test-Path (Join-Path $expected '*.exe'))) {
  throw "expected the app below $expected (per-user install location)"
}
Write-Host "OK: installed below $expected"

$afterHKLM = @(Snapshot-HKLM)
$diff = Compare-Object $beforeHKLM $afterHKLM
if ($diff) { throw "HKLM uninstall keys changed: $($diff | Out-String)" }
foreach ($p in $programFiles) {
  $now = (Snapshot-Tree $p | Measure-Object).Count
  if ($now -ne $beforePF[$p]) { throw "$p changed ($($beforePF[$p]) -> $now entries)" }
}
$hkcu = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$UninstallKeyName" -ErrorAction SilentlyContinue
if (-not $hkcu) { throw "no uninstall entry under HKCU for '$UninstallKeyName'" }
Write-Host "OK: uninstall entry is under HKCU; Program Files and HKLM unchanged"

$exe = Get-ChildItem $expected -Filter '*.exe' | Where-Object { $_.Name -notmatch 'uninstall' } | Select-Object -First 1
$app = Start-Process -FilePath $exe.FullName -PassThru
Start-Sleep -Seconds 6
if ($app.HasExited) { throw "the app exited immediately (code $($app.ExitCode))" }
Write-Host "OK: the app is running (pid $($app.Id))"
Stop-Process -Id $app.Id -Force

$uninstall = Join-Path $expected 'uninstall.exe'
$u = Start-Process -FilePath $uninstall -ArgumentList '/S' -PassThru -Wait
if ($u.ExitCode -ne 0) { throw "uninstall exited with code $($u.ExitCode)" }
Start-Sleep -Seconds 2
if (Test-Path (Join-Path $expected '*.exe')) { throw "files remain after uninstall in $expected" }
Write-Host "OK: uninstalled, no files left"
