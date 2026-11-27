# Building

## Building from Source

### Prerequisites

- Python 3.10+
- `build` package: `pip install build`
- Windows: Visual Studio Build Tools (for PyInstaller)
- Linux: `patchelf` (for PyInstaller)
- macOS: Xcode Command Line Tools

### Build Package (sdist + wheel)

```bash
# Clean previous builds
rm -rf dist/ build/ *.egg-info

# Build
python -m build

# Output in dist/
# download_manager-0.2.0.tar.gz
# download_manager-0.2.0-py3-none-any.whl
```

### Verify Build

```bash
# Check package contents
tar -tzf dist/download_manager-0.2.0.tar.gz

# Check wheel
unzip -l dist/download_manager-0.2.0-py3-none-any.whl

# Validate with twine
twine check dist/*
```

## Windows Installer

### Prerequisites

- Inno Setup 6 (https://jrsoftware.org/isinfo.php)
- PyInstaller: `pip install pyinstaller`
- ImageIO FFmpeg: `pip install imageio-ffmpeg`

### Build Process

```bash
cd installer
.\build.ps1 -Version 0.2.0
```

### Build Script Details

The `build.ps1` script:

1. Installs package in editable mode
2. Builds three executables with PyInstaller:
  - `AureliaDownloadManager.exe` (GUI, windowed, onedir)
   - `AureliaBrowserService.exe` (console)
   - `AureliaBrowserSetup.exe` (windowed)
3. Copies browser extension folder
4. Copies FFmpeg binary
5. Generates Inno Setup script with version
6. Compiles installer with ISCC

### Output

- `installer/dist/AureliaDownloadManager_Setup.exe`

### Customizing Installer

Edit `setup.iss`:

```iss
#define MyAppVersion "0.2.0"
#define MyAppExeName "AureliaDownloadManager.exe"

[Setup]
AppId={{AditSoft-Aurelia-Download-Manager}}
DefaultDirName={autopf}\Aurelia Download Manager
```

## PyInstaller Details

### Spec Files (Auto-generated)

```bash
# GUI
pyinstaller --noconfirm --clean --onefile --windowed \
  --name Aurelia \
  --add-data "download_manager/assets;download_manager/assets" \
  download_manager/__main__.py

# Browser Service
pyinstaller --noconfirm --clean --onefile \
  --name AureliaBrowserService \
  installer/browser_service_entry.py

# Browser Setup
pyinstaller --noconfirm --clean --onefile --windowed \
  --name AureliaBrowserSetup \
  installer/browser_setup_entry.py
```

### Hidden Imports

PyInstaller auto-detects most imports. Add to spec if needed:

```python
# In .spec file
hiddenimports = (
    [
        "yt_dlp",
        "curl_cffi",
        "PySide6.QtCore",
        "PySide6.QtWidgets",
        "imageio_ffmpeg",
    ],
)
```

### Data Files

```python
# In .spec file
datas = (
    [
        ("download_manager/assets/*", "download_manager/assets"),
        ("browser_extension/**/*", "browser_extension"),
    ],
)
```

## Cross-Platform Builds

### Linux (AppImage)

```bash
# Install dependencies
pip install pyinstaller

# Build
pyinstaller --noconfirm --clean --onefile --windowed \
  --name Aurelia \
  --add-data "download_manager/assets:download_manager/assets" \
  download_manager/__main__.py

# Create AppImage (requires appimagetool)
# See: https://github.com/AppImage/AppImageKit
```

### macOS (DMG)

```bash
# Build
pyinstaller --noconfirm --clean --onefile --windowed \
  --name Aurelia \
  --add-data "download_manager/assets:download_manager/assets" \
  --osx-bundle-identifier com.aditsoft.aurelia \
  download_manager/__main__.py

# Create DMG (requires create-dmg)
create-dmg \
  --volname "Aurelia Installer" \
  --window-pos 200 120 \
  --window-size 800 400 \
  --icon-size 100 \
  --icon "Aurelia.app" 200 190 \
  --hide-extension "Aurelia.app" \
  --app-drop-link 600 185 \
  "Aurelia-0.2.0.dmg" \
  "dist/Aurelia.app"
```

## Dependency Management

### Lock Files

```bash
# Generate requirements.txt
pip freeze > requirements.txt

# Or use pip-tools
pip install pip-tools
pip-compile pyproject.toml -o requirements.txt
```

### Security Scanning

```bash
# Scan for vulnerabilities
pip install safety
safety check -r requirements.txt

# Or use pip-audit
pip install pip-audit
pip-audit -r requirements.txt
```

## Version Management

### Version Sources

| File | Purpose |
|------|---------|
| `pyproject.toml` | Package metadata |
| `download_manager/__version__.py` | Runtime version |
| `browser_extension/manifest.json` | Extension version |
| `setup.iss` | Inno Setup 6 installer configuration |

### Version Sync

All versions should match. CI validates consistency:

```bash
# Check versions match
python -c "
import tomllib
with open('pyproject.toml', 'rb') as f:
    pyproject = tomllib.load(f)
import download_manager
import json
with open('browser_extension/manifest.json') as f:
    manifest = json.load(f)
print(f'pyproject: {pyproject[\"project\"][\"version\"]}')
print(f'package: {download_manager.__version__}')
print(f'extension: {manifest[\"version\"]}')
"
```

## Troubleshooting Builds

### PyInstaller Fails

```bash
# Clean cache
pyinstaller --clean ...

# Debug hidden imports
pyinstaller --debug=imports ...

# Check missing modules
python -c "import download_manager; print('OK')"
```

### Inno Setup Fails

```bash
# Check ISCC path
$env:PATH += ";${env:ProgramFiles}\Inno Setup 6"

# Run manually
iscc installer\Aurelia.generated.iss
```

### Missing Assets

Ensure `pyproject.toml` includes package data:

```toml
[tool.setuptools.package-data]
"download_manager" = ["assets/*.svg", "py.typed"]
"download_manager.assets" = ["*.svg"]
```

### Large Executable Size

```bash
# Exclude unnecessary modules
pyinstaller --exclude-module=matplotlib \
  --exclude-module=numpy \
  --exclude-module=pandas \
  ...
```

### UPX Compression

```bash
# Install UPX
# Windows: choco install upx
# Linux: apt install upx

# Build with UPX
pyinstaller --upx-dir=/path/to/upx ...
```