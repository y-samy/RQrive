[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$NoBuild,
    [ValidateSet("Nuitka", "PyInstaller")]
    [string]$Backend = "Nuitka",
    [switch]$MarkBuilder
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Version = (Select-String pyproject.toml -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value
$Payload = if ($Backend -eq "Nuitka") {
    Join-Path $Root "dist\.build\nuitka\entrypoint.dist"
} else {
    Join-Path $Root "dist\.build\pyinstaller\dist\RQrive"
}
if (-not $NoBuild) {
    if ($Backend -eq "Nuitka") {
        & (Join-Path $PSScriptRoot "build_nuitka.ps1") -Python $Python
    } else {
        & (Join-Path $PSScriptRoot "build_pyinstaller.ps1") -Python $Python
    }
    if ($LASTEXITCODE -ne 0) { throw "$Backend payload build failed." }
}
if (-not (Test-Path (Join-Path $Payload "RQrive.exe"))) {
    throw "$Backend payload not found at $Payload. Build it first or omit -NoBuild."
}
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw "Install .NET SDK 8+; WiX SDK is restored from NuGet by dotnet build."
}
$ReleaseDir = Join-Path $Root "dist"
$Out = Join-Path $Root "dist\.build\wix\out"
$Intermediate = Join-Path $Root "dist\.build\wix\obj"
New-Item -ItemType Directory -Force -Path $Out, $Intermediate, $ReleaseDir | Out-Null
$Project = Join-Path $PSScriptRoot "windows-installer\RQrive.wixproj"
& dotnet build $Project -c Release "-p:Version=$Version" "-p:PayloadDir=$Payload" "-p:OutputPath=$Out\" "-p:BaseIntermediateOutputPath=$Intermediate\"
if ($LASTEXITCODE -ne 0) { throw "MSI build failed." }
$Built = Join-Path $Out "RQrive.msi"
if (-not (Test-Path $Built)) {
    $Found = Get-ChildItem -Path $Out -Recurse -Filter "RQrive.msi" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($Found) { $Built = $Found.FullName }
}
if (-not (Test-Path $Built)) {
    throw "MSI output was not found under $Out."
}
$BuilderSuffix = if ($MarkBuilder) { "-$($Backend.ToLowerInvariant())" } else { "" }
$Named = Join-Path $ReleaseDir "RQrive-$Version-windows-x64$BuilderSuffix-per-user.msi"
Copy-Item $Built $Named -Force
Write-Host "MSI output: $Named" -ForegroundColor Green
