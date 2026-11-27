# Configuration Reference

Complete schema and every supported environment variable. For the short list of
options you are most likely to want, see
[Configuration](../getting-started/configuration.md).

## Configuration File Location

Aurelia stores its configuration in one place on every platform:

```
~/.download_manager/config.yaml
```

The format is chosen by file extension. `load_config()` accepts `.yaml`/`.yml`
and `.toml`; anything else raises `ValueError`. YAML is the default.

The file is optional. If it is missing, Aurelia runs on built-in defaults, and
the first save (from the Settings dialog) writes it out.

If the file is absent, all defaults still apply, so you only need it when you
want to change something persistently.

## Complete Configuration Schema

This is the full set of keys Aurelia understands, as defined by `DEFAULT_CONFIG`
in `download_manager/config_manager.py`. Unknown keys are merged in and preserved,
but nothing reads them.

```yaml
# ~/.download_manager/config.yaml

download:
  # Directory downloads are written to.
  output_directory: ~/Downloads

  # Maximum parallel segments per download.
  workers: 32

  # HTTP connection timeout, seconds.
  timeout: 60

  # Read/write buffer for segmented downloads, bytes (8 MiB).
  chunk_size: 8388608

  # Buffer used when concatenating finished segments, bytes (1 MiB).
  concat_buffer: 1048576

  # Global speed cap in bytes/second. 0 = unlimited.
  max_speed: 0

  verify_ssl: true
  follow_redirects: true
  max_redirects: 20

  user_agent: AureliaDownloadManager/1.0

  # Algorithm used for checksum verification (e.g. sha256, sha1, md5).
  checksum_algorithm: sha256

  # Warn when a download would overwrite an existing file.
  duplicate_detection: true

network:
  # Proxy URL, e.g. http://host:port or socks5://host:port.
  proxy: ""
  proxy_auth: ""          # "user:password"
  rate_limit_domains: ""  # Comma-separated per-domain caps, e.g. "youtube.com=2M"
  custom_headers: ""      # e.g. "Cookie: a=1\nReferer: https://example.com"
  bandwidth_schedule: ""  # Time-windowed caps, e.g. "09:00-17:00=5M"

media:
  # Strip watermarks from downloaded video.
  watermark_removal: false

  # One of: top-left, top-right, bottom-left, bottom-right, center.
  watermark_position: bottom-right

  # Watermark size as a fraction of video dimensions (0.20 = 20%).
  watermark_ratio: 0.20

storage:
  queue_path: ~/.download_manager/queue.json
  cookie_jar: ~/.download_manager/cookies.sqlite
  config_path: ~/.download_manager/config.yaml

features:
  auto_start: false           # Launch Aurelia at login
  smart_queue: true            # Order the queue by priority/bandwidth schedule
  clipboard_monitor: false     # Watch the clipboard for download links
  show_notifications: true
  auto_open_folder: false      # Open the folder after a download completes

appearance:
  theme: dark                  # light, dark, system
  language: en                 # UI language, see i18n/translations

# URLs POSTed when downloads change state.
webhooks: []

# Scheduled download entries.
scheduled_downloads: []
```

## Environment Variables

Environment variables supply Aurelia's **built-in defaults**. They are read once
at import in `download_manager/config.py`.

> **These are defaults, not overrides.** If `config.yaml` sets a key, the file
> wins. To change a setting for a single run, edit the file — setting the
> environment variable only helps when no file value is present.

All variables are prefixed `DOWNLOAD_MANAGER_`, not `AURELIA_`.

| Variable | Setting | Default |
|----------|---------|---------|
| `DOWNLOAD_MANAGER_DIR` | Base download directory | `%USERPROFILE%\Downloads` |
| `DOWNLOAD_MANAGER_QUEUE_PATH` | `storage.queue_path` | `~/.download_manager/queue.json` |
| `DOWNLOAD_MANAGER_COOKIE_JAR` | `storage.cookie_jar` | `~/.download_manager/cookies.sqlite` |
| `DOWNLOAD_MANAGER_WORKERS` | `download.workers` | `32` |
| `DOWNLOAD_MANAGER_TIMEOUT` | `download.timeout` | `60` |
| `DOWNLOAD_MANAGER_CHUNK_SIZE` | `download.chunk_size` | `8388608` |
| `DOWNLOAD_MANAGER_CONCAT_BUFFER` | `download.concat_buffer` | `1048576` |
| `DOWNLOAD_MANAGER_MAX_SPEED` | `download.max_speed` | `0` |
| `DOWNLOAD_MANAGER_VERIFY_SSL` | `download.verify_ssl` | `1` |
| `DOWNLOAD_MANAGER_FOLLOW_REDIRECTS` | `download.follow_redirects` | `1` |
| `DOWNLOAD_MANAGER_MAX_REDIRECTS` | `download.max_redirects` | `20` |
| `DOWNLOAD_MANAGER_USER_AGENT` | `download.user_agent` | `AureliaDownloadManager/1.0` |
| `DOWNLOAD_MANAGER_CHECKSUM` | `download.checksum_algorithm` | `sha256` |
| `DOWNLOAD_MANAGER_DUPLICATE_DETECTION` | `download.duplicate_detection` | `1` |
| `DOWNLOAD_MANAGER_PROXY` | `network.proxy` | *(empty)* |
| `DOWNLOAD_MANAGER_PROXY_AUTH` | `network.proxy_auth` | *(empty)* |
| `DOWNLOAD_MANAGER_RATE_LIMIT_DOMAINS` | `network.rate_limit_domains` | *(empty)* |
| `DOWNLOAD_MANAGER_CUSTOM_HEADERS` | `network.custom_headers` | *(empty)* |
| `DOWNLOAD_MANAGER_BANDWIDTH_SCHEDULE` | `network.bandwidth_schedule` | *(empty)* |
| `DOWNLOAD_MANAGER_THEME` | `appearance.theme` | `dark` |
| `DOWNLOAD_MANAGER_LANGUAGE` | `appearance.language` | `en` |
| `DOWNLOAD_MANAGER_AUTO_START` | `features.auto_start` | `0` |
| `DOWNLOAD_MANAGER_SMART_QUEUE` | `features.smart_queue` | `1` |
| `DOWNLOAD_MANAGER_MINIMIZE_TO_TRAY` | `features.minimize_to_tray` | `1` |
| `DOWNLOAD_MANAGER_CLOSE_TO_TRAY` | `features.close_to_tray` | `0` |
| `DOWNLOAD_MANAGER_NOTIFICATIONS` | `features.show_notifications` | `1` |
| `DOWNLOAD_MANAGER_AUTO_OPEN` | `features.auto_open_folder` | `0` |
| `DOWNLOAD_MANAGER_WATERMARK_REMOVAL` | `media.watermark_removal` | `0` |
| `DOWNLOAD_MANAGER_WATERMARK_POSITION` | `media.watermark_position` | `bottom-right` |
| `DOWNLOAD_MANAGER_WATERMARK_RATIO` | `media.watermark_ratio` | `0.20` |
| `DOWNLOAD_MANAGER_BRIDGE_TOKEN` | Fixed capture-bridge token | *(generated)* |

Boolean settings read `1` as on and anything else as off. Numeric settings are
parsed with `int()`/`float()`, so a malformed value raises at import.

There is **no** `DOWNLOAD_MANAGER_BRIDGE_PORT` or `DOWNLOAD_MANAGER_BRIDGE_HOST`.
The capture bridge is hardcoded to `http://127.0.0.1:8765`; see
[Browser Integration](../user-guide/browser-integration.md#bridge-address).

## Configuration Priority

1. Command-line arguments (highest)
2. `config.yaml`, merged over the defaults below
3. Environment variables
4. Built-in defaults (lowest)

Merging is a deep merge, so a file that sets only `download.workers` keeps every
other default.

## Example Configurations

### High-Performance (1 Gbps+)

```yaml
download:
  workers: 16
  chunk_size: 262144
```

Lower `chunk_size` trades throughput for smoother progress reporting on very
fast links.

### Unreliable Network

```yaml
download:
  timeout: 120
  max_redirects: 10
```

Resume is always on for supported servers; there is no toggle for it.

### Limited Bandwidth

```yaml
download:
  max_speed: 5242880   # 5 MiB/s
  workers: 2

network:
  bandwidth_schedule: "09:00-17:00=5242880,17:00-09:00=10485760"
```

### Privacy-Focused

```yaml
network:
  proxy: "socks5://127.0.0.1:9050"

features:
  show_notifications: false
  clipboard_monitor: false
```

To stop the capture bridge entirely, disable the browser extension rather than
looking for a port setting — there isn't one.

### Media Enthusiast

```yaml
media:
  watermark_removal: true
  watermark_position: bottom-right
  watermark_ratio: 0.15

download:
  checksum_algorithm: sha256
```

Format selection itself is not configurable — Aurelia prefers H.264/AAC in MP4
because HEVC often will not play in a default Windows player.