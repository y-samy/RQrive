[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$CliOnly,
    [switch]$SkipInstaller,
    [switch]$Jobs,
    [int]$JobCount = 0
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

& (Join-Path $PSScriptRoot "build_pyinstaller.ps1") -Python $Python -CliOnly:$CliOnly -AllFormats
if ($LASTEXITCODE -ne 0) { throw "PyInstaller formats failed." }
if (-not $CliOnly -and -not $SkipInstaller) {
    & (Join-Path $PSScriptRoot "build_msi.ps1") -Python $Python
}
& (Join-Path $PSScriptRoot "build_nuitka.ps1") -Python $Python -OutputDir "dist\nuitka" -CliOnly:$CliOnly -AllFormats -Jobs:$Jobs -JobCount $JobCount
if ($LASTEXITCODE -ne 0) { throw "Nuitka formats failed." }
if (-not $CliOnly) {
    & (Join-Path $PSScriptRoot "build_cli.ps1") -Backend PyInstaller -AllFormats
    & (Join-Path $PSScriptRoot "build_cli.ps1") -Backend Nuitka -OutputDir "dist\nuitka-cli" -AllFormats
}
