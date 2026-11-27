# Advanced Features

## Segmented Downloads

### How It Works

1. **Probe**: HEAD request checks `Accept-Ranges: bytes` and `Content-Length`
2. **Split**: File divided into N equal byte ranges
3. **Parallel Download**: Each segment downloaded by separate worker thread
4. **Merge**: Segments concatenated in order (atomic move on success)

### When Used

- Server supports `Accept-Ranges: bytes`
- File size > 1 MB
- Workers > 1 (default: 4)

### Configuration

```bash
# CLI
download-manager download "URL" -w 8

# Config
[download]
max_workers = 8
```

### Segment Retry

Failed segments are retried independently (up to 3 attempts by default). On merge failure, `.partN` files are preserved for manual recovery.

## Resume Support

### Single-Stream Resume

- Uses `Range: bytes=X-` header
- Tracks progress in `.resume.json` sidecar
- Automatic on restart for incomplete downloads

### Segmented Resume

- Each segment has own `.partN.resume.json`
- Completed segments skipped
- Partial segments resumed from last byte

### Resume Metadata Format

```json
{
  "url": "https://example.com/file.zip",
  "destination": "/path/to/file.zip",
  "total_size": 104857600,
  "downloaded": 52428800,
  "segments": [
    {"index": 0, "start": 0, "end": 26214399, "downloaded": 26214400},
    {"index": 1, "start": 26214400, "end": 52428799, "downloaded": 26214400},
    {"index": 2, "start": 52428800, "end": 78643199, "downloaded": 0},
    {"index": 3, "start": 78643200, "end": 104857599, "downloaded": 0}
  ],
  "updated": "2025-01-15T10:30:00Z"
}
```

## Queue Management

### Priority System

| Priority | Value | Use Case |
|----------|-------|----------|
| High | 0 | Urgent downloads |
| Normal | 50 | Default |
| Low | 100 | Background/large files |

```bash
# CLI (via queue file only)
# GUI: Right-click → Set Priority
```

### Retry Logic

- **Max Retries**: 3 (configurable)
- **Backoff**: Exponential (1s, 2s, 4s, 8s...)
- **Retry Conditions**: Network errors, 5xx, timeout
- **Non-retry**: 4xx (except 429), validation errors

### Pause/Resume Semantics

- **Pause**: Signals worker to stop at next chunk boundary
- **Resume**: Continues from last byte (uses resume metadata)
- **Cancel**: Removes download, deletes partial files (optional)

## Watermark Removal

### Supported Formats

- Video: MP4, MKV, WebM, MOV, AVI
- Requires FFmpeg with `delogo` filter

### Configuration

Watermark settings live under `media` in `config.yaml`:

```yaml
# ~/.download_manager/config.yaml
media:
  watermark_removal: true
  watermark_position: bottom-right
  watermark_ratio: 0.10
```

`watermark_ratio` is a fraction of the video dimensions, not a percentage
string — `0.10` means 10%.

### Usage (Programmatic)

```python
from download_manager import WatermarkRemover, WatermarkConfig

config = WatermarkConfig(
    enabled=True,
    x=100,
    y=100,  # Top-left of watermark
    width=200,
    height=50,
)

remover = WatermarkRemover(config)
remover.remove_watermark("input.mp4", "output.mp4")
```

### Limitations

- Fixed position/size (no motion tracking)
- Re-encodes video (quality loss)
- Processing time = video duration × 2-3x
- Not suitable for moving watermarks

## Progress & Speed Calculation

### Speed Calculation

- **Window**: 3-second rolling average
- **Formula**: `bytes_downloaded / elapsed_seconds`
- **Units**: Auto-scaled (B/s, KB/s, MB/s, GB/s)

### ETA Calculation

```
eta = (total_bytes - downloaded_bytes) / current_speed
```

- Updates every 500ms
- Shows "Unknown" if speed = 0 or total unknown
- Accounts for paused time

### Progress Callback

```python
def progress_callback(downloaded: int, total: int, speed: float):
    percent = (downloaded / total) * 100 if total > 0 else 0
    print(f"\r{percent:.1f}% - {format_speed(speed)} - ETA: {format_eta(eta)}", end="")
```

## Custom HTTP Headers

```bash
# CLI
download-manager download "URL" --headers '{"Authorization": "Bearer token", "Referer": "https://example.com"}'

# Python
from download_manager import DownloadManager

manager = DownloadManager()
manager.download(
    "https://example.com/file.zip",
    headers={"Authorization": "Bearer token"}
)
```

## Proxy Support

### Environment Variables

```bash
export HTTP_PROXY=http://proxy:8080
export HTTPS_PROXY=http://proxy:8080
export NO_PROXY=localhost,127.0.0.1,*.local
```

### Config File

```toml
[download]
proxy = "http://user:pass@proxy:8080"
```

### Per-Download

```bash
download-manager download "URL" --proxy "socks5://proxy:1080"
```

## Rate Limiting

```bash
# Limit to 5 MB/s
download-manager download "URL" --rate-limit "5M"

# Limit to 500 KB/s
download-manager download "URL" --rate-limit "500K"
```

Applied per-download. Total bandwidth may exceed if multiple downloads run.

## SSL/TLS Configuration

```toml
[download]
verify_ssl = true
ca_bundle = "/path/to/ca-bundle.crt"
client_cert = "/path/to/client.pem"
client_key = "/path/to/client.key"
```

```bash
# Disable SSL verification (NOT RECOMMENDED)
download-manager download "URL" --no-verify-ssl
```

## Webhook Notifications

Aurelia can POST an event payload to any HTTP endpoint when downloads change
state. Configure webhooks in `config.yaml`:

```yaml
# ~/.download_manager/config.yaml
webhooks:
  - url: https://example.com/hooks/aurelia
    events:
      - download_completed
      - download_failed
    secret: shared-secret-hmac
    timeout: 10
    retry_count: 3
```

Supported events: `download_started`, `download_progress`, `download_completed`,
`download_failed`, `download_paused`, `download_resumed`, `queue_started`,
`queue_completed`, `queue_paused`, `queue_resumed`.

Setting `secret` signs each request with an HMAC so the receiver can verify it.

> Aurelia does **not** run shell commands on download events. There is no
> `[hooks]` section. For arbitrary local automation, use a webhook receiver or
> the [plugin system](../developer-guide/architecture.md).

## File Naming

### Default Behavior

1. Extract from `Content-Disposition` header
2. Fallback to URL path basename
3. Sanitize: remove control chars, replace `/ \ : * ? " < > |`
4. Truncate to 255 chars (filesystem limit)
5. Add extension from Content-Type if missing

### Custom Naming (Python)

```python
from download_manager import DownloadManager
from download_manager.filename import sanitize_filename

manager = DownloadManager()
manager.download(
    "https://example.com/file.zip",
    filename="custom-name.zip",  # Override
)
```

## Concurrent Download Limits

| Limit | Default | Config |
|-------|---------|--------|
| Global parallel downloads | 3 | `max_concurrent_downloads` |
| Segments per download | 4 | `max_workers` |
| Total HTTP connections | 20 | System limit |

Adjust based on:
- Bandwidth
- Server connection limits
- Memory (each segment ~1-2 MB buffer)

## Logging Configuration

### Log Levels

| Level | Use Case |
|-------|----------|
| DEBUG | Detailed diagnostics (`-v`) |
| INFO | General progress (default) |
| WARNING | Recoverable issues |
| ERROR | Failed operations |

### Log Output

Aurelia logs plain text to stderr. Set the level with the `-v`/`--verbose` flag
and redirect to collect:

```bash
download-manager -v download "URL" 2> debug.log
```

There is no structured/JSON log mode and no log-format environment variable, so
pipe plain output through a formatter of your choice if you need JSON.

Log lines follow `LEVEL logger.name: message`, for example:

```text
INFO download_manager.download_manager: Download started: https://example.com/file.zip
```

## Performance Tuning

### For High-Latency Connections

```toml
[download]
timeout = 60
read_timeout = 120
max_workers = 8  # More segments to fill pipeline
```

### For Unreliable Connections

```toml
[download]
max_retries = 5
retry_delay = 2
resume_enabled = true
```

### For High-Bandwidth (1Gbps+)

```toml
[download]
max_workers = 16
chunk_size = 262144  # 256 KB chunks
```

### Memory Optimization

```toml
[download]
chunk_size = 65536  # 64 KB chunks (lower memory)
max_concurrent_downloads = 2
```

## Debugging

### Enable Debug Logging

```bash
download-manager -v download "URL" 2>&1 | tee debug.log
```

### Inspect Resume Files

```bash
cat /path/to/file.zip.resume.json | jq .
```

### Network Traces

```bash
# HTTP headers only
curl -I "URL"

# Full trace
curl -v "URL" 2>&1 | head -50
```

### Profile Download

```python
import cProfile
from download_manager import DownloadManager

profiler = cProfile.Profile()
profiler.enable()

manager = DownloadManager()
manager.download("https://example.com/large.iso")

profiler.disable()
profiler.print_stats(sort="cumulative")
```