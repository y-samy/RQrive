<#
.SYNOPSIS
    Build the standalone, GUI-free RQrive CLI with its own small environment.

.DESCRIPTION
    Synchronizes .venv-cli from the core CLI dependencies and only the selected
    packager extra, then builds RQrive-cli. No Qt / PySide6 dependency is
    installed in this environment.
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [string]$OutputDir = "",
    [ValidateSet("PyInstaller", "Nuitka")]
    [string]$Backend = "PyInstaller",
    [switch]$OneFile,
    [switch]$Zip,
    [switch]$AllFormats,
    [switch]$NoSync,
    [switch]$MarkBuilder
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if ($OneFile -and $Zip) {
    throw "-Zip packages an onedir/standalone folder and cannot be combined with -OneFile."
}
if ($AllFormats) {
    & $PSCommandPath -Python $Python -OutputDir $OutputDir -Backend $Backend -Zip -NoSync:$NoSync -MarkBuilder:$MarkBuilder
    & $PSCommandPath -Python $Python -OutputDir $OutputDir -Backend $Backend -OneFile -NoSync:$NoSync -MarkBuilder:$MarkBuilder
    return
}

$VenvPython = Join-Path $RepoRoot ".venv-cli\Scripts\python.exe"
if (-not $Python) { $Python = $VenvPython }
if (-not $NoSync) {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw "uv is required to prepare the isolated CLI build environment. Install uv or pass -NoSync after preparing .venv-cli."
    }
    $PreviousProjectEnvironment = $env:UV_PROJECT_ENVIRONMENT
    try {
        $env:UV_PROJECT_ENVIRONMENT = Join-Path $RepoRoot ".venv-cli"
        $BuildExtra = if ($Backend -eq "PyInstaller") { "pyinstaller-build" } else { "nuitka-build" }
        & uv sync --extra $BuildExtra --no-default-groups
        if ($LASTEXITCODE -ne 0) {
            throw "uv sync failed with exit code $LASTEXITCODE"
        }
    } finally {
        if ($null -eq $PreviousProjectEnvironment) {
            Remove-Item Env:UV_PROJECT_ENVIRONMENT -ErrorAction SilentlyContinue
        } else {
            $env:UV_PROJECT_ENVIRONMENT = $PreviousProjectEnvironment
        }
    }
}
if (-not (Test-Path $Python)) {
    throw "CLI build Python was not found at $Python. Run without -NoSync or pass -Python with the prepared interpreter."
}

$BuildParams = @{
    CliOnly = $true
    Python = $Python
}
if ($OneFile) { $BuildParams.OneFile = $true }
if ($Zip) { $BuildParams.Zip = $true }
if ($MarkBuilder) { $BuildParams.MarkBuilder = $true }

if ($Backend -eq "PyInstaller") {
    & (Join-Path $PSScriptRoot "build_pyinstaller.ps1") @BuildParams
} else {
    $BuildParams.OutputDir = if ($OutputDir) { $OutputDir } else { "dist\.build\nuitka-cli" }
    & (Join-Path $PSScriptRoot "build_nuitka.ps1") @BuildParams
}
if ($LASTEXITCODE -ne 0) {
    throw "$Backend CLI build failed with exit code $LASTEXITCODE"
}
