# GUI Usage

## Main Window

The main window contains:

1. **Toolbar**: Add URL, Start All, Pause All, Settings
2. **Download List**: Table of all downloads with progress
3. **Details Panel**: Selected download details (expandable)
4. **Status Bar**: Overall progress, speed, active count
5. **Menu Bar**: File, View, Tools, Help

## Adding Downloads

### Single URL

1. Click **Add URL** button (`Ctrl+N`)
2. Paste URL in dialog
3. Choose output directory (optional)
4. Click **Add**

### Multiple URLs

1. Click **Add URLs** button (`Ctrl+Shift+N`)
3. Paste multiple URLs (one per line)
4. Choose output directory
5. Click **Add All**

### Drag & Drop

Drag URLs from browser directly onto the download list.

### From Clipboard

Enable **Monitor clipboard** to queue unique HTTP(S) URLs copied to the clipboard. This
option is off by default; when disabled, clipboard changes are ignored. Pasting with
`Ctrl+V` in the URL field remains available for manual entry.

## Download List Columns

| Column | Description |
|--------|-------------|
| **Status** | Icon showing state (pending, downloading, paused, complete, error) |
| **Filename** | Sanitized filename from URL or server |
| **Progress** | Visual progress bar with percentage |
| **Speed** | Current download speed |
| **ETA** | Estimated time remaining |
| **Size** | Total file size (if known) |
| **Downloaded** | Bytes downloaded so far |

Right-click column headers to show/hide columns.

## Download Actions

### Per-Download (Right-click or buttons)

| Action | Shortcut | Description |
|--------|----------|-------------|
| **Start** | `Enter` | Start/resume download |
| **Pause** | `Space` | Pause active download |
| **Cancel** | `Delete` | Cancel and remove from list |
| **Retry** | `Ctrl+R` | Retry failed download |
| **Open File** | `Ctrl+O` | Open downloaded file |
| **Open Folder** | `Ctrl+Shift+O` | Open containing folder |
| **Copy URL** | `Ctrl+U` | Copy source URL to clipboard |
| **Remove** | `Ctrl+Delete` | Remove from list (completed only) |

### Batch Actions (Toolbar)

| Action | Description |
|--------|-------------|
| **Start All** | Start all pending/paused downloads |
| **Pause All** | Pause all active downloads |
| **Resume All** | Resume all paused downloads |
| **Cancel All** | Cancel all active downloads |
| **Clear Completed** | Remove all completed downloads |
| **Retry Failed** | Retry all failed downloads |

## Download Details Panel

Click a download to expand details:

- **Source URL**: Original URL (click to copy)
- **Destination**: Full output path
- **File Size**: Total and downloaded bytes
- **Speed**: Current, average, peak speeds
- **Time**: Started, elapsed, ETA
- **Segments**: Segment progress (for segmented downloads)
- **Error**: Error details (if failed)
- **Log**: Recent log entries for this download

## Queue Persistence

- Queue is auto-saved to `~/.download_manager/queue.json`
- Downloads resume automatically on restart
- Partial downloads (.part files) are preserved
- Resume metadata (.resume.json) enables crash recovery

## System Tray

When minimized, Aurelia runs in system tray:

- **Left-click**: Restore window
- **Right-click**: Context menu (Start All, Pause All, Show, Quit)
- **Hover**: Tooltip with active download count and speed

## Speed Cap

Set **Per-download cap** beside Live Metrics to limit each new download in KB/s.
Use **Unlimited** to remove the cap. The selected value is saved between launches;
changes apply to downloads started after the setting changes.

## Scheduled Downloads

Select **Start later** before adding URLs, choose a local date and time, then queue
the URL, import a list, or drop links onto the window. Scheduled times persist with
the queue. Aurelia must be running for scheduled items to start. At the scheduled
time, an item starts when the current queue run is idle; if Aurelia is closed, overdue
items become eligible when it next opens. **Start All** starts scheduled items
immediately.

## Settings Dialog

Access via **Tools → Settings** or `Ctrl+,`

### General Tab

- **Default Download Directory**: Where files are saved
- **Max Parallel Downloads**: Global concurrency limit
- **Default Segments**: Workers per download
- **Auto-start Downloads**: Begin immediately when added
- **Minimize to Tray**: Hide to tray on close
- **Close to Tray**: Minimize to tray on close button

### Network Tab

- **Connection Timeout**: HTTP timeout (seconds)
- **Read Timeout**: Data read timeout (seconds)
- **Max Retries**: Retry attempts for failed downloads
- **Retry Delay**: Base delay between retries (seconds)
- **User Agent**: Custom HTTP User-Agent
- **Proxy**: HTTP/HTTPS proxy settings

### Media Tab

- **Prefer H.264**: Transcode to H.264/AAC MP4 when possible
- **FFmpeg Path**: Custom FFmpeg binary path
- **yt-dlp Arguments**: Extra arguments for yt-dlp
- **Embed Subtitles**: Embed subtitles in video
- **Embed Thumbnail**: Embed thumbnail in media file

### Appearance Tab

- **Theme**: Light, Dark, System
- **Language**: UI language
- **Show Speed Graph**: Display speed graph in details
- **Compact Mode**: Smaller row height
- **Show File Extensions**: Always show extensions in list

### Browser Tab

- **Enable Bridge**: Start HTTP bridge on launch
- **Bridge Port**: HTTP port (default 8765)
- **Auto-start Service**: Start service at OS boot
- **Extension Origin**: Allowed extension origins

## Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl+N` | Add URL |
| `Ctrl+Shift+N` | Add Multiple URLs |
| `Ctrl+V` | Paste URLs from Clipboard |
| `Enter` | Start Selected |
| `Space` | Pause/Resume Selected |
| `Delete` | Cancel Selected |
| `Ctrl+R` | Retry Selected |
| `Ctrl+O` | Open File |
| `Ctrl+Shift+O` | Open Folder |
| `Ctrl+U` | Copy URL |
| `Ctrl+,` | Settings |
| `Ctrl+Q` | Quit |
| `F1` | Help |
| `F5` | Refresh List |

## Troubleshooting

### Download Stuck at 0%

- Check network connectivity
- Verify URL is accessible in browser
- Check proxy settings
- Try with `--no-segmented` flag

### "Range Not Supported" Warning

Server doesn't support byte-range requests. Download falls back to single-stream. This is normal for some servers.

### High Memory Usage

- Reduce `Max Parallel Downloads`
- Reduce `Default Segments`
- Large segmented downloads use more memory

### GUI Not Starting

```bash
# Check for errors
download-manager-gui -v

# Common issues:
# - PySide6 not installed: pip install PySide6
# - Display issues on Linux: export QT_QPA_PLATFORM=xcb
```