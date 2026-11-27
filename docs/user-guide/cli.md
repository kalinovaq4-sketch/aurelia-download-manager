# CLI Usage

Practical walkthroughs. For the exhaustive flag and exit-code listing see
[CLI Reference](../reference/cli.md).

## Commands

```bash
download-manager [OPTIONS] COMMAND [ARGS]...
```

### Global Options

| Option | Description |
|--------|-------------|
| `-v, --verbose` | Enable DEBUG logging |
| `-V, --version` | Show version and exit |
| `-h, --help` | Show help message |

### `download` Command

Download one or more HTTP(S) URLs.

```bash
download-manager download [OPTIONS] URLS...
```

#### Options

| Option | Description |
|--------|-------------|
| `-o, --output PATH` | Output directory (default: `~/Downloads`) |
| `-w, --workers INTEGER` | Number of parallel segments 1-16 (default: 4) |
| `-f, --format SELECTOR` | Media format selector for yt-dlp URLs |
| `--list-formats` | List available formats without downloading |
| `--no-resume` | Disable resume, start fresh download |
| `--no-segmented` | Force single-stream download |
| `--proxy URL` | HTTP/HTTPS proxy URL |
| `--rate-limit RATE` | Maximum download speed (e.g., `10M`, `500K`) |
| `--headers HEADERS` | Custom HTTP headers (JSON format) |

#### Format Selector Examples

```bash
# Best H.264 video + best audio
download-manager download "URL" -f "bv*[vcodec^=avc1]+ba/b"

# Specific resolution
download-manager download "URL" -f "1080p"

# Best video + best audio (any codec)
download-manager download "URL" -f "bv+ba/b"

# Audio only
download-manager download "URL" -f "ba"

# List formats
download-manager download "URL" --list-formats
```

#### Examples

```bash
# Basic download
download-manager download "https://example.com/file.zip"

# Multiple URLs
download-manager download "https://example.com/file1.zip" "https://example.com/file2.zip"

# To specific directory with 8 workers
download-manager download "https://example.com/large.iso" -o /data/downloads -w 8

# YouTube with format selection
download-manager download "https://youtube.com/watch?v=VIDEO_ID" -f "1080p H.264"

# With proxy
download-manager download "https://example.com/file.zip" --proxy "http://proxy:8080"

# Rate limited
download-manager download "https://example.com/file.zip" --rate-limit "5M"
```

### `autostart` Command

Manage OS auto-start for the browser capture service.

```bash
download-manager autostart [COMMAND]
```

#### Subcommands

| Command | Description |
|---------|-------------|
| `enable` | Enable auto-start at boot |
| `disable` | Disable auto-start |
| `status` | Show current auto-start status (default) |

#### Examples

```bash
# Check status
download-manager autostart status
download-manager autostart

# Enable
download-manager autostart enable

# Disable
download-manager autostart disable
```

## Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Failure (download error, or auto-start action did not take effect) |
| 2 | Unknown `autostart` action |

`autostart status` exits `1` when auto-start is disabled, which is the only case
where `1` does not mean an error.

## Logging

```bash
# Debug logging to console
download-manager -v download "URL"

# Debug logging to file
download-manager -v download "URL" 2> debug.log
```

Verbosity is set by the `-v`/`--verbose` flag only. There is no log-level or
log-format environment variable.

## Shell Completion

None. The CLI uses `argparse` and registers no completion hooks, so there is no
`_AURELIA_COMPLETE` variable. Bash and Zsh will fall back to completing flags
from `--help`.