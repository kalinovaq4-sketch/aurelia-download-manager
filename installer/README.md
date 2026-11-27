# Aurelia Windows Installer

Aurelia Download Manager is distributed as a branded Windows installer for AditSoft Technologies Ltd.

## Build

Requirements: Python 3.10+, Inno Setup 6 (`ISCC.exe`), and internet access for Python dependencies.

From the repository root:

```powershell
.\installer\build.ps1
```

The build takes its version from package metadata and creates `installer\dist\AureliaDownloadManager_Setup.exe`. The installer contains the PyInstaller onedir application, `bin\ffmpeg.exe`, browser service/setup helpers, browser extension files, and both legal notices. `LICENSE.txt` is shown before installation.

The wizard offers an optional Desktop shortcut and an optional per-user Windows startup entry. The browser auto-capture extension uses Aurelia's local HTTP bridge. No Native Messaging host is currently implemented; its task stays hidden unless both the native-host manifest and executable are supplied in the app folder.

## Installer Sources

- `..\setup.iss`: canonical Inno Setup 6 script
- `build.ps1`: PyInstaller, wizard artwork, staging, and ISCC build
- `make_wizard_images.py`: generates the branded wizard bitmaps
- `check_installer_script.ps1`: compiles the installer against stub files
- `test_install_uninstall.ps1`: silent install/uninstall and data-preservation check
- `verify_release.ps1`: installed binary, FFmpeg, extension, GUI, and metadata checks

Run the compiler check with:

```powershell
.\installer\check_installer_script.ps1
```

Run end-to-end checks with:

```powershell
.\installer\test_install_uninstall.ps1 -Setup .\installer\dist\AureliaDownloadManager_Setup.exe
.\installer\verify_release.ps1 -Setup .\installer\dist\AureliaDownloadManager_Setup.exe
```

These scripts refuse to overwrite existing Aurelia user data unless explicitly allowed. Interactive uninstall asks whether to delete settings, SQLite history, and captured URL logs; choosing No preserves them for a reinstall. Silent uninstall keeps user data. Downloaded files are never removed, and `[UninstallDelete]` is scoped to the application's own `logs` folder.

The main app and its runtime dependencies are installed under `{app}`. The setup stops a running `AureliaDownloadManager.exe` and browser service before removing application files. Its optional data cleanup covers current and legacy Aurelia application-state directories, never the user's Downloads directory.
