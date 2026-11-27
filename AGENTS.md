# AGENTS.md — Agent Instructions for Download Manager

This document provides context for AI agents and contributors working on the
Aurelia Download Manager codebase.

## Project Overview

Aurelia is a Python desktop download manager built on PySide6. It supports:
- Single-stream HTTP/HTTPS downloads with resume
- Parallel segmented downloads using HTTP Range requests
- Media extraction for YouTube, TikTok, Instagram, X, and similar sites via yt-dlp
- FFmpeg-backed video/audio merging
- Browser extension integration (Chrome/Edge/Firefox) via a local HTTP bridge
- Windows installer via Inno Setup + PyInstaller

### Media extraction notes

- URLs whose host serves a watch page rather than a media file are routed to
  yt-dlp. See `MEDIA_HOSTNAMES` in `download_manager/download_manager.py`.
- `curl-cffi` is a hard requirement for several of those sites. yt-dlp needs it
  to impersonate a browser TLS fingerprint; without it TikTok answers with an
  anti-bot challenge or HTTP 429. The dependency is declared as
  `yt-dlp[default,curl-cffi]`. Do not narrow it back to plain `yt-dlp`.
- Format selection prefers H.264/AAC in MP4. Do not relax this to a bare `bv*+ba/b`:
  several sites default to HEVC/H.265, which many Windows players cannot decode.
- Anti-bot and rate-limit failures are IP/network level, not link errors. They
  are translated by `_explain_extractor_error`; do not report them as bugs.

### Concurrency notes

- `DownloadQueue.start_all()` runs downloads in a `ThreadPoolExecutor` while the
  Qt GUI thread mutates and renders the same `DownloadStatus` objects.
- Each item owns its own cancel event (`DownloadStatus.ensure_cancel_event`).
  Do not key cancel events by `id()`; CPython reuses ids after GC, which would
  route a pause to an unrelated download.
- Pausing must go through `queue.pause_item()` / `queue.resume_item()`. Setting
  `is_paused` alone does not stop a running transfer.
- `save_to_file()` is called from worker and GUI threads. It is lock-guarded and
  writes atomically via a temp file; do not bypass it with direct file writes.
- Segment assembly stages into `<name>.merging` and moves into place, retaining
  the `.partN` segments on failure so a retry does not re-download.
  Segment files are NOT deleted when a segment worker fails; only the staging
  `.merging` file is discarded on merge error.

### Bridge security

- `browser_bridge.py` binds to loopback, but loopback is not sufficient: any web
  page can POST cross-origin to it. Every mutating request requires the
  `X-Aurelia-Token` header, and CORS reflects the caller's `Origin` rather than
  sending `*`.
- The `/token` endpoint hands out the shared secret, so it must only answer
  browser-extension origins, which a web page cannot forge. Do not relax this.

### Security notes

- `validate_url()` in `download_manager/url_validation.py` blocks downloads to
  loopback, link-local, private (RFC 1918), multicast, reserved, and other
  non-routable address ranges. This prevents the tool from being used as a port
  scanner or an internal-network foothold (SSRF). Do not add exemptions for
  "trusted" local addresses — any bypass is a vulnerability.
- `filename.py` sanitizes output names by stripping `< > : \ | / ? * " \n \r`
  and trailing dots/underscores, so a server-controlled `Content-Disposition`
  header cannot escape the output directory or overwrite system files.

## Project Structure

```
download_manager/
  __init__.py          — Package exports
  __main__.py          — Entry point: launches GUI
  app.py               — CLI entry point
  config.py            — Environment-driven configuration
  download_manager.py  — Core download orchestration
  download_worker.py   — Threaded byte-range segment download
  range_support.py     — Range request helpers
  resume.py            — Resume metadata persistence
  url_validation.py    — URL validation/sanitization
  filename.py          — Filename sanitization from URLs
  progress.py          — Progress/speed/ETA calculations
  models.py            — DownloadQueue dataclass and queue logic
  browser_bridge.py    — Local HTTP server for browser extension (token-authenticated)
  browser_service.py   — Background browser service runner
  browser_setup.py     — Browser extension installation helper
  ui/                  — PySide6 GUI components (see below)
  assets/              — SVG icons and static assets
  py.typed             — PEP 561 type marker

tests/                 — Unit tests (network-mocked)
installer/             — Windows installer scripts (Inno Setup, PyInstaller)
browser_extension/     — Chrome/Edge/Firefox extension (Manifest V3)
.github/workflows/     — CI/CD pipelines
```

### GUI layout

```
download_manager/ui/
  theme.py           — Palette tokens, DPI scaling helpers, css_color(),
                       build_stylesheet(). All widget colours live here.
  widgets.py         — Reusable widgets: metric_card, icon_button, shadow
  download_row.py    — One row in the download queue
  details_panel.py   — Metadata panel for the selected download
  settings_dialog.py — Tabbed settings dialog
  main_window.py     — DownloadWindow, launch_app()
```

`download_manager.ui` is type-checked by mypy like the rest of the package.

## Development Workflow

1. **Install dev dependencies:** `pip install -e ".[dev]"`
2. **Run tests:** `pytest tests/ -v`
3. **Run linter:** `ruff check . && ruff format --check .`
4. **Type check:** `mypy download_manager`
5. **Pre-commit:** `pre-commit run --all-files`

## Key Conventions

- Use `from __future__ import annotations` in all new modules
- Type hints are mandatory on all public functions
- Use `collections.abc.Callable` for callback type hints, not bare `callable`
- All network calls in tests must be mocked — never hit real URLs
- Keep line length at 100 characters (enforced by ruff)
- Follow the existing import ordering: stdlib → third-party → local

### GUI notes

- Never write a `try: from PySide6 import ... except ImportError:` shim.
  PySide6 is a hard runtime dependency, so the fallback classes are dead code.
- Colours belong in `theme.py` as named tokens, never as literals in QSS.
  Every colour the stylesheet emits must trace back to a module constant.
- `QColor` cannot parse CSS `rgba(...)`. Convert with `theme.css_color()`.
- Dynamic styling uses QSS *attribute* selectors (`[state="running"]`,
  `[class="secondary"]`, `[iconic="true"]`) to match `QWidget.setProperty`.
  The `.name` class syntax does not work.
- Use `theme.scale()` for any pixel value and `set_scale_factor()` at startup.
- Spell enums fully: `Qt.AlignmentFlag.AlignVCenter`, `QEasingCurve.Type.OutCubic`.
- `QWidget.setGraphicsEffect()` does not take ownership. Keep the effect in an
  instance attribute or it is garbage collected and the effect disappears.
- `QGridLayout.setColumnStretch()` on an index past the last used column creates
  a phantom trailing column. Only touch columns you have placed widgets in.
- All user-facing strings go through `tr()` with keys defined in every file
  under `i18n/translations/`.

## Testing

- Tests use `unittest` with `unittest.mock` for network isolation
- The mock helper `_make_response` in tests creates fresh `BytesIO` buffers
- Use `_make_urlopen_side_effect` for multi-threaded test scenarios
- Coverage target: 80% minimum (enforced in CI)
- `tests/test_ui.py` exercises the GUI on Qt's offscreen platform
  (`QT_QPA_PLATFORM=offscreen`). The `ui/` package is excluded from the coverage
  gate, so those tests are the only thing protecting the GUI.

## Build & Release

- Versioning follows semantic versioning (MAJOR.MINOR.PATCH)
- PyInstaller builds produce standalone Windows executables
- Inno Setup creates the installer from `setup.iss`
- Tag format for releases: `v0.1.0`
