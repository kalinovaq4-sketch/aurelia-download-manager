# Quick Start

## First Download (CLI)

```bash
# Download a single file
download-manager download "https://example.com/file.zip"

# Download to specific directory
download-manager download "https://example.com/file.zip" --output ~/Downloads

# Download multiple files
download-manager download "https://example.com/file1.zip" "https://example.com/file2.zip"

# Use segmented downloads (faster for large files)
download-manager download "https://example.com/large-file.iso" --workers 4
```

## First Download (GUI)

1. Launch the GUI:
   ```bash
   download-manager-gui
   ```

2. Click **"Add URL"** or press `Ctrl+V` to paste a URL

3. Choose download directory (defaults to `~/Downloads`)

4. Click **"Start"** to begin download

5. Monitor progress in the download list

## Browser Extension Setup

1. Start Aurelia (GUI or background service):
   ```bash
   # Option A: Start GUI (includes background service)
   download-manager-gui
   
   # Option B: Start background service only
   aurelia-browser-service
   ```

2. Install the browser extension:
   ```bash
   aurelia-browser-setup
   ```
   This copies the extension, starts the capture bridge, and shows a setup guide.

   - **Chrome / Edge** — the guide opens `chrome://extensions` or
     `edge://extensions` for you. Enable **Developer mode**, click **Load
     unpacked**, and select the `browser_extension` folder.
   - **Firefox** — no page is opened, because `about:debugging` only accepts a
     temporary add-on. Follow the guide's Firefox steps yourself: it is dropped
     when the browser closes.

3. Open the extension popup and choose **Enable capture** — it is off by default.

4. Visit any page with a video - a **Download Video** button appears over the player

5. Click the button, choose quality, and download starts in Aurelia

## Media Downloads (YouTube, TikTok, etc.)

```bash
# Download YouTube video
download-manager download "https://www.youtube.com/watch?v=VIDEO_ID"

# Download TikTok video
download-manager download "https://www.tiktok.com/@user/video/1234567890"

# List available formats first
download-manager download "https://youtube.com/watch?v=VIDEO_ID" --list-formats

# Download specific format
download-manager download "https://youtube.com/watch?v=VIDEO_ID" --format "1080p H.264"
```

## Common Options

| Option | Description |
|--------|-------------|
| `-o, --output` | Output directory |
| `-w, --workers` | Number of parallel segments (1-16) |
| `-f, --format` | Media format selector (for yt-dlp URLs) |
| `--list-formats` | List available formats without downloading |
| `-v, --verbose` | Enable debug logging |
| `--no-resume` | Disable resume, start fresh |

## Queue Management (GUI)

- **Pause**: Click pause button on any active download
- **Resume**: Click play button on paused download
- **Cancel**: Click stop button to cancel and remove
- **Retry**: Failed downloads show "Retry" button
- **Clear**: Remove completed downloads from list

## Next Steps

- [CLI Reference](../user-guide/cli.md)
- [GUI Reference](../user-guide/gui.md)
- [Browser Integration](../user-guide/browser-integration.md)
- [Configuration](configuration.md)