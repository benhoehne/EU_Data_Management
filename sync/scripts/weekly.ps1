<#
Weekly operator run for portal-sync (Windows PowerShell 5.1). Guide: docs\weekly-operator.md

  powershell -ExecutionPolicy Bypass -File sync\scripts\weekly.ps1 [-Pull] [-Yes] [-NoFetch] [-Config <file>]

  -Pull      git pull --ff-only first (refused if tracked files have local changes)
  -Yes       apply a pending database update without asking (never silent otherwise)
  -NoFetch   run `cycle` (ingest + publish) instead of `cycle --fetch --auto`
  -Config F  use this config file (default: sync\runtime\config.toml, else sync\config.toml)

No admin rights and no change of the execution policy needed: -ExecutionPolicy Bypass applies to
this one run only. Environment (rarely needed): PORTAL_SYNC_BIN (default <repo>\.venv\Scripts\portal-sync.exe),
WEEKLY_RUNTIME_DIR (default <repo>\sync\runtime).

Exit codes: the exit code of the portal-sync step that failed (table in docs\operator-runbook.md),
or 64 wrong usage, 65 local problem (no venv, no config, local git changes, git pull or backup
failed), 66 you answered "no" to the database update.
#>
param(
    [switch]$Pull,
    [switch]$Yes,
    [switch]$NoFetch,
    [string]$Config = ''
)

$ErrorActionPreference = 'Continue'   # native commands write to stderr; we check exit codes ourselves

$script:Log = $null
$script:LastOut = ''

function Say([string]$Text) {
    Write-Host $Text
    if ($script:Log) { Add-Content -Path $script:Log -Value $Text -Encoding UTF8 }
}

# Run a program, show and log every output line, keep the text in $script:LastOut, return its exit code.
function Invoke-Logged([string]$Exe, [string[]]$ArgList) {
    $lines = New-Object System.Collections.ArrayList
    & $Exe @ArgList 2>&1 | ForEach-Object {
        $t = $_.ToString()
        Write-Host $t
        Add-Content -Path $script:Log -Value $t -Encoding UTF8
        [void]$lines.Add($t)
    }
    $code = $LASTEXITCODE
    $script:LastOut = ($lines -join "`n")
    return [int]$code
}

function Get-ExitMeaning([int]$Code) {
    switch ($Code) {
        2  { 'configuration problem (no/invalid config, missing master or key, schema behind or newer than the code)' }
        3  { 'nothing to report / decision refused (see the message above)' }
        10 { 'portal login required: the EU Login did not complete' }
        11 { 'portal access denied for this account' }
        { $_ -in 20, 21, 22, 23 } { 'portal export problem (20 schema changed, 21 incomplete, 22 unavailable, 23 validation failed)' }
        30 { 'shared folder problem: not reachable or not synced yet; wait for OneDrive, then run again' }
        31 { 'a publish guard failed; nothing was published (see the guard lines above)' }
        32 { 'publish failed after writing (checksum mismatch); the old manifest is untouched' }
        33 { 'another run is active (cycle lock); finish or close it, then run again' }
        34 { 'recovery refused or failed' }
        35 { "stale master: the shared folder is AHEAD of this machine's master; do not run a cycle here, see docs\weekly-operator.md" }
        36 { 'this master was HANDED OVER to another machine; run the weekly script on that machine' }
        default { 'unexpected error (see the message above)' }
    }
}

function Stop-Run([string]$Step, [int]$Code) {
    Say ''
    Say ("STOPPED at step {0}: exit code {1} - {2}" -f $Step, $Code, (Get-ExitMeaning $Code))
    if ($Code -in 10, 11, 20, 21, 22, 23) {
        Say 'Note: the portal fetch failed, but edits from the inbox were still ingested and published (the run continues without new portal data).'
    }
    Say "Log: $script:Log"
    exit $Code
}

function Stop-Local([string]$Text, [int]$Code) {
    Say $Text
    exit $Code
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$syncDir = (Resolve-Path (Join-Path $here '..')).Path
$root = (Resolve-Path (Join-Path $syncDir '..')).Path
$psBin = $env:PORTAL_SYNC_BIN
if (-not $psBin) { $psBin = Join-Path $root '.venv\Scripts\portal-sync.exe' }
$runtime = $env:WEEKLY_RUNTIME_DIR
if (-not $runtime) { $runtime = Join-Path $syncDir 'runtime' }
$reports = Join-Path $runtime 'reports'
$backups = Join-Path $runtime 'backup'

if (-not $Config) {
    $a = Join-Path $syncDir 'runtime\config.toml'
    $b = Join-Path $syncDir 'config.toml'
    if (Test-Path $a) { $Config = $a }
    elseif (Test-Path $b) { $Config = $b }
    else { Write-Host 'error: no config found (looked for sync\runtime\config.toml and sync\config.toml).'; exit 65 }
}
if (-not (Test-Path $Config)) { Write-Host "error: config file not found: $Config"; exit 65 }
$Config = (Resolve-Path $Config).Path
if (-not (Test-Path $psBin)) {
    Write-Host "error: $psBin not found. Set up the environment first (docs\operator-runbook.md, one-time setup)."
    exit 65
}

New-Item -ItemType Directory -Force -Path $reports, $backups | Out-Null
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$script:Log = Join-Path $reports "weekly-$stamp.log"
Set-Content -Path $script:Log -Value '' -Encoding UTF8
$env:PYTHONUNBUFFERED = '1'   # prompts such as "press Enter after the EU Login" must appear at once

Say "== weekly run $stamp =="
Say "config: $Config"
Say "log:    $script:Log"
Set-Location $syncDir

function Invoke-PortalSync([string[]]$ArgList) {
    return (Invoke-Logged $psBin ($ArgList + @('--config', $Config)))
}

# ---- a. optional git pull
if ($Pull) {
    Say ''; Say '== a. git pull --ff-only =='
    $dirty = & git -C $root status --porcelain --untracked-files=no
    if ($dirty) { Stop-Local 'STOPPED at step a: tracked files have local changes; not pulling. Ask the developer, or undo your changes (git status).' 65 }
    $before = (& git -C $root rev-parse HEAD)
    $code = Invoke-Logged 'git' @('-C', $root, 'pull', '--ff-only')
    if ($code -ne 0) { Stop-Local 'STOPPED at step a: git pull --ff-only failed (no network, or the local branch has diverged).' 65 }
    $after = (& git -C $root rev-parse HEAD)
    if ($before -ne $after) { Say "Updated from $($before.Substring(0,8)) to $($after.Substring(0,8)). If the release notes mention new software dependencies, update the environment first." }
    else { Say 'Already up to date.' }
}

# ---- b. doctor, schema
Say ''; Say '== b. doctor =='
$code = Invoke-PortalSync @('doctor')
if ($code -ne 0) {
    if ($script:LastOut -match 'schema is behind') {
        $cur = ''; $target = ''
        if ($script:LastOut -match '\(at (.+?), code head ([^)]+)\)') { $cur = $Matches[1]; $target = $Matches[2] }
        # Is this master handed over? (guard 36 runs before the schema check)
        $probe = Invoke-PortalSync @('conflicts', 'list')
        if ($probe -eq 36) { Stop-Run 'b' 36 }
        Say ''
        Say "The database schema is behind this software: $cur -> $target."
        if ($Yes) { Say '-Yes given: applying the database update.' }
        else {
            $ans = Read-Host 'Apply database update now? [y/N]'
            Add-Content -Path $script:Log -Value $ans -Encoding UTF8
            if ($ans -notmatch '^(y|yes)$') { Stop-Local 'STOPPED: database update not applied (nothing changed).' 66 }
        }
        # `db upgrade` makes no backup itself: copy first (online backup, consistent).
        $backupFile = Join-Path $backups "pre-upgrade-$stamp.sqlite3"
        $code = Invoke-Logged $psBin @('db', 'backup', $backupFile, '--config', $Config)
        if ($code -ne 0) { Stop-Local "STOPPED: could not back up the database before the update (exit $code); not upgrading." 65 }
        $code = Invoke-PortalSync @('db', 'upgrade')
        if ($code -ne 0) { Stop-Run "b (db upgrade; backup is $backupFile)" $code }
        $code = Invoke-PortalSync @('doctor')
        if ($code -ne 0) { Stop-Run 'b (doctor after upgrade)' $code }
        Say 'Database updated. If the release notes say so, also run: portal-sync db rebuild-partners'
    }
    else { Stop-Run 'b' $code }
}

# ---- c. status
Say ''; Say '== c. status =='
$code = Invoke-PortalSync @('status')
if ($code -ne 0) { Stop-Run 'c' $code }

# ---- d. cycle
Say ''
if (-not $NoFetch) {
    Say '== d. cycle --fetch --auto (a browser opens: log in to EU Login, then press Enter here) =='
    $code = Invoke-PortalSync @('cycle', '--fetch', '--auto')
}
else {
    Say '== d. cycle (no portal fetch) =='
    $code = Invoke-PortalSync @('cycle')
}
$cycleOut = $script:LastOut
if ($code -ne 0) { Stop-Run 'd' $code }

# ---- e. held conflicts
Say ''; Say '== e. held conflicts =='
$code = Invoke-PortalSync @('conflicts', 'list')
if ($code -ne 0) { Stop-Run 'e' $code }
$held = 0
if ($script:LastOut -match '(\d+) held operation\(s\) open') { $held = [int]$Matches[1] }
if ($held -gt 0) {
    Say ''
    Say ">>> $held held conflict(s) wait for YOUR decision. Resolve each one, for example:"
    Say '    portal-sync conflicts resolve <id> --keep held      (apply the held value)'
    Say '    portal-sync conflicts resolve <id> --keep current   (keep the master value)'
    Say "    then run this script again (or 'portal-sync cycle') to publish the decisions."
}

# ---- f. identity report
Say ''; Say '== f. identity-report =='
$code = Invoke-PortalSync @('identity-report')
if ($code -eq 0) {
    $reportFile = Join-Path $reports ("identity-report-" + (Get-Date).ToUniversalTime().ToString('yyyy-MM-dd') + '.txt')
    Add-Content -Path $reportFile -Value ("=== $stamp ===`r`n" + $script:LastOut + "`r`n") -Encoding UTF8
    Say "(appended to $reportFile)"
}
elseif ($code -eq 3) { Say 'Note: no retained raw exports yet, so there is no identity report this week (not an error).' }
else { Stop-Run 'f' $code }

# ---- g. summary
Say ''; Say '== summary =='
foreach ($line in ($cycleOut -split "`n")) { if ($line -match '^\s*phase (1|7) ') { Say ('  ' + $line.Trim()) } }
Say "  held conflicts open: $held"
Say "  log: $script:Log"
Say 'Weekly run finished.'
exit 0
