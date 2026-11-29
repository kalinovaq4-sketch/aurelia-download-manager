param(
    [string]$Version = "",
    [string]$BuildDirectory = "",
    [string]$OutputDirectory = "",
    [string]$SignCertificate = "",
    # Defaults to the environment so CI can set a secret without it appearing in
    # the command line or in shell history.
    [string]$SignPassword = $env:DOWNLOAD_MANAGER_SIGN_PASSWORD,
    [string]$SignTimestampUrl = ""
)

$ErrorActionPreference = "Stop"

# pip and PyInstaller write progress and warnings to stderr even when they
# succeed. Under ErrorActionPreference "Stop" PowerShell turns that stderr into
# a terminating NativeCommandError, so a healthy build would abort mid-way with
# a misleading "failure". The exit code is the only trustworthy signal, so run
# every native tool through a helper that tolerates stderr and checks $LASTEXITCODE.
function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [Parameter(Mandatory = $true)][string]$FailureMessage
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $FilePath @Arguments
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    if ($code -ne 0) {
        throw "$FailureMessage (exit code $code)"
    }
}

function Invoke-NativeCapture {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [Parameter(Mandatory = $true)][string]$FailureMessage
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & $FilePath @Arguments
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    if ($code -ne 0) {
        throw "$FailureMessage (exit code $code)"
    }
    return $output
}

$Root = Split-Path -Parent $PSScriptRoot
$Icon = Join-Path $Root "Aurelia.ico"
$Assets = Join-Path $Root "download_manager\assets"
$AppEntry = Join-Path $PSScriptRoot "aurelia_entry.py"
$BrowserServiceEntry = Join-Path $PSScriptRoot "browser_service_entry.py"
$BrowserSetupEntry = Join-Path $PSScriptRoot "browser_setup_entry.py"
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = (Get-Command python -ErrorAction Stop).Source
}
# Ensure the chosen interpreter can run pip; fall back to system python otherwise.
$prevEAP = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$null = & $Python -m pip --version 2>$null
$ErrorActionPreference = $prevEAP
if ($LASTEXITCODE -ne 0) {
    $Python = (Get-Command python -ErrorAction Stop).Source
}
if ([string]::IsNullOrWhiteSpace($BuildDirectory)) {
    $BuildDirectory = $env:TEMP
}
$BuildDirectory = [System.IO.Path]::GetFullPath($BuildDirectory)
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $Root "dist"
}
$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
$BuildRoot = Join-Path $BuildDirectory ("AureliaBuild-" + [guid]::NewGuid().ToString("N"))
# The onedir payload is emitted to the repository-root dist\ so it persists for
# verification (dist\AureliaDownloadManager\_internal\...). Only the transient
# work/spec/config trees live under $BuildRoot and are cleaned up in finally.
$Payload = Join-Path $Root "dist\AureliaDownloadManager"
$PyInstallerConfigPath = Join-Path $BuildRoot "pyinstaller-config"
$PyInstallerSpecPath = Join-Path $BuildRoot "spec"
$PyInstallerWorkPath = Join-Path $BuildRoot "work"
$PyInstallerDistPath = Join-Path $Root "dist"
$PreviousTemp = $env:TEMP
$PreviousTmp = $env:TMP
$PreviousPyInstallerConfig = $env:PYINSTALLER_CONFIG_DIR
$PreviousQtPlatform = $env:QT_QPA_PLATFORM
$PyInstallerCommon = @(
    "--noconfirm",
    "--clean",
    "--icon",
    $Icon,
    "--specpath",
    $PyInstallerSpecPath,
    "--workpath",
    $PyInstallerWorkPath,
    "--distpath",
    $PyInstallerDistPath
)

Push-Location $Root
try {
    New-Item $BuildRoot -ItemType Directory -Force | Out-Null
    New-Item $OutputDirectory -ItemType Directory -Force | Out-Null
    $env:TEMP = $BuildRoot
    $env:TMP = $BuildRoot
    $env:PYINSTALLER_CONFIG_DIR = $PyInstallerConfigPath
    Invoke-Native $Python @("-m", "pip", "install", ".") "Failed to install the project and its dependencies."

    $PackageVersion = Invoke-NativeCapture $Python @("-c", "from importlib.metadata import version; print(version('aurelia-download-manager'))") "Could not read the installed Aurelia package version."
    $PackageVersion = ($PackageVersion | Select-Object -Last 1)
    if ([string]::IsNullOrWhiteSpace($PackageVersion)) {
        throw "Could not read the installed download-manager package version."
    }
    if ([string]::IsNullOrWhiteSpace($Version)) {
        $Version = $PackageVersion
    }
    elseif ($Version -ne $PackageVersion) {
        throw "Installer version $Version does not match package version $PackageVersion."
    }
    if (-not (Test-Path $Icon)) {
        throw "Aurelia icon was not found at $Icon."
    }

    Invoke-Native $Python @("-m", "pip", "install", "pyinstaller") "Failed to install PyInstaller."
    New-Item $Payload -ItemType Directory -Force | Out-Null

    $pyinstallerArgs = @("-m", "PyInstaller") + $PyInstallerCommon
    Invoke-Native $Python ($pyinstallerArgs + @("--onedir", "--windowed", "--name", "AureliaDownloadManager", "--hidden-import", "download_manager.ui", "--add-data", "$($Assets);download_manager/assets", "--add-data", "$($Root)\download_manager\ui\styles.qss;download_manager/ui", "--add-data", "$($Icon);.", "--add-data", "$($Root)\LICENSE.txt;.", "--add-data", "$($Root)\THIRD_PARTY_NOTICES.txt;.", "--collect-data", "download_manager.i18n", $AppEntry)) "Failed to build AureliaDownloadManager."
    New-Item $Payload -ItemType Directory -Force | Out-Null
    Invoke-Native $Python ($pyinstallerArgs + @("--onefile", "--name", "AureliaBrowserService", $BrowserServiceEntry)) "Failed to build AureliaBrowserService.exe."
    Invoke-Native $Python ($pyinstallerArgs + @("--onefile", "--windowed", "--name", "AureliaBrowserSetup", $BrowserSetupEntry)) "Failed to build AureliaBrowserSetup.exe."

    Copy-Item (Join-Path $PyInstallerDistPath "AureliaBrowserService.exe") $Payload
    Copy-Item (Join-Path $PyInstallerDistPath "AureliaBrowserSetup.exe") $Payload
    Copy-Item "browser_extension" (Join-Path $Payload "browser_extension") -Recurse -Force

    $ffmpeg = Invoke-NativeCapture $Python @("-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())") "Could not locate the bundled FFmpeg executable."
    $ffmpeg = ($ffmpeg | Select-Object -Last 1)
    if (-not (Test-Path $ffmpeg)) {
        throw "Could not locate the bundled FFmpeg executable."
    }
    $binDirectory = Join-Path $Payload "bin"
    New-Item $binDirectory -ItemType Directory -Force | Out-Null
    Copy-Item $ffmpeg (Join-Path $binDirectory "ffmpeg.exe") -Force

    $isccCandidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    )
    $iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) {
        throw "Inno Setup 6 was not found. Install it, then run installer\build.ps1 again."
    }

    # Render the branded wizard bitmaps from the app's own SVG. Checked-in
    # artwork would drift from the icon, so it is generated every build.
    $WizardImageDirectory = Join-Path $BuildRoot "wizard"
    $env:QT_QPA_PLATFORM = "offscreen"
    Invoke-Native $Python @("installer\make_wizard_images.py", $WizardImageDirectory) "Failed to render the Inno Setup wizard images."
    $wizardImage = Join-Path $WizardImageDirectory "wizard.bmp"
    $wizardSmallImage = Join-Path $WizardImageDirectory "wizard_small.bmp"
    foreach ($image in @($wizardImage, $wizardSmallImage)) {
        if (-not (Test-Path $image)) {
            throw "The wizard image was not produced at $image"
        }
    }

    # Replace whatever version the template currently defines rather than a
    # hardcoded literal, so editing setup.iss cannot silently ship a stale
    # version number. Fail loudly if the directive is missing entirely.
    $issPath = "setup.iss"
    $iss = Get-Content $issPath -Raw
    $pattern = '(?m)^#define\s+MyAppVersion\s+"[^"]*"'
    if ($iss -notmatch $pattern) {
        throw "Could not find the '#define MyAppVersion' directive in $issPath"
    }
    $generated = $iss -replace $pattern, "#define MyAppVersion `"$Version`""

    $versionParts = $Version.Split(".")
    while ($versionParts.Count -lt 4) { $versionParts += "0" }
    $versionInfo = ($versionParts[0..3]) -join "."
    $generated = $generated -replace '(?m)^VersionInfoVersion=.*$', "VersionInfoVersion=$versionInfo"
    $generated = $generated -replace '(?m)^VersionInfoProductVersion=.*$', "VersionInfoProductVersion=$versionInfo"

    $outputPattern = '(?m)^OutputDir=.*$'
    if ($generated -notmatch $outputPattern) {
        throw "Could not find the 'OutputDir' directive in $issPath"
    }
    $generated = $generated -replace $outputPattern, "OutputDir=$OutputDirectory"

    # Code signing is opt-in and off by default.
    #
    # A self-signed certificate does NOT clear SmartScreen for end users: Windows
    # only trusts certificates that chain to a root already in its own store, so a
    # made-up cert just swaps one warning for a more confusing one, and clearing it
    # requires every user to install your cert into Trusted Publishers by hand.
    # Only a certificate from a CA Microsoft trusts (DigiCert, Sectigo, GlobalSign,
    # SSL.com) actually removes the warning.
    #
    # Pass -SignCertificate with a CA-issued .pfx to sign for real. The password is
    # interpolated into the generated .iss in the build directory; that file is
    # deleted in the finally block below, but prefer passing it via the environment
    # on a shared build machine.
    if ($SignCertificate) {
        if (-not (Test-Path $SignCertificate)) {
            throw "Signing certificate not found: $SignCertificate"
        }
        # /fd is mandatory: signtool refuses to sign without a file digest
        # algorithm, and /td only sets the timestamp digest, not the file one.
        $signTool = "signtool sign /fd sha256 /a /f `"$SignCertificate`""
        if ($SignPassword) { $signTool += " /p `"$SignPassword`"" }
        if ($SignTimestampUrl) { $signTool += " /tr $SignTimestampUrl /td sha256" }
        $generated = $generated -replace $outputPattern, "OutputDir=$OutputDirectory`r`nSignTool=$signTool"
        Write-Host "Installer will be signed with: $SignCertificate"
    }
    $generated = $generated.Replace('OutputDir=installer\dist', "OutputDir=$OutputDirectory")
    $generated = $generated.Replace('LicenseFile=LICENSE.txt', "LicenseFile=$Root\LICENSE.txt")
    $generated = $generated.Replace('SetupIconFile=Aurelia.ico', "SetupIconFile=$Icon")
    $generated = $generated.Replace('WizardImageFile=installer\wizard.bmp', "WizardImageFile=$wizardImage")
    $generated = $generated.Replace('WizardSmallImageFile=installer\wizard_small.bmp', "WizardSmallImageFile=$wizardSmallImage")
    $generated = $generated.Replace('Source: "dist\AureliaDownloadManager\*"', "Source: `"$Payload\*`"")
    $generated = $generated.Replace('Source: "LICENSE.txt"', "Source: `"$Root\LICENSE.txt`"")
    $generated = $generated.Replace('Source: "THIRD_PARTY_NOTICES.txt"', "Source: `"$Root\THIRD_PARTY_NOTICES.txt`"")
    $generatedPath = Join-Path $BuildRoot "Aurelia.generated.iss"
    Set-Content -Path $generatedPath -Value $generated
    Invoke-Native $iscc @($generatedPath) "Inno Setup failed to create the installer."
    $installerPath = Join-Path $OutputDirectory "AureliaDownloadManager_Setup.exe"
    if (-not (Test-Path $installerPath)) {
        throw "Inno Setup reported success but $installerPath was not produced."
    }

    # Emit a sha256sum-compatible manifest next to the installer. A release that
    # ships an empty checksum file is worse than one that ships none, so the hash
    # is validated before anything is written and a bad one aborts the build.
    $hash = (Get-FileHash -Path $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -notmatch '^[0-9a-f]{64}$') {
        throw "Could not compute a valid SHA-256 for $installerPath (got '$hash')."
    }
    $checksumPath = Join-Path $OutputDirectory "SHA256SUMS.txt"
    Set-Content -Path $checksumPath -Encoding ascii -Value "$hash  $(Split-Path -Leaf $installerPath)"
    Write-Host "Checksum written: $checksumPath"

    Write-Host "Installer created: $installerPath ($([math]::Round((Get-Item $installerPath).Length / 1MB, 1)) MB)"
}
finally {
    Pop-Location
    $env:TEMP = $PreviousTemp
    $env:TMP = $PreviousTmp
    $env:PYINSTALLER_CONFIG_DIR = $PreviousPyInstallerConfig
    $env:QT_QPA_PLATFORM = $PreviousQtPlatform
    # Cleanup must never mask the real failure. A half-written build tree can
    # still be held open by the antivirus scanner, and that is not a build error.
    try {
        if (Test-Path $BuildRoot) {
            Remove-Item $BuildRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    catch {
        Write-Warning "Could not fully clean up $BuildRoot : $_"
    }
}
