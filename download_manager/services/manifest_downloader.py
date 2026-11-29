from __future__ import annotations

import asyncio
import logging
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core.cancel_token import CancelToken
from ..exceptions import DownloadError
from ..protocols import DownloadResult, ManifestDownloaderProtocol

logger = logging.getLogger(__name__)

MANIFEST_RE = re.compile(r"\.m3u8(?:[?#]|$)|\.mpd(?:[?#]|$)", re.IGNORECASE)


def is_manifest_url(url: str) -> bool:
    return bool(MANIFEST_RE.search(url or ""))


def sanitize_request_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    normalized = {str(name).lower(): value for name, value in headers.items()} if headers else {}
    for name in ("referer", "origin", "user-agent"):
        value = normalized.get(name)
        if isinstance(value, str) and value.strip():
            result[name] = value.strip()
    return result


def build_ffmpeg_header_args(headers: dict[str, Any] | None) -> list[str]:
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
    headers: dict[str, Any] | None = None,
    audio_only: bool = False,
    audio_quality: str = "192k",
    transcode_video: bool = False,
) -> list[str]:
    from ..audio_converter import normalize_mp3_quality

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


class ManifestDownloader(ManifestDownloaderProtocol):
    def __init__(self) -> None:
        self._logger = logging.getLogger(__name__)

    def _find_ffmpeg(self) -> str | None:
        import shutil

        return shutil.which("ffmpeg")

    async def download(
        self,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
        cancel: CancelToken | None = None,
        audio_only: bool = False,
        audio_quality: str = "192k",
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult:
        ffmpeg_path = self._find_ffmpeg()
        if ffmpeg_path is None:
            raise DownloadError(
                "FFmpeg was not found. Install FFmpeg or include it in the app bundle.",
                url,
            )

        destination.parent.mkdir(parents=True, exist_ok=True)
        suffix = ".mp3" if audio_only else ".mp4"
        destination = destination.with_suffix(suffix)
        staging = destination.with_name(f"{destination.stem}.converting{destination.suffix}")
        command = build_manifest_command(
            ffmpeg_path, url, staging, request_headers, audio_only, audio_quality
        )

        try:
            detail = await self._run_ffmpeg(command, cancel, progress, None)
            if detail and not audio_only:
                # Fallback with transcoding
                fallback_command = build_manifest_command(
                    ffmpeg_path,
                    url,
                    staging,
                    request_headers,
                    transcode_video=True,
                )
                fallback_detail = await self._run_ffmpeg(fallback_command, cancel, progress, None)
                if fallback_detail:
                    raise DownloadError("FFmpeg manifest download failed. " + fallback_detail, url)
            elif detail:
                raise DownloadError("FFmpeg manifest download failed. " + detail, url)

            if not staging.is_file() or staging.stat().st_size <= 0:
                raise DownloadError("FFmpeg did not produce a valid media file.", url)

            os.replace(staging, destination)
        except BaseException:
            staging.unlink(missing_ok=True)
            raise

        return DownloadResult(path=destination, size=destination.stat().st_size, url=url)

    async def _run_ffmpeg(
        self,
        command: list[str],
        cancel: CancelToken | None,
        progress: Callable[[int, int], None] | None,
        duration_seconds: float | None,
    ) -> str:
        loop = asyncio.get_event_loop()

        def run_ffmpeg_sync() -> str:
            process: subprocess.Popen[str] | None = None
            with tempfile.TemporaryFile(mode="w+b") as diagnostics:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=diagnostics,
                    text=True,
                    errors="replace",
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
                        if cancel and cancel.is_cancelled:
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
                            progress is not None
                            and elapsed is not None
                            and duration_seconds
                            and duration_seconds > 0
                        ):
                            # Note: sync callback from thread - would need to be async-safe
                            pass
                    process.wait()
                finally:
                    stdout.close()
                    reader.join(timeout=1)

                if process.returncode == 0:
                    return ""
                diagnostics.seek(0)
                detail = diagnostics.read().decode("utf-8", "replace").strip()
                return " | ".join(detail.splitlines()[-5:]) if detail else "FFmpeg failed"

        return await loop.run_in_executor(None, run_ffmpeg_sync)
