# Aurelia Download Manager

A high-performance desktop download manager for HTTP(S) URLs with resume, segmented downloads, and media extraction support.

[![CI](https://github.com/aditsoft/aurelia-download-manager/actions/workflows/CI.yml/badge.svg)](https://github.com/aditsoft/aurelia-download-manager/actions/workflows/CI.yml)
[![CodeQL](https://github.com/aditsoft/aurelia-download-manager/actions/workflows/codeql.yml/badge.svg)](https://github.com/aditsoft/aurelia-download-manager/actions/workflows/codeql.yml)
[![Release](https://github.com/aditsoft/aurelia-download-manager/actions/workflows/release.yml/badge.svg)](https://github.com/aditsoft/aurelia-download-manager/actions/workflows/release.yml)
[![PyPI Version](https://img.shields.io/pypi/v/aurelia-download-manager.svg)](https://pypi.org/project/download-manager/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/aurelia-download-manager.svg)](https://pypi.org/project/download-manager/)
[![Python Versions](https://img.shields.io/pypi/pyversions/aurelia-download-manager.svg)](https://pypi.org/project/download-manager/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Code Style: Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Type Checked: MyPy](https://img.shields.io/badge/type_checked-mypy-blue)](https://mypy-lang.org/)
[![Coverage](https://img.shields.io/codecov/c/github/aditsoft/aurelia-download-manager)](https://codecov.io/gh/aditsoft/aurelia-download-manager)
[![Pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit&logoColor=white)](https://github.com/pre-commit/pre-commit)
[![Security Policy](https://img.shields.io/badge/security-policy-blue.svg)](SECURITY.md)

---

## Features

| Feature | Description |
|---------|-------------|
| **Segmented Downloads** | Parallel HTTP Range requests for faster large file transfers |
| **Resume Support** | Automatic resume of interrupted downloads via Range headers |
| **Media Extraction** | Download from YouTube, TikTok, Instagram, X, Vimeo, Twitch, SoundCloud, and 1000+ sites via yt-dlp |
| **Browser Integration** | Manifest V3 extension for Chrome and Edge (persistent) or Firefox (temporary add-on) with one-click video download |
| **FFmpeg Integration** | Automatic video/audio merging with H.264/AAC preference for compatibility |
| **Queue Management** | Priority queue with pause, resume, retry, and persistence |
| **Modern UI** | PySide6 desktop interface with dark/light themes and system tray |
| **Cross-Platform** | Windows, macOS, Linux support |

## Installation

### From PyPI (Recommended)

```bash
pip install download-manager
```

### Windows Installer

Download `AureliaDownloadManager_Setup.exe` from [GitHub Releases](https://github.com/aditsoft/aurelia-download-manager/releases).

### From Source

```bash
git clone https://github.com/aditsoft/aurelia-download-manager
cd aurelia-download-manager
pip install -e ".[dev]"
```

## Quick Start

### CLI

```bash
# Download a file
download-manager download "https://example.com/file.zip"

# Download with 8 parallel segments
download-manager download "https://example.com/large.iso" -w 8

# Download YouTube video (H.264 preferred)
download-manager download "https://youtube.com/watch?v=VIDEO_ID" -f "1080p H.264"

# List available formats
download-manager download "https://youtube.com/watch?v=VIDEO_ID" --list-formats
```

### GUI

```bash
# Launch desktop application
download-manager-gui
```

### Browser Extension

```bash
# Copy the extension, start the capture service, and show the setup guide
aurelia-browser-setup
```

Browsers do not allow an installer to add an extension silently, so the last step
is manual. The command shows a dialog with the extension folder in a selectable
field plus numbered steps for every browser it finds. It is also available in the
app under **Settings > Browser**, and from the **Set up browser capture** entry
in the Start menu.

| Browser | How to load it | Persists? |
| --- | --- | --- |
| Chrome, Edge | Developer mode > Load unpacked > pick the folder | Yes |
| Firefox | Load Temporary Add-on > pick `manifest.json` | No, removed on browser exit |

Then visit any page with a video - a **Download Video** button appears over the player.

## Documentation

- [Installation Guide](docs/getting-started/installation.md)
- [Quick Start](docs/getting-started/quick-start.md)
- [Configuration](docs/getting-started/configuration.md)
- [CLI Reference](docs/reference/cli.md)
- [GUI Guide](docs/user-guide/gui.md)
- [Browser Integration](docs/user-guide/browser-integration.md)
- [Media Downloads](docs/user-guide/media-downloads.md)
- [Advanced Features](docs/user-guide/advanced.md)
- [API Reference](docs/reference/api.md)
- [Architecture](docs/developer-guide/architecture.md)
- [Contributing](docs/developer-guide/contributing.md)

## Development

### Setup

```bash
# Clone and install
git clone https://github.com/aditsoft/aurelia-download-manager
cd aurelia-download-manager
pip install -e ".[dev]"
pre-commit install
```

### Quality Checks

```bash
# Run all checks
pre-commit run --all-files

# Individual checks
ruff check .
ruff format --check .
mypy download_manager
pytest tests/ -v --cov=download_manager --cov-fail-under=80
```

### Building

```bash
# Build package
python -m build

# Build Windows installer
powershell installer/build.ps1 -Version 0.2.0
```

## Project Structure

```
aurelia-download-manager/
├── download_manager/          # Core package
│   ├── __init__.py
│   ├── app.py                 # CLI entry point
│   ├── download_manager.py    # Core orchestration
│   ├── download_worker.py     # Segment worker
│   ├── models.py              # Queue & status
│   ├── browser_bridge.py      # HTTP bridge server
│   ├── browser_service.py     # Background service
│   ├── browser_setup.py       # Extension installer
│   ├── auto_start.py          # OS auto-start
│   ├── watermark_remover.py   # FFmpeg watermark removal
│   ├── config.py              # Configuration
│   ├── ui/                    # PySide6 GUI
│   └── assets/                # SVG icons
├── browser_extension/         # Manifest V3 extension
├── installer/                 # Windows installer (Inno Setup)
├── tests/                     # Unit tests (215 tests)
├── docs/                      # MkDocs documentation
├── .github/workflows/         # CI/CD pipelines
├── pyproject.toml             # Package metadata
├── mkdocs.yml                 # Documentation config
└── SECURITY.md                # Security policy
```

## Security

- **Input Validation**: All URLs validated and sanitized
- **Path Traversal Protection**: Filenames sanitized
- **Secure Bridge**: Token auth + CORS restrictions
- **Dependency Scanning**: Dependabot + CodeQL
- **SBOM Generation**: CycloneDX on every release

See [SECURITY.md](SECURITY.md) for vulnerability reporting.

## Contributing

We welcome contributions! See [CONTRIBUTING.md](CONTRIBUTING.md) and [Developer Guide](docs/developer-guide/contributing.md).

1. Fork the repository
2. Create a feature branch
3. Make changes with tests
4. Run quality checks
5. Open a pull request

## License

MIT License - Copyright (c) 2025 AditSoft Technologies Ltd.

See [LICENSE](LICENSE) for details.

## Support

- **Issues**: [GitHub Issues](https://github.com/aditsoft/aurelia-download-manager/issues)
- **Discussions**: [GitHub Discussions](https://github.com/aditsoft/aurelia-download-manager/discussions)
- **Security**: security@aditsoft.com
- **Documentation**: [aditsoft.github.io/aurelia-download-manager](https://aditsoft.github.io/aurelia-download-manager)

---

**Made with ❤️ by [AditSoft Technologies Ltd.](https://aditsoft.com)**