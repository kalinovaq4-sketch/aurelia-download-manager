<#
.SYNOPSIS
    Helpers for the installer verification scripts.

.DESCRIPTION
    The uninstaller deletes the capture extension folder, the saved queue and
    the settings registry key, so both verification scripts have to seed those
    paths before an uninstall has anything to clean. On a machine that has
    actually run Aurelia they already exist and hold real data, and the default
    behaviour is to refuse rather than delete it.

    -AllowExistingUserData makes the scripts back those paths up first and put
    them back afterwards, so a release check can run on a working machine.
#>

function Get-AureliaUserDataPaths {
    [pscustomobject]@{
        Queue     = Join-Path $env:USERPROFILE ".download_manager"
        Extension = Join-Path $env:LOCALAPPDATA "Aurelia\browser_extension"
        Settings  = "HKCU:\Software\AditSoft Technologies Ltd.\Aurelia Download Manager"
    }
}

function Backup-AureliaUserData {
    <#
    .SYNOPSIS
        Move existing Aurelia user data aside so a check can run safely.
    .OUTPUTS
        A restore scriptblock, or $null when there was nothing to preserve.
    #>
    param(
        [string]$StagingDirectory
    )

    $paths = Get-AureliaUserDataPaths
    $created = [System.Collections.Generic.List[string]]::new()

    New-Item $StagingDirectory -ItemType Directory -Force | Out-Null

    foreach ($name in @("Settings", "Queue", "Extension")) {
        $source = $paths.$name
        if (-not (Test-Path $source)) { continue }

        Write-Host "  backing up existing $name : $source"
        $backup = Join-Path $StagingDirectory $name
        if ($name -eq "Settings") {
            # reg.exe is the only way to back up a registry subtree in PowerShell.
            $regKey = $source.Replace('HKCU:\', 'HKEY_CURRENT_USER\')
            $settingsBackup = Join-Path $StagingDirectory "settings.reg"
            $exportOutput = & reg.exe export $regKey $settingsBackup /y 2>&1
            $exportExitCode = $LASTEXITCODE
            if ($exportExitCode -ne 0 -or -not (Test-Path $settingsBackup)) {
                $details = $exportOutput -join " "
                throw "Could not back up Aurelia settings from '$regKey' (exit code $exportExitCode): $details"
            }
            Remove-Item -LiteralPath $source -Recurse -Force -ErrorAction SilentlyContinue
        }
        else {
            Move-Item -LiteralPath $source -Destination $backup -Force
        }
        $created.Add($name)
    }

    if ($created.Count -eq 0) {
        Remove-Item $StagingDirectory -Recurse -Force -ErrorAction SilentlyContinue
        return $null
    }

    return {
        param($Staging)
        $paths = Get-AureliaUserDataPaths
        foreach ($name in @("Queue", "Extension", "Settings")) {
            $target = $paths.$name
            if (Test-Path $target) {
                Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction SilentlyContinue
            }
            if ($name -eq "Settings") {
                $reg = Join-Path $Staging "settings.reg"
                if (Test-Path $reg) {
                    & reg.exe import $reg | Out-Null
                }
                continue
            }
            $backup = Join-Path $Staging $name
            if (Test-Path $backup) {
                $parent = Split-Path -Parent $target
                if ($parent) { New-Item $parent -ItemType Directory -Force | Out-Null }
                Move-Item -LiteralPath $backup -Destination $target -Force
            }
        }
        Remove-Item $Staging -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Assert-AureliaUserDataSafe {
    <#
    .SYNOPSIS
        Refuse to run when real Aurelia data is present and no backup was asked for.
    #>
    param(
        [switch]$AllowExistingUserData
    )

    if ($AllowExistingUserData) { return }

    foreach ($name in @("Queue", "Extension", "Settings")) {
        $existing = (Get-AureliaUserDataPaths).$name
        if (Test-Path $existing) {
            throw "Refusing to run: $existing already exists and holds real Aurelia data. Re-run with -AllowExistingUserData to back it up and restore it afterwards, or use a throwaway Windows account."
        }
    }
}
