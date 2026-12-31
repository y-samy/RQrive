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
    $Version = (Select-String -Path (Join-Path $RepoRoot "pyproject.toml") -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value
    $InstallerProject = Join-Path $PSScriptRoot "windows-installer\RQrive.wixproj"
    if (Get-Command dotnet -ErrorAction SilentlyContinue) {
        & dotnet build $InstallerProject -c Release "-p:Version=$Version" "-p:PayloadDir=$(Join-Path $RepoRoot 'dist\RQrive')"
        if ($LASTEXITCODE -ne 0) { throw "Per-user MSI build failed." }
        $Msi = Join-Path $RepoRoot "packaging\windows-installer\bin\Release\RQrive.msi"
        $NamedMsi = Join-Path $RepoRoot "dist\RQrive-$Version-windows-x64-per-user.msi"
        Copy-Item $Msi $NamedMsi -Force
        Write-Host "Per-user installer created: $NamedMsi" -ForegroundColor Green
    } else {
        throw "WiX Toolset 5 via dotnet is required. Install the .NET SDK or pass -SkipInstaller."
    }
}
& (Join-Path $PSScriptRoot "build_nuitka.ps1") -Python $Python -CliOnly:$CliOnly -AllFormats -Jobs:$Jobs -JobCount $JobCount
if ($LASTEXITCODE -ne 0) { throw "Nuitka formats failed." }
