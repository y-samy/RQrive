<#
.SYNOPSIS
    Build RQrive as a Windows executable with PyInstaller.

.DESCRIPTION
    Runs PyInstaller against packaging/RQrive.spec. By default this produces
    dist/RQrive/RQrive.exe with a portable folder of libraries (faster startup,
    recommended for QtWebEngine). Add -Zip to package that folder into a clean
    distributable archive under dist/. Use -OneFile for a single exe.

.EXAMPLE
    .\packaging\build_pyinstaller.ps1 -Zip
    .\packaging\build_pyinstaller.ps1 -OneFile -Python .\.venv\Scripts\python.exe
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$OneFile,
    [switch]$Zip,
    [switch]$NoClean
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not $Python) {
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $Python = $VenvPython
    } else {
        $Python = "python"
    }
}

Write-Host "Building RQrive with PyInstaller using $Python" -ForegroundColor Cyan

$ArgsList = @("-m", "PyInstaller", "--noconfirm", "packaging\RQrive.spec")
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
    $FolderPath = Join-Path $RepoRoot "dist\RQrive"
    Write-Host "Build finished: $FolderPath\RQrive.exe" -ForegroundColor Green
    if ($Zip) {
        $ZipPath = Join-Path $RepoRoot "dist\RQrive-1.1.0-windows-x64.zip"
        if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
        Compress-Archive -Path $FolderPath -DestinationPath $ZipPath -CompressionLevel Optimal
        Write-Host "Zip archive created: $ZipPath" -ForegroundColor Green
    }
} else {
    Write-Host "Build finished: dist\RQrive.exe" -ForegroundColor Green
}
