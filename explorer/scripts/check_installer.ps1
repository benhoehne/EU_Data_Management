<#
Installer gate (Windows, plan B7 / P0.2). Runs the built NSIS setup as the CURRENT (non-elevated)
user and proves:

  * a silent per-user install (setup.exe /S) needs no elevation and puts the program in
    %LOCALAPPDATA%\EU Data Explorer; nothing is created under Program Files; the only
    uninstall entry is under HKCU (HKLM unchanged); no service, no scheduled task, no Run entry;
  * the built program folder carries no key material and no HIG content (-ContentCheck);
  * the app starts, writes its settings below %APPDATA% and its cache below %LOCALAPPDATA%, and
    never writes into its program folder (before/after hash of the folder);
  * an update over the existing install (/S /UPDATE) keeps settings, cache and pending changes;
  * uninstall (silent): program, shortcuts and HKCU entry are gone, the cache is gone, settings
    are kept (removed with /DELETEAPPDATA), and a queue with unsent changes is KEPT while a queue
    without entries is not.

Usage:  pwsh -File explorer/scripts/check_installer.ps1 -Setup path\to\setup.exe
        [-ContentCheck explorer/scripts/check_bundle_contents.py] [-Python <python.exe>] [-RequireStandardUser] [-AllowDestructive]
Only runs when CI=true or with -AllowDestructive (it deletes the app's settings, cache and queue).

-RequireStandardUser fails when the process is elevated or in the Administrators group (used by
check_installer_standard_user.ps1). Without it the CI runner user (an administrator who is NOT
elevated for this step) is accepted; the real standard-user matrix is the human pilot P0.3.
#>
param(
  [Parameter(Mandatory = $true)][string]$Setup,
  [string]$ProductName = 'EU Data Explorer',
  [string]$BundleId = 'de.eudatamanagement.explorer',
  [string]$ContentCheck = '',
  [string]$Python = 'python',
  [switch]$RequireStandardUser,
  [switch]$AllowDestructive
)
$ErrorActionPreference = 'Stop'
# This script deletes the app's settings and cache folders (and installs/uninstalls the app) to
# test the uninstaller: on a real machine that would wipe a real pending queue.
if ($env:CI -ne 'true' -and -not $AllowDestructive) {
  throw 'refusing to run outside CI: it deletes the settings, cache and pending queue of EU Data Explorer. Pass -AllowDestructive on a throw-away machine.'
}

# Program Files: only the top level is compared (a program would appear as a new folder there);
# walking the whole tree several times takes minutes on a runner.
function Snapshot-Tree($path) {
  if (-not (Test-Path $path)) { return @() }
  @(Get-ChildItem $path -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.Name } | Sort-Object)
}

function Snapshot-Hashes($path) {
  Get-ChildItem $path -Recurse -Force -File |
    ForEach-Object { "$($_.FullName)|$($_.Length)|$((Get-FileHash $_.FullName -Algorithm SHA256).Hash)" } | Sort-Object
}

function Snapshot-HKLM {
  $roots = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
           'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
  foreach ($r in $roots) {
    if (Test-Path $r) { (Get-ChildItem $r).Name }
  }
}

function Snapshot-Services { @((Get-Service).Name | Sort-Object) }
function Snapshot-Tasks {
  try { @((Get-ScheduledTask).TaskName | Sort-Object) } catch { @() }
}

function Assert-Same($before, $after, $what) {
  $diff = Compare-Object @($before) @($after)
  if ($diff) { throw "$what changed: $($diff | Out-String)" }
}

function Run-Setup($setupArgs) {
  $p = Start-Process -FilePath $Setup -ArgumentList $setupArgs -PassThru -Wait
  if ($p.ExitCode -ne 0) { throw "setup $setupArgs exited with code $($p.ExitCode)" }
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
$elevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "Running as $($identity.Name); elevated=$elevated"
if ($RequireStandardUser -and $elevated) { throw 'expected a standard (non-administrator) user' }

$expected = Join-Path $env:LOCALAPPDATA $ProductName
$localData = Join-Path $env:LOCALAPPDATA $BundleId
$roamingData = Join-Path $env:APPDATA $BundleId
$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$ProductName"
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'

# the runner image may carry leftovers of a failed earlier run on a developer machine
foreach ($p in @($localData, $roamingData)) { if (Test-Path $p) { Remove-Item $p -Recurse -Force } }

$programFiles = @($env:ProgramFiles, ${env:ProgramFiles(x86)}) | Where-Object { $_ }
$beforePF = @{}
foreach ($p in $programFiles) { $beforePF[$p] = @(Snapshot-Tree $p) }
$beforeHKLM = @(Snapshot-HKLM)
$beforeServices = Snapshot-Services
$beforeTasks = Snapshot-Tasks

function Assert-NothingSystemWide {
  Assert-Same $beforeHKLM @(Snapshot-HKLM) 'HKLM uninstall keys'
  foreach ($p in $programFiles) {
    Assert-Same $beforePF[$p] @(Snapshot-Tree $p) "the top level of $p"
  }
  Assert-Same $beforeServices (Snapshot-Services) 'the list of services'
  Assert-Same $beforeTasks (Snapshot-Tasks) 'the list of scheduled tasks'
  if (Get-ItemProperty $runKey -Name $ProductName -ErrorAction SilentlyContinue) { throw 'a Run entry was created' }
}

# ---- 1. silent per-user install ------------------------------------------------------------
Write-Host "Installing silently: $Setup /S"
Run-Setup '/S'
if (-not (Test-Path (Join-Path $expected '*.exe'))) {
  throw "expected the app below $expected (per-user install location)"
}
Write-Host "OK: installed below $expected"
Assert-NothingSystemWide
$entry = Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue
if (-not $entry) { throw "no uninstall entry under HKCU for '$ProductName'" }
if (($entry.InstallLocation).Trim('"') -ne $expected) { throw "InstallLocation is $($entry.InstallLocation), expected $expected" }
Write-Host 'OK: uninstall entry only under HKCU; Program Files, HKLM, services and scheduled tasks unchanged'

if ($ContentCheck) {
  & $Python -I $ContentCheck $expected
  if ($LASTEXITCODE -ne 0) { throw 'the installed program folder failed the content check' }
}

# ---- 2. the app runs and never writes into its program folder ------------------------------
$exe = Get-ChildItem $expected -Filter '*.exe' | Where-Object { $_.Name -notmatch 'uninstall' } | Select-Object -First 1
$hashBefore = @(Snapshot-Hashes $expected)
$app = Start-Process -FilePath $exe.FullName -PassThru
# a cold start on a fresh runner (Defender scanning the new exe, WebView2 start-up) can take longer
# than a few seconds before the app's setup creates its folders: wait for them, up to 60 s
$deadline = (Get-Date).AddSeconds(60)
do {
  Start-Sleep -Seconds 2
  if ($app.HasExited) { break }
} until (((Test-Path $roamingData) -and (Test-Path $localData)) -or ((Get-Date) -gt $deadline))
Start-Sleep -Seconds 3
if ($app.HasExited) { throw "the app exited immediately (code $($app.ExitCode))" }
Write-Host "OK: the app is running (pid $($app.Id))"
Stop-Process -Id $app.Id -Force
Start-Sleep -Seconds 2
Assert-Same $hashBefore @(Snapshot-Hashes $expected) 'the program folder while the app ran'
Write-Host 'OK: the program folder is unchanged after the app ran'
if (-not (Test-Path $roamingData)) { throw "the app did not create its settings folder $roamingData" }
if (-not (Test-Path $localData)) { throw "the app did not create its cache folder $localData" }
Write-Host "OK: settings below $roamingData, cache below $localData"

function Seed($pending) {
  New-Item -ItemType Directory -Force -Path (Join-Path $localData 'pending'), (Join-Path $localData 'cache'), $roamingData | Out-Null
  Set-Content -Path (Join-Path $localData 'cache\x.bin') -Value 'cache'
  Set-Content -Path (Join-Path $roamingData 'preferences.json') -Value '{"csv_decimal": "."}'
  $queue = Join-Path $localData 'pending\pending-ci.json'
  if ($pending) {
    # the app writes pretty JSON (serde_json); a queue with an entry has `"entries": [` + newline
    "{`n  `"format`": 1,`n  `"user`": `"ci`",`n  `"entries`": [`n    {`n      `"id`": `"x`"`n    }`n  ]`n}`n" | Set-Content -NoNewline -Path $queue
  } else {
    "{`n  `"format`": 1,`n  `"user`": `"ci`",`n  `"entries`": []`n}`n" | Set-Content -NoNewline -Path $queue
  }
}

# The uninstaller normally copies itself to %TEMP% and returns at once. `_?=<dir>` makes it run in
# place and wait, so the checks below see the final state; it cannot delete itself, so the folder
# is removed here (the reinstall page of the installer does the same).
function Run-Uninstall($flags) {
  $p = Start-Process -FilePath (Join-Path $expected 'uninstall.exe') -ArgumentList "$flags _?=$expected" -PassThru -Wait
  if ($p.ExitCode -ne 0) { throw "uninstall $flags exited with code $($p.ExitCode)" }
}

function Assert-Uninstalled {
  if (Test-Path (Join-Path $expected $exe.Name)) { throw "the program file remains after uninstall in $expected" }
  Remove-Item $expected -Recurse -Force
  if (Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue) { throw 'the HKCU uninstall entry remains' }
  Assert-NothingSystemWide
}

# ---- 3. update over the existing install keeps settings, cache and pending changes ----------
Seed $true
Write-Host 'Updating in place: /S /UPDATE'
Run-Setup '/S /UPDATE'
foreach ($f in @('cache\x.bin', 'pending\pending-ci.json')) {
  if (-not (Test-Path (Join-Path $localData $f))) { throw "update removed $f" }
}
if (-not (Test-Path (Join-Path $roamingData 'preferences.json'))) { throw 'update removed the settings' }
Write-Host 'OK: update kept settings, cache and the pending queue'

# ---- 4. uninstall with unsent changes: queue kept, cache removed, settings kept --------------
Write-Host 'Uninstalling silently with unsent changes: uninstall.exe /S'
Run-Uninstall '/S'
Assert-Uninstalled
if (-not (Test-Path (Join-Path $localData 'pending\pending-ci.json'))) { throw 'the queue with unsent changes was deleted' }
if (Test-Path (Join-Path $localData 'cache')) { throw 'the cache was not removed' }
if (-not (Test-Path (Join-Path $roamingData 'preferences.json'))) { throw 'the settings were deleted without asking' }
Write-Host 'OK: uninstalled; queue with unsent changes and settings kept, cache removed'

# ---- 5. reinstall (finds the kept queue), then /DELETEAPPDATA with unsent changes -------------
Run-Setup '/S'
Seed $true
Run-Uninstall '/S /DELETEAPPDATA'
Assert-Uninstalled
if (-not (Test-Path (Join-Path $localData 'pending\pending-ci.json'))) { throw '/DELETEAPPDATA deleted unsent changes' }
if (Test-Path $roamingData) { throw '/DELETEAPPDATA did not remove the settings' }
Write-Host 'OK: /DELETEAPPDATA removed the settings but kept the unsent changes'

# ---- 6. an empty queue is not "pending": everything goes ------------------------------------
Run-Setup '/S'
Seed $false
Run-Uninstall '/S /DELETEAPPDATA'
Assert-Uninstalled
if (Test-Path $localData) { throw "the cache folder remains although no changes were pending: $localData" }
if (Test-Path $roamingData) { throw 'the settings folder remains after /DELETEAPPDATA' }
Write-Host 'OK: no pending changes -> program, cache and (with /DELETEAPPDATA) settings are gone'
