<#
.SYNOPSIS
    Build RQrive or the GUI-free CLI as a Windows executable with PyInstaller.

.DESCRIPTION
    Builds the GUI by default. -CliOnly builds RQrive-cli.exe without PySide6
    or QML. Builds use portable folders by default; add -Zip to package the
    folder, or use -OneFile for a single exe (which cannot be combined with -Zip).
    Build intermediates stay under dist\.build; release assets are copied to
    the root of dist with versioned names.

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
    [switch]$NoClean,
    [switch]$MarkBuilder
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot
$Version = (Select-String -Path (Join-Path $RepoRoot "pyproject.toml") -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value

if ($AllFormats) {
    & $PSCommandPath -Python $Python -CliOnly:$CliOnly -Zip -NoClean:$NoClean -MarkBuilder:$MarkBuilder
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller portable build failed." }
    & $PSCommandPath -Python $Python -CliOnly:$CliOnly -OneFile -NoClean:$NoClean -MarkBuilder:$MarkBuilder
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

if ($OneFile -and $Zip) {
    throw "-Zip packages the standalone folder and cannot be combined with -OneFile."
}

Write-Host "Building RQrive with PyInstaller using $Python" -ForegroundColor Cyan

$BuildName = if ($CliOnly) { "RQrive-cli" } else { "RQrive" }
$ExeName = "$BuildName.exe"
$SpecPath = if ($CliOnly) { "packaging\RQrive-cli.spec" } else { "packaging\RQrive.spec" }
$ReleaseDir = Join-Path $RepoRoot "dist"
$BuildRoot = Join-Path $ReleaseDir $(if ($CliOnly) { ".build\pyinstaller-cli" } else { ".build\pyinstaller" })
$DistPath = Join-Path $BuildRoot "dist"
$WorkPath = Join-Path $BuildRoot "work"
$ArgsList = @("-m", "PyInstaller", "--noconfirm", "--distpath", $DistPath, "--workpath", $WorkPath)
if (-not $NoClean) {
    $ArgsList += "--clean"
}
$ArgsList += $SpecPath

if ($OneFile) {
    Remove-Item Env:RQRIVE_ONEDIR -ErrorAction SilentlyContinue
} else {
    $env:RQRIVE_ONEDIR = "1"
}

try {
    & $Python @ArgsList
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }
} finally {
    Remove-Item Env:RQRIVE_ONEDIR -ErrorAction SilentlyContinue
}

New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
$BuilderSuffix = if ($MarkBuilder) { "-pyinstaller" } else { "" }

if (-not $OneFile) {
    $FolderPath = Join-Path $DistPath $BuildName
    Write-Host "Build finished: $FolderPath\$ExeName" -ForegroundColor Green
    if ($Zip) {
        $ZipPath = Join-Path $ReleaseDir "$BuildName-$Version-windows-x64$BuilderSuffix-portable.zip"
        if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
        Compress-Archive -Path $FolderPath -DestinationPath $ZipPath -CompressionLevel Optimal
        Write-Host "Zip archive created: $ZipPath" -ForegroundColor Green
    }
} else {
    $VersionedExe = Join-Path $ReleaseDir "$BuildName-$Version$BuilderSuffix-onefile.exe"
    Copy-Item (Join-Path $DistPath $ExeName) $VersionedExe -Force
    Write-Host "Build finished: $VersionedExe" -ForegroundColor Green
}
