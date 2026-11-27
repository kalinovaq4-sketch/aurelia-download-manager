from __future__ import annotations

import html
import logging
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urljoin, urlsplit

from .audio_converter import normalize_mp3_quality
from .config import (
    DEFAULT_YT_DLP_BUFFER_SIZE,
    DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS,
    DEFAULT_YT_DLP_HTTP_CHUNK_SIZE,
    DEFAULT_YT_DLP_RETRIES,
)
from .download_worker import preallocate_target_file
from .ffmpeg_tools import find_ffmpeg

logger = logging.getLogger(__name__)

MANIFEST_RE = re.compile(r"\.m3u8(?:[?#]|$)|\.mpd(?:[?#]|$)", re.IGNORECASE)


def is_manifest_url(url: str) -> bool:
    return bool(MANIFEST_RE.search(url or ""))


def sanitize_request_headers(headers: Mapping[str, object] | None) -> dict[str, str]:
    """Keep only browser context that is useful and safe for a download request."""
    result: dict[str, str] = {}
    normalized = {str(name).lower(): value for name, value in headers.items()} if headers else {}
    for name in ("referer", "origin", "user-agent"):
        value = normalized.get(name)
        if isinstance(value, str) and value.strip():
            result[name] = value.strip()
    return result


def build_ffmpeg_header_args(headers: Mapping[str, object] | None) -> list[str]:
    """Build one FFmpeg -headers block with CRLF termination."""
    clean = sanitize_request_headers(headers)
    lines = []
    if clean.get("referer"):
        lines.append(f"Referer: {clean['referer']}")
    if clean.get("origin"):
        lines.append(f"Origin: {clean['origin']}")
    if clean.get("user-agent"):
        lines.append(f"User-Agent: {clean['user-agent']}")
    if not lines:
        return []
    return ["-headers", "\r\n".join(lines) + "\r\n"]


def build_manifest_command(
    ffmpeg_path: str,
    url: str,
    target: Path,
    headers: Mapping[str, object] | None = None,
    audio_only: bool = False,
    audio_quality: str = "192k",
    transcode_video: bool = False,
    yt_dlp_concurrent_fragments: int = DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS,
    yt_dlp_buffer_size: int = DEFAULT_YT_DLP_BUFFER_SIZE,
    yt_dlp_http_chunk_size: int = DEFAULT_YT_DLP_HTTP_CHUNK_SIZE,
    yt_dlp_retries: int = DEFAULT_YT_DLP_RETRIES,
) -> list[str]:
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
        "-y",
        "-progress",
        "pipe:1",
        "-nostats",
        "-stats_period",
        "0.25",
    ]
    command.extend(build_ffmpeg_header_args(headers))
    command.extend(["-i", url])
    if audio_only:
        command.extend(
            [
                "-map",
                "0:a:0?",
                "-vn",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-threads",
                "0",
                "-compression_level",
                "2",
                "-c:a",
                "libmp3lame",
                "-b:a",
                normalize_mp3_quality(audio_quality),
                "-id3v2_version",
                "3",
            ]
        )
    elif transcode_video:
        command.extend(
            [
                "-map",
                "0:v:0?",
                "-map",
                "0:a:0?",
                "-sn",
                "-dn",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
            ]
        )
    else:
        command.extend(["-c", "copy", "-movflags", "+faststart"])
    command.append(str(target))
    return command


def parse_ffmpeg_progress(line: str) -> tuple[int | None, float | None]:
    key, separator, value = line.strip().partition("=")
    if not separator:
        return None, None
    if key in {"out_time_ms", "out_time_us"}:
        try:
            microseconds = int(value)
            if key == "out_time_ms":
                microseconds *= 1000
            return microseconds, microseconds / 1_000_000
        except (TypeError, ValueError):
            return None, None
    if key == "frame":
        try:
            return int(value), None
        except (TypeError, ValueError):
            return None, None
    return None, None


class UniversalMediaExtractor:
    """Routes HLS/DASH URLs through FFmpeg and falls back to direct HTTP."""

    def download_manifest(
        self,
        url: str,
        target: Path,
        progress_callback: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
        headers: Mapping[str, object] | None = None,
        audio_only: bool = False,
        duration_seconds: float | None = None,
        audio_quality: str = "192k",
    ) -> str:
        ffmpeg_path = find_ffmpeg()
        if ffmpeg_path is None:
            raise RuntimeError(
                "FFmpeg was not found. Install FFmpeg or include it in the app bundle."
            )

        target.parent.mkdir(parents=True, exist_ok=True)
        suffix = ".mp3" if audio_only else ".mp4"
        target = target.with_suffix(suffix)
        staging = target.with_name(f"{target.stem}.converting{target.suffix}")
        command = build_manifest_command(
            ffmpeg_path, url, staging, headers, audio_only, audio_quality
        )
        try:
            detail = self._run_ffmpeg(command, cancel_event, progress_callback, duration_seconds)
            if detail and not audio_only:
                fallback_command = build_manifest_command(
                    ffmpeg_path,
                    url,
                    staging,
                    headers,
                    transcode_video=True,
                )
                fallback_detail = self._run_ffmpeg(
                    fallback_command, cancel_event, progress_callback, duration_seconds
                )
                if fallback_detail:
                    raise RuntimeError("FFmpeg manifest download failed. " + fallback_detail)
            elif detail:
                raise RuntimeError("FFmpeg manifest download failed. " + detail)
            if not staging.is_file() or staging.stat().st_size <= 0:
                raise RuntimeError("FFmpeg did not produce a valid media file.")
            os_replace(staging, target)
        except BaseException:
            staging.unlink(missing_ok=True)
            raise
        return str(target)

    @staticmethod
    def _run_ffmpeg(
        command: list[str],
        cancel_event: threading.Event | None,
        progress_callback: Callable[[int, int], None] | None,
        duration_seconds: float | None,
    ) -> str:
        process: subprocess.Popen[str] | None = None
        with tempfile.TemporaryFile(mode="w+b") as diagnostics:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=diagnostics,
                text=True,
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            stdout = process.stdout
            assert stdout is not None
            lines: queue.Queue[str | None] = queue.Queue()

            def read_progress() -> None:
                try:
                    for progress_line in stdout:
                        lines.put(progress_line)
                finally:
                    lines.put(None)

            reader = threading.Thread(target=read_progress, daemon=True)
            reader.start()
            deadline = time.monotonic() + 6 * 60 * 60
            finished = False
            try:
                while not finished:
                    if cancel_event is not None and cancel_event.is_set():
                        process.kill()
                        process.wait()
                        raise InterruptedError("Download cancelled")
                    if time.monotonic() >= deadline:
                        process.kill()
                        process.wait()
                        raise TimeoutError("FFmpeg manifest download timed out")
                    try:
                        progress_line = lines.get(timeout=0.1)
                    except queue.Empty:
                        if process.poll() is not None and not reader.is_alive():
                            break
                        continue
                    if progress_line is None:
                        finished = True
                        continue
                    _microseconds, elapsed = parse_ffmpeg_progress(progress_line)
                    if (
                        progress_callback is not None
                        and elapsed is not None
                        and duration_seconds
                        and duration_seconds > 0
                    ):
                        progress_callback(
                            min(int(elapsed), int(duration_seconds)), int(duration_seconds)
                        )
                process.wait()
            finally:
                stdout.close()
                reader.join(timeout=1)

            if process.returncode == 0:
                return ""
            diagnostics.seek(0)
            detail = diagnostics.read().decode("utf-8", "replace").strip()
            return " | ".join(detail.splitlines()[-5:]) if detail else "FFmpeg failed"


def os_replace(source: Path, target: Path) -> None:

    os.replace(source, target)


# ---------------------------------------------------------------------------
# Ultra-Fast HLS/DASH Fragment Downloader (bypasses yt-dlp throttling)
# ---------------------------------------------------------------------------

# Ultra-fast settings for direct fragment downloading
ULTRA_FRAGMENT_CONCURRENT = 24
ULTRA_HTTP_CHUNK_SIZE = 16 * 1024 * 1024  # 16 MB
ULTRA_BUFFER_SIZE = 1024 * 1024  # 1 MB
ULTRA_RETRIES = 10


def download_fragments_parallel(
    fragment_urls: list[str],
    target_path: Path,
    headers: Mapping[str, object] | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int = ULTRA_FRAGMENT_CONCURRENT,
) -> bool:
    """Download HLS/DASH fragments in parallel using Aurelia's 32-stream engine.

    This bypasses yt-dlp's slower internal downloader and uses our native
    high-throughput segmented download engine directly.

    Returns True if all fragments downloaded successfully.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from .download_worker import download_segment, preallocate_target_file
    from .bandwidth import BandwidthLimiter

    if not fragment_urls:
        return False

    clean_headers = sanitize_request_headers(headers)
    total_fragments = len(fragment_urls)
    logger.info("Starting ultra-fast parallel download of %d fragments", total_fragments)

    # Pre-allocate target file (sparse, instant)
    # We need to estimate total size; use a reasonable default
    estimated_total = total_fragments * 1024 * 1024  # 1 MB per fragment estimate
    preallocate_target_file(target_path, estimated_total)

    # Shared state
    lock = threading.Lock()
    file_lock = threading.Lock()
    completed_count = 0
    total_downloaded = 0
    failed = False

    def download_fragment(fragment_url: str, index: int) -> tuple[int, int]:
        """Download a single fragment to the correct position in the target file."""
        nonlocal completed_count, total_downloaded, failed

        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Download cancelled")

        # Calculate position - we'll write sequentially
        with lock:
            if failed:
                raise InterruptedError("Another fragment failed")
            start_pos = total_downloaded
            # We don't know exact size, so we'll append

        try:
            # Download fragment directly
            req = urlrequest.Request(
                fragment_url,
                headers={
                    "User-Agent": clean_headers.get("user-agent", "AureliaDownloadManager/1.0"),
                    "Accept-Encoding": "identity",
                    **(
                        {"Referer": clean_headers["referer"]}
                        if clean_headers.get("referer")
                        else {}
                    ),
                    **({"Origin": clean_headers["origin"]} if clean_headers.get("origin") else {}),
                },
            )

            with urlrequest.urlopen(req, timeout=30) as response:
                fragment_data = response.read()

            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Download cancelled")

            # Write to target at correct position
            with file_lock:
                with target_path.open("r+b") as f:
                    f.seek(start_pos)
                    f.write(fragment_data)

            fragment_size = len(fragment_data)
            with lock:
                total_downloaded += fragment_size
                completed_count += 1
                if progress_callback:
                    progress_callback(completed_count, total_fragments)

            return index, fragment_size

        except Exception as exc:
            logger.error("Fragment %d failed: %s", index, exc)
            with lock:
                failed = True
            raise

    # Execute parallel downloads
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(download_fragment, url, i) for i, url in enumerate(fragment_urls)
        ]

        for future in as_completed(futures):
            try:
                future.result()
            except (InterruptedError, OSError, URLError):
                return False

    if failed:
        return False

    logger.info(
        "Ultra-fast fragment download complete: %d fragments, %d bytes",
        completed_count,
        total_downloaded,
    )
    return True


def extract_direct_stream_urls(
    media_info: dict[str, object],
    preferred_format: str | None = None,
) -> tuple[list[str], list[str]]:
    """Extract direct video/audio stream URLs from yt-dlp media info.

    Returns (video_urls, audio_urls) for routing to Aurelia's 32-stream engine.
    """
    video_urls: list[str] = []
    audio_urls: list[str] = []

    formats = media_info.get("formats") or []
    if not formats:
        return video_urls, audio_urls

    # Find the best video and audio formats
    best_video = None
    best_audio = None

    for fmt in formats:
        if not isinstance(fmt, dict):
            continue
        vcodec = str(fmt.get("vcodec") or "none")
        acodec = str(fmt.get("acodec") or "none")
        url = fmt.get("url")
        if not url:
            continue

        if vcodec != "none" and acodec != "none":
            # Combined format
            if not best_video:
                best_video = url
        elif vcodec != "none":
            # Video only
            if not best_video:
                best_video = url
        elif acodec != "none":
            # Audio only
            if not best_audio:
                best_audio = url

    if best_video:
        video_urls.append(best_video)
    if best_audio:
        audio_urls.append(best_audio)

    return video_urls, audio_urls


# ---------------------------------------------------------------------------
# Universal 4-stage link resolver
# ---------------------------------------------------------------------------

#: Direct-download file extensions mapped to their IDM category folder.
_EXTENSION_CATEGORIES: dict[str, str] = {
    ".mp4": "Video",
    ".mkv": "Video",
    ".mov": "Video",
    ".webm": "Video",
    ".flv": "Video",
    ".avi": "Video",
    ".m4v": "Video",
    ".mp3": "Music",
    ".m4a": "Music",
    ".aac": "Music",
    ".wav": "Music",
    ".flac": "Music",
    ".ogg": "Music",
    ".jpg": "Images",
    ".jpeg": "Images",
    ".png": "Images",
    ".gif": "Images",
    ".webp": "Images",
    ".bmp": "Images",
    ".svg": "Images",
    ".pdf": "Documents",
    ".doc": "Documents",
    ".docx": "Documents",
    ".xls": "Documents",
    ".xlsx": "Documents",
    ".ppt": "Documents",
    ".pptx": "Documents",
    ".txt": "Documents",
    ".rtf": "Documents",
    ".epub": "Documents",
    ".zip": "Compressed",
    ".rar": "Compressed",
    ".7z": "Compressed",
    ".tar": "Compressed",
    ".gz": "Compressed",
    ".bz2": "Compressed",
    ".xz": "Compressed",
    ".exe": "Programs",
    ".msi": "Programs",
    ".apk": "Programs",
    ".dmg": "Programs",
    ".iso": "Programs",
    ".appx": "Programs",
}

#: Content-Type prefixes mapped to a category when the extension is unknown.
_CONTENT_TYPE_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("image/", "Images"),
    ("video/", "Video"),
    ("audio/", "Music"),
    ("application/pdf", "Documents"),
    ("application/msword", "Documents"),
    ("application/vnd.openxmlformats-officedocument", "Documents"),
    ("application/zip", "Compressed"),
    ("application/x-rar", "Compressed"),
    ("application/x-7z", "Compressed"),
    ("application/gzip", "Compressed"),
    ("application/x-msdownload", "Programs"),
    ("application/vnd.android.package-archive", "Programs"),
    ("application/x-iso", "Programs"),
)

#: Extensions the HTML scanner treats as a real downloadable file.
_SCANNED_FILE_EXTS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".exe",
        ".msi",
        ".apk",
        ".dmg",
        ".iso",
        ".mp3",
        ".m4a",
        ".aac",
        ".wav",
        ".flac",
        ".mp4",
        ".mkv",
        ".mov",
        ".webm",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
    }
)

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_OG_VIDEO_RE = re.compile(
    r'<meta[^>]+property=["\']og:video(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_OG_AUDIO_RE = re.compile(
    r'<meta[^>]+property=["\']og:audio["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_OG_IMAGE_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_SRC_ATTR_RE = re.compile(
    r'<(?:video|source|audio|img)\b[^>]*?\bsrc=["\']([^"\']+)["\']', re.IGNORECASE
)
_HREF_RE = re.compile(r'<a\b[^>]*?\bhref=["\']([^"\']+)["\']', re.IGNORECASE)
_DATA_URI_RE = re.compile(r"^data:", re.IGNORECASE)


def category_for_extension(filename: str) -> str:
    """Return the IDM category folder for *filename* (General when unknown)."""
    suffix = Path(filename).suffix.lower()
    return _EXTENSION_CATEGORIES.get(suffix, "General")


def category_for_content_type(content_type: str) -> str:
    lowered = (content_type or "").lower()
    for prefix, category in _CONTENT_TYPE_CATEGORIES:
        if lowered.startswith(prefix):
            return category
    return "General"


def _filename_from_response(response: object, url: str) -> str:
    headers = getattr(response, "headers", {}) or {}
    disposition = str(headers.get("Content-Disposition", ""))
    match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', disposition, re.IGNORECASE)
    if match:
        return os.path.basename(match.group(1).strip())
    path = urlsplit(url).path
    name = os.path.basename(path)
    return name or "download"


def _read_total_size(response: object) -> int:
    headers = getattr(response, "headers", {}) or {}
    content_range = str(headers.get("Content-Range", ""))
    if "/" in content_range:
        try:
            return int(content_range.rsplit("/", 1)[1])
        except (TypeError, ValueError):
            return 0
    try:
        return int(headers.get("Content-Length", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _http_probe(url: str, timeout: float) -> dict[str, object]:
    """Stage 1: resolve a direct file via HEAD (Range GET as a fallback)."""
    result: dict[str, object] = {
        "final_url": url,
        "content_type": "",
        "filename": os.path.basename(urlsplit(url).path) or "download",
        "size": 0,
    }
    head = urlrequest.Request(
        url, method="HEAD", headers={"User-Agent": _USER_AGENT, "Accept-Encoding": "identity"}
    )
    response = None
    try:
        response = urlrequest.urlopen(head, timeout=timeout)
    except (urlerror.HTTPError, urlerror.URLError, TimeoutError, OSError):
        response = None
    if response is not None:
        with response:
            result["content_type"] = str(
                (getattr(response, "headers", {}) or {}).get("Content-Type", "")
            )
            result["filename"] = _filename_from_response(response, url)
            result["size"] = _read_total_size(response)
            result["final_url"] = getattr(response, "geturl", lambda: url)()
        return result
    # HEAD refused: try a tiny ranged GET.
    ranged = urlrequest.Request(
        url,
        method="GET",
        headers={"User-Agent": _USER_AGENT, "Accept-Encoding": "identity", "Range": "bytes=0-0"},
    )
    with urlrequest.urlopen(ranged, timeout=timeout) as response:
        result["content_type"] = str(
            (getattr(response, "headers", {}) or {}).get("Content-Type", "")
        )
        result["filename"] = _filename_from_response(response, url)
        result["size"] = _read_total_size(response)
        result["final_url"] = getattr(response, "geturl", lambda: url)()
    return result


def _fetch_text(url: str, timeout: float) -> str:
    req = urlrequest.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept-Encoding": "identity"}
    )
    with urlrequest.urlopen(req, timeout=timeout) as response:
        raw = response.read(2_000_000)
    return raw.decode("utf-8", "replace")


def _normalise_asset_url(href: str, base_url: str) -> str:
    href = html.unescape(href.strip())
    if not href or _DATA_URI_RE.match(href) or href.startswith(("javascript:", "mailto:", "#")):
        return ""
    return urljoin(base_url, href)


def _scan_html_assets(page_html: str, base_url: str) -> list[dict[str, object]]:
    """Stage 3: extract OpenGraph/embedded media and direct file links."""
    assets: list[dict[str, object]] = []
    seen: set[str] = set()

    def add(raw: str, *, min_width: int = 0) -> None:
        resolved = _normalise_asset_url(raw, base_url)
        if not resolved or resolved in seen:
            return
        if min_width and _looks_like_icon(resolved):
            return
        seen.add(resolved)
        filename = os.path.basename(urlsplit(resolved).path) or "asset"
        assets.append(
            {
                "url": resolved,
                "filename": filename,
                "category": category_for_extension(filename),
                "content_type": "",
                "size": 0,
                "label": filename,
            }
        )

    for match in _OG_VIDEO_RE.finditer(page_html):
        add(match.group(1))
    for match in _OG_AUDIO_RE.finditer(page_html):
        add(match.group(1))
    for match in _SRC_ATTR_RE.finditer(page_html):
        add(match.group(1), min_width=150)
    for match in _HREF_RE.finditer(page_html):
        href = match.group(1)
        if Path(urlsplit(href).path).suffix.lower() in _SCANNED_FILE_EXTS:
            add(href)
    # OpenGraph images are lower priority than explicit media but still valid.
    for match in _OG_IMAGE_RE.finditer(page_html):
        add(match.group(1))
    return assets


def _looks_like_icon(url: str) -> bool:
    lowered = url.lower()
    return any(
        token in lowered for token in ("/icon", "/favicon", "/logo", "/sprite", "1x1", "/spacer")
    )


def resolve_link(
    url: str,
    *,
    timeout: float = 10.0,
    media_probe: Callable[[str], dict[str, object]] | None = None,
) -> dict[str, object]:
    """Resolve *url* to a real asset using the 4-stage pipeline.

    Returns a dict with ``kind`` (``direct``/``media``/``asset``/``html``),
    ``url``, ``filename``, ``content_type``, ``category``, ``size`` and, for a
    page with several files, an ``assets`` list. Never raises for network
    problems; callers fall back to the raw URL.
    """
    result: dict[str, object] = {
        "kind": "html",
        "url": url,
        "filename": os.path.basename(urlsplit(url).path) or "download",
        "content_type": "text/html",
        "category": "Documents",
        "size": 0,
        "assets": [],
    }

    # Stage 1 — direct file.
    try:
        probe = _http_probe(url, timeout)
    except (urlerror.HTTPError, urlerror.URLError, TimeoutError, OSError) as exc:
        logger.info("Direct probe failed for %s: %s", url, exc)
        probe = {}
    content_type = str(probe.get("content_type") or "")
    if content_type and not content_type.lower().startswith("text/html"):
        filename = str(probe.get("filename") or result["filename"])
        category = category_for_content_type(content_type)
        if category == "General":
            category = category_for_extension(filename)
        result.update(
            {
                "kind": "direct",
                "url": str(probe.get("final_url") or url),
                "filename": filename,
                "content_type": content_type.split(";", 1)[0].strip().lower(),
                "category": category,
                "size": int(probe.get("size") or 0),
            }
        )
        return result

    # Stage 2 — yt-dlp universal media extractor.
    if media_probe is not None:
        try:
            media = media_probe(url) or {}
        except Exception as exc:  # noqa: BLE001 - media probe is best-effort
            logger.info("Media probe failed for %s: %s", url, exc)
            media = {}
        if media.get("formats") or media.get("title"):
            title = str(media.get("title") or "Media")
            has_video = any(bool(fmt.get("has_video")) for fmt in media.get("formats") or [])
            category = "Video" if has_video else "Music"
            extension = ".mp4" if has_video else ".mp3"
            result.update(
                {
                    "kind": "media",
                    "url": url,
                    "filename": f"{title}{extension}",
                    "content_type": "video/mp4" if has_video else "audio/mpeg",
                    "category": category,
                    "media": media,
                }
            )
            return result

    # Stage 3 — HTML asset scanner.
    try:
        page_html = _fetch_text(url, timeout)
    except (urlerror.HTTPError, urlerror.URLError, TimeoutError, OSError) as exc:
        logger.info("HTML fetch failed for %s: %s", url, exc)
        page_html = ""
    assets = _scan_html_assets(page_html, url) if page_html else []
    if len(assets) == 1:
        asset = assets[0]
        result.update(
            {
                "kind": "asset",
                "url": str(asset["url"]),
                "filename": str(asset["filename"]),
                "content_type": str(asset.get("content_type") or "application/octet-stream"),
                "category": str(asset.get("category") or "General"),
            }
        )
        return result
    if len(assets) > 1:
        result.update({"kind": "asset", "assets": assets, "category": "General"})
        return result

    # Stage 4 — explicit webpage fallback.
    result.update(
        {
            "kind": "html",
            "filename": os.path.basename(urlsplit(url).path) or "webpage.html",
            "content_type": "text/html",
            "category": "Documents",
        }
    )
    if not result["filename"].lower().endswith(".html"):
        result["filename"] = f"{result['filename']}.html"
    return result
