# Media Downloads

## Supported Sites

Aurelia uses yt-dlp for media extraction, supporting 1000+ sites including:

| Category | Sites |
|----------|-------|
| **Video** | YouTube, Vimeo, Dailymotion, Twitch, TikTok, Instagram, Twitter/X, Reddit, Facebook, Bilibili, NicoNico |
| **Audio** | SoundCloud, Bandcamp, Mixcloud, Audiomack, Spotify (previews) |
| **Streaming** | Twitch VODs, YouTube Live (recorded), Vimeo Livestream |
| **Adult** | Many adult sites (see yt-dlp docs) |
| **Generic** | Any site with embedded media via generic extractor |

## How It Works

1. **URL Detection**: Aurelia checks if URL hostname matches known media sites
2. **Extraction**: yt-dlp fetches metadata and available formats
3. **Format Selection**: User chooses or auto-selects best format
4. **Download**: yt-dlp downloads video/audio streams
5. **Merging**: FFmpeg merges streams into single file (MP4/MKV)
6. **Post-processing**: Optional subtitle embedding, thumbnail embedding

## Format Selection

### Automatic (Default)

Aurelia prefers:
- **Video**: H.264 (AVC) in MP4 container
- **Audio**: AAC in MP4/M4A
- **Reason**: Maximum compatibility with Windows/macOS players

HEVC/H.265 formats are marked "needs modern player" and deprioritized.

### Manual Selection (CLI)

```bash
# List available formats
download-manager download "URL" --list-formats

# Output example:
# ID       Resolution  Codec      Container  Size      Note
# 137      1080p       avc1       mp4        45.2 MB   video only
# 248      1080p       vp9        webm       38.1 MB   video only
# 140      audio       mp4a       m4a        3.2 MB    audio only
# 251      audio       opus       webm       2.8 MB    audio only

# Download specific format
download-manager download "URL" -f "137+140"

# Best H.264 + best audio
download-manager download "URL" -f "bv*[vcodec^=avc1]+ba/b"

# Best quality (any codec)
download-manager download "URL" -f "bv+ba/b"
```

### Format Selector Syntax

| Selector | Meaning |
|----------|---------|
| `bv` | Best video only |
| `ba` | Best audio only |
| `bv+ba` | Best video + best audio (merged) |
| `bv*[vcodec^=avc1]` | Best H.264 video |
| `ba[acodec^=mp4a]` | Best AAC audio |
| `137+140` | Specific format IDs |
| `1080p` | Shortcut for 1080p video |
| `720p` | Shortcut for 720p video |
| `worst` | Lowest quality |

### GUI Format Selection

1. Add media URL to queue
2. Right-click → **Select Format** (or click format column)
3. Choose from dropdown:
   - Auto (H.264 preferred)
   - Best Quality
   - 1080p H.264
   - 720p H.264
   - Audio Only (M4A)
   - Custom (enter selector)

## Codec Compatibility

### Recommended (Auto-selected)

| Codec | Container | Windows | macOS | Linux | Notes |
|-------|-----------|---------|-------|-------|-------|
| H.264 (AVC) | MP4 | ✅ | ✅ | ✅ | Universal support |
| AAC | M4A/MP4 | ✅ | ✅ | ✅ | Universal support |

### May Require Modern Player

| Codec | Container | Windows | macOS | Linux | Notes |
|-------|-----------|---------|-------|-------|-------|
| HEVC (H.265) | MP4/MKV | ⚠️ | ✅ | ✅ | Needs HEVC extensions on Windows |
| VP9 | WebM | ✅ | ✅ | ✅ | Good browser support |
| AV1 | WebM/MP4 | ⚠️ | ✅ | ✅ | Very new, limited hardware decode |
| Opus | WebM/Ogg | ✅ | ✅ | ✅ | Excellent audio quality |

### Windows HEVC Support

To play HEVC on Windows:
1. Install **HEVC Video Extensions** from Microsoft Store ($0.99)
2. Or use VLC/MPV which include built-in decoders
3. Aurelia marks HEVC formats with "needs modern player" badge

## Audio Extraction

```bash
# Extract audio only (best quality)
download-manager download "URL" -f "ba" -o ~/Music

# Specific audio format
download-manager download "URL" -f "ba[ext=m4a]"

# Convert to MP3 (requires FFmpeg)
download-manager download "URL" -f "ba" --audio-format mp3
```

## Subtitles

```bash
# List available subtitles
download-manager download "URL" --list-subs

# Download with subtitles
download-manager download "URL" --sub-langs "en,es" --embed-subs

# Download subtitles only
download-manager download "URL" --write-subs --skip-download
```

## Thumbnails & Metadata

```bash
# Embed thumbnail in file
download-manager download "URL" --embed-thumbnail

# Add metadata (title, artist, etc.)
download-manager download "URL" --add-metadata
```

## Playlist Support

```bash
# Download entire playlist
download-manager download "https://youtube.com/playlist?list=PL..."

# Limit playlist items
download-manager download "URL" --playlist-items "1-5"

# Download playlist as separate files
download-manager download "URL" --no-playlist
```

## Live Streams

```bash
# Record live stream (Twitch, YouTube Live)
download-manager download "https://twitch.tv/channel" --live-from-start

# Wait for stream to start
download-manager download "URL" --wait-for-video 300
```

## Common Issues

### "Sign in to confirm you're not a bot" (YouTube)

YouTube requires authentication for some videos:

```bash
# Use cookies from browser
download-manager download "URL" --cookies-from-browser chrome

# Or export cookies.txt manually
download-manager download "URL" --cookies cookies.txt
```

### "This video is unavailable" / Geo-blocked

```bash
# Use proxy
download-manager download "URL" --proxy "http://proxy:8080"

# Or use VPN before downloading
```

### "Requested format not available"

The format may have been removed or is region-locked:

```bash
# List current formats
download-manager download "URL" --list-formats

# Use generic selector
download-manager download "URL" -f "bv+ba/b"
```

### Download Slow / Stalled

- Reduce segments: `-w 1`
- Check network: `curl -I "URL"`
- Try different format (smaller size)
- Use `--rate-limit` to prevent throttling

### FFmpeg Merge Fails

```bash
# Check FFmpeg version
ffmpeg -version

# Update imageio-ffmpeg
pip install -U imageio-ffmpeg

# Use system FFmpeg
export IMAGEIO_FFMPEG_EXE=/usr/bin/ffmpeg
```

## Adjusting yt-dlp Behaviour

Aurelia does not expose a `yt_dlp_args` setting or a `--ytdlp-args` flag.
Format selection is fixed to prefer H.264/AAC in MP4, because HEVC often will
not play in a default Windows player.

When a site needs different handling, adjust the request instead:

```yaml
# ~/.download_manager/config.yaml
network:
  custom_headers: "Cookie: session=abc"
  rate_limit_domains: "example.com=2097152"
  bandwidth_schedule: "09:00-17:00=5242880"
```

If a site still fails, check the extractor error message in the download details
panel — anti-bot and rate-limit responses are IP-level and usually need a proxy
rather than a config change.

## Legal Notice

**Only download content you own or have permission to download.**

- Respect copyright and terms of service
- YouTube ToS prohibits downloading without permission
- Many sites allow personal use only
- Commercial use typically requires licensing
- Check site-specific terms before downloading

Aurelia is a tool for managing downloads. Users are responsible for compliance with applicable laws and terms of service.