# Aurelia Download Manager

A high-performance desktop download manager for HTTP(S) URLs with resume and segmented download support.

## Features

- **Segmented Downloads**: Parallel downloads using HTTP Range requests for faster transfers
- **Resume Support**: Automatic resume of interrupted downloads via Range headers
- **Media Extraction**: Download videos from YouTube, TikTok, Instagram, X, and more via yt-dlp
- **Browser Integration**: Capture browser downloads automatically with the browser extension
- **FFmpeg Integration**: Automatic video/audio merging with single-stream fallback
- **Cross-Platform**: Windows, macOS, and Linux support
- **Modern UI**: PySide6-based desktop interface with dark/light themes

## Quick Links

- [Installation](getting-started/installation.md)
- [Quick Start](getting-started/quick-start.md)
- [CLI Usage](user-guide/cli.md)
- [GUI Usage](user-guide/gui.md)
- [Browser Integration](user-guide/browser-integration.md)
- [Architecture](developer-guide/architecture.md)

## Installation

```bash
pip install download-manager
```

Or install from source:

```bash
git clone https://github.com/aditsoft/aurelia-download-manager
cd aurelia-download-manager
pip install -e ".[dev]"
```

## License

MIT License - see [LICENSE](license.md) for details.