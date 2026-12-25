[CmdletBinding()]
param(
    [ValidateRange(5, 50)][int]$Launches = 10,
    [ValidateRange(1, 8)][int]$SettleSeconds = 5,
    [switch]$IncludeLargeReport,
    [string]$OutputDirectory = (Join-Path ([IO.Path]::GetTempPath()) ('taskbot-gui-bench-' + [guid]::NewGuid().ToString('N')))
)

$ErrorActionPreference = 'Stop'
$crate = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$release = Join-Path $crate 'target/release'
$gui = Join-Path $release 'taskbot-gui.exe'
$fixture = Join-Path $release 'taskbot-fixture.exe'
$frequency = [Diagnostics.Stopwatch]::Frequency
$build = 'cargo build --release --locked --features bench --bin taskbot-gui'

# Query the native per-process page list between samples. The Shared flag
# identifies shareable resident pages, independent of private commit.
Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
public static class TaskBotWorkingSet {
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool K32QueryWorkingSet(IntPtr process, [Out] IntPtr[] entries, int bytes);
    private static IntPtr[] entries = new IntPtr[65536];
    public static long PrivateBytes(Process process) {
        if (!K32QueryWorkingSet(process.Handle, entries, entries.Length * IntPtr.Size)) {
            if (Marshal.GetLastWin32Error() != 24) return -1;
            entries = new IntPtr[entries.Length * 2];
            if (!K32QueryWorkingSet(process.Handle, entries, entries.Length * IntPtr.Size)) return -1;
        }
        int count = entries[0].ToInt32();
        long pages = 0;
        for (int i = 1; i <= count; i++) {
            if ((entries[i].ToInt64() & 256L) == 0) pages++;
        }
        return pages * Environment.SystemPageSize;
    }
}
'@

function Read-Mark([string]$Path, [string]$Name) {
    if (Test-Path -LiteralPath $Path) {
        foreach ($line in (Get-Content -LiteralPath $Path)) {
            if ($line -match ('^' + [regex]::Escape($Name) + ' ([0-9]+)$')) {
                return [long]$Matches[1]
            }
        }
    }
}

function Wait-Mark([Diagnostics.Process]$Process, [string]$Path, [string]$Name) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 30) {
        if ($Process.HasExited) {
            throw "GUI exited before marker $Name, with code $($Process.ExitCode). Output is in $OutputDirectory."
        }
        $mark = Read-Mark $Path $Name
        if ($null -ne $mark) { return $mark }
        Start-Sleep -Milliseconds 20
    }
    throw "GUI did not emit marker $Name within 30 seconds. Output is in $OutputDirectory."
}

function Read-Memory([Diagnostics.Process]$Process) {
    $Process.Refresh()
    if ($Process.HasExited) { throw 'GUI exited while measuring memory.' }
    return [ordered]@{
        workingSetBytes = $Process.WorkingSet64
        peakWorkingSetBytes = $Process.PeakWorkingSet64
        privateBytes = $Process.PrivateMemorySize64
    }
}

function Read-GpuMemory([Diagnostics.Process]$Process) {
    try {
        $rows = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -Filter "Name LIKE 'pid_$($Process.Id)_%'" -ErrorAction Stop)
        if ($rows.Count -eq 0) { return }
        return [ordered]@{
            dedicatedBytes = ($rows | Measure-Object DedicatedUsage -Sum).Sum
            sharedBytes = ($rows | Measure-Object SharedUsage -Sum).Sum
        }
    } catch {
        return
    }
}

function Read-PrivateWorkingSet([Diagnostics.Process]$Process) {
    try {
        $bytes = [TaskBotWorkingSet]::PrivateBytes($Process)
        if ($bytes -ge 0) { return $bytes }
    } catch {
        return
    }
}

function Private-WorkingSet-Stats($Rows, [string]$Stage) {
    $values = @($Rows | ForEach-Object { $_[$Stage] } | Where-Object { $null -ne $_ })
    if ($values.Count -gt 0) { return Stats $values }
}

function Gpu-Stats($Rows, [string]$Stage) {
    $samples = @($Rows | ForEach-Object { $_[$Stage] } | Where-Object { $null -ne $_ })
    if ($samples.Count -eq 0) { return }
    return [ordered]@{
        samples = $samples.Count
        dedicatedBytes = Stats @($samples | ForEach-Object { $_.dedicatedBytes })
        sharedBytes = Stats @($samples | ForEach-Object { $_.sharedBytes })
    }
}
function Elapsed-Ms([long]$Start, [long]$End) {
    return [math]::Round((1000.0 * ($End - $Start)) / $frequency, 2)
}

function Launch([string]$Mode, [string]$Origin, [int]$Number) {
    $marker = Join-Path $OutputDirectory "$Mode-$Number.markers"
    $signal = Join-Path $OutputDirectory "$Mode-$Number.paste"
    $info = [Diagnostics.ProcessStartInfo]::new($gui)
    $info.UseShellExecute = $false
    $info.WorkingDirectory = $OutputDirectory
    # The origin keeps the GUI off the saved token. Its other settings are in these two folders,
    # so every launch gets the same empty ones: nothing of the user's profile is read.
    foreach ($name in 'LOCALAPPDATA', 'APPDATA') { $info.EnvironmentVariables[$name] = Join-Path $profileFolder $name }
    $info.EnvironmentVariables['TASKBOT_GUI_API_ORIGIN'] = $Origin
    $info.EnvironmentVariables['TASKBOT_GUI_BENCH_MARKERS'] = $marker
    $info.EnvironmentVariables.Remove('TASKBOT_GUI_BENCH_TOKEN')
    $info.EnvironmentVariables.Remove('TASKBOT_GUI_BENCH_PASTE_SIGNAL')
    $info.EnvironmentVariables.Remove('TASKBOT_GUI_BENCH_ACTION')
    $action = if ($Mode -eq 'report') { 'report' } else { 'paste' }
    if ($Mode -ne 'shell') {
        $info.EnvironmentVariables['TASKBOT_GUI_BENCH_ACTION'] = $action
        $info.EnvironmentVariables['TASKBOT_GUI_BENCH_TOKEN'] = 'taskbot-synthetic-fixture-bearer-v1'
        $info.EnvironmentVariables['TASKBOT_GUI_BENCH_PASTE_SIGNAL'] = $signal
    }

    $started = [Diagnostics.Stopwatch]::GetTimestamp()
    $process = [Diagnostics.Process]::Start($info)
    try {
        $shell = Wait-Mark $process $marker 'shell'
        $result = [ordered]@{ shellMs = Elapsed-Ms $started $shell }
        if ($Mode -eq 'shell') {
            Start-Sleep -Seconds $SettleSeconds
            $result.shellIdle = Read-Memory $process
            $result.shellPrivateWorkingSet = Read-PrivateWorkingSet $process
            $result.shellGpu = Read-GpuMemory $process
        } else {
            $dashboard = Wait-Mark $process $marker 'dashboard'
            $result.dashboardMs = Elapsed-Ms $started $dashboard
            Start-Sleep -Seconds $SettleSeconds
            $result.dashboardIdle = Read-Memory $process
            $result.dashboardPrivateWorkingSet = Read-PrivateWorkingSet $process
            $result.dashboardGpu = Read-GpuMemory $process

            $peak = Read-Memory $process
            $privatePeak = Read-PrivateWorkingSet $process
            $signalTick = [Diagnostics.Stopwatch]::GetTimestamp()
            [IO.File]::WriteAllText($signal, '')
            $timer = [Diagnostics.Stopwatch]::StartNew()
            $done = $null
            while ($timer.Elapsed.TotalSeconds -lt ($SettleSeconds + 30)) {
                $memory = Read-Memory $process
                $sample = Read-PrivateWorkingSet $process
                if ($null -ne $sample) {
                    if ($null -eq $privatePeak) { $privatePeak = $sample }
                    else { $privatePeak = [math]::Max($privatePeak, $sample) }
                }
                foreach ($name in @('workingSetBytes', 'peakWorkingSetBytes', 'privateBytes')) {
                    $peak[$name] = [math]::Max($peak[$name], $memory[$name])
                }
                if ($null -eq $done) { $done = Read-Mark $marker ($action + '_rendered') }
                if ($done -and (([Diagnostics.Stopwatch]::GetTimestamp() - $done) / $frequency -ge $SettleSeconds)) { break }
                Start-Sleep -Milliseconds 10
            }
            if ($null -eq $done) { throw "The $action action did not render." }
            $actionStart = Read-Mark $marker ($action + '_start')
            $result.actionRenderMs = Elapsed-Ms $actionStart $done
            $result.actionSignalToRenderMs = Elapsed-Ms $signalTick $done
            $result.actionPeak = $peak
            $result.actionPrivateWorkingSetPeak = $privatePeak
            $result.actionPrivateWorkingSet = Read-PrivateWorkingSet $process
            $result.actionGpu = Read-GpuMemory $process
        }
        return $result
    } finally {
        if (!$process.HasExited) {
            if (!$process.CloseMainWindow() -or !$process.WaitForExit(2000)) {
                $process.Kill()
                $process.WaitForExit()
            }
        }
        $process.Dispose()
        Start-Sleep -Milliseconds 300
    }
}

function Stats([double[]]$Values) {
    $sorted = @($Values | Sort-Object)
    $half = [int][math]::Floor($sorted.Count / 2)
    $median = if ($sorted.Count % 2) { $sorted[$half] } else { ($sorted[$half - 1] + $sorted[$half]) / 2 }
    return [ordered]@{ median = [math]::Round($median, 2); min = $sorted[0]; max = $sorted[-1] }
}

function Memory-Stats($Rows, [string]$Stage) {
    $data = [ordered]@{}
    foreach ($counter in @('workingSetBytes', 'peakWorkingSetBytes', 'privateBytes')) {
        $data[$counter] = Stats @($Rows | ForEach-Object { $_[$Stage][$counter] })
    }
    return $data
}

function Summary-Line([string]$Name, $Stats, [double]$Scale, [string]$Unit, $Limit) {
    $median = [math]::Round($Stats.median / $Scale, 2)
    $min = [math]::Round($Stats.min / $Scale, 2)
    $max = [math]::Round($Stats.max / $Scale, 2)
    $verdict = if ($null -eq $Limit) { '' } elseif ($median -le $Limit) { " (budget $Limit $Unit, pass)" } else { " (budget $Limit $Unit, fail)" }
    return "- $Name median $median $Unit, range $min to $max $Unit$verdict"
}

$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
[IO.Directory]::CreateDirectory($OutputDirectory) | Out-Null
if (Get-ChildItem -LiteralPath $OutputDirectory -Force | Select-Object -First 1) {
    throw 'Use an empty scratch output directory.'
}
$profileFolder = Join-Path $OutputDirectory 'profile'
foreach ($name in 'LOCALAPPDATA', 'APPDATA') { [IO.Directory]::CreateDirectory((Join-Path $profileFolder $name)) | Out-Null }

Push-Location $crate
try {
    if ($env:CARGO_TARGET_DIR -or $env:CARGO_BUILD_TARGET) {
        throw 'Run with the default Cargo target directory and host build target.'
    }
    $portable = & (Join-Path $crate 'package/package.ps1') -OutputDirectory (Join-Path $OutputDirectory 'portable')
    $productionExeBytes = (Get-Item -LiteralPath $gui).Length
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($portable.FullName)
    try { $deployedBundleBytes = ($archive.Entries | Measure-Object Length -Sum).Sum }
    finally { $archive.Dispose() }
    cargo build --release --locked --features fixture --bin taskbot-fixture
    if ($LASTEXITCODE -ne 0) { throw 'Fixture release build failed.' }
    cargo build --release --locked --features bench --bin taskbot-gui
    if ($LASTEXITCODE -ne 0) { throw 'Benchmark release build failed.' }
    $rust = (rustc -vV) -join [Environment]::NewLine

    $fixtureLog = Join-Path $OutputDirectory 'fixture.stdout'
    $server = Start-Process -WindowStyle Hidden -FilePath $fixture -ArgumentList 'populated', '0' -WorkingDirectory $OutputDirectory -RedirectStandardOutput $fixtureLog -RedirectStandardError (Join-Path $OutputDirectory 'fixture.stderr') -PassThru
    try {
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $origin = $null
        while ($timer.Elapsed.TotalSeconds -lt 10 -and !$server.HasExited) {
            $candidate = Get-Content -LiteralPath $fixtureLog -TotalCount 1 -ErrorAction SilentlyContinue
            if ($candidate -match '^http://127\.0\.0\.1:([0-9]+)$' -and $Matches[1] -ne '8765') {
                $origin = $candidate
                break
            }
            Start-Sleep -Milliseconds 20
        }
        if (!$origin) { throw 'The standalone fixture did not announce its ephemeral port.' }

        $shellRows = @()
        $dashboardRows = @()
        foreach ($number in 1..$Launches) {
            if ($number % 2) {
                $shellRows += Launch 'shell' $origin $number
                $dashboardRows += Launch 'dashboard' $origin $number
            } else {
                $dashboardRows += Launch 'dashboard' $origin $number
                $shellRows += Launch 'shell' $origin $number
            }
        }
    } finally {
        if (!$server.HasExited) { $server.Kill(); $server.WaitForExit() }
        $server.Dispose()
    }

    $reportRows = @()
    if ($IncludeLargeReport) {
        $largeLog = Join-Path $OutputDirectory 'large.stdout'
        $largeServer = Start-Process -WindowStyle Hidden -FilePath $fixture -ArgumentList 'large', '0' -WorkingDirectory $OutputDirectory -RedirectStandardOutput $largeLog -RedirectStandardError (Join-Path $OutputDirectory 'large.stderr') -PassThru
        try {
            $timer = [Diagnostics.Stopwatch]::StartNew()
            $largeOrigin = $null
            while ($timer.Elapsed.TotalSeconds -lt 10 -and !$largeServer.HasExited) {
                $largeOrigin = Get-Content -LiteralPath $largeLog -TotalCount 1 -ErrorAction SilentlyContinue
                if ($largeOrigin -match '^http://127\.0\.0\.1:\d+$' -and $largeOrigin -ne 'http://127.0.0.1:8765') { break }
                Start-Sleep -Milliseconds 20
            }
            if ($largeOrigin -notmatch '^http://127\.0\.0\.1:\d+$' -or $largeOrigin -eq 'http://127.0.0.1:8765') { throw 'Large fixture did not announce its origin.' }
            foreach ($number in 1..$Launches) { $reportRows += Launch 'report' $largeOrigin $number }
        } finally {
            if (!$largeServer.HasExited) { $largeServer.Kill(); $largeServer.WaitForExit() }
            $largeServer.Dispose()
        }
    }

    $stats = [ordered]@{
        shellMs = Stats @($shellRows | ForEach-Object { $_.shellMs })
        dashboardMs = Stats @($dashboardRows | ForEach-Object { $_.dashboardMs })
        dashboardProcessShellMs = Stats @($dashboardRows | ForEach-Object { $_.shellMs })
        pasteRenderMs = Stats @($dashboardRows | ForEach-Object { $_.actionRenderMs })
        pasteSignalToRenderMs = Stats @($dashboardRows | ForEach-Object { $_.actionSignalToRenderMs })
        shellIdle = Memory-Stats $shellRows 'shellIdle'
        dashboardIdle = Memory-Stats $dashboardRows 'dashboardIdle'
        pastePeak = Memory-Stats $dashboardRows 'actionPeak'
        privateWorkingSet = [ordered]@{
            shellIdle = Private-WorkingSet-Stats $shellRows 'shellPrivateWorkingSet'
            dashboardIdle = Private-WorkingSet-Stats $dashboardRows 'dashboardPrivateWorkingSet'
            pasteSettled = Private-WorkingSet-Stats $dashboardRows 'actionPrivateWorkingSet'
            pastePeak = Private-WorkingSet-Stats $dashboardRows 'actionPrivateWorkingSetPeak'
        }
    }
    if ($reportRows.Count) {
        $stats.reportRenderMs = Stats @($reportRows | ForEach-Object { $_.actionRenderMs })
        $stats.reportPeak = Memory-Stats $reportRows 'actionPeak'
        $stats.privateWorkingSet.reportPeak = Private-WorkingSet-Stats $reportRows 'actionPrivateWorkingSetPeak'
    }
    $os = Get-CimInstance Win32_OperatingSystem
    $computer = Get-CimInstance Win32_ComputerSystem
    $report = [ordered]@{
        dateUtc = [DateTime]::UtcNow.ToString('o')
        machine = "$($computer.Manufacturer) $($computer.Model)"
        cpu = @(Get-CimInstance Win32_Processor | Select-Object -ExpandProperty Name)
        ramBytes = $computer.TotalPhysicalMemory
        windows = "$($os.Caption) $($os.Version) build $($os.BuildNumber)"
        gpuDrivers = @(Get-CimInstance Win32_VideoController | Select-Object Caption, DriverVersion)
        gpuMemory = [ordered]@{
            method = 'Separate per-process WDDM dedicated and shared byte samples at settled stages. Null means the counter did not provide a row. Paste GPU is sampled after render, not a GPU peak.'
            shellIdle = Gpu-Stats $shellRows 'shellGpu'
            dashboardIdle = Gpu-Stats $dashboardRows 'dashboardGpu'
            pasteSettled = Gpu-Stats $dashboardRows 'actionGpu'
            reportSettled = Gpu-Stats $reportRows 'actionGpu'
        }
        rust = $rust
        cargo = (cargo --version)
        command = $build
        rustflags = $env:RUSTFLAGS
        cargoEncodedRustflags = $env:CARGO_ENCODED_RUSTFLAGS
        profile = 'Cargo release with opt-level=z, lto=thin and strip=true. eframe 0.33.3, Glow (OpenGL).'
        viewport = '1100 x 760 logical pixels, system DPI and theme without overrides'
        launchesPerMode = $Launches
        launchMethod = 'Warm files, fresh GUI processes. Shell and dashboard order alternates by pair, with a 300 ms cooldown after each exit. The large report is a separate fixture group.'
        coldLaunchGate = 'UNVERIFIED'
        settleSeconds = $SettleSeconds
        pasteInput = 'Synthetic 50,000 entries and 900,000 characters through the egui paste event path. Windows clipboard transfer is outside this measurement.'
        memory = 'WorkingSet64, lifetime PeakWorkingSet64, and PrivateMemorySize64 (private bytes, commit). The native page list counts resident pages with the Shared flag clear. At paste and report, sampled maxima are lower bounds and may miss transient peaks.'
        exeBytes = (Get-Item -LiteralPath $gui).Length
        productionExeBytes = $productionExeBytes
        deployedBundleBytes = $deployedBundleBytes
        statistics = $stats
        shellRuns = $shellRows
        dashboardRuns = $dashboardRows
        reportWorkload = if ($IncludeLargeReport) { '50,000 items from the large fixture; only visible masked rows rendered.' } else { 'Skipped' }
        reportRuns = $reportRows
    }
    $report | ConvertTo-Json -Depth 10 | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $OutputDirectory 'results.json')

    $lines = @(
        '# TaskBot GUI benchmark'
        ''
        "Measured on $($report.machine), $($report.windows), $Launches warm launches per mode with $SettleSeconds seconds to settle."
        ''
        (Summary-Line 'Warm launch to shell' $stats.shellMs 1 'ms' $null)
        (Summary-Line 'Warm launch to shell marker in dashboard mode' $stats.dashboardProcessShellMs 1 'ms' $null)
        (Summary-Line 'Warm launch to dashboard' $stats.dashboardMs 1 'ms' $null)
        (Summary-Line 'Paste generation through rendered metrics' $stats.pasteRenderMs 1 'ms' $null)
        (Summary-Line 'Idle shell working set' $stats.shellIdle.workingSetBytes 1MB 'MiB' $null)
        (Summary-Line 'Idle dashboard working set' $stats.dashboardIdle.workingSetBytes 1MB 'MiB' $null)
        (Summary-Line 'Paste lifetime peak working set' $stats.pastePeak.peakWorkingSetBytes 1MB 'MiB' $null)
        (Summary-Line 'Paste sampled working set' $stats.pastePeak.workingSetBytes 1MB 'MiB' $null)
        $(if ($stats.privateWorkingSet.shellIdle) { Summary-Line 'Idle shell private working set' $stats.privateWorkingSet.shellIdle 1MB 'MiB' $null })
        $(if ($stats.privateWorkingSet.dashboardIdle) { Summary-Line 'Idle dashboard private working set' $stats.privateWorkingSet.dashboardIdle 1MB 'MiB' $null })
        $(if ($stats.privateWorkingSet.pastePeak) { Summary-Line 'Paste sampled private working-set maximum (lower bound)' $stats.privateWorkingSet.pastePeak 1MB 'MiB' $null })
        ''
        $(if ($stats.reportPeak) {
            Summary-Line 'Large report rendered' $stats.reportRenderMs 1 'ms' $null
            Summary-Line 'Large report lifetime peak working set' $stats.reportPeak.peakWorkingSetBytes 1MB 'MiB' $null
            Summary-Line 'Large report sampled total working-set peak' $stats.reportPeak.workingSetBytes 1MB 'MiB' $null
            if ($stats.privateWorkingSet.reportPeak) { Summary-Line 'Large report sampled private working-set maximum (lower bound)' $stats.privateWorkingSet.reportPeak 1MB 'MiB' $null }
        })
        ''
        'Cold-launch budgets of 1 s to shell and 2 s to dashboard remain UNVERIFIED.'
        ''
        "Measured bench executable $($report.exeBytes) bytes. Production executable $productionExeBytes bytes. Deployed portable files $deployedBundleBytes bytes before ZIP compression."
        ''
        $(if ($stats.privateWorkingSet.shellIdle -or $stats.privateWorkingSet.dashboardIdle -or $stats.privateWorkingSet.pasteSettled) {
            'Settled private working set is included in results.json.'
        } else {
            'Private working set was unavailable.'
        })
        ''
        $(if ($report.gpuMemory.shellIdle -or $report.gpuMemory.dashboardIdle -or $report.gpuMemory.pasteSettled) {
            'Separate GPU memory samples, all process measurements and host details are in results.json.'
        } else {
            'GPU memory was not captured. Full process measurements and host details are in results.json.'
        })
    )
    $lines | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $OutputDirectory 'results.md')
    $lines
    Write-Output "Results are in $OutputDirectory"
} finally {
    Pop-Location
}
