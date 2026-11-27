# CLI Reference

Exhaustive flag, option, and exit-code listing. For task-oriented walkthroughs
see [CLI Usage](../user-guide/cli.md).

## Command Structure

```bash
download-manager [GLOBAL_OPTIONS] COMMAND [COMMAND_OPTIONS] [ARGS]
```

Short alias: `download-manager`

## Global Options

| Option | Short | Description |
|--------|-------|-------------|
| `--verbose` | `-v` | Enable DEBUG logging |
| `--version` | `-V` | Show version and exit |
| `--help` | `-h` | Show help message |

## Commands

### `download` - Download URLs

```bash
download-manager download [OPTIONS] URLS...
```

#### Options

| Option | Short | Type | Default | Description |
|--------|-------|------|---------|-------------|
| `--output` | `-o` | `PATH` | `~/Downloads` | Output directory |
| `--workers` | `-w` | `INT` | `4` | Parallel segments (1-16) |
| `--format` | `-f` | `STR` | `auto` | Media format selector |
| `--list-formats` | | `FLAG` | `false` | List formats without downloading |
| `--no-resume` | | `FLAG` | `false` | Disable resume |
| `--no-segmented` | | `FLAG` | `false` | Force single-stream |
| `--proxy` | | `STR` | | Proxy URL |
| `--rate-limit` | | `STR` | | Max speed (e.g., `10M`) |
| `--headers` | | `JSON` | | Custom HTTP headers |
| `--priority` | | `INT` | `50` | Queue priority (0-100) |
| `--retries` | | `INT` | `3` | Max retry attempts |

#### Format Selector

```bash
# Auto (H.264 preferred)
download-manager download "URL" -f auto

# Best quality
download-manager download "URL" -f best

# Specific resolution
download-manager download "URL" -f 1080p

# H.264 only
download-manager download "URL" -f "bv*[vcodec^=avc1]+ba/b"

# Audio only
download-manager download "URL" -f "ba"

# Custom selector
download-manager download "URL" -f "137+140"
```

#### Examples

```bash
# Basic
download-manager download "https://example.com/file.zip"

# Multiple URLs
download-manager download "https://a.com/1.zip" "https://b.com/2.zip"

# Custom directory, 8 workers
download-manager download "URL" -o /data -w 8

# YouTube with format
download-manager download "https://youtu.be/VIDEO" -f "1080p H.264"

# With proxy and rate limit
download-manager download "URL" --proxy "http://p:8080" --rate-limit "5M"

# List formats
download-manager download "URL" --list-formats

# JSON headers
download-manager download "URL" --headers '{"Authorization": "Bearer xyz"}'
```

### `autostart` - Manage Auto-start

```bash
download-manager autostart [COMMAND]
```

#### Subcommands

| Command | Description |
|---------|-------------|
| `enable` | Enable auto-start at boot |
| `disable` | Disable auto-start |
| `status` | Show status (default) |

#### Examples

```bash
# Check status
download-manager autostart
download-manager autostart status

# Enable
download-manager autostart enable

# Disable
download-manager autostart disable
```

## Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Success |
| `1` | Failure (download error, or auto-start action did not take effect) |
| `2` | Unknown `autostart` action |

## Environment Variables

Aurelia reads its environment variables at import time. They supply **defaults**
— a value in `config.yaml` takes precedence over them.

| Variable | Description |
|----------|-------------|
| `DOWNLOAD_MANAGER_DIR` | Default download directory |
| `DOWNLOAD_MANAGER_QUEUE_PATH` | Queue file path |
| `DOWNLOAD_MANAGER_WORKERS` | Parallel segments per download |
| `DOWNLOAD_MANAGER_TIMEOUT` | HTTP timeout (seconds) |
| `DOWNLOAD_MANAGER_USER_AGENT` | Custom User-Agent |
| `DOWNLOAD_MANAGER_PROXY` / `DOWNLOAD_MANAGER_PROXY_AUTH` | Proxy URL and credentials |
| `DOWNLOAD_MANAGER_MAX_SPEED` | Global speed cap in bytes/second (`0` = unlimited) |
| `DOWNLOAD_MANAGER_BRIDGE_TOKEN` | Fixed capture-bridge token |
| `IMAGEIO_FFmpeg_EXE` | FFmpeg binary path |
| `HTTP_PROXY` / `HTTPS_PROXY` | Proxy settings honoured by libraries |

There is no `AURELIA_*` prefix and no `AURELIA_BRIDGE_PORT`; the capture bridge
address is fixed. See the
[Configuration Reference](configuration.md) for the full table.

## Logging

Log verbosity is set by flags, not environment variables.

```bash
# Verbose to console
download-manager -v download "URL"

# Verbose to file
download-manager -v download "URL" 2> download.log
```

## Configuration File

The CLI reads `~/.download_manager/config.yaml`, same as the GUI. See
[Configuration Reference](configuration.md).

Options precedence: CLI > config file > environment variables > defaults.

### PowerShell
```powershell
Download-Manager --help | Out-String | Invoke-Expression
# Or use PSReadLine completion
```