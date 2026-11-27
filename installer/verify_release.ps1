param(
    [string]$Setup = "",
    [switch]$AllowExistingUserData
)

# Deep verification of a built installer, beyond install/uninstall mechanics.
#
# test_install_uninstall.ps1 proves the wizard logic. This one proves the thing
# that actually shipped works: the installed binaries are valid PE images, the
# bundled FFmpeg runs, the GUI process starts from the install directory, and
# the setup executable carries the expected version metadata.
#
# The uninstaller's data paths are fixed to the current user profile. Real data
# there is refused by default; -AllowExistingUserData backs it up and restores
# it afterwards.

$ErrorActionPreference = "Stop"
if (-not $Setup -or -not (Test-Path $Setup)) { throw "pass -Setup <path to AureliaDownloadManager_Setup.exe>" }

. (Join-Path $PSScriptRoot "TestUserData.ps1")
Assert-AureliaUserDataSafe -AllowExistingUserData:$AllowExistingUserData

$Sandbox = Join-Path $env:TEMP ("AureliaVerify-" + [guid]::NewGuid().ToString("N"))
$Target = Join-Path $Sandbox "app"
$UserData = (Get-AureliaUserDataPaths).Queue
$BrowserData = (Get-AureliaUserDataPaths).Extension
$LocalAureliaDirectory = Split-Path -Parent $BrowserData
$LocalAureliaDirectoryExisted = Test-Path $LocalAureliaDirectory
$SettingsKey = "HKCU:\Software\AditSoft Technologies Ltd.\Aurelia Download Manager"

$Failed = $false
function Assert-Step($label, $condition) {
    if ($condition) { Write-Host "  PASS  $label" }
    else { Write-Host "  FAIL  $label"; $script:Failed = $true }
}

function Get-PeInfo([string]$path) {
    $bytes = [System.IO.File]::ReadAllBytes($path)
    if ($bytes.Length -lt 0x40 -or $bytes[0] -ne 0x4D -or $bytes[1] -ne 0x5A) { return $null }
    $peOffset = [BitConverter]::ToInt32($bytes, 0x3C)
    if ($peOffset -le 0 -or $peOffset + 4 -ge $bytes.Length) { return $null }
    if ([BitConverter]::ToUInt32($bytes, $peOffset) -ne 0x00004550) { return $null }
    $machine = [BitConverter]::ToUInt16($bytes, $peOffset + 4)
    $magic = [BitConverter]::ToUInt16($bytes, $peOffset + 24)
    $subsystem = [BitConverter]::ToUInt16($bytes, $peOffset + 24 + 68)
    [pscustomobject]@{
        Machine   = $machine   # 0x8664 = x64
        Magic     = $magic     # 0x20B = PE32+
        Subsystem = $subsystem # 2 = GUI, 3 = console
    }
}

New-Item $Sandbox -ItemType Directory -Force | Out-Null
# Back up before seeding, otherwise the backup would capture the empty
# placeholders created below instead of the real data.
$restoreUserData = Backup-AureliaUserData (Join-Path $Sandbox "userdata-backup")

New-Item $UserData -ItemType Directory -Force | Out-Null
Set-Content -Path (Join-Path $UserData "queue.json") -Value "[]"
New-Item -Path $SettingsKey -Force | Out-Null
Set-ItemProperty -Path $SettingsKey -Name "marker" -Value "verify"
New-Item $BrowserData -ItemType Directory -Force | Out-Null
# The launched app is a real build and will write real settings. Point it at the
# sandbox so a verification run leaves nothing behind in the user profile.
$env:DOWNLOAD_MANAGER_QUEUE_PATH = Join-Path $Sandbox "profile\queue.json"
$env:DOWNLOAD_MANAGER_COOKIE_JAR = Join-Path $Sandbox "profile\cookies.sqlite"
$env:DOWNLOAD_MANAGER_DIR = Join-Path $Sandbox "profile\downloads"
Write-Host "sandbox: $Sandbox"

try {
    Write-Host "`n[1] setup executable metadata"
    # The PE version resource is the semantic version padded to four parts. It is
    # derived from the setup file name so the check stays correct on every
    # release; a hardcoded literal silently verifies the wrong build.
    $SetupName = Split-Path -Leaf $Setup
    if ($SetupName -ne "AureliaDownloadManager_Setup.exe") {
        throw "Unexpected setup file name: $SetupName"
    }
    $projectMetadata = Get-Content (Join-Path $PSScriptRoot "..\\pyproject.toml") -Raw
    if ($projectMetadata -notmatch '(?m)^version\s*=\s*"(\d+\.\d+\.\d+)"') {
        throw "Could not determine package version from pyproject.toml"
    }
    $expectedFileVersion = $Matches[1]
    $expectedProductVersion = $expectedFileVersion + '.0'
    Write-Host "        expecting file version $expectedFileVersion and product version $expectedProductVersion"
    $info = (Get-Item $Setup).VersionInfo
    # PowerShell pads these fixed-width fields with trailing spaces.
    $productName = $info.ProductName.Trim()
    $companyName = $info.CompanyName.Trim()
    $productVersion = $info.ProductVersion.Trim()
    $fileVersion = $info.FileVersion.Trim()
    Assert-Step "product name is 'Aurelia Download Manager' (got '$productName')" ($productName -eq "Aurelia Download Manager")
    Assert-Step "company is 'AditSoft Technologies Ltd' (got '$companyName')" ($companyName -eq "AditSoft Technologies Ltd")
    Assert-Step "product version is $expectedProductVersion (got '$productVersion')" ($productVersion -eq $expectedProductVersion)
    Assert-Step "file version is $expectedFileVersion (got '$fileVersion')" ($fileVersion -eq $expectedFileVersion)

    Write-Host "`n[2] silent install"
    $proc = Start-Process -FilePath $Setup -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL",
        "/DIR=$Target", "/LOG=$Sandbox\install.log"
    ) -Wait -PassThru
    Assert-Step "installer exit code 0 (got $($proc.ExitCode))" ($proc.ExitCode -eq 0)

    Write-Host "`n[3] installed binaries are valid 64-bit PE images"
    foreach ($name in @("AureliaDownloadManager.exe", "AureliaBrowserService.exe", "AureliaBrowserSetup.exe", "bin\\ffmpeg.exe")) {
        $path = Join-Path $Target $name
        $pe = if (Test-Path $path) { Get-PeInfo $path } else { $null }
        Assert-Step "$name is a PE image" ($null -ne $pe)
        if ($pe) {
            Assert-Step "$name is x64" ($pe.Machine -eq 0x8664)
            Assert-Step "$name is PE32+ (got 0x$('{0:X}' -f $pe.Magic))" ($pe.Magic -eq 0x20B)
        }
    }
    # The main app and setup helper are built --windowed, so subsystem 2.
    $aurelia = Get-PeInfo (Join-Path $Target "AureliaDownloadManager.exe")
    Assert-Step "AureliaDownloadManager.exe is a GUI subsystem app (got $($aurelia.Subsystem))" ($aurelia.Subsystem -eq 2)
    # The browser service is a console app, it is launched by the shell not the user.
    $service = Get-PeInfo (Join-Path $Target "AureliaBrowserService.exe")
    Assert-Step "AureliaBrowserService.exe is a console app (got $($service.Subsystem))" ($service.Subsystem -eq 3)

    Write-Host "`n[4] bundled FFmpeg actually runs"
    $ffmpegOut = & (Join-Path $Target "bin\\ffmpeg.exe") -hide_banner -version 2>&1 | Out-String
    Assert-Step "ffmpeg reports a version (got '$($ffmpegOut.Split("`n")[0].Trim())')" ($ffmpegOut -match "^ffmpeg version")

    Write-Host "`n[5] browser extension assets"
    $manifest = Join-Path $Target "browser_extension\manifest.json"
    Assert-Step "manifest.json present" (Test-Path $manifest)
    if (Test-Path $manifest) {
        $parsed = $null
        try { $parsed = Get-Content $manifest -Raw | ConvertFrom-Json } catch { }
        Assert-Step "manifest.json parses and declares a version" ($null -ne $parsed -and $null -ne $parsed.version)
        Assert-Step "manifest.json declares manifest_version 3" ($parsed.manifest_version -eq 3)
    }

    Write-Host "`n[6] installed app starts and shows a window"
    # PyInstaller onefile runs a small bootloader parent that extracts the bundle
    # and then spawns the real child process, so poll every Aurelia process rather
    # than trusting the one that was started. A cold start extracts ~100 MB, and
    # the splash screen carries its own window, so wait specifically for the main
    # window instead of accepting the first handle that appears.
    Start-Process -FilePath (Join-Path $Target "AureliaDownloadManager.exe") | Out-Null
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $splashSeen = $false
    $mainWindow = $null
    while ($sw.Elapsed.TotalSeconds -lt 180) {
        Start-Sleep -Seconds 3
        $procs = @(Get-Process -Name "AureliaDownloadManager" -ErrorAction SilentlyContinue)
        if (-not $splashSeen -and @($procs | Where-Object { $_.MainWindowHandle -ne 0 }).Count -gt 0) {
            $splashSeen = $true
            Write-Host "        splash window appeared at $([int]$sw.Elapsed.TotalSeconds)s"
        }
        $mainWindow = $procs |
            Where-Object { $_.MainWindowTitle -like "Aurelia Download Manager*" } |
            Select-Object -First 1
        if ($mainWindow) { break }
    }
    Assert-Step "splash screen appeared" $splashSeen
    Assert-Step "main window titled 'Aurelia Download Manager ...' appeared within 180s" ($null -ne $mainWindow)
    if ($mainWindow) {
        Write-Host "        window '$($mainWindow.MainWindowTitle)' after $([int]$sw.Elapsed.TotalSeconds)s"
    }

    Write-Host "`n[7] uninstall"
    $uninstaller = Get-ChildItem $Target -Filter "unins*.exe" -ErrorAction SilentlyContinue
    Assert-Step "uninstaller present" ($null -ne $uninstaller)
    $uproc = Start-Process -FilePath $uninstaller.FullName -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=$Sandbox\uninstall.log"
    ) -Wait -PassThru
    Assert-Step "uninstaller exit code 0 (got $($uproc.ExitCode))" ($uproc.ExitCode -eq 0)
    Assert-Step "AureliaDownloadManager.exe removed" (-not (Test-Path (Join-Path $Target "AureliaDownloadManager.exe")))
    Assert-Step "uninstaller removed itself" (-not (Test-Path $uninstaller.FullName))
    Assert-Step "app directory removed" (-not (Test-Path $Target))
    Assert-Step "saved queue preserved by default" (Test-Path (Join-Path $UserData "queue.json"))
}
finally {
    Get-Process -Name "AureliaDownloadManager" -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Seconds 2
    Remove-Item $UserData -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item $BrowserData -Recurse -Force -ErrorAction SilentlyContinue
    if (-not $LocalAureliaDirectoryExisted -and (Test-Path $LocalAureliaDirectory)) {
        $remainingItems = @(
            Get-ChildItem -LiteralPath $LocalAureliaDirectory -Force -ErrorAction SilentlyContinue
        )
        if ($remainingItems.Count -eq 0) {
            Remove-Item -LiteralPath $LocalAureliaDirectory -Force -ErrorAction SilentlyContinue
        }
    }
    Remove-Item -Path $SettingsKey -Recurse -Force -ErrorAction SilentlyContinue
    # Put the user's own data back before the staging directory is discarded.
    if ($restoreUserData) {
        & $restoreUserData (Join-Path $Sandbox "userdata-backup")
    }
    Remove-Item $Sandbox -Recurse -Force -ErrorAction SilentlyContinue
}

if ($Failed) { Write-Host "`nRESULT: FAILURES PRESENT"; exit 1 }
Write-Host "`nRESULT: release verification passed"
exit 0
