from __future__ import annotations

import asyncio
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from ..config_models import YtDlpConfig
from ..core.cancel_token import CancelToken
from ..exceptions import ExtractionError
from ..protocols import DownloadResult, FormatChoice, FormatProbeResult, MediaExtractorProtocol

logger = logging.getLogger(__name__)


class _YtdlpLoggerAdapter:
    def __init__(self, logger: logging.Logger):
        self._logger = logger

    def debug(self, msg: str) -> None:
        self._logger.debug("yt-dlp: %s", msg)

    def info(self, msg: str) -> None:
        self._logger.info("yt-dlp: %s", msg)

    def warning(self, msg: str) -> None:
        self._logger.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        self._logger.error("yt-dlp: %s", msg)


def _format_label(has_video: bool, height: int | None, vcodec: str) -> str:
    if not has_video:
        return "Audio only"
    codec = "H.264" if vcodec in {"h264", "avc1"} else "HEVC" if vcodec in {"h265", "hevc"} else ""
    if not height:
        return f"Original{f' {codec}' if codec else ''}"
    return f"{height}p{f' {codec}' if codec else ''}"


def build_format_choices(info: dict[str, Any]) -> list[FormatChoice]:
    """Convert yt-dlp format metadata into FormatChoice entries.

    Uses IDM-grade deduplication (one clean option per height tier) with
    combined video+audio sizes. Falls back to the legacy per-codec listing
    when the new dedup produces no entries.
    """
    from ..universal_extractor import deduplicate_video_formats

    duration = float(info.get("duration") or 0.0) or None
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
        return [
            FormatChoice(
                format_id=str(entry.get("format_id") or ""),
                label=str(entry.get("label") or ""),
                ext=str(entry.get("ext") or ""),
                height=cast(int | None, entry.get("height")),
                vcodec=str(entry.get("vcodec") or ""),
                acodec=str(entry.get("acodec") or ""),
                has_video=bool(entry.get("has_video")),
                filesize=int(cast(int | None, entry.get("combined_size")) or 0),
                size_is_approximate=True,
                selector=str(entry.get("selector") or ""),
                compatible=bool(entry.get("compatible")),
            )
            for entry in deduped
        ]

    # Legacy fallback path
    choices: list[FormatChoice] = []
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
        size = int(exact_size or approximate_size or 0)
        has_video = vcodec != "none"

        key = (ext, height_value, "avc1" if vcodec in {"h264", "avc1"} else vcodec)
        if key in seen:
            continue
        seen.add(key)

        choices.append(
            FormatChoice(
                format_id=str(entry.get("format_id") or ""),
                label=_format_label(has_video, height_value, vcodec),
                ext=ext,
                height=height_value,
                vcodec=vcodec,
                acodec=acodec,
                has_video=has_video,
                filesize=int(size) if isinstance(size, (int, float)) else 0,
                size_is_approximate=not bool(exact_size) and bool(approximate_size),
                selector=(
                    str(entry.get("format_id") or "") + "+bestaudio/best"
                    if has_video and acodec == "none"
                    else str(entry.get("format_id") or "")
                ),
                compatible=vcodec in {"h264", "avc1", "none"},
            )
        )

    choices.sort(key=lambda c: (bool(c.has_video), c.height or 0), reverse=True)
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


class MediaExtractor(MediaExtractorProtocol):
    def __init__(self, config: YtDlpConfig):
        self._config = config
        self._logger = logging.getLogger(__name__)

    async def extract(
        self,
        url: str,
        destination: Path,
        format_selector: str | None = None,
        progress: Callable[[int, int], None] | None = None,
        cancel: CancelToken | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult:
        try:
            import yt_dlp
        except ImportError as exc:
            raise ExtractionError(
                "Downloading from this site requires the yt-dlp package. Install it with: pip install yt-dlp",
                url,
                "yt-dlp",
                cause=exc,
            ) from exc

        destination.parent.mkdir(parents=True, exist_ok=True)
        output_name = (
            "%(title)s [%(format_id)s].%(ext)s" if format_selector else "%(title)s.%(ext)s"
        )
        output_template = str(destination.parent / output_name)

        ffmpeg_path = self._find_ffmpeg()
        if convert_profile == "mp3" and ffmpeg_path is None:
            raise ExtractionError(
                "FFmpeg is required to produce a normalized MP3 download.",
                url,
                "yt-dlp",
            )

        def progress_hook(payload: dict[str, Any]) -> None:
            if cancel and cancel.is_cancelled:
                raise InterruptedError("Download cancelled")
            if progress is None or payload.get("status") != "downloading":
                return
            try:
                downloaded = self._coerce_int(payload.get("downloaded_bytes"))
                total = self._coerce_int(payload.get("total_bytes")) or self._coerce_int(
                    payload.get("total_bytes_estimate")
                )
                progress(downloaded, total)
            except InterruptedError:
                raise
            except Exception:
                self._logger.debug("Ignoring progress hook failure", exc_info=True)

        selected_format = format_selector or (
            "bestaudio/best"
            if convert_profile == "mp3"
            else self._resolve_format(None, ffmpeg_path is not None)
        )
        options: dict[str, Any] = {
            "format": selected_format,
            "outtmpl": output_template,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "concurrent_fragment_downloads": self._config.concurrent_fragments,
            "buffersize": self._config.buffer_size,
            "http_chunk_size": self._config.http_chunk_size,
            "socket_timeout": max(300, 60),
            "retries": self._config.retries,
            "fragment_retries": self._config.retries,
            "file_access_retries": 5,
            "skip_unavailable_fragments": False,
            "extractor_args": self._fast_extractor_args(),
            "progress_hooks": [progress_hook],
            "logger": _YtdlpLoggerAdapter(self._logger),
            "http_headers": self._build_http_headers(request_headers),
        }
        js_runtime = self._find_js_runtime()
        if js_runtime:
            options["js_runtimes"] = {"deno": {"path": js_runtime}}

        loop = asyncio.get_event_loop()

        def run_extraction() -> tuple[str, dict]:
            info: dict | None = None
            with yt_dlp.YoutubeDL(cast(Any, options)) as downloader:
                try:
                    info = cast(dict[str, Any], downloader.extract_info(url, download=True))
                except getattr(yt_dlp, "DownloadError", RuntimeError) as exc:
                    raise ExtractionError(
                        self._explain_extractor_error(url, str(exc)),
                        url,
                        getattr(info, "extractor_key", "unknown")
                        if isinstance(info, dict)
                        else "unknown",
                        cause=exc,
                        retryable="429" in str(exc).lower()
                        or "too many requests" in str(exc).lower(),
                    ) from exc

                if info is None:
                    raise ExtractionError("Media extraction returned no info.", url, "unknown")

                candidates = [
                    Path(entry["filepath"]) for entry in info.get("requested_downloads") or []
                ]
                prepared = Path(downloader.prepare_filename(cast(Any, info)))
                candidates.append(prepared)
                if ffmpeg_path:
                    candidates.append(prepared.with_suffix(".mp4"))

                existing = [
                    p
                    for p in candidates
                    if p.exists() and p.is_file() and p.suffix not in {".part", ".ytdl"}
                ]
                if not existing:
                    raise ExtractionError(
                        "Media extraction finished without producing a media file.",
                        url,
                        info.get("extractor_key", "unknown"),
                    )

                final = self._normalize_media_name(max(existing, key=lambda p: p.stat().st_mtime))
                return str(final), dict(info)

        try:
            final_path, info = await loop.run_in_executor(None, run_extraction)
        except InterruptedError:
            raise
        except ExtractionError:
            raise
        except Exception as exc:
            raise ExtractionError(str(exc), url, "unknown", cause=exc) from exc

        # Post-process if needed
        if convert_profile and ffmpeg_path:
            # Conversion would be handled by ConversionService
            pass

        return DownloadResult(path=Path(final_path), size=Path(final_path).stat().st_size, url=url)

    async def probe_formats(self, url: str) -> FormatProbeResult:
        try:
            import yt_dlp
        except ImportError as exc:
            raise ExtractionError(
                "Probing media requires the yt-dlp package.",
                url,
                "yt-dlp",
                cause=exc,
            ) from exc

        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "logger": _YtdlpLoggerAdapter(self._logger),
            "socket_timeout": max(60, 60),
            "extractor_args": self._fast_extractor_args(),
        }
        js_runtime = self._find_js_runtime()
        if js_runtime:
            options["js_runtimes"] = {"deno": {"path": js_runtime}}

        loop = asyncio.get_event_loop()

        def run_probe() -> FormatProbeResult:
            with yt_dlp.YoutubeDL(cast(Any, options)) as downloader:
                try:
                    info = downloader.extract_info(url, download=False)
                except getattr(yt_dlp, "DownloadError", RuntimeError) as exc:
                    raise ExtractionError(
                        self._explain_extractor_error(url, str(exc)),
                        url,
                        "unknown",
                        cause=exc,
                    ) from exc

                return FormatProbeResult(
                    title=str(info.get("title") or "Video"),
                    duration=float(info.get("duration") or 0.0),
                    thumbnail=str(info.get("thumbnail") or ""),
                    extractor=str(info.get("extractor_key") or ""),
                    formats=build_format_choices(dict(info)),
                )

        return await loop.run_in_executor(None, run_probe)

    def _coerce_int(self, value: Any, default: int = 0) -> int:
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

    def _resolve_format(self, media_format: str | None, has_ffmpeg: bool) -> str:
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

    def _fast_extractor_args(self) -> dict[str, Any]:
        return {
            "youtube": [
                "player_client=android",
                "player_client=tv_embedded",
                "player_client=ios",
                "player_client=web",
            ],
            "youtubepref": ["player_client=android"],
        }

    def _find_ffmpeg(self) -> str | None:
        return shutil.which("ffmpeg")

    def _find_js_runtime(self) -> str | None:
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

    def _build_http_headers(self, request_headers: dict[str, str] | None) -> dict[str, str]:
        headers = {}
        if request_headers:
            if request_headers.get("referer"):
                headers["Referer"] = request_headers["referer"]
            if request_headers.get("origin"):
                headers["Origin"] = request_headers["origin"]
            if request_headers.get("user-agent"):
                headers["User-Agent"] = request_headers["user-agent"]
        return headers

    def _normalize_media_name(self, path: Path) -> Path:
        from ..filename import sanitize_filename

        cleaned = sanitize_filename(path.stem)
        if cleaned == path.stem:
            return path
        target = path.with_name(f"{cleaned}{path.suffix}")
        if target.exists():
            return path
        try:
            path.rename(target)
        except OSError as exc:
            self._logger.warning("Could not rename %s to %s: %s", path.name, target.name, exc)
            return path
        return target

    def _explain_extractor_error(self, url: str, message: str) -> str:
        from urllib.parse import urlsplit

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
