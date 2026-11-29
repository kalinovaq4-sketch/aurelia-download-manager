# Apache License
#
# Copyright (c) 2025 AditSoft Technologies Ltd.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from email.message import Message
from pathlib import Path
from typing import Any, cast
from urllib import request
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from .bandwidth import BandwidthLimiter
from .categories import MEDIA_HOSTNAMES, category_directory, category_for_url
from .config import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_MAX_CONCURRENT_DOWNLOADS,
    DEFAULT_MAX_DOWNLOAD_SPEED,
    DEFAULT_MAX_WORKERS,
    DEFAULT_TIMEOUT,
    DEFAULT_WATERMARK_POSITION,
    DEFAULT_WATERMARK_RATIO,
    DEFAULT_WATERMARK_REMOVAL,
    DEFAULT_WORKERS,
    DEFAULT_YT_DLP_BUFFER_SIZE,
    DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS,
    DEFAULT_YT_DLP_HTTP_CHUNK_SIZE,
    DEFAULT_YT_DLP_RETRIES,
    ensure_download_directory,
)
from .converter import VIDEO_EXTENSIONS, ConversionError, MediaConverter, get_profile
from .download_worker import DownloadWorker, _get_or_create_session, preallocate_target_file
from .ffmpeg_tools import find_ffmpeg as _locate_ffmpeg
from .filename import filename_from_url, sanitize_filename
from .range_support import build_ranges, supports_range
from .resume import save_resume_state
from .universal_extractor import (
    UniversalMediaExtractor,
    extract_direct_stream_urls,
    is_manifest_url,
    resolve_link,
    sanitize_request_headers,
)
from .url_validation import validate_url
from .watermark_remover import WatermarkConfig, WatermarkRemover

_ORIGINAL_URLOPEN = request.urlopen

logger = logging.getLogger(__name__)

UserAgent = "AureliaDownloadManager/1.0"
MIN_SEGMENT_SIZE_BYTES = 4 * 1024 * 1024


class _YtdlpLoggerAdapter:
    """Route yt-dlp's own console output through the application logger.

    Without this, yt-dlp writes ``ERROR:`` lines straight to stderr, duplicating
    and competing with the application's own logging.
    """

    def debug(self, message: str) -> None:
        logger.debug("yt-dlp: %s", message)

    def info(self, message: str) -> None:
        logger.info("yt-dlp: %s", message)

    def warning(self, message: str) -> None:
        logger.warning("yt-dlp: %s", message)

    def error(self, message: str) -> None:
        logger.error("yt-dlp: %s", message)


def _coerce_int(value: object, default: int = 0) -> int:
    """Best-effort integer conversion for values reported by external sources.

    yt-dlp reports byte counts as floats for HLS/DASH fragments (e.g. ``'68352.0'``)
    and as strings for some extractors, so a plain ``int()`` raises. Non-numeric or
    unparseable values fall back to ``default`` rather than aborting a download.
    """
    if value is None or value == "":
        return default
    if isinstance(value, int | float):
        try:
            return int(value)
        except (OverflowError, ValueError):
            return default
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            try:
                return int(float(value))
            except ValueError:
                return default
    return default


def _format_label(has_video: bool, height: int | None, vcodec: str) -> str:
    """Human-readable quality label, e.g. ``1080p HEVC`` or ``Audio only``."""
    if not has_video:
        return "Audio only"
    codec = "H.264" if vcodec in {"h264", "avc1"} else "HEVC" if vcodec in {"h265", "hevc"} else ""
    if not height:
        return f"Original{f' {codec}' if codec else ''}"
    return f"{height}p{f' {codec}' if codec else ''}"


def build_format_choices(info: dict[str, Any]) -> list[dict[str, object]]:
    """Convert yt-dlp format metadata into a user-facing quality list.

    Uses IDM-grade deduplication (one clean option per height tier) with
    combined video+audio sizes. Falls back to the legacy per-codec listing
    when the new dedup produces no entries.
    """
    from .universal_extractor import deduplicate_video_formats

    duration = float(info.get("duration") or 0.0) or None
    # Estimate best audio size for combined-size calculation
    best_audio_size = 0
    for entry in info.get("formats") or []:
        if not isinstance(entry, dict):
            continue
        acodec = str(entry.get("acodec") or "none")
        if acodec != "none":
            size = _estimate_entry_size(entry, duration)
            if size > best_audio_size:
                best_audio_size = size

    deduped = deduplicate_video_formats(
        list(info.get("formats") or []), duration=duration, best_audio_size=best_audio_size
    )
    if deduped:
        return deduped

    # Legacy fallback path
    choices: list[dict[str, object]] = []
    seen: set[tuple[str, int | None, str]] = set()

    for entry in info.get("formats") or []:
        if not isinstance(entry, dict):
            continue
        vcodec = str(entry.get("vcodec") or "none")
        acodec = str(entry.get("acodec") or "none")
        if vcodec == "none" and acodec == "none":
            continue
        height = entry.get("height")
        height_value = int(height) if isinstance(height, int) else None
        ext = str(entry.get("ext") or "").lower()
        exact_size = entry.get("filesize")
        approximate_size = entry.get("filesize_approx")
        size_value = exact_size or approximate_size
        size = int(size_value) if isinstance(size_value, (int, float)) else 0
        has_video = vcodec != "none"

        # Collapse the per-codec variants yt-dlp lists for a single rendition.
        key = (ext, height_value, "avc1" if vcodec in {"h264", "avc1"} else vcodec)
        if key in seen:
            continue
        seen.add(key)

        choices.append(
            {
                "format_id": str(entry.get("format_id") or ""),
                "label": _format_label(has_video, height_value, vcodec),
                "ext": ext,
                "height": height_value,
                "vcodec": vcodec,
                "acodec": acodec,
                "has_video": has_video,
                "filesize": int(size) if isinstance(size, (int, float)) else 0,
                "size_is_approximate": not bool(exact_size) and bool(approximate_size),
                "selector": (
                    str(entry.get("format_id") or "") + "+bestaudio/best"
                    if has_video and acodec == "none"
                    else str(entry.get("format_id") or "")
                ),
                "compatible": vcodec in {"h264", "avc1", "none"},
            }
        )

    def _sort_key(choice: dict[str, object]) -> tuple[bool, int]:
        height = choice.get("height")
        return (bool(choice.get("has_video")), int(height) if isinstance(height, int) else 0)

    choices.sort(key=_sort_key, reverse=True)
    return choices


def _estimate_entry_size(entry: dict[str, object], duration: float | None) -> int:
    """Best-effort byte size for one format entry (legacy fallback path)."""
    exact = entry.get("filesize")
    approx = entry.get("filesize_approx")
    if isinstance(exact, (int, float)) and exact > 0:
        return int(exact)
    if isinstance(approx, (int, float)) and approx > 0:
        return int(approx)
    tbr = entry.get("tbr")
    if duration and isinstance(tbr, (int, float)) and tbr > 0:
        return int((tbr * 1000 / 8) * duration)
    return 0


def _selected_stream_codecs(info: dict[str, Any]) -> tuple[bool, str, str]:
    """Return whether codec metadata exists and the selected video/audio codecs."""
    candidates = [info]
    for key in ("requested_formats", "requested_downloads"):
        value = info.get(key)
        if isinstance(value, list):
            candidates.extend(item for item in value if isinstance(item, dict))

    has_metadata = any("vcodec" in item or "acodec" in item for item in candidates)
    video_codec = ""
    audio_codec = ""
    for item in candidates:
        candidate_video = str(item.get("vcodec") or "").lower()
        candidate_audio = str(item.get("acodec") or "").lower()
        if not video_codec and candidate_video not in {"", "none"}:
            video_codec = candidate_video
        if not audio_codec and candidate_audio not in {"", "none"}:
            audio_codec = candidate_audio
    return has_metadata, video_codec, audio_codec


def _reserve_mp4_target(source: Path) -> tuple[Path, bool]:
    """Reserve a collision-free MP4 destination; keep an existing MP4 in place."""
    if source.suffix.lower() == ".mp4":
        return source, False

    candidate = source.with_suffix(".mp4")
    suffix = 1
    while True:
        try:
            with candidate.open("xb"):
                pass
            return candidate, True
        except FileExistsError:
            candidate = source.with_name(f"{source.stem} (converted {suffix}).mp4")
            suffix += 1


def _normalize_video_to_mp4(
    source: Path,
    info: dict[str, Any],
    ffmpeg_path: str,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Produce an MP4 with H.264/AAC, copying compatible streams when possible."""
    has_metadata, video_codec, audio_codec = _selected_stream_codecs(info)
    if source.suffix.lower() not in VIDEO_EXTENSIONS or (has_metadata and not video_codec):
        return source

    target, reserved_target = _reserve_mp4_target(source)
    compatible_codecs = (
        bool(video_codec and audio_codec)
        and video_codec.startswith(("h264", "avc1"))
        and audio_codec.startswith(("aac", "mp4a"))
    )
    converter = MediaConverter(ffmpeg_path=ffmpeg_path)
    copy_profile = replace(get_profile("mp4"), video_codec="copy", audio_codec="copy")
    succeeded = False
    try:
        with tempfile.TemporaryDirectory(prefix=".aurelia-mp4-", dir=source.parent) as directory:
            converted_path = Path(directory) / "normalized.mp4"
            if compatible_codecs:
                try:
                    converter.run(
                        source,
                        copy_profile,
                        target=converted_path,
                        cancel_event=cancel_event,
                        overwrite=True,
                    )
                except InterruptedError:
                    raise
                except (ConversionError, OSError):
                    converter.run(
                        source,
                        "mp4",
                        target=converted_path,
                        cancel_event=cancel_event,
                        overwrite=True,
                    )
            else:
                converter.run(
                    source,
                    "mp4",
                    target=converted_path,
                    cancel_event=cancel_event,
                    overwrite=True,
                )

            os.replace(converted_path, target)
            if target != source:
                try:
                    source.unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("Could not remove normalized source %s: %s", source, exc)
            succeeded = True
        return target
    finally:
        if reserved_target and not succeeded:
            target.unlink(missing_ok=True)


def _finalize_media_output(
    source: str | Path,
    convert_profile: str | None,
    convert_quality: str | None,
    cancel_event: threading.Event | None,
) -> str:
    path = Path(source)
    if convert_profile == "mp3" or path.suffix.lower() in {
        ".mp3",
        ".m4a",
        ".aac",
        ".opus",
        ".ogg",
        ".oga",
        ".wav",
        ".flac",
        ".wma",
    }:
        from .audio_converter import convert_to_mp3

        return str(convert_to_mp3(path, convert_quality, cancel_event))
    if path.suffix.lower() in VIDEO_EXTENSIONS:
        ffmpeg_path = DownloadManager._find_ffmpeg()
        if ffmpeg_path is None:
            raise RuntimeError("FFmpeg is required to produce a compatible MP4 video download.")
        return str(_normalize_video_to_mp4(path, {}, ffmpeg_path, cancel_event))
    return str(path)


def _tune_socket(response: Any) -> None:
    """Optimize the underlying socket for high-throughput downloads."""
    sock = getattr(response, "sock", None)
    if sock is None:
        return
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    with contextlib.suppress(OSError):
        # 16 MB receive buffer for high-latency international servers
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
    with contextlib.suppress(OSError):
        # 16 MB send buffer
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024 * 1024)


class DownloadManager:
    """High-performance download manager with resume and parallel segmented download.

    Supports single-stream HTTP/HTTPS downloads with resume, parallel segmented
    downloads using HTTP Range requests, and media extraction (YouTube, TikTok,
    Instagram, X, etc.) via yt-dlp.
    """

    def __init__(
        self, output_dir: str | os.PathLike[str] | None = None, workers: int | None = None
    ):
        self.output_dir: str = ensure_download_directory(output_dir).as_posix()
        self.workers: int = min(
            DEFAULT_MAX_WORKERS, max(1, workers if workers is not None else DEFAULT_WORKERS)
        )
        self.max_workers: int = DEFAULT_MAX_WORKERS
        self.max_concurrent_downloads: int = DEFAULT_MAX_CONCURRENT_DOWNLOADS
        self.chunk_size: int = max(64 * 1024, DEFAULT_CHUNK_SIZE)
        self.timeout: int = max(5, DEFAULT_TIMEOUT)
        self.max_download_speed = DEFAULT_MAX_DOWNLOAD_SPEED
        self._target_reservation_lock = threading.Lock()
        self._reserved_output_paths: set[Path] = set()
        self.watermark_remover: WatermarkRemover | None = (
            WatermarkRemover(
                enabled=True,
                config=WatermarkConfig(
                    position=DEFAULT_WATERMARK_POSITION,
                    area_ratio=DEFAULT_WATERMARK_RATIO,
                ),
            )
            if DEFAULT_WATERMARK_REMOVAL
            else None
        )
        # yt-dlp accelerated fragment download settings
        self.yt_dlp_concurrent_fragments: int = DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS
        self.yt_dlp_buffer_size: int = DEFAULT_YT_DLP_BUFFER_SIZE
        self.yt_dlp_http_chunk_size: int = DEFAULT_YT_DLP_HTTP_CHUNK_SIZE
        self.yt_dlp_retries: int = DEFAULT_YT_DLP_RETRIES
        logger.debug(
            "DownloadManager initialised (output_dir=%s, workers=%d, max_workers=%d, max_concurrent_downloads=%d, chunk_size=%d, timeout=%d)",
            self.output_dir,
            self.workers,
            self.max_workers,
            self.max_concurrent_downloads,
            self.chunk_size,
            self.timeout,
        )

    def set_max_download_speed(self, bytes_per_second: int) -> None:
        """Set the per-download speed limit; zero disables limiting."""
        if bytes_per_second < 0:
            raise ValueError("Download speed limit cannot be negative.")
        self.max_download_speed = int(bytes_per_second)

    def shutdown(self) -> None:
        """Clean up resources on application shutdown."""
        pass

    def _read_response_total_size(self, response: Any) -> int:
        headers = getattr(response, "headers", {})
        if hasattr(headers, "get"):
            content_range = headers.get("Content-Range")
            if content_range:
                try:
                    return int(content_range.rsplit("/", 1)[1])
                except ValueError:
                    pass
            content_length = headers.get("Content-Length")
            try:
                return int(content_length) if content_length is not None else 0
            except (TypeError, ValueError):
                return 0
        return 0

    def _resolve_target(self, url: str, destination: str | os.PathLike[str] | None) -> str:
        validated_url = validate_url(url)
        if destination is None:
            return self._unique_target_path(
                os.path.join(self.output_dir, filename_from_url(validated_url))
            )

        target = str(destination)
        if os.path.isdir(target):
            return self._unique_target_path(os.path.join(target, filename_from_url(validated_url)))
        if target.endswith(os.sep) or target.endswith("/"):
            return self._unique_target_path(os.path.join(target, filename_from_url(validated_url)))
        return target

    def _unique_target_path(self, target: str) -> str:
        """Reserve a collision-free target for an auto-generated output name."""
        path = Path(target)
        with self._target_reservation_lock:
            candidate = path
            stem = path.stem
            suffix = path.suffix
            counter = 1
            while candidate.exists() or candidate in self._reserved_output_paths:
                candidate = path.parent / f"{stem} ({counter}){suffix}"
                counter += 1
            self._reserved_output_paths.add(candidate)
            return str(candidate)

    @staticmethod
    def _is_youtube_url(url: str) -> bool:
        """Return ``True`` for media sites and likely watch-page URLs.

        yt-dlp's generic extractor supports more than the known-host list. Send
        extensionless and webpage URLs through it, while keeping file-like URLs
        on the direct HTTP path unless their host is a known media site.
        """
        hostname = (urlsplit(url).hostname or "").lower()
        if hostname.startswith("www."):
            hostname = hostname[4:]
        if hostname in MEDIA_HOSTNAMES or any(
            hostname.endswith("." + domain) for domain in MEDIA_HOSTNAMES
        ):
            return True

        last_segment = urlsplit(url).path.rsplit("/", 1)[-1].lower()
        if "." not in last_segment:
            return True
        extension = last_segment.rsplit(".", 1)[-1]
        return extension in {
            "ashx",
            "asp",
            "aspx",
            "cgi",
            "htm",
            "html",
            "jsp",
            "jspx",
            "m3u8",
            "mpd",
            "php",
        }

    @staticmethod
    def _yt_dlp_supports_url(url: str) -> bool:
        """Return true only when yt-dlp has a specific extractor for the URL."""
        last_segment = urlsplit(url).path.rsplit("/", 1)[-1].lower()
        if "." in last_segment:
            extension = last_segment.rsplit(".", 1)[-1]
            if extension in {"mp4", "webm", "mkv", "flv", "mov", "mp3", "m4a", "m3u8", "mpd"}:
                return False
        try:
            import yt_dlp

            for extractor in yt_dlp.gen_extractors():
                if getattr(extractor, "IE_NAME", "") == "Generic":
                    continue
                if extractor.suitable(url):
                    return True
        except (ImportError, AttributeError, RuntimeError, TypeError):
            return False
        return False

    @staticmethod
    def _find_ffmpeg() -> str | None:
        return _locate_ffmpeg()

    @staticmethod
    def _find_js_runtime() -> str | None:
        """Locate a JavaScript runtime yt-dlp can use for signature deciphering.

        YouTube extraction without a JS runtime is deprecated and silently loses
        formats, so look beyond ``PATH``: WinGet installs Deno into a versioned
        package directory that a process started before the install will not see.
        """
        installed = shutil.which("deno")
        if installed:
            return installed
        winget_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if not winget_root.is_dir():
            return None
        for candidate in winget_root.glob("DenoLand.Deno_*/deno.exe"):
            if candidate.is_file():
                return str(candidate)
        return None

    @staticmethod
    def _js_runtime_options() -> dict[str, object]:
        """Return the ``js_runtimes`` yt-dlp option block, empty when none is found."""
        deno = DownloadManager._find_js_runtime()
        if deno is None:
            return {}
        return {"js_runtimes": {"deno": {"path": deno}}}

    @staticmethod
    def _fast_extractor_args() -> dict[str, object]:
        """Prefer client handshakes that do not need a JS runtime.

        yt-dlp's default client list tries the full browser first, which means a
        signature-cipher round-trip on every probe. Multiple lightweight clients
        (Android, tv_embedded, iOS, web) are tried in sequence so quality scanning
        exposes all resolution tiers including adaptive video-only streams.
        """
        return {
            "youtube": [
                "player_client=android",
                "player_client=tv_embedded",
                "player_client=ios",
                "player_client=web",
            ],
            "youtubepref": ["player_client=android"],
        }

    @staticmethod
    def _resolve_format(media_format: str | None, has_ffmpeg: bool) -> str:
        """Build the yt-dlp format selector.

        An explicit user choice wins. Otherwise prefer H.264/AAC in MP4, because
        several sites default to HEVC/H.265 which many Windows players cannot
        decode.
        """
        if media_format:
            return media_format
        if has_ffmpeg:
            return (
                "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/"
                "b[ext=mp4][vcodec^=avc1][acodec^=mp4a]/"
                "bv*[vcodec^=h264]+ba[acodec^=aac]/"
                "b[ext=mp4][vcodec^=h264][acodec^=aac]/bv*+ba/b"
            )
        return (
            "b[ext=mp4][vcodec^=avc1][acodec^=mp4a]/"
            "b[ext=mp4][vcodec^=h264][acodec^=aac]/b[ext=mp4]/b"
        )

    def probe_formats(self, url: str) -> dict[str, object]:
        """Return the downloadable formats for *url* without downloading.

        Used by the browser extension to populate its quality picker. The probe
        is a network round-trip that can take several seconds, so it prefers
        extractor clients that do not need a JS runtime (see
        :meth:`_fast_extractor_args`).
        """
        url = validate_url(url)
        try:
            import yt_dlp
        except ImportError as exc:
            raise RuntimeError("Probing media requires the yt-dlp package.") from exc

        options: Any = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "logger": _YtdlpLoggerAdapter(),
            "socket_timeout": 8,
            "extractor_args": self._fast_extractor_args(),
            **self._js_runtime_options(),
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            try:
                info = downloader.extract_info(url, download=False) or {}
            except getattr(yt_dlp, "DownloadError", RuntimeError) as exc:
                # A specific media extractor (YouTube, TikTok, …) failed: surface
                # an actionable message instead of silently degrading.
                if self._yt_dlp_supports_url(url):
                    raise RuntimeError(self._explain_extractor_error(url, str(exc))) from exc
                # Generic page or direct-file link: fall back to a lightweight
                # HTTP probe so the user still gets a usable confirmation dialog.
                logger.info("yt-dlp could not probe %s, falling back to HTTP: %s", url, exc)
                return self._http_probe_fallback(url)
        if not isinstance(info, dict):
            info = {}
        formats = info.get("formats") or []
        return {
            "title": str(info.get("title") or "Video"),
            "duration": float(info.get("duration") or 0.0),
            "thumbnail": str(info.get("thumbnail") or ""),
            "extractor": str(info.get("extractor_key") or ""),
            "formats": build_format_choices(dict(info)) if formats else [],
        }

    def _http_probe_fallback(self, url: str) -> dict[str, object]:
        """Best-effort metadata for a generic/direct URL when yt-dlp cannot help.

        Returns a ``probe_formats``-shaped dict so the confirmation dialog can
        still offer a "download raw URL anyway" path instead of an error.
        """
        metadata = self.probe_download_metadata(url)
        filename = str(metadata.get("filename") or filename_from_url(url))
        size = int(cast(int, metadata.get("size")) or 0)
        if metadata.get("probe_error") and size <= 0:
            raise RuntimeError("Could not reach URL — check your connection or verify the link.")
        return {
            "title": filename,
            "duration": 0.0,
            "thumbnail": "",
            "extractor": "",
            "formats": [],
            "filename": filename,
            "size": size,
            "content_type": str(metadata.get("content_type") or "application/octet-stream"),
            "direct": True,
        }

    def _download_media(
        self,
        url: str,
        target_path: Path,
        progress_callback: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
        media_format: str | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
        request_headers: dict[str, str] | None = None,
        skip_normalization: bool = False,
    ) -> str:
        """Download media using direct stream URLs when available (hyper-speed engine).

        This method first tries to extract direct video/audio stream URLs from the
        media info using yt-dlp (without downloading). If direct URLs are available,
        they are downloaded using Aurelia's 32-stream parallel engine. Otherwise,
        it falls back to the standard yt-dlp download path.
        """
        try:
            import yt_dlp
        except ImportError as exc:
            raise RuntimeError(
                "Downloading from this site requires the yt-dlp package. "
                "Install it with: pip install yt-dlp"
            ) from exc

        target_path.parent.mkdir(parents=True, exist_ok=True)

        ffmpeg_path = self._find_ffmpeg()
        if convert_profile == "mp3" and ffmpeg_path is None:
            raise RuntimeError("FFmpeg is required to produce a normalized MP3 download.")

        # Phase 1: Extract media info ONLY (no download) to get direct stream URLs
        # Use minimal options for fast info extraction
        info_options: Any = {
            "format": media_format or self._resolve_format(None, ffmpeg_path is not None),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,  # Only extract info, don't download
            "extractor_args": self._fast_extractor_args(),
            "logger": _YtdlpLoggerAdapter(),
            "http_headers": {
                **(
                    {"Referer": request_headers["referer"]}
                    if request_headers and request_headers.get("referer")
                    else {}
                ),
                **(
                    {"Origin": request_headers["origin"]}
                    if request_headers and request_headers.get("origin")
                    else {}
                ),
                **(
                    {"User-Agent": request_headers["user-agent"]}
                    if request_headers and request_headers.get("user-agent")
                    else {}
                ),
            },
            **self._js_runtime_options(),
        }
        if progress_callback is not None:
            # Include progress hooks so that yt-dlp progress hooks are called
            # (useful for cancellation checks during info extraction)
            def info_progress_hook(payload: dict[str, object]) -> None:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("Download cancelled")
                # We don't forward progress during info extraction

            info_options["progress_hooks"] = [info_progress_hook]
        if cancel_event is not None:
            info_options["progress_hooks"] = info_options.get("progress_hooks", [])
            info_options["progress_hooks"].append(
                lambda _payload: (
                    (_ for _ in ()).throw(InterruptedError("Download cancelled"))
                    if cancel_event.is_set()
                    else None
                )
            )
        if ffmpeg_path:
            info_options["ffmpeg_location"] = ffmpeg_path

        media_info: dict[str, object] = {}
        with yt_dlp.YoutubeDL(info_options) as downloader:
            try:
                media_info = dict(downloader.extract_info(url, download=False) or {})
            except getattr(yt_dlp, "DownloadError", RuntimeError) as exc:
                raise RuntimeError(self._explain_extractor_error(url, str(exc))) from exc

        # Phase 2: Try to extract direct stream URLs and download via hyper-speed engine
        video_urls, audio_urls = extract_direct_stream_urls(media_info, media_format)
        direct_urls = video_urls + audio_urls

        if direct_urls:
            # Use the first available direct URL (prefer video, then audio)
            direct_url = video_urls[0] if video_urls else audio_urls[0]
            logger.info("Direct stream URL found, using hyper-speed 32-stream engine: %s", url)

            # Probe the direct URL for size and range support
            total_size, range_supported = self._probe_server(direct_url, request_headers or {})
            if total_size > 0 and range_supported:
                # Use adaptive segment count: 32 for files >= 20 MB, 16 below
                num_segments = 32 if total_size >= 20 * 1024 * 1024 else 16

                # Determine output filename from media info
                title = str(media_info.get("title") or "video")
                ext = ".mp4" if video_urls else ".m4a"
                if convert_profile == "mp3":
                    ext = ".mp3"
                safe_title = sanitize_filename(title)
                output_name = f"{safe_title}{ext}"
                output_path = Path(self._unique_target_path(str(target_path.parent / output_name)))

                def direct_progress(downloaded: int, total: int) -> None:
                    if progress_callback:
                        progress_callback(downloaded, total)

                result_path = self._download_segmented(
                    direct_url,
                    output_path,
                    total_size,
                    num_segments,
                    progress_callback=direct_progress,
                    cancel_event=cancel_event,
                    bandwidth_limiter=None,
                    request_headers=request_headers,
                )

                # Post-process if needed (convert to MP3, etc.)
                if not skip_normalization and (
                    convert_profile is not None
                    or Path(result_path).suffix.lower() in VIDEO_EXTENSIONS
                ):
                    result_path = _finalize_media_output(
                        Path(result_path), convert_profile, convert_quality, cancel_event
                    )
                self._maybe_remove_watermark(result_path)
                return result_path

            logger.warning(
                "Direct URL not range-supported or no size, falling back to yt-dlp: %s", url
            )

        # Phase 3: Fallback to standard yt-dlp download with optimized settings.
        # Each extraction is isolated in a temporary directory so concurrent jobs
        # cannot rename or normalize the same title/format files.
        logger.info("Falling back to yt-dlp download: %s", url)
        output_name = "%(title)s [%(format_id)s].%(ext)s" if media_format else "%(title)s.%(ext)s"
        staging_directory = tempfile.TemporaryDirectory(
            prefix=".aurelia-media-",
            dir=target_path.parent,
        )
        output_template = str(Path(staging_directory.name) / output_name)

        def progress_hook(payload: dict[str, object]) -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Download cancelled")
            if progress_callback is None or payload.get("status") != "downloading":
                return
            try:
                downloaded = _coerce_int(payload.get("downloaded_bytes"))
                total = _coerce_int(payload.get("total_bytes")) or _coerce_int(
                    payload.get("total_bytes_estimate")
                )
                progress_callback(downloaded, total)
            except InterruptedError:
                raise
            except Exception:  # pragma: no cover - defensive
                logger.debug("Ignoring progress hook failure", exc_info=True)

        selected_format = media_format or (
            "bestaudio/best"
            if convert_profile == "mp3"
            else self._resolve_format(None, ffmpeg_path is not None)
        )
        options: Any = {
            "format": selected_format,
            "outtmpl": output_template,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "concurrent_fragment_downloads": self.yt_dlp_concurrent_fragments,
            "buffersize": self.yt_dlp_buffer_size,
            "http_chunk_size": self.yt_dlp_http_chunk_size,
            "socket_timeout": 15,
            "retries": self.yt_dlp_retries,
            "fragment_retries": self.yt_dlp_retries,
            "file_access_retries": 5,
            "skip_unavailable_fragments": False,
            "extractor_args": self._fast_extractor_args(),
            "progress_hooks": [progress_hook],
            "logger": _YtdlpLoggerAdapter(),
            "http_headers": {
                **(
                    {"Referer": request_headers["referer"]}
                    if request_headers and request_headers.get("referer")
                    else {}
                ),
                **(
                    {"Origin": request_headers["origin"]}
                    if request_headers and request_headers.get("origin")
                    else {}
                ),
                **(
                    {"User-Agent": request_headers["user-agent"]}
                    if request_headers and request_headers.get("user-agent")
                    else {}
                ),
            },
            **self._js_runtime_options(),
        }
        if self.max_download_speed > 0:
            options["ratelimit"] = self.max_download_speed
        if ffmpeg_path:
            options["ffmpeg_location"] = ffmpeg_path
            if convert_profile != "mp3":
                options["merge_output_format"] = "mp4"
        with yt_dlp.YoutubeDL(options) as downloader:
            try:
                info = downloader.extract_info(url, download=True)
            except getattr(yt_dlp, "DownloadError", RuntimeError) as exc:
                raise RuntimeError(self._explain_extractor_error(url, str(exc))) from exc
            candidates = [
                Path(entry["filepath"]) for entry in info.get("requested_downloads") or []
            ]
            prepared = Path(downloader.prepare_filename(info))
        candidates.append(prepared)
        if ffmpeg_path:
            candidates.append(prepared.with_suffix(".mp4"))

        existing = [
            path
            for path in candidates
            if path.exists() and path.is_file() and path.suffix not in {".part", ".ytdl"}
        ]
        if not existing:
            raise RuntimeError("Media extraction finished without producing a media file.")
        final = self._normalize_media_name(max(existing, key=lambda path: path.stat().st_mtime))
        has_metadata, video_codec, _audio_codec = _selected_stream_codecs(dict(info))
        needs_mp4 = final.suffix.lower() in VIDEO_EXTENSIONS and (
            bool(video_codec) or not has_metadata
        )
        if ffmpeg_path is None and needs_mp4:
            raise RuntimeError("FFmpeg is required to produce a compatible MP4 video download.")
        if ffmpeg_path and not convert_profile:
            final = _normalize_video_to_mp4(final, dict(info), ffmpeg_path, cancel_event)

        final_name = self._unique_target_path(str(target_path.parent / final.name))
        final_target = Path(final_name)
        if final.resolve() != final_target.resolve():
            os.replace(final, final_target)
        return final_target.as_posix()

    @staticmethod
    def _normalize_media_name(path: Path) -> Path:
        """Clean up the yt-dlp output name, which can contain trailing spaces.

        Titles such as ``"#ddg #fyp "`` produce names like ``"#ddg #fyp .mp4"``,
        which is awkward on Windows and can collide with the extension.
        """
        cleaned = sanitize_filename(path.stem)
        if cleaned == path.stem:
            return path
        target = path.with_name(f"{cleaned}{path.suffix}")
        if target.exists():
            return path
        try:
            path.rename(target)
        except OSError as exc:
            logger.warning("Could not rename %s to %s: %s", path.name, target.name, exc)
            return path
        return target

    @staticmethod
    def _explain_extractor_error(url: str, message: str) -> str:
        """Turn a raw yt-dlp error into an actionable message for the UI.

        TikTok and several other sites answer automated requests with a bot
        challenge or HTTP 429 long before a real extractor failure occurs, so the
        raw message is misleading without this context.
        """
        lowered = message.lower()
        if "429" in lowered or "too many requests" in lowered:
            return (
                "The site is rate-limiting this connection (HTTP 429). "
                "Wait a few minutes and retry, or use a different network."
            )
        if "unexpected response from webpage" in lowered or "challenge" in lowered:
            return (
                f"{urlsplit(url).hostname or 'The site'} served an anti-bot challenge "
                "instead of the media page, so no video could be extracted. This is a "
                "network/IP level block, not a broken link. Retrying later, using a "
                "different network, or supplying browser cookies usually resolves it."
            )
        return message

    @staticmethod
    def _content_disposition_filename(response: Any) -> str | None:
        header = response.headers.get("Content-Disposition", "")
        if not header:
            return None
        message = Message()
        message["Content-Disposition"] = header
        filename = message.get_filename()
        return sanitize_filename(filename) if filename else None

    def _probe_server(
        self, url: str, request_headers: dict[str, str] | None = None
    ) -> tuple[int, bool]:
        """Probe via HEAD request to discover total size and range support."""
        logger.debug("Probing server: %s", url)
        try:
            probe_headers = {
                "User-Agent": (request_headers or {}).get("user-agent", UserAgent),
                "Accept-Encoding": "identity",
            }
            clean_probe_headers = sanitize_request_headers(request_headers)
            if clean_probe_headers.get("referer"):
                probe_headers["Referer"] = clean_probe_headers["referer"]
            if clean_probe_headers.get("origin"):
                probe_headers["Origin"] = clean_probe_headers["origin"]
            req = request.Request(url, method="HEAD", headers=probe_headers)
            with request.urlopen(req, timeout=self.timeout) as response:
                _tune_socket(response)
                total = self._read_response_total_size(response)
                range_supported = supports_range(dict(getattr(response, "headers", {})))
                logger.debug("Probe result: total=%d, range_supported=%s", total, range_supported)
                return total, range_supported
        except (HTTPError, URLError, TimeoutError, OSError):
            return 0, False

    def probe_download_metadata(self, url: str) -> dict[str, object]:
        """Return best-effort metadata for a validated HTTP(S) download URL.

        A HEAD request keeps confirmation dialogs responsive and avoids reading
        file content. Servers that reject HEAD still get a safe filename and
        unknown-size result, so the caller can offer a deliberate fallback.
        """
        validated_url = validate_url(url)
        fallback: dict[str, object] = {
            "filename": filename_from_url(validated_url),
            "size": 0,
            "content_type": "application/octet-stream",
            "resume_supported": None,
            "source_domain": urlsplit(validated_url).hostname or "",
            "probe_error": "",
        }
        req = request.Request(
            validated_url,
            method="HEAD",
            headers={"User-Agent": UserAgent, "Accept-Encoding": "identity"},
        )
        try:
            with request.urlopen(req, timeout=min(self.timeout, 10)) as response:
                headers = getattr(response, "headers", {})
                fallback["filename"] = (
                    self._content_disposition_filename(response) or fallback["filename"]
                )
                fallback["size"] = self._read_response_total_size(response)
                content_type = str(headers.get("Content-Type", "application/octet-stream"))
                fallback["content_type"] = content_type.split(";", 1)[0].strip().lower()
                fallback["resume_supported"] = supports_range(dict(headers))
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            logger.info("HEAD metadata probe unavailable for %s: %s", validated_url, exc)
            self._range_probe_fallback(validated_url, fallback, str(exc))
        self._resolve_html_assets(validated_url, fallback)
        return fallback

    def _resolve_html_assets(self, validated_url: str, fallback: dict[str, object]) -> None:
        """Upgrade a ``text/html`` (or unreachable) probe to the real asset.

        Runs the 4-stage universal resolver so an HTML page resolves to its
        image/video/file instead of being mislabelled ``.html``. Best-effort:
        any failure leaves the original fallback untouched.
        """
        content_type = str(fallback.get("content_type") or "")
        if not content_type.startswith("text/html"):
            return
        try:
            resolved = resolve_link(validated_url, timeout=10, media_probe=self.probe_formats)
        except Exception as exc:  # noqa: BLE001 - resolver must never break probing
            logger.info("Universal resolve failed for %s: %s", validated_url, exc)
            return
        if resolved.get("kind") == "html":
            fallback["filename"] = str(resolved.get("filename") or fallback["filename"])
            fallback["category"] = "Documents"
            return
        fallback["filename"] = str(resolved.get("filename") or fallback["filename"])
        fallback["category"] = str(resolved.get("category") or "General")
        fallback["content_type"] = str(resolved.get("content_type") or content_type)
        fallback["size"] = int(cast(int, resolved.get("size")) or 0)
        fallback["resolved_kind"] = str(resolved.get("kind") or "")
        assets = resolved.get("assets")
        if isinstance(assets, list) and assets:
            fallback["assets"] = assets

    def _range_probe_fallback(
        self, validated_url: str, fallback: dict[str, object], head_error: str
    ) -> None:
        """Second-chance probe using ``Range: bytes=0-0`` when HEAD is refused.

        Many servers reject HEAD but honour a tiny ranged GET, which still
        exposes ``Content-Length``/``Content-Type`` and a filename. Never raises;
        records ``probe_error`` only when both attempts fail.
        """
        req = request.Request(
            validated_url,
            method="GET",
            headers={
                "User-Agent": UserAgent,
                "Accept-Encoding": "identity",
                "Range": "bytes=0-0",
            },
        )
        try:
            with request.urlopen(req, timeout=10) as response:
                headers = getattr(response, "headers", {})
                fallback["filename"] = (
                    self._content_disposition_filename(response) or fallback["filename"]
                )
                content_range = str(headers.get("Content-Range", ""))
                total = self._total_from_content_range(content_range)
                if total:
                    fallback["size"] = total
                else:
                    fallback["size"] = self._read_response_total_size(response)
                content_type = str(headers.get("Content-Type", "application/octet-stream"))
                fallback["content_type"] = content_type.split(";", 1)[0].strip().lower()
                fallback["resume_supported"] = supports_range(dict(headers))
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            fallback["probe_error"] = head_error or str(exc)
            logger.info("Metadata probe unavailable for %s: %s", validated_url, exc)

    @staticmethod
    def _total_from_content_range(content_range: str) -> int:
        """Parse total size from a ``Content-Range: bytes 0-0/12345`` header."""
        _, _, total = content_range.partition("/")
        try:
            return int(total)
        except (TypeError, ValueError):
            return 0

    def _download_segmented(
        self,
        url: str,
        target_path: Path,
        total_size: int,
        num_segments: int,
        progress_callback: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
        resume_from: int = 0,
        bandwidth_limiter: BandwidthLimiter | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> str:
        """Download a file using parallel HTTP Range requests with work stealing.

        This implementation uses direct offset writing to the target file,
        eliminating the need for .part file concatenation. Workers that finish
        early can steal remaining byte ranges from slower workers.
        """
        remaining = max(0, total_size - resume_from)
        if remaining == 0:
            logger.info("Nothing to download (already complete): %s", target_path)
            return target_path.as_posix()

        # Pre-allocate the target file instantly using sparse allocation (0.001s regardless of size)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        preallocate_target_file(target_path, total_size)

        # Build initial ranges
        ranges = build_ranges(remaining, num_segments)
        ranges = [(start + resume_from, end + resume_from) for start, end in ranges]

        # Shared state for work stealing
        lock = threading.Lock()
        file_lock = threading.Lock()
        segment_progress = [0 for _ in ranges]
        segment_ranges = list(ranges)  # mutable copy for work stealing
        active_workers: dict[int, DownloadWorker] = {}
        workers_completed: set[int] = set()
        total_downloaded = resume_from

        # Get persistent session for connection reuse
        session = _get_or_create_session(url, request_headers)

        def seg_progress(index: int, downloaded: int) -> None:
            nonlocal total_downloaded
            with lock:
                segment_progress[index] = min(
                    max(0, downloaded), segment_ranges[index][1] - segment_ranges[index][0] + 1
                )
                total_downloaded = resume_from + sum(segment_progress)
                if progress_callback is not None:
                    progress_callback(total_downloaded, total_size)

        def steal_work(completed_start: int, completed_end: int) -> tuple[int, int] | None:
            """Work stealing: find the slowest active worker and split its remaining range."""
            with lock:
                # Find the active worker with the most remaining bytes
                best_idx = -1
                best_remaining = 0
                for idx, (start, end) in enumerate(segment_ranges):
                    if idx in workers_completed or idx not in active_workers:
                        continue
                    progress = segment_progress[idx]
                    remaining_bytes = (end - start + 1) - progress
                    if remaining_bytes > best_remaining:
                        best_remaining = remaining_bytes
                        best_idx = idx

                if best_idx == -1 or best_remaining < 2 * 1024 * 1024:  # Don't steal tiny ranges
                    return None

                # Split the remaining range in half
                start, end = segment_ranges[best_idx]
                progress = segment_progress[best_idx]
                current_pos = start + progress
                if current_pos >= end:
                    return None

                mid = (current_pos + end) // 2
                if mid <= current_pos:
                    return None

                # Assign the second half to the stealing worker
                stolen_range = (mid + 1, end)
                # Update the original worker's range to the first half
                segment_ranges[best_idx] = (start, mid)
                logger.debug(
                    "Work stolen: worker %d gave up %d-%d, new range %d-%d",
                    best_idx,
                    mid + 1,
                    end,
                    start,
                    mid,
                )
                return stolen_range

        # Start initial workers
        for i, (start, end) in enumerate(ranges):
            if start > total_size:
                start = total_size
            if end >= total_size:
                end = total_size - 1
            if start > end:
                continue

            def segment_callback(downloaded: int, index: int = i) -> None:
                seg_progress(index, downloaded)

            worker = DownloadWorker(
                url,
                start,
                end,
                target_path,  # Write directly to target file at offset
                progress_callback=segment_callback,
                cancel_event=cancel_event,
                timeout=self.timeout,
                chunk_size=self.chunk_size,
                bandwidth_limiter=bandwidth_limiter,
                request_headers=request_headers,
                session=session,
                work_stealing_enabled=True,
                steal_callback=steal_work,
                file_lock=file_lock,
                total_file_size=total_size,
            )
            with lock:
                active_workers[i] = worker
            worker.start()

        # Wait for all workers to complete
        failed: list[Exception] = []
        while active_workers:
            # Check for completed workers
            completed_indices = []
            for idx, worker in active_workers.items():
                if not worker.is_alive():
                    completed_indices.append(idx)

            for idx in completed_indices:
                worker = active_workers.pop(idx)
                if worker.exception is not None:
                    failed.append(worker.exception)
                    logger.error("Segment %d failed: %s", idx, worker.exception)
                else:
                    workers_completed.add(idx)
                    logger.debug("Segment %d completed (%d bytes)", idx, worker.bytes_downloaded)

            if failed:
                # Cancel remaining workers
                for w in active_workers.values():
                    if w.cancel_event:
                        w.cancel_event.set()
                break

            if active_workers:
                time.sleep(0.05)  # Brief sleep to avoid busy-waiting

        if failed:
            logger.error(
                "Segmented download failed for %s; %d worker(s) failed",
                target_path,
                len(failed),
            )
            # Clean up the pre-allocated file on failure
            target_path.unlink(missing_ok=True)
            raise failed[0]

        # Verify download completeness.
        actual_size = target_path.stat().st_size if target_path.exists() else 0
        if actual_size != total_size:
            logger.warning("Download size mismatch: expected %d, got %d", total_size, actual_size)

        save_resume_state(target_path.with_suffix(target_path.suffix + ".resume.json"), total_size)
        logger.info("Segmented download complete: %s (%d bytes)", target_path, total_size)
        return target_path.as_posix()

    def _persist_partial_state(
        self,
        target_path: Path,
        resume_from: int,
        progress_callback: Callable[[int, int], None] | None,
    ) -> None:
        """Ensure partial file and resume metadata exist for the next attempt."""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if not target_path.exists():
            target_path.write_bytes(b"")
        current_size = max(target_path.stat().st_size, resume_from)
        save_resume_state(
            target_path.with_suffix(target_path.suffix + ".resume.json"), current_size
        )
        if progress_callback is not None:
            progress_callback(current_size, current_size)

    def download_to_path(
        self,
        url: str,
        destination: str | os.PathLike[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        resume_from: int = 0,
        cancel_event: threading.Event | None = None,
        media_format: str | None = None,
        bandwidth_limiter: BandwidthLimiter | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> str:
        """Download a single URL to *destination* using a single HTTP stream.

        Falls back gracefully when the server does not support range requests.
        Supports resumable downloads via the *resume_from* byte offset.
        """
        validated_url = validate_url(url)
        target = self._resolve_target(validated_url, destination)
        target_path = Path(target)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        active_limiter = bandwidth_limiter

        clean_headers = sanitize_request_headers(request_headers)
        if is_manifest_url(validated_url):
            try:
                target_path = target_path.with_suffix(
                    ".mp3" if convert_profile == "mp3" else ".mp4"
                )
                return UniversalMediaExtractor().download_manifest(
                    validated_url,
                    target_path,
                    progress_callback,
                    cancel_event,
                    clean_headers,
                    convert_profile == "mp3",
                    audio_quality=convert_quality or "192k",
                )
            except InterruptedError:
                raise
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                logger.warning("Manifest download failed for %s: %s", validated_url, exc)

        if self._is_youtube_url(validated_url) or self._yt_dlp_supports_url(validated_url):
            try:
                return self._download_media(
                    validated_url,
                    target_path,
                    progress_callback,
                    cancel_event,
                    media_format,
                    convert_profile,
                    convert_quality,
                    clean_headers,
                    False,  # skip_normalization not exposed at this level
                )
            except (RuntimeError, OSError) as exc:
                logger.warning(
                    "yt-dlp extraction failed for %s; trying direct/manifest fallback: %s",
                    validated_url,
                    exc,
                )

        resume_from = max(0, int(resume_from))
        downloaded = resume_from
        total_size = 0
        try:
            direct_headers: dict[str, str] = {
                "Accept-Encoding": "identity",
                "User-Agent": clean_headers.get("user-agent", UserAgent),
            }
            if clean_headers.get("referer"):
                direct_headers["Referer"] = clean_headers["referer"]
            if clean_headers.get("origin"):
                direct_headers["Origin"] = clean_headers["origin"]
            if resume_from > 0 and target_path.exists():
                direct_headers["Range"] = f"bytes={resume_from}-"

            with request.urlopen(
                request.Request(validated_url, headers=direct_headers), timeout=self.timeout
            ) as response:
                _tune_socket(response)
                total_size = self._read_response_total_size(response)
                header_filename = self._content_disposition_filename(response)
                if header_filename and (destination is None or os.path.isdir(str(destination))):
                    target_path = target_path.with_name(header_filename)
                mode = "ab" if resume_from > 0 and target_path.exists() else "wb"

                with target_path.open(mode) as handle:
                    if mode == "ab":
                        handle.seek(0, os.SEEK_END)
                    while True:
                        if (
                            cancel_event is not None
                            and hasattr(cancel_event, "is_set")
                            and cancel_event.is_set()
                        ):
                            raise InterruptedError("Download cancelled")
                        read_size = (
                            active_limiter.chunk_size(self.chunk_size)
                            if active_limiter is not None
                            else self.chunk_size
                        )
                        chunk = response.read(read_size)
                        if not chunk:
                            break
                        if active_limiter is not None:
                            active_limiter.wait_for_chunk(len(chunk), cancel_event)
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback is not None:
                            progress_callback(downloaded, max(total_size, downloaded))
        except InterruptedError:
            raise
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            logger.warning("Download failed for %s: %s", validated_url, exc)
            self._persist_partial_state(target_path, resume_from, progress_callback)
            raise

        save_resume_state(target_path.with_suffix(target_path.suffix + ".resume.json"), downloaded)
        return target_path.as_posix()

    def download(
        self,
        url: str,
        output_dir: str | os.PathLike[str] | None = None,
        workers: int | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
        destination: str | os.PathLike[str] | None = None,
        media_format: str | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
        request_headers: dict[str, str] | None = None,
        apply_profile: bool = True,
        skip_normalization: bool = False,
    ) -> str:
        """Download a single URL, using segmented download when range requests are supported.

        Args:
            url: The HTTP(S) URL to download.
            output_dir: Target directory (ignored if *destination* is given).
            workers: Number of parallel segments (0 or 1 = single stream).
            progress_callback: Called as (downloaded, total) during transfer.
            cancel_event: Threading event to signal cancellation.
            destination: Explicit output directory or file path.
            media_format: yt-dlp format selector for extracted media. When None
                a broadly compatible H.264/AAC MP4 is preferred.
            skip_normalization: If True, skip post-download video/audio normalization
                (FFmpeg conversion) for maximum download speed. The file is saved
                as-is from the server.

        Returns:
            The resolved path to the downloaded file.
        """
        validated_url = validate_url(url)
        resolved_dir = output_dir if output_dir is not None else self.output_dir
        resolved_workers = min(
            self.max_workers, max(1, workers if workers is not None else self.workers)
        )
        bandwidth_limiter = (
            BandwidthLimiter(self.max_download_speed) if self.max_download_speed > 0 else None
        )

        clean_headers = sanitize_request_headers(request_headers)
        category = "Music" if convert_profile == "mp3" else category_for_url(validated_url)
        requested_destination = destination or resolved_dir
        if (
            requested_destination is not None
            and os.path.isdir(str(requested_destination))
            and os.path.abspath(str(requested_destination)) == os.path.abspath(str(self.output_dir))
        ):
            requested_destination = str(category_directory(str(requested_destination), category))
        target = self._resolve_target(validated_url, requested_destination)
        target_path = Path(target)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if is_manifest_url(validated_url):
            try:
                manifest_audio_only = convert_profile == "mp3" and apply_profile
                target_path = target_path.with_suffix(".mp3" if manifest_audio_only else ".mp4")
                result = UniversalMediaExtractor().download_manifest(
                    validated_url,
                    target_path,
                    progress_callback,
                    cancel_event,
                    clean_headers,
                    manifest_audio_only,
                    audio_quality=convert_quality or "192k",
                )
                self._maybe_remove_watermark(result)
                return result
            except InterruptedError:
                raise
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                logger.warning("Manifest download failed for %s: %s", validated_url, exc)

        if self._is_youtube_url(validated_url) or self._yt_dlp_supports_url(validated_url):
            logger.info("Starting media extraction download: %s", validated_url)
            try:
                result = self._download_media(
                    validated_url,
                    target_path,
                    progress_callback,
                    cancel_event,
                    media_format,
                    convert_profile,
                    convert_quality,
                    clean_headers,
                    skip_normalization,
                )
            except (RuntimeError, OSError) as exc:
                logger.warning(
                    "yt-dlp extraction failed for %s; trying direct fallback: %s",
                    validated_url,
                    exc,
                )
            else:
                result_suffix = Path(result).suffix.lower()
                if apply_profile and convert_profile == "mp3" and not skip_normalization:
                    result = _finalize_media_output(
                        result, convert_profile, convert_quality, cancel_event
                    )
                elif (
                    apply_profile
                    and not skip_normalization
                    and not convert_profile
                    and result_suffix in VIDEO_EXTENSIONS
                    and self._find_ffmpeg() is None
                ):
                    raise RuntimeError(
                        "FFmpeg is required to produce a compatible MP4 video download."
                    )
                self._maybe_remove_watermark(result)
                return result

        total_size, range_supported = self._probe_server(validated_url, clean_headers)
        existing_size = target_path.stat().st_size if target_path.exists() else 0
        remaining_size = max(0, total_size - existing_size)

        # Adaptive parallel engine: 64 streams base, scale to 512 for files > 1 GB, 256 for files > 500 MB, 128 for files > 100 MB
        if total_size > 1024 * 1024 * 1024 and range_supported:
            max_segments = 512
        elif total_size > 500 * 1024 * 1024 and range_supported:
            max_segments = 256
        elif total_size > 100 * 1024 * 1024 and range_supported:
            max_segments = 128
        elif total_size > 25 * 1024 * 1024 and range_supported:
            max_segments = 64
        else:
            max_segments = 64
        segment_count = min(
            resolved_workers, max_segments, max(1, remaining_size // MIN_SEGMENT_SIZE_BYTES)
        )

        if total_size > 0:
            if existing_size >= total_size:
                logger.info("File already complete, skipping: %s", target_path)
                return target_path.as_posix()
        elif existing_size > 0:
            # No Content-Length from the server, but the file already exists
            # on disk with non-zero size. Don't re-download; assume complete.
            logger.info("File already on disk (unknown size), skipping: %s", target_path)
            return target_path.as_posix()

        if range_supported and total_size > 0 and segment_count > 1:
            logger.info(
                "Starting segmented download (%d segments): %s", segment_count, validated_url
            )
            result_path = self._download_segmented(
                validated_url,
                target_path,
                total_size,
                segment_count,
                progress_callback=progress_callback,
                cancel_event=cancel_event,
                resume_from=existing_size,
                bandwidth_limiter=bandwidth_limiter,
                request_headers=clean_headers,
            )
        else:
            logger.info("Starting single-stream download: %s", validated_url)
            result_path = self.download_to_path(
                validated_url,
                target,
                progress_callback=progress_callback,
                resume_from=existing_size,
                cancel_event=cancel_event,
                bandwidth_limiter=bandwidth_limiter,
                request_headers=clean_headers,
            )

        if not skip_normalization and (
            apply_profile or Path(result_path).suffix.lower() in VIDEO_EXTENSIONS
        ):
            result_path = _finalize_media_output(
                result_path, convert_profile, convert_quality, cancel_event
            )
        self._maybe_remove_watermark(result_path)
        return result_path

    def _maybe_remove_watermark(self, file_path: str) -> str:
        """Apply watermark removal to a downloaded video if enabled."""
        remover = self.watermark_remover
        if remover is None:
            return file_path
        try:
            if remover.should_process(file_path):
                return remover.remove_watermark(file_path)
        except (RuntimeError, OSError) as exc:
            logger.warning("Watermark removal skipped: %s", exc)
        return file_path

    def download_many(
        self,
        urls: str | Iterable[str],
        output_dir: str | os.PathLike[str] | None = None,
        workers: int | None = None,
    ) -> list[str]:
        """Download multiple URLs concurrently with no artificial limit.

        Each URL is dispatched as its own task; the number of parallel
        segments per download is controlled by *workers*.
        """
        candidates = [urls] if isinstance(urls, str) else list(urls)

        if not candidates:
            return []

        resolved_dir = output_dir if output_dir is not None else self.output_dir
        resolved_workers = max(1, workers if workers is not None else self.workers)
        logger.info("Starting batch download of %d URL(s)", len(candidates))
        with ThreadPoolExecutor(max_workers=len(candidates)) as executor:
            futures = [
                executor.submit(self.download, url, resolved_dir, resolved_workers)
                for url in candidates
            ]
            return [future.result() for future in futures]
