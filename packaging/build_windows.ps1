[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$CliOnly,
    [switch]$SkipInstaller,
    [switch]$Jobs,
    [int]$JobCount = 0,
    [ValidateSet("nuitka", "pyinstaller", "both")]
    [string]$Builder = "nuitka",
    [Alias("Targets", "Components")]
    [ValidateSet("all", "gui", "msi", "cli", "pyinstaller", "nuitka", "pyinstaller-cli", "nuitka-cli")]
    [string[]]$Format = @("all")
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Get-SelectedBuilders {
    param([string]$BuilderValue)
    if ($BuilderValue -eq "both") {
        return @("nuitka", "pyinstaller")
    }
    return @($BuilderValue)
}

function Invoke-CliStandalone {
    param(
        [string[]]$Builders,
        [bool]$MarkBuilder
    )
    foreach ($Item in $Builders) {
        $Backend = if ($Item -eq "nuitka") { "Nuitka" } else { "PyInstaller" }
        & (Join-Path $PSScriptRoot "build_cli.ps1") -Python $Python -Backend $Backend -Zip -MarkBuilder:$MarkBuilder
        if ($LASTEXITCODE -ne 0) { throw "$Backend CLI build failed." }
    }
}

if ($CliOnly) {
    if ($Format -notcontains "all") {
        throw "-CliOnly cannot be combined with -Format. Use -Builder nuitka|pyinstaller|both for isolated CLI builds."
    }
    $SelectedBuilders = Get-SelectedBuilders $Builder
    $MarkBuilder = $SelectedBuilders.Count -gt 1
    Invoke-CliStandalone -Builders $SelectedBuilders -MarkBuilder:$MarkBuilder
    return
}

$SelectedFormats = @($Format | ForEach-Object { $_.ToLowerInvariant() } | Select-Object -Unique)
$Stages = [System.Collections.Generic.HashSet[string]]::new()
$BuilderHints = [System.Collections.Generic.List[string]]::new()
if ($SelectedFormats -contains "all") {
    [void]$Stages.Add("gui")
    [void]$Stages.Add("msi")
    [void]$Stages.Add("cli")
} else {
    foreach ($Item in $SelectedFormats) {
        switch ($Item) {
            "gui" { [void]$Stages.Add("gui") }
            "msi" { [void]$Stages.Add("msi") }
            "cli" { [void]$Stages.Add("cli") }
            "nuitka" { [void]$Stages.Add("gui"); $BuilderHints.Add("nuitka") }
            "pyinstaller" { [void]$Stages.Add("gui"); $BuilderHints.Add("pyinstaller") }
            "nuitka-cli" { [void]$Stages.Add("cli"); $BuilderHints.Add("nuitka") }
            "pyinstaller-cli" { [void]$Stages.Add("cli"); $BuilderHints.Add("pyinstaller") }
        }
    }
}

if (-not $PSBoundParameters.ContainsKey("Builder") -and $BuilderHints.Count -gt 0) {
    $HintedBuilders = @($BuilderHints | Select-Object -Unique)
    $BuilderValue = if ($HintedBuilders.Count -gt 1) { "both" } else { $HintedBuilders[0] }
} else {
    $BuilderValue = $Builder
}
$SelectedBuilders = Get-SelectedBuilders $BuilderValue
$MarkBuilder = $SelectedBuilders.Count -gt 1
$RunGui = $Stages.Contains("gui")
$RunMsi = ($Stages.Contains("msi")) -and -not $SkipInstaller
$RunCli = $Stages.Contains("cli")

if ($RunGui) {
    foreach ($Item in $SelectedBuilders) {
        if ($Item -eq "nuitka") {
            & (Join-Path $PSScriptRoot "build_nuitka.ps1") -Python $Python -Zip -Jobs:$Jobs -JobCount $JobCount -MarkBuilder:$MarkBuilder
            if ($LASTEXITCODE -ne 0) { throw "Nuitka GUI build failed." }
        } else {
            & (Join-Path $PSScriptRoot "build_pyinstaller.ps1") -Python $Python -Zip -MarkBuilder:$MarkBuilder
            if ($LASTEXITCODE -ne 0) { throw "PyInstaller GUI build failed." }
        }
    }
}

if ($RunMsi) {
    foreach ($Item in $SelectedBuilders) {
        $Backend = if ($Item -eq "nuitka") { "Nuitka" } else { "PyInstaller" }
        $Payload = if ($Item -eq "nuitka") {
            Join-Path $RepoRoot "dist\.build\nuitka\entrypoint.dist"
        } else {
            Join-Path $RepoRoot "dist\.build\pyinstaller\dist\RQrive"
        }
        if ($RunGui -or (Test-Path (Join-Path $Payload "RQrive.exe"))) {
            & (Join-Path $PSScriptRoot "build_msi.ps1") -Python $Python -Backend $Backend -NoBuild -MarkBuilder:$MarkBuilder
        } else {
            & (Join-Path $PSScriptRoot "build_msi.ps1") -Python $Python -Backend $Backend -MarkBuilder:$MarkBuilder
        }
        if ($LASTEXITCODE -ne 0) { throw "$Backend MSI build failed." }
    }
}

if ($RunCli) {
    Invoke-CliStandalone -Builders $SelectedBuilders -MarkBuilder:$MarkBuilder
}
