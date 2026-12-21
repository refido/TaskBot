$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'postmaster.ps1')

# The test uses a fabricated identity and a harmless child, with no database.
$scratch = Join-Path $env:LOCALAPPDATA ('postmaster-test-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory((Join-Path $scratch 'data')) | Out-Null
[IO.Directory]::CreateDirectory((Join-Path $scratch 'verification')) | Out-Null
$start = [System.Diagnostics.ProcessStartInfo]::new()
$start.FileName = Join-Path $PSHOME 'powershell.exe'
$start.Arguments = '-NoProfile -Command "exit 77"'
$start.UseShellExecute = $false
$start.CreateNoWindow = $true
$pidFile = Join-Path $scratch 'data/postmaster.pid'
[IO.File]::WriteAllLines($pidFile, @('12345', 'unused', 'unused', '55432'))
$script:observations = 0
$script:replacePostmaster = $false
function Get-Process {
    param([int]$Id)
    if ($Id -ne 12345) { throw 'Unexpected PID' }
    $script:observations++
    $time = if ($script:replacePostmaster -and $script:observations % 2 -eq 0) {
        [datetime]'2026-12-10T12:34:57Z'
    } else {
        [datetime]'2026-12-10T12:34:56Z'
    }
    [pscustomobject]@{ Id = $Id; StartTime = $time; ProcessName = 'postgres' }
}

try {
    $artifact = Join-Path $scratch 'verification/case'
    $code = Invoke-TrackedHarnessCase $start $scratch $artifact
    if ($code -ne 77) { throw 'Child exit code changed' }
    $evidence = Get-Content -Raw -LiteralPath ($artifact + '.postmaster.json') | ConvertFrom-Json
    if ($evidence.before.pid -ne 12345 -or
        $evidence.before.created_utc -ne $evidence.after.created_utc) {
        throw 'Expected unchanged identity in evidence'
    }
    $script:replacePostmaster = $true
    try {
        Invoke-TrackedHarnessCase $start $scratch ($artifact + '-changed')
        throw 'Expected changed identity to fail the case'
    } catch {
        if ($_.Exception.Message -notmatch 'PostgreSQL postmaster changed') { throw }
    }
    $evidence = Get-Content -Raw -LiteralPath ($artifact + '-changed.postmaster.json') | ConvertFrom-Json
    if ($evidence.before.created_utc -eq $evidence.after.created_utc) {
        throw 'The changed creation time was not recorded'
    }
} finally {
    Remove-Item -LiteralPath $pidFile, ($artifact + '.postmaster.json'),
        ($artifact + '-changed.postmaster.json') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $scratch 'data') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $scratch 'verification') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $scratch -ErrorAction SilentlyContinue
}
