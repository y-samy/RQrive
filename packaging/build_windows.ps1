[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$CliOnly,
    [switch]$SkipInstaller,
    [switch]$Jobs,
    [int]$JobCount = 0,
    [Alias("Targets", "Components")]
    [ValidateSet("all", "pyinstaller", "msi", "nuitka", "cli", "pyinstaller-cli", "nuitka-cli")]
    [string[]]$Format = @("all")
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if ($CliOnly) {
    if ($Format -notcontains "all") {
        throw "-CliOnly cannot be combined with -Format. Use -Format pyinstaller-cli or -Format nuitka-cli for isolated CLI builds."
    }
    & (Join-Path $PSScriptRoot "build_pyinstaller.ps1") -Python $Python -CliOnly -AllFormats
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller CLI formats failed." }
    & (Join-Path $PSScriptRoot "build_nuitka.ps1") -Python $Python -CliOnly -AllFormats -Jobs:$Jobs -JobCount $JobCount
    if ($LASTEXITCODE -ne 0) { throw "Nuitka CLI formats failed." }
    return
}

$Selected = @($Format | ForEach-Object { $_.ToLowerInvariant() } | Select-Object -Unique)
if ($Selected -contains "all") {
    $Selected = @("pyinstaller", "msi", "nuitka", "pyinstaller-cli", "nuitka-cli")
} else {
    $Expanded = @(foreach ($Item in $Selected) {
        if ($Item -eq "cli") { "pyinstaller-cli"; "nuitka-cli" } else { $Item }
    })
    $Selected = @($Expanded | Select-Object -Unique)
}

$RunPyInstaller = $Selected -contains "pyinstaller"
$RunMsi = ($Selected -contains "msi") -and -not $SkipInstaller
$RunNuitka = $Selected -contains "nuitka"
$RunPyInstallerCli = $Selected -contains "pyinstaller-cli"
$RunNuitkaCli = $Selected -contains "nuitka-cli"

if ($RunPyInstaller) {
    & (Join-Path $PSScriptRoot "build_pyinstaller.ps1") -Python $Python -AllFormats
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller formats failed." }
}
if ($RunMsi) {
    $Payload = Join-Path $RepoRoot "dist\.build\pyinstaller\dist\RQrive"
    if ($RunPyInstaller -or (Test-Path (Join-Path $Payload "RQrive.exe"))) {
        & (Join-Path $PSScriptRoot "build_msi.ps1") -Python $Python -NoBuild
    } else {
        & (Join-Path $PSScriptRoot "build_msi.ps1") -Python $Python
    }
    if ($LASTEXITCODE -ne 0) { throw "MSI build failed." }
}
if ($RunNuitka) {
    & (Join-Path $PSScriptRoot "build_nuitka.ps1") -Python $Python -AllFormats -Jobs:$Jobs -JobCount $JobCount
    if ($LASTEXITCODE -ne 0) { throw "Nuitka formats failed." }
}
if ($RunPyInstallerCli) {
    & (Join-Path $PSScriptRoot "build_cli.ps1") -Backend PyInstaller -AllFormats
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller CLI builds failed." }
}
if ($RunNuitkaCli) {
    & (Join-Path $PSScriptRoot "build_cli.ps1") -Backend Nuitka -AllFormats
    if ($LASTEXITCODE -ne 0) { throw "Nuitka CLI builds failed." }
}
