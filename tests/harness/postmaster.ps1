function Get-HarnessPostmaster {
    param([string]$Cluster)

    $pidFile = Join-Path $Cluster 'data/postmaster.pid'
    $lines = @(Get-Content -LiteralPath $pidFile -TotalCount 4 -ErrorAction Stop)
    if ($lines.Count -ne 4 -or $lines[0] -notmatch '^[1-9][0-9]*$' -or $lines[3] -ne '55432') {
        throw 'Expected the Phase 1 test cluster on port 55432'
    }
    $postmaster = Get-Process -Id ([int]$lines[0]) -ErrorAction Stop
    try {
        if ($postmaster.ProcessName -ne 'postgres' -or $postmaster.HasExited) {
            throw 'Phase 1 postmaster is unavailable'
        }
        [ordered]@{
            pid = $postmaster.Id
            created_utc = $postmaster.StartTime.ToUniversalTime().ToString('o')
        }
    } finally {
        if ($postmaster -is [System.Diagnostics.Process]) { $postmaster.Dispose() }
    }
}

function Invoke-TrackedHarnessCase {
    param(
        [System.Diagnostics.ProcessStartInfo]$StartInfo,
        [string]$Cluster,
        [string]$Artifact
    )

    $artifactPath = [IO.Path]::GetFullPath($Artifact).TrimEnd('\', '/')
    $verification = [IO.Path]::GetFullPath((Join-Path $Cluster 'verification')).TrimEnd('\') + '\'
    if (-not $artifactPath.StartsWith($verification, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Choose a fresh artifact path below the Phase 1 verification directory'
    }
    $before = Get-HarnessPostmaster $Cluster
    $evidence = $artifactPath + '.postmaster.json'
    # Keep the evidence next to the run directory so archive comparisons stay untouched.
    $record = [IO.File]::Open($evidence, [IO.FileMode]::CreateNew)
    try {
        $process = [System.Diagnostics.Process]::Start($StartInfo)
        try {
            $process.WaitForExit()
            $exitCode = $process.ExitCode
        } finally {
            $process.Dispose()
        }
    } finally {
        $after = $null
        try {
            $after = Get-HarnessPostmaster $Cluster
        } catch {
            # Record that the postmaster could not be observed, then fail the case.
        } finally {
            try {
                $json = [ordered]@{ before = $before; after = $after } | ConvertTo-Json -Depth 3
                $bytes = [Text.Encoding]::UTF8.GetBytes($json + [Environment]::NewLine)
                $record.Write($bytes, 0, $bytes.Length)
            } finally {
                $record.Dispose()
            }
        }
        if ($null -eq $after -or $before.pid -ne $after.pid -or
            $before.created_utc -ne $after.created_utc) {
            throw "PostgreSQL postmaster changed or disappeared during the harness case. See $evidence"
        }
    }
    return $exitCode
}
