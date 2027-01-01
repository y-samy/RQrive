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
    [switch]$AllFormats,
    [switch]$Jobs,
    [int]$JobCount = 0,
    [switch]$MarkBuilder
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot
$Version = (Select-String -Path (Join-Path $RepoRoot "pyproject.toml") -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value

if ($AllFormats) {
    & $PSCommandPath -Python $Python -OutputDir $OutputDir -CliOnly:$CliOnly -Zip -Jobs:$Jobs -JobCount $JobCount -MarkBuilder:$MarkBuilder
    if ($LASTEXITCODE -ne 0) { throw "Nuitka standalone build failed." }
    & $PSCommandPath -Python $Python -OutputDir $OutputDir -CliOnly:$CliOnly -OneFile -Jobs:$Jobs -JobCount $JobCount -MarkBuilder:$MarkBuilder
    if ($LASTEXITCODE -ne 0) { throw "Nuitka one-file build failed." }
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

$Mode = if ($OneFile) { "onefile" } else { "standalone" }
if (-not $OutputDir) {
    $DefaultOutput = if ($CliOnly) { "dist\.build\nuitka-cli" } else { "dist\.build\nuitka" }
    $OutputDir = Join-Path $RepoRoot $DefaultOutput
} elseif (-not [IO.Path]::IsPathRooted($OutputDir)) {
    $OutputDir = Join-Path $RepoRoot $OutputDir
}
$ReleaseDir = Join-Path $RepoRoot "dist"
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
    "--file-version=$($Version).0",
    "--product-version=$($Version).0",
    "--file-description=RQrive Google Drive download manager",
    "--copyright=MIT License",
    "--include-windows-runtime-dlls=yes",
    "--assume-yes-for-downloads",
    "--remove-output"
)

if (-not $CliOnly) {
    $NuitkaArgs += "--include-package=RQrive"
    $NuitkaArgs += "--enable-plugins=pyside6"
    $NuitkaArgs += "--include-qt-plugins=qml"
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

$SourcePath = if ($CliOnly) { "packaging\cli_entrypoint.py" } else { "packaging\entrypoint.py" }
$NuitkaArgs += $SourcePath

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

Write-Host "Build finished under $OutputDir (executable name: $ExeName)" -ForegroundColor Green

$BuilderSuffix = if ($MarkBuilder) { "-nuitka" } else { "" }
if (($Zip -and -not $OneFile) -or $OneFile) {
    New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
}
if ($Zip -and -not $OneFile) {
    $DistFolder = Join-Path $OutputDir "$([IO.Path]::GetFileNameWithoutExtension($SourcePath)).dist"
    if (Test-Path $DistFolder) {
        $Name = if ($CliOnly) { "RQrive-cli" } else { "RQrive" }
        $ZipName = "$Name-$Version-windows-x64$BuilderSuffix-portable.zip"
        $ZipPath = Join-Path $ReleaseDir $ZipName
        if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
        Compress-Archive -Path $DistFolder -DestinationPath $ZipPath -CompressionLevel Optimal
        Write-Host "Zip archive created: $ZipPath" -ForegroundColor Green
    } else {
        Write-Warning "No standalone .dist folder found at $DistFolder to zip."
    }
}
if ($OneFile) {
    $VersionedExe = Join-Path $ReleaseDir ($ExeName -replace '\.exe$', "-$Version$BuilderSuffix-onefile.exe")
    Copy-Item (Join-Path $OutputDir $ExeName) $VersionedExe -Force
    Write-Host "Versioned executable: $VersionedExe" -ForegroundColor Green
}
