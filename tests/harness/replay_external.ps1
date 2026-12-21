param(
    [Parameter(Mandatory = $true)][ValidateSet('paired', 'golden', 'routes', 'month', 'persistence', 'recovery', 'workers', 'postgres')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$Output,
    [ValidateSet('type_nib', 'consent_nib', 'both_nib', 'close', 'both_update',
        'unclear', 'stock', 'jsonl', 'permanent', 'db_once', 'db_always',
        'after_confirm', 'after_commit', 'journal_order', 'remote_only', 'after_begin',
        'operator_01_first', 'operator_02_first')][string]$Case
)

$ErrorActionPreference = 'Stop'
$project = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '../..')).FullName
$cluster = Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18'
$key = Get-Content -Raw -LiteralPath (Join-Path $cluster 'admin.dpapi') | ConvertTo-SecureString
$start = [System.Diagnostics.ProcessStartInfo]::new()
$start.FileName = Join-Path $project '.venv/Scripts/python.exe'
$start.UseShellExecute = $false
$start.WorkingDirectory = $project
$start.EnvironmentVariables.Clear()
foreach ($name in @(
    'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC', 'PATH', 'PATHEXT',
    'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMDATA', 'NUMBER_OF_PROCESSORS',
    'PROCESSOR_ARCHITECTURE', 'TEMP', 'TMP', 'LOCALAPPDATA'
)) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($null -ne $value) { $start.EnvironmentVariables[$name] = $value }
}
$start.EnvironmentVariables['PYTHON_DOTENV_DISABLED'] = '1'
$start.EnvironmentVariables['PILOT_DB_PASSWORD'] = [System.Net.NetworkCredential]::new('postgres', $key).Password
$start.Arguments = '-I -B "' + (Join-Path $PSScriptRoot 'replay_external.py') + '" ' + $Mode + ' "' +
    [IO.Path]::GetFullPath($Output) + '"'
if ($Case) { $start.Arguments += ' --case ' + $Case }
. (Join-Path $PSScriptRoot 'postmaster.ps1')
exit (Invoke-TrackedHarnessCase $start $cluster $Output)
