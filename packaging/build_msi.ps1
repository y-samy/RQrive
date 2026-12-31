[CmdletBinding()]
param([string]$Python = "")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Version = (Select-String pyproject.toml -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value
& (Join-Path $PSScriptRoot "build_pyinstaller.ps1") -Python $Python
if ($LASTEXITCODE -ne 0) { throw "PyInstaller payload build failed." }
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw "Install .NET SDK 8+; WiX SDK is restored from NuGet by dotnet build."
}
$Out = Join-Path $Root "dist\installers"
$Intermediate = Join-Path $Root "dist\.build\wix\obj"
New-Item -ItemType Directory -Force -Path $Out, $Intermediate | Out-Null
$Project = Join-Path $PSScriptRoot "windows-installer\RQrive.wixproj"
& dotnet build $Project -c Release "-p:Version=$Version" "-p:PayloadDir=$(Join-Path $Root 'dist\RQrive')" "-p:OutputPath=$Out\" "-p:BaseIntermediateOutputPath=$Intermediate\"
if ($LASTEXITCODE -ne 0) { throw "MSI build failed." }
$Built = Join-Path $Out "RQrive.msi"
$Named = Join-Path $Out "RQrive-$Version-windows-x64-per-user.msi"
if ((Test-Path $Built) -and $Built -ne $Named) { Move-Item $Built $Named -Force }
Write-Host "MSI output: $Named" -ForegroundColor Green
