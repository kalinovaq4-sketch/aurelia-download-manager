param(
    [string]$Setup = ""
)

# End-to-end check of the wizard logic: silent install, verify the payload and
# registry footprint, then silent uninstall and verify nothing is left behind.
# The uninstaller's optional-data path is exercised by seeding a fake user data
# folder and registry key first.
#
# The uninstaller's data paths include %USERPROFILE%\.download_manager and
# %LOCALAPPDATA%\Aurelia, so this script cannot run against a redirected
# profile. It refuses to touch anything that already exists: a real saved queue
# is not this script's to delete.

$ErrorActionPreference = "Stop"
if (-not $Setup -or -not (Test-Path $Setup)) { throw "pass -Setup <path to AureliaDownloadManager_Setup.exe>" }

$Sandbox = Join-Path $env:TEMP ("AureliaE2E-" + [guid]::NewGuid().ToString("N"))
$Target = Join-Path $Sandbox "app"
$UserData = Join-Path $env:USERPROFILE ".download_manager"
$BrowserData = Join-Path $env:LOCALAPPDATA "Aurelia\browser_extension"
$SettingsKey = "HKCU:\Software\AditSoft Technologies Ltd.\Aurelia Download Manager"
$AutostartKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$AutostartValue = "AureliaDownloadManager"

foreach ($existing in @($UserData, $BrowserData, $SettingsKey)) {
    if (Test-Path $existing) {
        throw "Refusing to run: $existing already exists. This script would overwrite and then delete real Aurelia user data. Remove or rename it first, or run the check in a throwaway Windows account."
    }
}

New-Item $Sandbox -ItemType Directory -Force | Out-Null
Write-Host "sandbox: $Sandbox"

# Seed optional user data so the uninstall path has something to clean. None of
# these paths existed, verified above, so the cleanup below is safe.
New-Item $UserData -ItemType Directory -Force | Out-Null
Set-Content -Path (Join-Path $UserData "queue.json") -Value "[]"
New-Item -Path $SettingsKey -Force | Out-Null
Set-ItemProperty -Path $SettingsKey -Name "marker" -Value "e2e"
New-ItemProperty -Path $AutostartKey -Name $AutostartValue -Value "stub.exe" -PropertyType String -Force | Out-Null
New-Item $BrowserData -ItemType Directory -Force | Out-Null
Write-Host "seeded user data, settings registry, autostart Run value, browser_extension"

function Assert-Step($label, $condition) {
    if ($condition) { Write-Host "  PASS  $label" }
    else { Write-Host "  FAIL  $label"; $script:Failed = $true }
}
$Failed = $false

Write-Host "`n[1] silent install"
$proc = Start-Process -FilePath $Setup -ArgumentList @(
    "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL",
    "/DIR=$Target", "/LOG=$Sandbox\install.log"
) -Wait -PassThru
Assert-Step "installer exit code 0 (got $($proc.ExitCode))" ($proc.ExitCode -eq 0)

Write-Host "`n[2] installed payload"
foreach ($file in @("AureliaDownloadManager.exe", "AureliaBrowserService.exe", "AureliaBrowserSetup.exe")) {
    Assert-Step "$file present" (Test-Path (Join-Path $Target $file))
}
Assert-Step "bin\\ffmpeg.exe present" (Test-Path (Join-Path $Target "bin\\ffmpeg.exe"))
Assert-Step "browser_extension present" (Test-Path (Join-Path $Target "browser_extension\manifest.json"))
$uninstaller = Get-ChildItem $Target -Filter "unins*.exe" -ErrorAction SilentlyContinue
Assert-Step "uninstaller created" ($null -ne $uninstaller)
Assert-Step "start menu shortcut created" (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Aurelia Download Manager\Aurelia Download Manager.lnk")
# The Desktop can be redirected (OneDrive), so resolve it the way the shell does
# rather than assuming $env:USERPROFILE\Desktop.
$desktop = (Get-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders" -Name "Desktop").Desktop
$desktop = [Environment]::ExpandEnvironmentVariables($desktop)
Assert-Step "desktop shortcut created at $desktop" (Test-Path (Join-Path $desktop "Aurelia Download Manager.lnk"))

Write-Host "`n[3] silent uninstall"
$proc = Start-Process -FilePath $uninstaller.FullName -ArgumentList @(
    "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=$Sandbox\uninstall.log"
) -Wait -PassThru
Assert-Step "uninstaller exit code 0 (got $($proc.ExitCode))" ($proc.ExitCode -eq 0)
Assert-Step "AureliaDownloadManager.exe removed" (-not (Test-Path (Join-Path $Target "AureliaDownloadManager.exe")))
Assert-Step "uninstaller removed itself" (-not (Test-Path $uninstaller.FullName))
Assert-Step "start menu shortcut removed" (-not (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Aurelia Download Manager\Aurelia Download Manager.lnk"))
Assert-Step "desktop shortcut removed" (-not (Test-Path (Join-Path $desktop "Aurelia Download Manager.lnk")))
Assert-Step "autostart Run value removed" ($null -eq (Get-ItemProperty -Path $AutostartKey -Name $AutostartValue -ErrorAction SilentlyContinue))
# Silent uninstall keeps user data because no interactive retention choice was made.
Assert-Step "browser capture files preserved by default" (Test-Path $BrowserData)
Assert-Step "saved queue preserved by default" (Test-Path (Join-Path $UserData "queue.json"))
Assert-Step "settings registry preserved by default" (Test-Path $SettingsKey)

# Only the paths this script created are removed, which the guard above proved
# were absent beforehand.
Write-Host "`n[4] cleanup of seeded data"
Remove-Item $UserData -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $env:LOCALAPPDATA "Aurelia") -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path $SettingsKey -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $Sandbox -Recurse -Force -ErrorAction SilentlyContinue

if ($Failed) { Write-Host "`nRESULT: FAILURES PRESENT"; exit 1 }
Write-Host "`nRESULT: all end-to-end checks passed"
exit 0
