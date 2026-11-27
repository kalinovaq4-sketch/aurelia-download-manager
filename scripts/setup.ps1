#Requires -Version 5.1
<#
.SYNOPSIS
    Quick setup script for Aurelia Download Manager development environment
.DESCRIPTION
    Installs dependencies, sets up virtual environment, and prepares the development environment
.PARAMETER SkipTests
    Skip running tests after setup
.PARAMETER SkipPreCommit
    Skip pre-commit hooks installation
.PARAMETER CreateShortcut
    Create a desktop shortcut for the GUI
.PARAMETER PythonPath
    Path to Python executable (defaults to python from PATH)
#>

param(
    [switch]$SkipTests,
    [switch]$SkipPreCommit,
    [switch]$CreateShortcut,
    [string]$PythonPath = "python"
)

$ErrorActionPreference = "Stop"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Aurelia Download Manager - Quick Setup" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# Check Python version
Write-Host "[1/7] Checking Python installation..." -ForegroundColor Yellow
try {
    $pythonVersion = & $PythonPath --version 2>&1
    Write-Host "Found: $pythonVersion" -ForegroundColor Green
    
    # Check if version is 3.9+
    $versionMatch = $pythonVersion -match "Python (\d+)\.(\d+)"
    if ($versionMatch) {
        $major = [int]$Matches[1]
        $minor = [int]$Matches[2]
        if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 9)) {
            Write-Host "Error: Python 3.9 or higher is required" -ForegroundColor Red
            exit 1
        }
    }
}
catch {
    Write-Host "Error: Python not found. Please install Python 3.9+ from https://python.org" -ForegroundColor Red
    exit 1
}

# Create virtual environment
Write-Host "`n[2/7] Creating virtual environment..." -ForegroundColor Yellow
if (Test-Path ".venv") {
    Write-Host "Virtual environment already exists, skipping..." -ForegroundColor Gray
}
else {
    & $PythonPath -m venv .venv
    Write-Host "Virtual environment created" -ForegroundColor Green
}

# Activate virtual environment
Write-Host "`n[3/7] Activating virtual environment..." -ForegroundColor Yellow
$venvPython = ".\.venv\Scripts\python.exe"
$venvPip = ".\.venv\Scripts\pip.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Error: Virtual environment activation failed" -ForegroundColor Red
    exit 1
}
Write-Host "Virtual environment activated" -ForegroundColor Green

# Upgrade pip
Write-Host "`n[4/7] Upgrading pip..." -ForegroundColor Yellow
& $venvPython -m pip install --upgrade pip wheel setuptools | Out-Null
Write-Host "pip upgraded" -ForegroundColor Green

# Install dependencies
Write-Host "`n[5/7] Installing dependencies..." -ForegroundColor Yellow
Write-Host "This may take several minutes..." -ForegroundColor Gray
& $venvPip install -e ".[dev]"
Write-Host "Dependencies installed" -ForegroundColor Green

# Install pre-commit hooks
if (-not $SkipPreCommit) {
    Write-Host "`n[6/7] Installing pre-commit hooks..." -ForegroundColor Yellow
    try {
        & $venvPython -m pre_commit install 2>&1 | Out-Null
        Write-Host "Pre-commit hooks installed" -ForegroundColor Green
    }
    catch {
        Write-Host "Warning: Failed to install pre-commit hooks" -ForegroundColor Yellow
    }
}
else {
    Write-Host "`n[6/7] Skipping pre-commit hooks..." -ForegroundColor Gray
}

# Run tests
if (-not $SkipTests) {
    Write-Host "`n[7/7] Running tests..." -ForegroundColor Yellow
    Write-Host "This may take a while..." -ForegroundColor Gray
    try {
        & $venvPython -m pytest tests/ -v --tb=short -x
        Write-Host "`nAll tests passed!" -ForegroundColor Green
    }
    catch {
        Write-Host "`nSome tests failed. You can run them later with: pytest tests/" -ForegroundColor Yellow
    }
}
else {
    Write-Host "`n[7/7] Skipping tests..." -ForegroundColor Gray
}

# Create desktop shortcut
if ($CreateShortcut) {
    Write-Host "`nCreating desktop shortcut..." -ForegroundColor Yellow
    $WScriptShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WScriptShell.CreateShortcut("$env:USERPROFILE\Desktop\Aurelia Download Manager.lnk")
    $Shortcut.TargetPath = "$PWD\.venv\Scripts\pythonw.exe"
    $Shortcut.Arguments = "-m download_manager.__main__"
    $Shortcut.WorkingDirectory = "$PWD"
    $Shortcut.IconLocation = "$PWD\Aurelia.ico"
    $Shortcut.Description = "Aurelia Download Manager"
    $Shortcut.Save()
    Write-Host "Desktop shortcut created" -ForegroundColor Green
}

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "Setup Complete!" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "To start Aurelia:" -ForegroundColor White
Write-Host "  .\.venv\Scripts\activate" -ForegroundColor Gray
Write-Host "  download-manager-gui" -ForegroundColor Gray
Write-Host ""
Write-Host "Or run directly:" -ForegroundColor White
Write-Host "  .\.venv\Scripts\python -m download_manager" -ForegroundColor Gray
Write-Host ""
Write-Host "For more information, see SETUP_GUIDE.md" -ForegroundColor White
Write-Host ""