[CmdletBinding()]
param(
    [string]$OutputDirectory = (Join-Path ([IO.Path]::GetTempPath()) ('taskbot-gui-package-' + [guid]::NewGuid().ToString('N')))
)
$ErrorActionPreference = 'Stop'
$crate = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if ($env:CARGO_TARGET_DIR -or $env:CARGO_BUILD_TARGET) { throw 'Use the default Cargo target directory and host target.' }

$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
[IO.Directory]::CreateDirectory($OutputDirectory) | Out-Null
$zip = Join-Path $OutputDirectory 'taskbot-gui-portable.zip'
if (Test-Path -LiteralPath $zip) { throw 'Choose a new output directory for this package.' }

Push-Location $crate
try {
    cargo build --release --locked --bin taskbot-gui | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Portable release build failed.' }
    $exe = Join-Path $crate 'target/release/taskbot-gui.exe'
    $readme = Join-Path $PSScriptRoot 'PORTABLE-README.md'
    $manifest = Join-Path $OutputDirectory 'manifest.json'
    $commit = (git rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Package requires a Git checkout.' }
    $dirty = @((git status --porcelain -- .)).Count -gt 0
    [ordered]@{
        commit = $commit
        executableSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash
        sourceDirty = $dirty
    } | ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath $manifest
    Compress-Archive -LiteralPath @($exe, $readme, $manifest) -DestinationPath $zip
    Get-Item -LiteralPath $zip
} finally {
    Pop-Location
}
