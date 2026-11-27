# Aurelia Download Manager — Architecture

## Overview

Aurelia is a Python desktop download manager built on PySide6. It supports
single-stream HTTP/HTTPS downloads with resume, parallel segmented downloads
using HTTP Range requests, YouTube media extraction via yt-dlp, and a browser
extension that captures browser-initiated downloads.

## Architecture Diagram

```
┌──────────────────────────────────────────────────┐
│  Browser Extension (Manifest V3)                 │
│  • service_worker.js                              │
│  • capture.html / popup.html                      │
│      │                                            │
│      ▼ POST /capture {url}                        │
│  ┌──────────┐    localhost:8765                    │
│  │Browser   │                                    │
│  │Bridge    │── callback(url)                    │
│  │HTTP      │                                   │
│  │Server    │                                    │
└────────────┴──────────────────────────────────────┘
               │
               ▼ starts download
┌──────────────────────────────────────────────────┐
│  DownloadManager                                  │
│  ┌──────────────────────────────────────────┐    │
│  │ _probe_server() — HEAD request          │    │
│  │   returns (total_size, range_supported) │    │
│  └──────────────────────────────────────────┘    │
│  ┌──────────────────────────────────────────┐    │
│  │ _download_segmented()                   │    │
│  │   • build_ranges(total, N)              │    │
│  │   • DownloadWorker[0..N-1] (threads)    │    │
│  │   • combine .partN files → target       │    │
│  └──────────────────────────────────────────┘    │
│  ┌──────────────────────────────────────────┐    │
│  │ download_to_path() — single-stream       │    │
│  │   with Range header resume fallback     │    │
│  └──────────────────────────────────────────┘    │
│  ┌──────────────────────────────────────────┐    │
│  │ _download_youtube() — yt-dlp + ffmpeg   │    │
│  └──────────────────────────────────────────┘    │
└──────────────────────────────────────────────────┘
               │
               ▼
┌──────────────────────────────────────────────────┐
│  DownloadQueue (models.py)                       │
│  • Priority-ordered download list                │
│  • Persistence to queue.json                     │
│  • Pause, resume, retry, cancel                  │
│  • start_all() — ThreadPoolExecutor orchestrator  │
└──────────────────────────────────────────────────┘
               │
               ▼
┌──────────────────────────────────────────────────┐
│  PySide6 GUI (ui/main_window.py)                 │
│  • DownloadWindow (QMainWindow)                  │
│  • DownloadRowWidget                            │
│  • DownloadDetailsPanel                         │
│  • Metrics dashboard                            │
└──────────────────────────────────────────────────┘
```

## Key Components

### Download Orchestration (`download_manager.py`)

1. **`download(url, output_dir, workers)`** — Entry point for a single URL.
   Probes the server via HEAD to check range support and total size.
   If range requests are supported and `workers > 1`, delegates to
   `_download_segmented()`. Otherwise falls back to `download_to_path()`.

2. **`_download_segmented(url, target_path, total_size, num_segments)`** —
   Splits the file into `num_segments` byte ranges using `build_ranges()`,
   downloads each in parallel via `DownloadWorker` threads, then concatenates
   the `.partN` segment files in order. Progress from all segments is
   aggregated and reported through a single callback.

3. **`download_to_path(url, destination, progress_callback, resume_from)`** —
   Single-stream HTTP download with resume support via the `Range` header.
   Writes a `.resume.json` sidecar for crash recovery. Falls back when
   the server doesn't support range requests.

4. **`_download_youtube(url, target_path)`** — Delegates to `yt-dlp` for
   media extraction, with optional FFmpeg merging of video+audio streams.

### Download Worker (`download_worker.py`)

A `threading.Thread` subclass that downloads a single `[start, end]` byte range.
Streams chunks to avoid high memory usage, supports progress callbacks and
cancellation via `threading.Event`.

### Range Support (`range_support.py`)

- `supports_range(headers)` — checks `Accept-Ranges: bytes` or `Content-Range`
- `build_ranges(total, parts)` — splits a file size into equal N parts

### Queue & Persistence (`models.py`)

`DownloadQueue` manages the list of `DownloadStatus` items with:
- Priority-ordered execution
- JSON persistence to disk
- Pause, resume, retry, and cancel semantics
- `start_all(manager)` — runs downloads concurrently via `ThreadPoolExecutor`

### Browser Bridge (`browser_bridge.py`)

A `ThreadingHTTPServer` that listens on `127.0.0.1:8765` and exposes:
- `GET /health` — liveness check
- `POST /capture` — accepts `{url: "..."}` from the browser extension
- `OPTIONS *` — CORS preflight

The browser extension calls `/capture` which triggers a download via callback.

### Resume Metadata (`resume.py`)

Writes/reads `.resume.json` sidecar files containing `downloaded_bytes` for
crash recovery.

## Data Flow

```
User adds URL → DownloadQueue.add_url() → queue.json
                          │
User clicks Start → queue.start_all(manager)
                          ↓
        ┌─────────────────────────────────┐
        │ DownloadManager.download(url)   │
        │ 1. HEAD probe (size, range)     │
        │ 2. Segmented or single-stream   │
        │ 3. Progress callback → update   │
        │ 4. Save .resume.json            │
        └─────────────────────────────────┘
                          ↓
   QMainWindow refresh timer (400ms) updates UI
```

## Testing Strategy

- All network calls are mocked via `unittest.mock.patch`
- Tests use a `_make_response` helper that creates fresh `BytesIO` buffers
- Multi-threaded tests use `side_effect` to avoid shared-state race conditions
- Coverage target: 80% minimum (enforced in CI)
