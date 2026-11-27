# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-09-30

### Added

- One-click video download with a quality picker, in the style of Internet
  Download Manager. The extension detects `<video>` players on any page and
  injects a download button; clicking it lists the available qualities and
  starts the download in a single click.
- `DownloadManager.probe_formats()` reports the available renditions for a URL
  without downloading, returning a normalised, best-first quality list with
  resolution, codec, container and size.
- `POST /formats` on the local bridge, used by the extension to populate the
  quality picker.
- Explicit format selection end-to-end: `download(..., media_format=...)`,
  `DownloadQueue.add_url(..., media_format=...)`, and a `format` field on
  `DownloadStatus` that persists across restarts.
- Unit tests covering format probing, choice ordering and de-duplication,
  label generation, selector resolution, queue round-tripping, and the
  `/formats` endpoint including its authorization and failure handling.

### Added

- `curl-cffi` support via the `yt-dlp[default,curl-cffi]` extra, which supplies
  the browser TLS impersonation required by sites such as TikTok. Without it,
  extraction fails with an anti-bot challenge or HTTP 429.
- Media extraction now covers TikTok, Instagram, X, Reddit, Vimeo, Twitch,
  SoundCloud, Dailymotion and Tumblr in addition to YouTube, selected by host.
- Shared-secret token plus restricted CORS on the browser capture bridge, with
  a `/token` endpoint restricted to browser-extension origins.
- 64 KiB cap on bridge request payloads.
- Unit tests for media routing, extractor error reporting, queue resilience
  under failure, single-item pause/resume, and bridge authentication.

### Fixed

- Media URLs (TikTok and others) were fetched as plain HTTP, saving the watch
  page HTML instead of a video. They are now routed to the yt-dlp extractor.
- The result of an extraction was chosen by scanning the output directory, which
  could return an unrelated file. It now uses the paths yt-dlp actually wrote.
- A yt-dlp failure escaped the queue worker and killed the queue thread,
  silently abandoning every remaining download in the batch.
- Pause, resume and remove buttons in a download row raised
  `AttributeError: 'bool' object has no attribute ...` because the Qt `clicked`
  signal's `checked` argument overrode the handler's bound item.
- Pausing a single item only set a flag and never signalled the running
  download, so the transfer continued to completion.
- Cancel events were keyed by `id()`, which CPython reuses after garbage
  collection and could therefore route a pause to an unrelated download. Events
  now live on the item itself.
- `DownloadQueue.save_to_file` was written concurrently by worker and GUI
  threads without locking, which could truncate or corrupt the queue. Writes
  are now serialised and atomic.
- Queue persistence ran on every progress callback, saturating disk I/O with
  many concurrent workers. It is now throttled to once per second.
- Segment assembly appended directly to the target and deleted each segment as
  it was consumed, so an interrupted merge destroyed the only copy of the data.
  The merge is now staged and moved into place atomically, and segments are
  retained if it fails.
- Merging segments for a resumed download discarded the bytes already on disk.
- Extracted media is normalised to H.264/AAC where available, instead of
  defaulting to HEVC/H.265 that many Windows players cannot decode.
- Titles such as `"#ddg #fyp "` produced unusable names like
  `"#ddg #fyp .mp4"`.
- Extractor failures now report an actionable message instead of a raw
  extractor traceback, and yt-dlp's duplicate console output is routed through
  the application logger.

### Added (documentation)

- **LICENSE** file (MIT).
- **AGENTS.md** with project architecture, workflow, and conventions for AI agents.
- **CONTRIBUTING.md** with development setup and PR process.
- **CODE_OF_CONDUCT.md** adopting the Contributor Covenant.
- `.editorconfig` and `.gitattributes` for consistent editor and VCS settings.
- `.pre-commit-config.yaml` with ruff, mypy, codespell, and trailing-whitespace hooks.
- GitHub Actions CI workflow (`.github/workflows/CI.yml`) for lint, type-check, test, build, and release.
- `[project.optional-dependencies]` for `dev`, `test`, and `lint` in `pyproject.toml`.
- `[tool.ruff]`, `[tool.mypy]`, `[tool.coverage]`, and `[tool.pytest.ini_options]` configurations.
- `py.typed` marker file for PEP 561 compliance.
- `ProgressCallback` type alias in `download_worker.py`.
- Support for `Callable` type hints replacing bare `callable`.
- `format_speed` now supports B/s, KB/s, MB/s, GB/s, and TB/s units.
- `format_bytes` helper function for human-readable file sizes.
- Network-mocked unit tests for all download manager operations.
- Download worker unit tests.

### Changed

- `pyproject.toml` now includes subpackages (`download_manager.ui`, `download_manager.assets`) in packaging, fixing a critical bug where the GUI and assets were excluded from installed packages.
- `download_worker.DownloadWorker` now streams chunk-by-chunk instead of reading entire segments into memory.
- `download_worker.DownloadWorker` now supports `progress_callback` and `cancel_event` parameters.
- `download_manager.DownloadManager.download()` now performs server capability probing (HEAD request) and uses parallel segmented downloads when range requests are supported.
- `download_manager.DownloadManager.download_to_path()` raises exceptions on network errors instead of silently returning partial state; partial state is still persisted for resume.
- `models.DownloadQueue.start_all()` now catches specific exception types instead of broad `Exception`.
- `.gitignore` expanded to cover build artifacts, IDE files, environment files, and installer artifacts.

### Removed

- Dead code in `download_manager.download()`: `build_ranges` and `load_resume_state` results are now used or removed.
- Unused `ProgressCallback` import in `download_manager.py`.

## [0.1.0] - 2025-09-25

### Added

- Initial project scaffold with PySide6 desktop GUI.
- HTTP/HTTPS URL validation with sanitization.
- Single-stream download with resume support via Range headers.
- Segmented download framework (`DownloadWorker`, `build_ranges`).
- Download queue with priority ordering, pause/resume, and retry logic.
- Progress, speed, and ETA reporting.
- YouTube media extraction via yt-dlp with FFmpeg-backed merging.
- Browser extension (Manifest V3) for Chrome/Edge/Firefox download capture.
- Local HTTP bridge server for browser integration.
- Windows installer with Inno Setup and PyInstaller.
