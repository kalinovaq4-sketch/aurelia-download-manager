param(
    [string]$Version = "0.2.0",
    [switch]$KeepWorkDir
)

# Fast iteration helper: applies the same .iss rewrites build.ps1 performs, but
# against a stub payload so ISCC can validate the script in seconds instead of
# waiting for a full PyInstaller build.
#
# Pass -KeepWorkDir to inspect the generated script and compiled installer; the
# work directory is removed otherwise, so repeated runs do not litter %TEMP%.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Icon = Join-Path $Root "Aurelia.ico"
$Work = Join-Path $env:TEMP ("AureliaIssCheck-" + [guid]::NewGuid().ToString("N"))
$Payload = Join-Path $Work "AureliaDownloadManager"
$Output = Join-Path $Work "dist"

try {
    New-Item $Payload -ItemType Directory -Force | Out-Null
    New-Item (Join-Path $Payload "browser_extension") -ItemType Directory -Force | Out-Null
    New-Item (Join-Path $Payload "bin") -ItemType Directory -Force | Out-Null
    New-Item $Output -ItemType Directory -Force | Out-Null
    foreach ($name in @("AureliaDownloadManager.exe", "AureliaBrowserService.exe", "AureliaBrowserSetup.exe")) {
        [System.IO.File]::WriteAllBytes((Join-Path $Payload $name), [byte[]](77, 90, 0, 0))
    }
    [System.IO.File]::WriteAllBytes((Join-Path $Payload "bin\ffmpeg.exe"), [byte[]](77, 90, 0, 0))
    Set-Content -Path (Join-Path $Payload "browser_extension\manifest.json") -Value "{}"

    $WizardDir = Join-Path $Work "wizard"
    $previousQtPlatform = $env:QT_QPA_PLATFORM
    $env:QT_QPA_PLATFORM = "offscreen"
    try {
        & (Join-Path $Root ".venv\Scripts\python.exe") "installer\make_wizard_images.py" $WizardDir
        if ($LASTEXITCODE -ne 0) { throw "wizard image generation failed" }
    }
    finally {
        $env:QT_QPA_PLATFORM = $previousQtPlatform
    }

    $iss = Get-Content (Join-Path $Root "setup.iss") -Raw
    $iss = $iss -replace '(?m)^#define\s+MyAppVersion\s+"[^"]*"', "#define MyAppVersion `"$Version`""
    $iss = $iss -replace '(?m)^OutputDir=.*$', "OutputDir=$Output"
    $iss = $iss.Replace('LicenseFile=LICENSE.txt', "LicenseFile=$Root\LICENSE.txt")
    $iss = $iss.Replace('SetupIconFile=Aurelia.ico', "SetupIconFile=$Icon")
    $iss = $iss.Replace('WizardImageFile=installer\wizard.bmp', "WizardImageFile=$(Join-Path $WizardDir 'wizard.bmp')")
    $iss = $iss.Replace('WizardSmallImageFile=installer\wizard_small.bmp', "WizardSmallImageFile=$(Join-Path $WizardDir 'wizard_small.bmp')")
    $iss = $iss.Replace('Source: "dist\AureliaDownloadManager\*"', "Source: `"$Payload\*`"")
    $iss = $iss.Replace('Source: "LICENSE.txt"', "Source: `"$Root\LICENSE.txt`"")
    $iss = $iss.Replace('Source: "THIRD_PARTY_NOTICES.txt"', "Source: `"$Root\THIRD_PARTY_NOTICES.txt`"")

    $generated = Join-Path $Work "AureliaDownloadManager.generated.iss"
    Set-Content -Path $generated -Value $iss -Encoding UTF8

    $iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    # PowerShell truncates ISCC's multi-line diagnostics into a NativeCommandError,
    # so capture the raw stream and re-emit it ourselves.
    $isccLog = Join-Path $Work "iscc.log"
    $proc = Start-Process -FilePath $iscc -ArgumentList "`"$generated`"" -Wait -PassThru -NoNewWindow `
        -RedirectStandardOutput $isccLog -RedirectStandardError (Join-Path $Work "iscc.err")
    $code = $proc.ExitCode
    Get-Content $isccLog | Where-Object { $_ -notmatch '^Parsing \[|^   Reading' }
    if (Test-Path (Join-Path $Work "iscc.err")) { Get-Content (Join-Path $Work "iscc.err") }
    Write-Host "--- ISCC exit code: $code ---"
    if ($code -eq 0) {
        Get-ChildItem $Output | Select-Object Name, Length | Format-Table -AutoSize
    }
    if ($KeepWorkDir) { Write-Host "work dir kept: $Work" }
}
finally {
    if (-not $KeepWorkDir -and (Test-Path $Work)) {
        try {
            Remove-Item $Work -Recurse -Force -ErrorAction SilentlyContinue
        }
        catch {
            Write-Warning "Could not remove $Work : $_"
        }
    }
}
exit $code
