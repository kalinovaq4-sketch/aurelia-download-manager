# Configuration

Aurelia works with no configuration at all. This page covers the options you are
most likely to want; see the [Configuration Reference](../reference/configuration.md)
for the complete schema.

## Configuration File

Aurelia reads `~/.download_manager/config.yaml` on every platform. The file is
optional and is created the first time you save from the Settings dialog.

```yaml
# ~/.download_manager/config.yaml

download:
  output_directory: ~/Downloads
  workers: 32
  timeout: 60
  user_agent: AureliaDownloadManager/1.0
  verify_ssl: true
  checksum_algorithm: sha256

network:
  proxy: ""

storage:
  queue_path: ~/.download_manager/queue.json

features:
  minimize_to_tray: true
  smart_queue: true

appearance:
  theme: dark
  language: en
```

Only include keys you want to change — anything omitted keeps its default.

## Environment Variables

Aurelia reads these at startup to supply **defaults**. A value in
`config.yaml` takes precedence over them.

| Variable | Default | Description |
|----------|---------|-------------|
| `DOWNLOAD_MANAGER_DIR` | `%USERPROFILE%\Downloads` | Default download directory |
| `DOWNLOAD_MANAGER_QUEUE_PATH` | `~/.download_manager/queue.json` | Queue persistence file |
| `DOWNLOAD_MANAGER_WORKERS` | `32` | Parallel segments per download |
| `DOWNLOAD_MANAGER_TIMEOUT` | `60` | HTTP timeout in seconds |
| `DOWNLOAD_MANAGER_USER_AGENT` | `AureliaDownloadManager/1.0` | HTTP User-Agent header |
| `DOWNLOAD_MANAGER_MAX_SPEED` | `0` | Global speed cap in bytes/second; `0` is unlimited |
| `DOWNLOAD_MANAGER_PROXY` | *(empty)* | Proxy URL |
| `DOWNLOAD_MANAGER_BRIDGE_TOKEN` | *(generated)* | Pin the capture-bridge token |
| `IMAGEIO_FFMPEG_EXE` | Auto | Path to the FFmpeg binary |

Booleans read `1` as on. Numbers are parsed as integers, so a malformed value
raises at startup rather than being ignored.

## Command Line Configuration

The `download` command accepts a few flags that override the file:

```bash
# Override download directory
download-manager download "https://example.com/file.zip" --output-dir /custom/path

# Override segment count
download-manager download "https://example.com/file.zip" --workers 8

# Verbose (DEBUG) logging
download-manager -v download "https://example.com/file.zip"

# Auto-start management
download-manager autostart enable|disable|status
```

The `download` subcommand is optional — `download-manager "URL"` works too.

## Browser Bridge Security

The bridge uses token-based authentication:

1. A token is generated when the bridge starts
2. The extension fetches it from the `/token` endpoint, which answers extension
   origins only
3. Every mutating request must carry the `X-Aurelia-Token` header
4. The server binds loopback and reflects the caller's `Origin` rather than
   sending `*`

The bridge address is fixed at `http://127.0.0.1:8765`. There is no port or host
setting — deliberately, because `/token` hands out the shared secret. To stop
capture, disable the extension; there is nothing to switch off server-side.

## Advanced Configuration

### Proxy Support

```bash
# Honoured by the underlying HTTP libraries
export HTTP_PROXY=http://proxy.example.com:8080
export HTTPS_PROXY=http://proxy.example.com:8080
```

Or in `config.yaml`:

```yaml
network:
  proxy: "http://proxy.example.com:8080"
  proxy_auth: "user:password"
```

### Rate Limiting

Speeds are plain byte counts, not strings like `"10M"`:

```yaml
download:
  max_speed: 10485760   # 10 MiB/s
```

To cap only during certain hours, use a schedule:

```yaml
network:
  bandwidth_schedule: "09:00-17:00=5242880,17:00-09:00=10485760"
```

## Configuration Precedence

1. CLI arguments (highest)
2. Configuration file
3. Environment variables
4. Built-in defaults (lowest)