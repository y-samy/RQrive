<#
.SYNOPSIS
    Build RQrive as a Windows executable with Nuitka.

.DESCRIPTION
    Compiles RQrive in standalone folder mode (default) or single-file mode
    (-OneFile).  The pyside6 Nuitka plugin collects the PySide6 bindings, Qt
    platform/QML plugins and the QtWebEngine helper process + resources.
    RQrive's QML, icons and theme packs are copied next to the compiled package
    under RQrive\ui so AppPaths.package_dir() finds them at runtime.
    Pass -Zip with standalone mode to create a clean distributable zip archive.
    Use -CliOnly to build a console executable without the GUI or Qt runtime.

    Nuitka needs a C compiler; on Windows use MSVC (Visual Studio Build Tools)
    and run from a "x64 Native Tools" shell or let Nuitka download the
    MinGW-w64 toolchain automatically (--assume-yes-for-downloads).

.EXAMPLE
    .\packaging\build_nuitka.ps1 -Zip
    .\packaging\build_nuitka.ps1 -OneFile -Python .\.venv\Scripts\python.exe
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [string]$OutputDir = "",
    [switch]$OneFile,
    [switch]$CliOnly,
    [switch]$Zip,
    [switch]$Jobs,
    [int]$JobCount = 0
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

$Mode = if ($OneFile) { "onefile" } else { "standalone" }
if (-not $OutputDir) {
    $OutputDir = Join-Path $RepoRoot "dist-nuitka"
} elseif (-not [IO.Path]::IsPathRooted($OutputDir)) {
    $OutputDir = Join-Path $RepoRoot $OutputDir
}
$IconPath = Join-Path $RepoRoot "packaging\rqrive.ico"

$ExeName = if ($CliOnly) { "RQrive-cli.exe" } else { "RQrive.exe" }
$NuitkaArgs = @(
    "-m", "nuitka",
    "--mode=$Mode",
    "--output-dir=$OutputDir",
    "--output-filename=$ExeName",
    $(if ($CliOnly) { "--windows-console-mode=force" } else { "--windows-console-mode=disable" }),
    "--company-name=RQrive Contributors",
    "--product-name=RQrive",
    "--file-version=1.1.0.0",
    "--product-version=1.1.0.0",
    "--file-description=RQrive Google Drive download manager",
    "--copyright=MIT License",
    "--assume-yes-for-downloads",
    "--remove-output"
)

if (-not $CliOnly) {
    $NuitkaArgs += "--include-package=RQrive"
    $NuitkaArgs += "--enable-plugins=pyside6"
    $NuitkaArgs += "--include-data-dir=src\RQrive\ui=RQrive\ui"
    $NuitkaArgs += "--include-data-dir=src\RQrive\downloads\assets=RQrive\downloads\assets"
}

if (Test-Path $IconPath) {
    $NuitkaArgs += "--windows-icon-from-ico=$IconPath"
}

if ($OneFile) {
    $NuitkaArgs += "--onefile-tempdir-spec={CACHE_DIR}\RQrive\{VERSION}"
}

if ($Jobs) {
    if ($JobCount -gt 0) {
        $NuitkaArgs += "--jobs=$JobCount"
    } else {
        $NuitkaArgs += "--jobs"
    }
}

$NuitkaArgs += if ($CliOnly) { "packaging\cli_entrypoint.py" } else { "packaging\entrypoint.py" }

Write-Host "Building RQrive with Nuitka ($Mode) using $Python" -ForegroundColor Cyan

$OldPythonPath = $env:PYTHONPATH
$srcPath = Join-Path $RepoRoot "src"
if ($OldPythonPath) {
    $env:PYTHONPATH = "$srcPath$([IO.Path]::PathSeparator)$OldPythonPath"
} else {
    $env:PYTHONPATH = $srcPath
}
try {
    & $Python @NuitkaArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Nuitka failed with exit code $LASTEXITCODE"
    }
} finally {
    if ($null -eq $OldPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPATH = $OldPythonPath
    }
}

Write-Host "Build finished under dist-nuitka (executable name: $ExeName)" -ForegroundColor Green

if ($Zip -and -not $OneFile) {
    $DistFolder = Get-ChildItem -Path $OutputDir -Directory | Where-Object { $_.Name -like "*.dist" } | Select-Object -First 1
    if ($DistFolder) {
        $ZipName = if ($CliOnly) { "RQrive-cli-1.1.0-windows-x64.zip" } else { "RQrive-1.1.0-windows-x64.zip" }
        $ZipPath = Join-Path $OutputDir $ZipName
        if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
        Compress-Archive -Path $DistFolder.FullName -DestinationPath $ZipPath -CompressionLevel Optimal
        Write-Host "Zip archive created: $ZipPath" -ForegroundColor Green
    } else {
        Write-Warning "No standalone .dist folder found under $OutputDir to zip."
    }
}
