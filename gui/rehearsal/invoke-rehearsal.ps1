[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Project,
    [Parameter(Mandatory)][string]$Cluster,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$TestExecutable,
    [Parameter(Mandatory)][string]$Evidence,
    [switch]$RunQueue
)

$ErrorActionPreference = 'Stop'
$driverName = if ($RunQueue) { 'run_gui_runs_rehearsal.py' } else { 'run_gui_rehearsal.py' }
$driver = Join-Path $PSScriptRoot $driverName
$scratchLocal = Join-Path (Split-Path -Parent $Evidence) ('local-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($scratchLocal) | Out-Null
$start = [Diagnostics.ProcessStartInfo]::new($Python)
$start.UseShellExecute = $false
$start.WorkingDirectory = $Project
$start.Arguments = '-I -B -X utf8 "' + $driver + '" "' + $Project + '" "' + $Cluster + '" "' + $TestExecutable + '" "' + $Evidence + '"'
$start.EnvironmentVariables.Clear()
foreach ($name in @('SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','PATH','PATHEXT','PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMDATA','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE')) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($null -ne $value) { $start.EnvironmentVariables[$name] = $value }
}
$start.EnvironmentVariables['PYTHON_DOTENV_DISABLED'] = '1'
$start.EnvironmentVariables['LOCALAPPDATA'] = $scratchLocal
$credential = Get-Content -Raw -LiteralPath (Join-Path $Cluster 'admin.dpapi') | ConvertTo-SecureString
try {
    try {
        $start.EnvironmentVariables['PILOT_DB_PASSWORD'] = [Net.NetworkCredential]::new('postgres', $credential).Password
        $process = [Diagnostics.Process]::Start($start)
    } finally {
        $start.EnvironmentVariables.Remove('PILOT_DB_PASSWORD')
    }
    try {
        $process.WaitForExit()
        exit $process.ExitCode
    } finally {
        $process.Dispose()
    }
} finally {
    $credential.Dispose()
}
