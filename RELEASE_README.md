# Aurelia Download Manager — Releases

This repository contains only the Windows installer releases for [Aurelia Download Manager](https://github.com/kalinovaq4-sketch/aurelia-download-manager).

> **Source code is private** — this repo is for distribution only.

---

## Download

### Latest Release
[![Latest Release](https://img.shields.io/github/v/release/kalinovaq4-sketch/aurelia-download-manager-releases?label=Latest&color=blue)](https://github.com/kalinovaq4-sketch/aurelia-download-manager-releases/releases/latest)

**[Download AureliaDownloadManager_Setup.exe](https://github.com/kalinovaq4-sketch/aurelia-download-manager-releases/releases/latest/download/AureliaDownloadManager_Setup.exe)**

### All Releases
See the [Releases page](https://github.com/kalinovaq4-sketch/aurelia-download-manager-releases/releases) for version history and release notes.

---

## Installation

1. Download `AureliaDownloadManager_Setup.exe` from the latest release above
2. Run the installer
3. Follow the setup wizard

The installer will:
- Install Aurelia Download Manager to `%LOCALAPPDATA%\Aurelia Download Manager`
- Create Start Menu shortcuts
- Optionally create a Desktop shortcut
- Register the browser native messaging host (for Chrome/Edge extension integration)

### System Requirements
- Windows 10 (64-bit) or later
- No additional runtime required (self-contained)

---

## Verification

Each release includes a `SHA256SUMS.txt` file with the SHA-256 checksum of the installer. Verify the download:

```powershell
# PowerShell
Get-FileHash AureliaDownloadManager_Setup.exe -Algorithm SHA256
```

Compare the output with the hash in `SHA256SUMS.txt`.

---

## Features

- **16-thread segmented downloads** with automatic resume
- **Universal media extraction** — YouTube, TikTok, Instagram, X, Vimeo, Twitch, SoundCloud, and 1000+ sites
- **FFmpeg-powered conversion** — Hardware-accelerated MP3/MP4 conversion
- **Browser integration** — Manifest V3 extension for Chrome/Edge/Firefox
- **Modern UI** — Dark/light themes, system tray, download queue with categories
- **Auto-start** — Launch minimized to tray on Windows startup

---

## Support

- **Issues**: [Private repo issues](https://github.com/kalinovaq4-sketch/aurelia-download-manager/issues) (source repo)
- **Documentation**: [Built-in help](https://github.com/kalinovaq4-sketch/aurelia-download-manager) or press F1 in the app
- **Security**: Report vulnerabilities privately via [security advisory](https://github.com/kalinovaq4-sketch/aurelia-download-manager/security/advisories/new)

---

## License

MIT License — Copyright (c) 2025 AditSoft Technologies Ltd.

See [LICENSE](https://github.com/kalinovaq4-sketch/aurelia-download-manager/blob/main/LICENSE) in the source repository.