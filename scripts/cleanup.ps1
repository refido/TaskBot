<#
.SYNOPSIS
    Deletes rebuildable agent leftovers: idle Claude Code session scratchpads,
    TaskBot build and cache folders, Codex temp/cache, old Orca logs and caches.

.DESCRIPTION
    Every target here is rebuilt or recreated on demand. A folder is deleted only
    when no file inside it changed within -IdleHours, so scratchpads and builds of
    sessions that are still running are kept. Orca's browser caches are skipped
    while Orca is running, because their files are locked.

    Not touched: Claude/Codex/Orca settings, credentials, memory, session history,
    installed packages and runtimes, Orca worktrees, and D:\...\TaskBot\backup.

.PARAMETER IdleHours
    Keep anything with a file changed in the last N hours. Default 6.

.PARAMETER DryRun
    Report what would be deleted and how much space it holds, without deleting.

.EXAMPLE
    powershell -File scripts\cleanup.ps1 -DryRun
    powershell -File scripts\cleanup.ps1 -IdleHours 24
#>
[CmdletBinding()]
param(
    [double]$IdleHours = 6,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$cutoff = (Get-Date).AddHours(-$IdleHours)
$repo = Split-Path -Parent $PSScriptRoot
$script:freed = [double]0
$script:keptActive = 0

function Get-FolderStat([string]$Path) {
    # One pass: total bytes and newest write time. Unreadable entries are skipped.
    $bytes = [double]0
    $newest = (Get-Item -LiteralPath $Path -Force).LastWriteTime
    $stack = New-Object System.Collections.Stack
    $stack.Push([System.IO.DirectoryInfo]$Path)
    while ($stack.Count -gt 0) {
        $dir = $stack.Pop()
        try { $entries = $dir.GetFileSystemInfos() } catch { continue }
        foreach ($e in $entries) {
            if ($e.LastWriteTime -gt $newest) { $newest = $e.LastWriteTime }
            if ($e -is [System.IO.DirectoryInfo]) {
                # Do not follow junctions or symlinks out of the target.
                if (-not ($e.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) { $stack.Push($e) }
            } else {
                $bytes += $e.Length
            }
        }
    }
    [pscustomobject]@{ Bytes = $bytes; Newest = $newest }
}

function Remove-IdleFolder([string]$Path, [string]$Why) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $stat = Get-FolderStat $Path
    if ($stat.Newest -gt $cutoff) {
        $script:keptActive++
        Write-Verbose ("keep (changed {0:yyyy-MM-dd HH:mm})  {1}" -f $stat.Newest, $Path)
        return
    }
    $freedHere = $stat.Bytes
    $note = ''
    if (-not $DryRun) {
        Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $Path) {
            $left = (Get-FolderStat $Path).Bytes
            $freedHere -= $left
            $note = '  [not fully deleted: locked or access denied, {0:N1} MB left]' -f ($left / 1MB)
        }
    }
    $script:freed += $freedHere
    '{0,10:N1} MB  {1}  ({2}){3}' -f ($freedHere / 1MB), $Path, $Why, $note
}

if ($DryRun) { 'DRY RUN: nothing is deleted.' }
'Keeping anything changed since {0:yyyy-MM-dd HH:mm} ({1} h).' -f $cutoff, $IdleHours

'=== Claude Code session scratchpads (%LOCALAPPDATA%\Temp\claude)'
$claudeTemp = Join-Path $env:LOCALAPPDATA 'Temp\claude'
if (Test-Path -LiteralPath $claudeTemp) {
    foreach ($group in Get-ChildItem -LiteralPath $claudeTemp -Directory -Force) {
        $children = @(Get-ChildItem -LiteralPath $group.FullName -Directory -Force)
        if ($children.Count -eq 0) {
            Remove-IdleFolder $group.FullName 'idle'
        } else {
            foreach ($session in $children) { Remove-IdleFolder $session.FullName 'idle session' }
            if (-not $DryRun -and -not (Get-ChildItem -LiteralPath $group.FullName -Force)) {
                Remove-Item -LiteralPath $group.FullName -Force
            }
        }
    }
}

'=== TaskBot build and cache folders'
$repoTargets = @('gui\target', '.mypy_cache', '.ruff_cache', '__pycache__') | ForEach-Object { Join-Path $repo $_ }
$repoTargets += Get-ChildItem -LiteralPath $repo -Directory -Force -Filter '.pytest_*' | ForEach-Object FullName
foreach ($t in $repoTargets) { Remove-IdleFolder $t 'rebuildable' }

'=== Codex temp and cache'
foreach ($d in '.tmp', 'cache') { Remove-IdleFolder (Join-Path $env:USERPROFILE ".codex\$d") 'temp/cache' }

'=== Orca logs and browser caches'
$orca = Join-Path $env:APPDATA 'orca'
$orcaLogs = Join-Path $orca 'logs'
if (Test-Path -LiteralPath $orcaLogs) {
    $old = @(Get-ChildItem -LiteralPath $orcaLogs -Recurse -File -Force | Where-Object { $_.LastWriteTime -lt $cutoff.AddDays(-1) })
    $oldBytes = [double]($old | Measure-Object Length -Sum).Sum
    if (-not $DryRun) { $old | Remove-Item -Force -ErrorAction SilentlyContinue }
    $script:freed += $oldBytes
    '{0,10:N1} MB  {1}  ({2} log files older than 1 day)' -f ($oldBytes / 1MB), $orcaLogs, $old.Count
}
if (Get-Process -Name 'Orca' -ErrorAction SilentlyContinue) {
    '      skip  Orca browser caches (Orca is running; close it to clean them)'
} else {
    foreach ($d in 'Cache', 'Code Cache', 'GPUCache', 'GrShaderCache', 'ShaderCache', 'DawnGraphiteCache', 'DawnWebGPUCache') {
        Remove-IdleFolder (Join-Path $orca $d) 'browser cache'
    }
}

''
$verb = 'Freed'
if ($DryRun) { $verb = 'Would free' }
'=== {0}: {1:N2} GB. Kept {2} folder(s) still in use (-Verbose lists them).' -f $verb, ($script:freed / 1GB), $script:keptActive
'Free on C: {0:N1} GB' -f ((Get-PSDrive C).Free / 1GB)
exit 0
