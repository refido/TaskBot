param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('direct', 'close', 'type_nib', 'consent_nib', 'both_nib', 'both_update',
        'unclear', 'stock', 'month', 'jsonl', 'permanent', 'db_once', 'db_always',
        'after_confirm', 'after_commit', 'journal_order', 'replay_sold', 'replay_seeded',
        'operator_01_first', 'operator_02_first',
        'api_direct', 'api_crash', 'api_sequence', 'api_parity',
        'api_db_inside', 'api_db_max', 'api_db_empty', 'api_db_unresolved',
        'api_db_missing', 'api_db_writer', 'api_db_writable',
        'api_db_outside_refused', 'api_db_outside_cap', 'api_db_outside_closed',
        'api_db_outside_max', 'api_db_outside_below', 'api_db_switch_inflight', 'api_db_switch_claim',
        'api_db_run_all', 'api_db_anomaly', 'api_run_all_input', 'api_batches_parallel', 'api_batches_isolated', 'api_db_settlement', 'api_input_settlement',
        'api_hold_limit', 'api_hold_stop', 'api_settle_stop', 'api_settle_kill',
        'gui_recovery', 'review_audit', 'independent_mutations')]
    [string]$Case,
    [Parameter(Mandatory = $true)][string]$Artifact,
    [ValidateRange(0, 65535)][int]$Port = 0,
    [string]$Compare
)

$ErrorActionPreference = 'Stop'
if ($Port -eq 8765) { throw 'Port 8765 is reserved for the live API' }
$project = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '../..')).FullName
$python = Join-Path $project '.venv/Scripts/python.exe'
$cluster = Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18'
$key = Get-Content -Raw -LiteralPath (Join-Path $cluster 'admin.dpapi') | ConvertTo-SecureString
$start = [System.Diagnostics.ProcessStartInfo]::new()
$start.FileName = $python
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
$start.EnvironmentVariables['PYTHONUTF8'] = '1'
$start.EnvironmentVariables['PILOT_DB_PASSWORD'] = [System.Net.NetworkCredential]::new('postgres', $key).Password
$entry = if ($Case -in 'after_confirm', 'after_commit', 'journal_order') { 'recovery_runner.py' }
    elseif ($Case.StartsWith('replay_')) { 'independent_replay.py' }
    elseif ($Case -in 'operator_01_first', 'operator_02_first') { 'worker_runner.py' }
    elseif ($Case.StartsWith('api_')) { 'api_runner.py' }
    elseif ($Case -in 'gui_recovery', 'review_audit', 'independent_mutations') { $Case + '.py' }
    else { 'pilot.py' }
$argumentCase = if ($entry -eq 'api_runner.py') { $Case.Substring(4) }
    elseif ($entry -eq 'independent_replay.py') { $Case.Substring(7) }
    else { $Case }
if ($Case -in 'gui_recovery', 'review_audit', 'independent_mutations') { $argumentCase = '' }
$start.Arguments = '-B "' + (Join-Path $PSScriptRoot $entry) + '" ' + $argumentCase + ' "' +
    [IO.Path]::GetFullPath($Artifact) + '"'
if ($entry -notin 'api_runner.py', 'independent_replay.py', 'gui_recovery.py', 'review_audit.py',
    'independent_mutations.py') { $start.Arguments += ' --port ' + $Port }
if ($Compare) { $start.Arguments += ' --compare "' + [IO.Path]::GetFullPath($Compare) + '"' }
. (Join-Path $PSScriptRoot 'postmaster.ps1')
exit (Invoke-TrackedHarnessCase $start $cluster $Artifact)
