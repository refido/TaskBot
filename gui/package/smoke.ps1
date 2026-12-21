[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Zip,
    [Parameter(Mandatory)][string]$PreviousZip,
    [Parameter(Mandatory)][string]$FixtureExecutable,
    [string]$OutputDirectory = (Join-Path ([IO.Path]::GetTempPath()) ('taskbot-gui-smoke-' + [guid]::NewGuid().ToString('N')))
)
$ErrorActionPreference = 'Stop'
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$PreviousZip = (Resolve-Path -LiteralPath $PreviousZip).Path
$FixtureExecutable = (Resolve-Path -LiteralPath $FixtureExecutable).Path
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
[IO.Directory]::CreateDirectory($OutputDirectory) | Out-Null
$installed = [IO.Path]::GetFullPath((Join-Path $OutputDirectory 'install'))
if (!(Split-Path -Parent $installed).Equals($OutputDirectory.TrimEnd('\', '/'), [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Install directory is outside the scratch folder.'
}
if (Test-Path -LiteralPath $installed) { throw 'Choose a scratch folder without an install directory.' }

Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class TaskBotSmokeWindow {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    public static uint ActiveProcess() {
        uint process;
        GetWindowThreadProcessId(GetForegroundWindow(), out process);
        return process;
    }
}
'@

function Find-Control($Root, [string]$Name) {
    $condition = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty, $Name)
    $Root.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
}

function Unlock-Fixture([Diagnostics.Process]$Process) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 10 -and !$Process.HasExited) {
        $Process.Refresh()
        if ($Process.MainWindowHandle -ne 0) {
            $root = [Windows.Automation.AutomationElement]::FromHandle($Process.MainWindowHandle)
            $tokenName = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty, 'API bearer token')
            $password = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::IsPasswordProperty, $true)
            $condition = [Windows.Automation.AndCondition]::new($tokenName, $password)
            $token = $root.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
            if ($token) {
                $shell = New-Object -ComObject WScript.Shell
                if (!$shell.AppActivate($Process.Id)) { throw 'The fixture GUI could not be activated.' }
                $token.SetFocus()
                $focused = [Windows.Automation.AutomationElement]::FocusedElement
                if ([TaskBotSmokeWindow]::ActiveProcess() -ne $Process.Id -or
                    $focused.Current.ProcessId -ne $Process.Id -or !$focused.Current.IsPassword) {
                    throw 'The fixture token field is not focused in the expected process.'
                }
                [Windows.Forms.SendKeys]::SendWait('taskbot-synthetic-fixture-bearer-v1')
                if ([TaskBotSmokeWindow]::ActiveProcess() -ne $Process.Id) { throw 'Fixture GUI lost focus.' }
                [Windows.Forms.SendKeys]::SendWait('{ENTER}')
                return $root
            }
        }
        Start-Sleep -Milliseconds 100
    }
    throw 'The fixture GUI token field did not become accessible.'
}

# Origin override avoids reading or writing the desktop user configuration.
function Test-Launch([string]$Archive, [string]$Version, [string]$Origin) {
    Expand-Archive -LiteralPath $Archive -DestinationPath $installed
    $exe = Join-Path $installed 'taskbot-gui.exe'
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Portable executable is missing.' }
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash
    $manifestPath = Join-Path $installed 'manifest.json'
    if (Test-Path -LiteralPath $manifestPath) {
        $manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
        if ($manifest.executableSha256 -ne $hash -or $manifest.commit -notmatch '^[a-f0-9]{40}$') {
            throw 'The extracted package does not match its release manifest.'
        }
    } elseif ($Version -ne 'rollback') { throw 'Current release manifest is missing.' }
    $start = [Diagnostics.ProcessStartInfo]::new($exe)
    $start.UseShellExecute = $false
    $start.WorkingDirectory = $installed
    $start.EnvironmentVariables['TASKBOT_GUI_API_ORIGIN'] = $Origin
    $start.EnvironmentVariables['APPDATA'] = Join-Path $OutputDirectory 'appdata'
    $process = [Diagnostics.Process]::Start($start)
    try {
        $visible = $false
        $tcpRows = 0
        $populated = $false
        $root = if ($Version -eq 'fixture-unlocked') { Unlock-Fixture $process }
        $port = ([Uri]$Origin).Port
        $timer = [Diagnostics.Stopwatch]::StartNew()
        while (!$process.HasExited -and $timer.Elapsed.TotalSeconds -lt 4) {
            $process.Refresh()
            $visible = $visible -or ($process.MainWindowHandle -ne 0 -and $process.MainWindowTitle -eq 'TaskBot')
            if ($root -and !$populated) { $populated = $null -ne (Find-Control $root 'Fixture Operator 01') }
            $pattern = '^\s*TCP\s+\S+\s+(\S+)\s+\S+\s+' + $process.Id + '\s*$'
            foreach ($line in (netstat.exe -ano -p tcp) + (netstat.exe -ano -p tcpv6)) {
                if ($line -match $pattern) {
                    $tcpRows++
                    if ($Matches[1] -ne "127.0.0.1:${port}") {
                        throw 'A GUI TCP endpoint did not target the expected loopback port.'
                    }
                }
            }
            Start-Sleep -Milliseconds 80
        }
        if ($process.HasExited -or !$visible) { throw "The $Version package did not open its offline shell." }
        if ($root -and (!$populated -or $tcpRows -eq 0)) { throw 'Unlocked fixture smoke saw no populated dashboard or expected TCP endpoint.' }
        [ordered]@{
            package = $Version
            archive = $Archive
            executableSha256 = $hash
            origin = $Origin
            visibleShell = $visible
            populatedFixtureDashboard = $populated
            sampledTcpRows = $tcpRows
            nonLoopbackTcpRows = 0
        }
    } finally {
        if (!$process.HasExited -and (!$process.CloseMainWindow() -or !$process.WaitForExit(2000))) {
            $process.Kill()
            $process.WaitForExit()
        }
        $process.Dispose()
    }
}

function Remove-Installation {
    Remove-Item -LiteralPath $installed -Recurse -Force
    if (Test-Path -LiteralPath $installed) { throw 'The portable installation was not removed.' }
}

$current = Test-Launch $Zip 'current' 'http://127.0.0.1:1'
Remove-Installation
$previous = Test-Launch $PreviousZip 'rollback' 'http://127.0.0.1:1'
Remove-Installation
if ($current.executableSha256 -eq $previous.executableSha256) { throw 'Rollback requires a distinct prior executable.' }
$stdout = Join-Path $OutputDirectory 'fixture.stdout'
$stderr = Join-Path $OutputDirectory 'fixture.stderr'
$fixture = Start-Process -WindowStyle Hidden -FilePath $FixtureExecutable -ArgumentList 'populated', '0' -WorkingDirectory $OutputDirectory -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
try {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $origin = $null
    while ($timer.Elapsed.TotalSeconds -lt 10 -and !$fixture.HasExited) {
        $origin = Get-Content -LiteralPath $stdout -TotalCount 1 -ErrorAction SilentlyContinue
        if ($origin -match '^http://127\.0\.0\.1:\d+$' -and $origin -ne 'http://127.0.0.1:8765') { break }
        Start-Sleep -Milliseconds 50
    }
    if ($origin -notmatch '^http://127\.0\.0\.1:\d+$' -or $origin -eq 'http://127.0.0.1:8765') { throw 'The fixture did not provide its loopback origin.' }
    $unlocked = Test-Launch $Zip 'fixture-unlocked' $origin
    Remove-Installation
} finally {
    if (!$fixture.HasExited) { $fixture.Kill(); $fixture.WaitForExit() }
    $fixture.Dispose()
}
$result = [ordered]@{
    method = 'Process-specific IPv4 and IPv6 TCP snapshots during offline and authenticated fixture startup.'
    current = $current
    previous = $previous
    unlocked = $unlocked
    removedInstallations = $true
}
$report = Join-Path $OutputDirectory 'smoke.json'
$result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $report -Encoding UTF8
Get-Content -LiteralPath $report
