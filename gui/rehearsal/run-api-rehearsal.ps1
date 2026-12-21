[CmdletBinding()]
param(
    [switch]$ClusterSlotConfirmed,
    [switch]$RunQueue,
    [string]$OutputDirectory = (Join-Path ([IO.Path]::GetTempPath()) ('taskbot-gui-rehearsal-' + [guid]::NewGuid().ToString('N')))
)

$ErrorActionPreference = 'Stop'
if (!$ClusterSlotConfirmed) {
    throw 'Obtain the test-cluster slot from the coordinator, then pass -ClusterSlotConfirmed.'
}

$project = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$crate = Join-Path $project 'gui'
for ($folder = [IO.DirectoryInfo]::new($project); $null -ne $folder; $folder = $folder.Parent) {
    $blocked = Get-ChildItem -LiteralPath $folder.FullName -Force -Name |
        Where-Object { $_ -in @('.env', '.env.local', '.env.backup.prod') }
    if ($blocked) { throw 'Operational dotenv path found in project or ancestor.' }
}
if ($env:CARGO_TARGET_DIR -or $env:CARGO_BUILD_TARGET) {
    throw 'Use the default Cargo target directory and host target.'
}

$cluster = (Resolve-Path (Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18')).Path
$data = Join-Path $cluster 'data'
$pgBin = Join-Path $env:ProgramFiles 'PostgreSQL/18/bin'
$ctl = Join-Path $pgBin 'pg_ctl.exe'
$ready = Join-Path $pgBin 'pg_isready.exe'
if ((Get-Content -Raw -LiteralPath (Join-Path $data 'PG_VERSION')).Trim() -ne '18') {
    throw 'Expected PostgreSQL 18 test data.'
}
$config = Get-Content -Raw -LiteralPath (Join-Path $data 'postgresql.conf')
if ($config -notmatch "(?m)^\s*listen_addresses\s*=\s*'127\.0\.0\.1'\s*(?:#.*)?$" -or
    $config -notmatch '(?m)^\s*port\s*=\s*55432\s*(?:#.*)?$' -or
    $config -notmatch "(?m)^\s*cluster_name\s*=\s*'taskbot_phase1'\s*(?:#.*)?$") {
    throw 'Unexpected test cluster configuration.'
}
$python = (Resolve-Path (Join-Path $project '.venv/Scripts/python.exe')).Path

Push-Location $crate
try {
    $messages = cargo test --locked --lib --no-run --message-format=json
    if ($LASTEXITCODE -ne 0) { throw 'Could not build the GUI rehearsal test.' }
} finally {
    Pop-Location
}
$executables = @($messages | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object {
    $_.reason -eq 'compiler-artifact' -and $_.target.name -eq 'taskbot_gui' -and
        $_.target.kind -contains 'lib' -and $_.profile.test -and $_.executable
} | Select-Object -ExpandProperty executable)
if ($executables.Count -ne 1) { throw 'Could not identify the GUI library test executable.' }
$exe = (Resolve-Path -LiteralPath $executables[0]).Path
$targetPrefix = (Resolve-Path (Join-Path $crate 'target')).Path.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
if (!$exe.StartsWith($targetPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The rehearsal executable must be in the GUI target directory.'
}

& $ctl -D $data status
if ($LASTEXITCODE -ne 3) { throw 'Expected a stopped PostgreSQL test cluster.' }
& $ready -q -h 127.0.0.1 -p 55432
if ($LASTEXITCODE -ne 2) { throw 'The reserved test port must report no response.' }

$output = [IO.Path]::GetFullPath($OutputDirectory)
[IO.Directory]::CreateDirectory($output) | Out-Null
$nonce = [guid]::NewGuid().ToString('N')
$bootLog = Join-Path $output "postgres-$nonce.log"
$result = Join-Path $output "rehearsal-$nonce.json"
$commit = (git -C $project rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Could not identify the rehearsal revision.' }
$treeClean = @((git -C $project status --porcelain)).Count -eq 0
if ($LASTEXITCODE -ne 0) { throw 'Could not check the source tree.' }
$testSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash
Set-Content -LiteralPath $bootLog -Encoding ASCII "Rehearsal commit $commit"

$quotedData = '"' + $data + '"'
$quotedLog = '"' + $bootLog + '"'
$testCode = 1
$statusCode = $readyCode = $stopCode = $null
$startupReady = $false
$startup = $null
try {
    $pgOptions = '"-h 127.0.0.1 -p 55432"'
    $startup = Start-Process -WindowStyle Hidden -FilePath $ctl -ArgumentList "-D $quotedData -l $quotedLog -o $pgOptions -w start" -PassThru
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        & $ready -q -h 127.0.0.1 -p 55432
        if ($LASTEXITCODE -eq 0) { $startupReady = $true; break }
        if ($startup.HasExited -and $startup.ExitCode -ne 0) { throw 'Test cluster start failed.' }
        Start-Sleep -Milliseconds 250
    } while ($timer.Elapsed.TotalSeconds -lt 30)
    if (!$startupReady) { throw 'Test cluster readiness timed out.' }

    $runner = Join-Path $PSScriptRoot 'invoke-rehearsal.ps1'
    $driverArgs = @('-NoProfile', '-File', $runner, '-Project', $project, '-Cluster', $cluster,
        '-Python', $python, '-TestExecutable', $exe, '-Evidence', $result)
    if ($RunQueue) { $driverArgs += '-RunQueue' }
    & (Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe') @driverArgs
    $testCode = $LASTEXITCODE
} finally {
    try {
        if ($null -ne $startup) {
            $startup.Dispose()
            & $ctl -D $data status
            $statusCode = $LASTEXITCODE
            if ($statusCode -eq 0) {
                & $ctl -D $data -m fast -w stop
                $stopCode = $LASTEXITCODE
            }
            & $ctl -D $data status
            $statusCode = $LASTEXITCODE
            & $ready -h 127.0.0.1 -p 55432
            $readyCode = $LASTEXITCODE
        }
    } finally {
        $evidence = if (Test-Path -LiteralPath $result) {
            Get-Content -Raw -LiteralPath $result -Encoding UTF8 | ConvertFrom-Json
        } else {
            [pscustomobject]@{
                checks = [pscustomobject]@{
                    ifMatchPatch = $false; forced412 = $false; explicitReapply = $false
                    operatorCreated = $false; operatorPatched = $false; credentialsUpdated = $false
                    batch201AndSkipCounts = $false; sameKeyReplay200 = $false
                    delete204 = $false; get404 = $false; cleanup = $false
                }
                errorType = 'Harness did not write a result'
            }
        }
        $clusterStopped = $statusCode -eq 3 -and $readyCode -eq 2 -and (!$startupReady -or $stopCode -eq 0)
        $evidence.checks.cleanup = $evidence.checks.cleanup -and $clusterStopped
        if ($evidence.PSObject.Properties['commit']) {
            $evidence.PSObject.Properties.Remove('commit')
        }
        $evidence | Add-Member -NotePropertyMembers @{
            commit = $commit
            cleanTree = $treeClean
            testExecutableSha256 = $testSha256
            launcherExit = $testCode
            clusterLifecycle = [ordered]@{
                startedAndReady = $startupReady
                fastStopExit = $stopCode
                statusAfterStopExit = $statusCode
                readinessAfterStopExit = $readyCode
                stoppedAndUnreachable = $clusterStopped
            }
        }
        $evidence | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $result -Encoding UTF8
        Write-Output $result
        if (!$clusterStopped) { throw 'Could not verify stopped and unreachable test cluster.' }
    }
}
exit $testCode
