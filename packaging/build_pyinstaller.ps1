<#
.SYNOPSIS
    Build RQrive or the GUI-free CLI as a Windows executable with PyInstaller.

.DESCRIPTION
    Builds the GUI by default. -CliOnly builds RQrive-cli.exe without PySide6
    or QML. Builds use portable folders by default; add -Zip to package the
    folder, or use -OneFile for a single exe (which cannot be combined with -Zip).

.EXAMPLE
    .\packaging\build_pyinstaller.ps1 -Zip
    .\packaging\build_pyinstaller.ps1 -OneFile -Python .\.venv\Scripts\python.exe
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$OneFile,
    [switch]$CliOnly,
    [switch]$Zip,
    [switch]$AllFormats,
    [switch]$NoClean
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot
$Version = (Select-String -Path (Join-Path $RepoRoot "pyproject.toml") -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value

if ($AllFormats) {
    & $PSCommandPath -Python $Python -CliOnly:$CliOnly -Zip -NoClean:$NoClean
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller portable build failed." }
    & $PSCommandPath -Python $Python -CliOnly:$CliOnly -OneFile -NoClean:$NoClean
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller one-file build failed." }
    return
}

if (-not $Python) {
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $Python = $VenvPython
    } else {
        $Python = "python"
    }
}

Write-Host "Building RQrive with PyInstaller using $Python" -ForegroundColor Cyan

$SpecPath = if ($CliOnly) { "packaging\RQrive-cli.spec" } else { "packaging\RQrive.spec" }
$ArgsList = @("-m", "PyInstaller", "--noconfirm", $SpecPath)
if (-not $NoClean) {
    $ArgsList += "--clean"
}

if ($OneFile) {
    Remove-Item Env:RQRIVE_ONEDIR -ErrorAction SilentlyContinue
} else {
    $env:RQRIVE_ONEDIR = "1"
}

if ($OneFile -and $Zip) {
    throw "-Zip packages the standalone folder and cannot be combined with -OneFile."
}

try {
    & $Python @ArgsList
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }
} finally {
    Remove-Item Env:RQRIVE_ONEDIR -ErrorAction SilentlyContinue
}

if (-not $OneFile) {
    $BuildName = if ($CliOnly) { "RQrive-cli" } else { "RQrive" }
    $FolderPath = Join-Path $RepoRoot "dist\$BuildName"
    Write-Host "Build finished: $FolderPath\$BuildName.exe" -ForegroundColor Green
    if ($Zip) {
        $ZipPath = Join-Path $RepoRoot "dist\$BuildName-$Version-windows-x64-pyinstaller-portable.zip"
        if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
        Compress-Archive -Path $FolderPath -DestinationPath $ZipPath -CompressionLevel Optimal
        Write-Host "Zip archive created: $ZipPath" -ForegroundColor Green
    }
} else {
    $ExeName = if ($CliOnly) { "RQrive-cli.exe" } else { "RQrive.exe" }
    $VersionedExe = Join-Path $RepoRoot "dist\$($ExeName -replace '\.exe$', "-$Version-pyinstaller-onefile.exe")"
    Copy-Item (Join-Path $RepoRoot "dist\$ExeName") $VersionedExe -Force
    Write-Host "Build finished: $VersionedExe" -ForegroundColor Green
}
