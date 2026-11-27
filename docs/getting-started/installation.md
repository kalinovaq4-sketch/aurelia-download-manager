# Installation

## Requirements

- Python 3.10 or later
- Windows 10/11, macOS 11+, or Linux (glibc 2.28+)
- FFmpeg (bundled with installer, auto-downloaded via `imageio-ffmpeg` for pip installs)

## Installation Methods

### From PyPI (Recommended)

```bash
pip install download-manager
```

This installs:
- Core download manager
- PySide6 GUI
- yt-dlp with curl-cffi for media extraction
- FFmpeg via imageio-ffmpeg

### Windows Installer

Download `AureliaDownloadManager_Setup.exe` from [GitHub Releases](https://github.com/aditsoft/aurelia-download-manager/releases).

The installer includes:
- Standalone executables (no Python required)
- Browser extension files
- FFmpeg binary
- Auto-start service integration

### From Source

```bash
git clone https://github.com/aditsoft/aurelia-download-manager
cd aurelia-download-manager
pip install -e ".[dev]"
```

The `dev` extra includes:
- `ruff` (linting/formatting)
- `mypy` (type checking)
- `pytest` (testing)
- `pre-commit` (git hooks)

### Development Setup

```bash
# Install pre-commit hooks
pre-commit install

# Run tests
pytest tests/ -v

# Run linting
ruff check .

# Run type checking
mypy download_manager
```

## Verifying Installation

```bash
# Check version
download-manager --version

# Launch GUI
download-manager-gui

# Test CLI
download-manager download "https://example.com/file.zip"
```

## Troubleshooting

### PySide6 Issues on Linux

```bash
# Ubuntu/Debian
sudo apt install python3-pyside6.qt6

# Fedora
sudo dnf install pyside6

# Arch
sudo pacman -S pyside6
```

### FFmpeg Not Found

FFmpeg is bundled with the installer. For pip installs, `imageio-ffmpeg` downloads it automatically on first use.

To use system FFmpeg:
```bash
export IMAGEIO_FFMPEG_EXE=/usr/bin/ffmpeg
```

### Permission Errors on Windows

Run PowerShell as Administrator for installer, or install to user directory:
```bash
pip install --user download-manager
```